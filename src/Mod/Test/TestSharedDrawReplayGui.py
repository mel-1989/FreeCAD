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

if App.GuiUp:
    import FreeCADGui as Gui
    from FreeCADGui import Selection
    from PySide6 import QtGui, QtWidgets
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


def _differing(a, b):
    """The number of pixels that differ between two QImages."""
    assert a.size() == b.size()
    n = 0
    for y in range(a.height()):
        for x in range(a.width()):
            if a.pixel(x, y) != b.pixel(x, y):
                n += 1
    return n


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

    def _image(self, name="img", view=None):
        path = os.path.join(self.tmp.name, name + ".png")
        (view or self.view).saveImage(path, SIZE[0], SIZE[1], "Current")
        img = QtGui.QImage(path)
        self.assertFalse(img.isNull())
        return img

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

    def test_lighting_model_change_drops_the_recordings(self):
        off0, on0, _ = self._both("lit")
        self.assertEqual(_differing(on0, off0), 0)
        # the scene of the documents hangs below the second child of the view's root
        root = self.view.getSceneGraph().getChild(1)
        light = coin.SoLightModel()
        light.model = coin.SoLightModel.BASE_COLOR
        light.setOverride(True)
        root.insertChild(light, 0)
        try:
            _flush()
            on1 = self._image("flat_on")
            self._replay(False)
            off1 = self._image("flat_off")
            self.assertGreater(_differing(off1, off0), 500, "the lighting change must show")
            self.assertEqual(_differing(on1, off1), 0, "recordings made under the old lighting replayed")
        finally:
            root.removeChild(light)
            _flush()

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
        self.assertEqual(_differing(self._image("first_again"), off), 0)
        # close the second view, the first stays open and replays on
        mdi = Gui.getMainWindow().findChild(QtWidgets.QMdiArea)
        mdi.activeSubWindow().close()
        _flush()
        self.assertEqual(_differing(self._image("first_after_close"), off), 0)
