# SPDX-License-Identifier: LGPL-2.1-or-later

"""GUI tests for the shared-draw replay (G05 slice 5b).

With the preference View/SharedDrawReplay on, the geometry of a linked object is recorded once into an
OpenGL display list and replayed for every link instance instead of being traversed again per link. The
technique is generic (OpenGL 2.1 display lists, compare Coin's own SoSeparator render caching); the
frame must be exactly the one the stock traversal draws.

Registered in InitGui.py, so only FreeCAD -t TestSharedDrawReplayGui runs them. Each test renders the 3D
view offscreen with View.saveImage at a fixed size and compares pixels with the same scene drawn with the
preference off. The counters of Gui.sharedDrawReplayStats() show that the replay really ran (a test of
the pixels alone would pass with the replay never switched on).
"""

import os
import tempfile
import time
import unittest

import FreeCAD as App

try:
    import numpy as np
except ImportError:  # pragma: no cover
    np = None

if App.GuiUp:
    import FreeCADGui as Gui
    from FreeCADGui import Selection
    from PySide6 import QtGui, QtOpenGLWidgets, QtWidgets
    from pivy import coin  # noqa: F401  (loads the SWIG wrapper getCameraNode needs)

PARAMS = "User parameter:BaseApp/Preferences/View"
KEY = "SharedDrawReplay"
CULL_KEY = "SmallComponentCullPixels"
SIZE = (400, 300)
LINKS = 5


def _flush():
    for _ in range(25):
        Gui.updateGui()
        QtWidgets.QApplication.processEvents()
        time.sleep(0.01)


def _array(img):
    img = img.convertToFormat(QtGui.QImage.Format_RGBA8888)
    return np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.width(), 4).copy()


def _differing(a, b):
    """The number of pixels that differ between two images (arrays of rows of RGBA)."""
    assert a.shape == b.shape, (a.shape, b.shape)
    return int((a != b).any(axis=2).sum())


@unittest.skipUnless(App.GuiUp, "Requires the FreeCAD GUI")
class TestSharedDrawReplayGui(unittest.TestCase):
    def setUp(self):
        self.params = App.ParamGet(PARAMS)
        self.saved = self.params.GetBool(KEY, False)
        self.saved_cull = self.params.GetInt(CULL_KEY, 0)
        self.params.SetBool(KEY, False)
        self.params.SetInt(CULL_KEY, 0)
        # the GUI lane's default profile has selection off, and the selection test needs it
        self.saved_selection = self.params.GetBool("EnableSelection", True)
        self.params.SetBool("EnableSelection", True)
        self.doc = App.newDocument("TestSharedDrawReplayGui")
        Gui.ActiveDocument = Gui.getDocument(self.doc.Name)
        self.view = Gui.ActiveDocument.ActiveView
        self.view.setAxisCross(False)
        self.tmp = tempfile.TemporaryDirectory()
        self.box = self.doc.addObject("Part::Box", "Box")
        self.box.ViewObject.Visibility = False
        self.links = []
        for i in range(LINKS):
            link = self.doc.addObject("App::Link", "Link%d" % i)
            link.LinkedObject = self.box
            link.Placement = App.Placement(App.Vector(30 * i, 0, 0), App.Rotation())
            self.links.append(link)
        self.doc.recompute()
        for link in self.links:
            link.ViewObject.Visibility = True
        self.view.setCameraType("Orthographic")
        self.view.viewIsometric()
        self.camera = self.view.getCameraNode()
        self.camera.height.setValue(200.0)
        _flush()
        self.gl = self._gl_widget()

    def tearDown(self):
        self.params.SetBool(KEY, self.saved)
        self.params.SetInt(CULL_KEY, self.saved_cull)
        self.params.SetBool("EnableSelection", self.saved_selection)
        try:
            Selection.clearSelection()
        except Exception:
            pass
        App.closeDocument(self.doc.Name)
        self.tmp.cleanup()

    def _gl_widget(self):
        for g in Gui.getMainWindow().findChildren(QtOpenGLWidgets.QOpenGLWidget):
            parent = g.parentWidget()
            if (
                parent is not None
                and parent.metaObject().className() == "Gui::View3DInventorViewer"
                and g.isVisible()
            ):
                return g
        self.fail("no visible 3D view")

    def _image(self, name="img", view=None):
        """The frame the viewer drew last (its own GL context, so recordings made before are reused),
        or, for another view, a render of that view with saveImage (a context of its own)."""
        if view is not None:
            path = os.path.join(self.tmp.name, name + ".png")
            view.saveImage(path, SIZE[0], SIZE[1], "Current")
            img = QtGui.QImage(path)
        else:
            _flush()
            img = self.gl.grabFramebuffer()
        self.assertFalse(img.isNull())
        return _array(img)

    def _replay(self, on):
        self.params.SetBool(KEY, on)
        _flush()

    def _stats(self):
        return Gui.sharedDrawReplayStats()

    def _both(self, name, view=None):
        """The frame with the replay off, then on: (off image, on image, counters gained while on)."""
        self._replay(False)
        off = self._image(name + "_off", view)
        before = self._stats()
        self._replay(True)
        on = self._image(name + "_on", view)
        after = self._stats()
        gained = {k: after[k] - before[k] for k in after}
        return off, on, gained

    def _drawn(self, name):
        """The scene with every link hidden, to see that a frame holds the links."""
        for link in self.links:
            link.ViewObject.Visibility = False
        _flush()
        img = self._image(name)
        for link in self.links:
            link.ViewObject.Visibility = True
        _flush()
        return img

    def test_replayed_frame_equals_stock_frame(self):
        empty = self._drawn("empty")
        off, on, gained = self._both("plain")
        self.assertGreater(_differing(off, empty), 1000, "the links must draw")
        self.assertGreater(gained["replayed"], 0, "the replay never ran")
        self.assertEqual(_differing(on, off), 0, "replayed frame differs from the stock frame")

        # the preference is live: off again, the stock traversal draws and nothing is replayed
        self._replay(False)
        before = self._stats()
        again = self._image("again")
        self.assertEqual(self._stats()["replayed"], before["replayed"], "replay still running when off")
        self.assertEqual(_differing(again, off), 0)

        # and on again: the old recordings are dropped and the frame is still the same
        self._replay(True)
        self.assertEqual(_differing(self._image("on_again"), off), 0)

    def test_replay_with_the_small_component_cull(self):
        # far out the links are a few pixels; the cull decides per link, the replay must agree
        self.camera.height.setValue(3000.0)
        _flush()
        self.params.SetInt(CULL_KEY, 4)
        _flush()
        off, on, _ = self._both("far")
        self.assertEqual(_differing(on, off), 0, "replay differs under the cull (far)")
        self.camera.height.setValue(200.0)
        _flush()
        off, on, gained = self._both("near")
        self.assertEqual(_differing(on, off), 0, "replay differs under the cull (near)")

    def test_selected_link_falls_back(self):
        off_plain, on_plain, _ = self._both("plain")
        self.assertEqual(_differing(on_plain, off_plain), 0)
        Selection.addSelection(self.links[2])
        # the selection colour reaches the scene graph a little after addSelection returns
        for _ in range(40):
            _flush()
            off_sel = self._image("sel_check")
            if _differing(off_sel, off_plain) > 0:
                break
        self._replay(False)
        off_sel = self._image("sel_off")
        self.assertGreater(_differing(off_sel, off_plain), 100, "selection not visible")
        before = self._stats()
        self._replay(True)
        on_sel = self._image("sel_on")
        gained = {k: v - before[k] for k, v in self._stats().items()}
        self.assertGreater(gained["fb_selection"], 0, "the selected link did not fall back")
        self.assertEqual(_differing(on_sel, off_sel), 0, "selected link drawn without its highlight")

        # preselection of another link is a highlight too
        Selection.clearSelection()
        for _ in range(40):
            _flush()
            if _differing(self._image("cleared"), off_plain) == 0:
                break
        self.assertEqual(_differing(self._image("cleared2"), off_plain), 0, "selection not cleared")

    def test_override_colour_falls_back(self):
        off_plain, _, _ = self._both("plain")
        vo = self.links[1].ViewObject
        vo.OverrideMaterial = True
        vo.ShapeAppearance = (App.Material(DiffuseColor=(1.0, 0.0, 0.0, 1.0)),)
        _flush()
        self._replay(False)
        off_col = self._image("col_off")
        self.assertGreater(_differing(off_col, off_plain), 100, "override colour not visible")
        before = self._stats()
        self._replay(True)
        on_col = self._image("col_on")
        gained = {k: v - before[k] for k, v in self._stats().items()}
        self.assertGreater(gained["fb_content"], 0, "the coloured link did not fall back: %s" % gained)
        self.assertEqual(_differing(on_col, off_col), 0, "colour override lost under the replay")
        # without the override the replay runs again, with the same pixels as the stock frame
        vo.OverrideMaterial = False
        _flush()
        self._replay(False)
        off_back = self._image("back_off")
        self.assertEqual(_differing(off_back, off_plain), 0, "override not removed")
        before = self._stats()
        self._replay(True)
        on_back = self._image("back_on")
        self.assertGreater(self._stats()["replayed"], before["replayed"], "replay did not resume")
        self.assertEqual(_differing(on_back, off_back), 0)

    def test_view_dependent_link_and_edit_mode_fall_back(self):
        off_plain, _, _ = self._both("plain")
        link = self.links[3]
        # the placement indicator hangs below the root of the linked Box (its size follows the view)
        self.box.Placement = App.Placement(App.Vector(0, 80, 0), App.Rotation())
        self.box.ViewObject.Visibility = True
        self.doc.recompute()
        _flush()
        off_plain, _, _ = self._both("plain2")
        self.box.ViewObject.ShowPlacement = True
        _flush()
        self._replay(False)
        off_axes = self._image("axes_off")
        before = self._stats()
        self._replay(True)
        on_axes = self._image("axes_on")
        self.assertEqual(_differing(on_axes, off_axes), 0, "view dependent content differs under the replay")
        self.box.ViewObject.ShowPlacement = False
        _flush()
        Gui.ActiveDocument.setEdit(link.Name)
        _flush()
        try:
            self._replay(False)
            off_edit = self._image("edit_off")
            before = self._stats()
            self._replay(True)
            on_edit = self._image("edit_on")
            self.assertEqual(_differing(on_edit, off_edit), 0, "link in edit mode differs under the replay")
            self.assertGreater(self._stats()["fb_editing"] + self._stats()["fb_view_dependent"], 0)
        finally:
            Gui.ActiveDocument.resetEdit()
            _flush()

    def test_plain_link_is_replayed_as_a_whole(self):
        # a plain link is replayed without walking the nodes above its prototype (link root, the
        # link's own root, shape hints): the counter of the link level replay rises, the frame is the stock one
        off, on, gained = self._both("whole")
        self.assertGreater(gained["replayed_link"], 0, "no link was replayed as a whole: %s" % gained)
        self.assertEqual(_differing(on, off), 0, "link level replay differs from the stock frame")

    def test_link_override_material_is_not_skipped(self):
        # LinkView.setMaterial puts a colour override on the link's own root, a node the link level
        # replay does not walk: it must draw by the stock walk and show its colour
        off_plain, _, _ = self._both("plain")
        self.links[2].ViewObject.LinkView.setMaterial(App.Material(DiffuseColor=(1.0, 0.0, 0.0, 1.0)))
        _flush()
        self._replay(False)
        off_col = self._image("col_off")
        self.assertGreater(_differing(off_col, off_plain), 100, "override colour not visible")
        before = self._stats()
        self._replay(True)
        on_col = self._image("col_on")
        gained = {k: v - before[k] for k, v in self._stats().items()}
        self.assertGreater(gained["fb_color_override"], 0, "no fall-back: %s" % gained)
        self.assertEqual(_differing(on_col, off_col), 0, "override colour lost under the link level replay")

    def test_array_elements_are_replayed_as_a_whole(self):
        for link in self.links:
            link.ViewObject.Visibility = False
        arr = self.doc.addObject("App::Link", "Array")
        arr.LinkedObject = self.box
        arr.ElementCount = 8
        arr.Placement = App.Placement(App.Vector(0, 60, 0), App.Rotation())
        self.doc.recompute()
        arr.ViewObject.Visibility = True
        for i, el in enumerate(arr.ElementList):
            el.Placement = App.Placement(App.Vector(20 * i, 0, 0), App.Rotation())
        self.doc.recompute()
        _flush()
        off, on, gained = self._both("array")
        self.assertGreater(gained["replayed_link"], 0, "no element was replayed as a whole: %s" % gained)
        self.assertEqual(_differing(on, off), 0, "array elements differ under the replay")

    def test_changed_prototype_is_recorded_again(self):
        off0, on0, gained0 = self._both("before")
        self.assertEqual(_differing(on0, off0), 0)
        self.assertGreater(gained0["recorded"], 0)
        self.box.Height = 40.0
        self.doc.recompute()
        _flush()
        recorded = self._stats()["recorded"]
        off1, on1, gained1 = self._both("after")
        self.assertGreater(_differing(off1, off0), 500, "the new shape must show")
        self.assertEqual(_differing(on1, off1), 0, "replayed links show the old shape")
        self.assertGreater(self._stats()["recorded"], recorded, "no new recording after the change")
        # a second change, while the replay stays on
        self.box.Length = 25.0
        self.doc.recompute()
        _flush()
        on2 = self._image("on2")
        self._replay(False)
        off2 = self._image("off2")
        self.assertGreater(_differing(off2, off1), 200)
        self.assertEqual(_differing(on2, off2), 0, "replayed links show the shape before the second change")

    def test_mirrored_link_records_under_its_own_shape_hints(self):
        # a link scaled by -1 flips the winding of its faces; the link's shape-hints node is skipped by the
        # link level replay, so the recording is keyed by the hints. A mirrored link must get a recording
        # of its own, else it replays the unmirrored list and draws with the wrong winding (back faces)
        for kind in ("Part::Plane", "Part::Box"):
            with self.subTest(kind=kind):
                for link in self.links:
                    link.ViewObject.Visibility = False
                proto = self.doc.addObject(kind, "Proto" + kind[-3:])
                proto.ViewObject.Visibility = False
                links = []
                for i in range(6):
                    link = self.doc.addObject("App::Link", "M%s%d" % (kind[-3:], i))
                    link.LinkedObject = proto
                    link.Placement = App.Placement(
                        App.Vector(30 * (i % 3), 30 * (i // 3), 0), App.Rotation(App.Vector(1, 1, 0), 17 * i)
                    )
                    links.append(link)
                self.doc.recompute()
                for link in links:
                    link.ViewObject.Visibility = True
                _flush()
                off_plain, on_plain, gained_plain = self._both("plain" + kind[-3:])
                self.assertEqual(_differing(on_plain, off_plain), 0)
                self.assertGreater(gained_plain["replayed_link"], 0, "no replay: %s" % gained_plain)
                for i in (0, 2, 3):
                    links[i].ScaleVector = App.Vector(-1, 1, 1) if i % 2 == 0 else App.Vector(1, -1, 1)
                self.doc.recompute()
                _flush()
                off, on, gained = self._both("mirrored" + kind[-3:])
                self.assertGreater(_differing(off, off_plain), 100, "the mirroring must show")
                self.assertGreater(gained["replayed_link"], 0, "no link was replayed as a whole: %s" % gained)
                self.assertEqual(_differing(on, off), 0, "mirrored link differs under the replay")
                self.assertGreaterEqual(
                    gained["recorded"], 2, "mirrored hints share the recording of the plain ones: %s" % gained
                )
                for link in links:
                    link.ViewObject.Visibility = False
                self.doc.removeObject(proto.Name)
                for link in links:
                    self.doc.removeObject(link.Name)
                self.doc.recompute()

    def test_lighting_model_change_drops_the_recordings(self):
        off0, on0, _ = self._both("lit")
        self.assertEqual(_differing(on0, off0), 0)
        # the scene of the documents hangs below the second child of the view's root
        root = self.view.getSceneGraph().getChild(1)
        light = coin.SoLightModel()
        light.model = coin.SoLightModel.BASE_COLOR
        light.setOverride(True)
        root.insertChild(light, 0)
        removed = False
        try:
            # the recordings of the lit frame are dropped, the flat frame is recorded again
            on1 = self._image("flat_on")
            self._replay(False)
            off1 = self._image("flat_off")
            self.assertGreater(_differing(off1, off0), 500, "the lighting change must show")
            self.assertEqual(_differing(on1, off1), 0, "recordings made under the old lighting replayed")
            # and back: the flat recording must not be replayed under the lit scene
            self._replay(True)
            self.assertEqual(_differing(self._image("flat_on_again"), off1), 0)
            root.removeChild(light)
            removed = True
            on2 = self._image("lit_on_again")
            self._replay(False)
            off2 = self._image("lit_off_again")
            self.assertEqual(_differing(off2, off0), 0, "lighting not restored")
            self.assertEqual(_differing(on2, off2), 0, "flat recordings replayed under the lit scene")
        finally:
            if not removed:
                root.removeChild(light)
            _flush()

    def test_preselected_link_falls_back(self):
        off_plain, _, _ = self._both("plain")
        Selection.setPreselection(self.links[1], "")
        for _ in range(40):
            _flush()
            self._replay(False)
            off_hl = self._image("hl_off")
            if _differing(off_hl, off_plain) > 0:
                break
        self.assertGreater(_differing(off_hl, off_plain), 100, "preselection not visible")
        before = self._stats()
        self._replay(True)
        on_hl = self._image("hl_on")
        self.assertGreater(self._stats()["fb_selection"], before["fb_selection"], "no fall-back")
        self.assertEqual(_differing(on_hl, off_hl), 0, "preselected link drawn without its highlight")
        Selection.clearSelection()
        _flush()

    def test_cull_change_drops_the_recordings(self):
        # Links to an App::Part holding a big box and a tiny one. With the small component cull off the
        # whole part is recorded; with it on the tiny box is culled per link, so a recording made before
        # must not be replayed.
        for link in self.links:
            link.ViewObject.Visibility = False
        part = self.doc.addObject("App::Part", "Part")
        big = self.doc.addObject("Part::Box", "Big")
        tiny = self.doc.addObject("Part::Box", "Tiny")
        tiny.Length = tiny.Width = tiny.Height = 0.5
        tiny.Placement = App.Placement(App.Vector(12, 12, 0), App.Rotation())
        part.addObject(big)
        part.addObject(tiny)
        self.doc.recompute()
        part_links = []
        for i in range(LINKS):
            link = self.doc.addObject("App::Link", "PartLink%d" % i)
            link.LinkedObject = part
            link.Placement = App.Placement(App.Vector(30 * i, 0, 0), App.Rotation())
            part_links.append(link)
        self.doc.recompute()
        part.ViewObject.Visibility = False
        for link in part_links:
            link.ViewObject.Visibility = True
        _flush()
        off0, on0, gained = self._both("cull0")
        self.assertEqual(_differing(on0, off0), 0)
        self.assertGreater(gained["replayed"], 0, "the part links were not replayed")
        self.params.SetInt(CULL_KEY, 4)
        _flush()
        on1 = self._image("cull4_on")
        self._replay(False)
        off1 = self._image("cull4_off")
        self.assertGreater(_differing(off1, off0), 5, "the cull must remove the tiny boxes")
        self.assertEqual(_differing(on1, off1), 0, "recordings made without the cull replayed under it")

    def test_second_view_and_closing_a_view(self):
        self._replay(True)
        off, on, gained = self._both("first")
        self.assertEqual(_differing(on, off), 0)
        view2 = Gui.ActiveDocument.createView("Gui::View3DInventor")
        _flush()
        view2.setCameraType("Orthographic")
        view2.viewIsometric()
        view2.getCameraNode().height.setValue(200.0)
        _flush()
        self._replay(False)
        off2 = self._image("second_off", view2)
        self._replay(True)
        on2 = self._image("second_on", view2)
        self.assertEqual(_differing(on2, off2), 0, "second view differs under the replay")
        # the first view still draws the same after the second one drew from its own context
        off_first = self._image("first_off_2")
        self._replay(False)
        off_first = self._image("first_off_3")
        self._replay(True)
        self.assertEqual(_differing(self._image("first_again"), off_first), 0)
        # close the second view, the first stays open and replays on
        mdi = Gui.getMainWindow().findChild(QtWidgets.QMdiArea)
        mdi.activeSubWindow().close()
        _flush()
        self._replay(False)
        off_after = self._image("first_off_after")
        before = self._stats()["replayed"]
        self._replay(True)
        after = self._image("first_after_close")
        self.assertGreater(self._stats()["replayed"], before, "the first view stopped replaying")
        self.assertEqual(_differing(after, off_after), 0)
