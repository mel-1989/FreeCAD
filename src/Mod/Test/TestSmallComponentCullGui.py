# SPDX-License-Identifier: LGPL-2.1-or-later

"""GUI tests for small-component culling (G05 slice 5a).

With the preference View/SmallComponentCullPixels at N > 0 a link whose projected screen extent is under
N pixels is not drawn; it draws again as soon as it projects at N pixels or more. The behaviour is generic
level-of-detail practice (compare Coin's SoSeparator culling and screen-space size tests).

Registered in InitGui.py, so only FreeCAD -t TestSmallComponentCullGui runs them. Each test renders the
3D view offscreen with View.saveImage at a fixed size and compares pixels with a render of the same scene
with the link hidden (nothing drawn) and with the cull off.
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
KEY = "SmallComponentCullPixels"
SIZE = (400, 300)
THRESHOLD = 4


def _flush():
    # long enough for the view animation of viewIsometric() and the selection redraws to finish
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
class TestSmallComponentCullGui(unittest.TestCase):
    def setUp(self):
        self.params = App.ParamGet(PARAMS)
        self.saved = self.params.GetInt(KEY, 0)
        self.params.SetInt(KEY, 0)
        # the GUI lane's default profile has selection off, and the selection test needs it
        self.saved_selection = self.params.GetBool("EnableSelection", True)
        self.params.SetBool("EnableSelection", True)
        self.doc = App.newDocument("TestSmallComponentCullGui")
        Gui.ActiveDocument = Gui.getDocument(self.doc.Name)
        self.view = Gui.ActiveDocument.ActiveView
        self.view.setAxisCross(False)
        self.tmp = tempfile.TemporaryDirectory()
        self.box = self.doc.addObject("Part::Box", "Box")
        self.box.ViewObject.Visibility = False
        self.link = self.doc.addObject("App::Link", "Link")
        self.link.LinkedObject = self.box
        self.doc.recompute()
        self.link.ViewObject.Visibility = True
        self.camera = self.view.getCameraNode()
        _flush()

    def tearDown(self):
        self.params.SetInt(KEY, self.saved)
        self.params.SetBool("EnableSelection", self.saved_selection)
        try:
            Selection.clearSelection()
        except Exception:
            pass
        App.closeDocument(self.doc.Name)
        self.tmp.cleanup()

    def _image(self, name="img"):
        path = os.path.join(self.tmp.name, name + ".png")
        self.view.saveImage(path, SIZE[0], SIZE[1], "Current")
        img = QtGui.QImage(path)
        self.assertFalse(img.isNull())
        return img

    def _empty(self):
        """The same view with the link hidden: what a culled link must look like."""
        self.link.ViewObject.Visibility = False
        _flush()
        img = self._image("empty")
        self.link.ViewObject.Visibility = True
        _flush()
        return img

    def _orthographic(self, height):
        self.view.setCameraType("Orthographic")
        self.view.viewIsometric()
        self.camera = self.view.getCameraNode()
        self.camera.height.setValue(height)
        _flush()

    def _cull(self, pixels):
        self.params.SetInt(KEY, pixels)
        _flush()

    def test_far_link_is_culled_and_draws_again_when_zoomed_in(self):
        # A 10 mm box in a 3000 mm tall orthographic view is about one pixel in a 300 px image.
        self._orthographic(3000.0)
        empty = self._empty()
        self._cull(0)
        far_off = self._image("far_off")
        self.assertGreater(_differing(far_off, empty), 0, "the link must draw with the cull off")
        self._cull(THRESHOLD)
        self.assertEqual(_differing(self._image("far_on"), empty), 0, "far link not culled")

        # Zoomed in the same link is far over the threshold and draws exactly as with the cull off.
        self.camera.height.setValue(40.0)
        _flush()
        self._cull(0)
        near_off = self._image("near_off")
        self.assertGreater(_differing(near_off, self._empty()), 100)
        self._cull(THRESHOLD)
        self.assertEqual(_differing(self._image("near_on"), near_off), 0, "near link culled")

        # Zooming back out culls it again, and the preference is live: no restart in between.
        self.camera.height.setValue(3000.0)
        _flush()
        self.assertEqual(_differing(self._image("far_again"), empty), 0)
        self._cull(0)
        self.assertGreater(_differing(self._image("far_off_again"), empty), 0)

    def test_moved_link_draws_when_it_projects_large(self):
        # Perspective camera 2000 mm above the box looking down: about 2 px, culled. Moving the
        # link towards the camera makes it about 36 px and it must draw, with no other change.
        self.view.setCameraType("Perspective")
        self.view.viewTop()
        self.camera = self.view.getCameraNode()
        self.camera.position.setValue(5.0, 5.0, 2000.0)
        self.camera.nearDistance.setValue(1.0)
        self.camera.farDistance.setValue(5000.0)
        _flush()
        empty = self._empty()
        self._cull(THRESHOLD)
        self.assertEqual(_differing(self._image("far"), empty), 0, "far link not culled")

        self.link.Placement = App.Placement(App.Vector(0, 0, 1900), App.Rotation())
        _flush()
        moved_on = self._image("moved_on")
        self._cull(0)
        moved_off = self._image("moved_off")
        self.assertGreater(_differing(moved_off, empty), 100)
        self.assertEqual(_differing(moved_on, moved_off), 0, "moved link still culled")

        # Moving it back culls it again: the cull state follows the placement both ways.
        self._cull(THRESHOLD)
        self.link.Placement = App.Placement()
        _flush()
        self.assertEqual(_differing(self._image("back"), empty), 0)

    def test_selected_link_is_never_culled(self):
        self._orthographic(3000.0)
        empty = self._empty()
        self._cull(0)
        unselected = self._image("unsel_off")
        Selection.addSelection(self.link)
        # the selection colour reaches the scene graph a little after addSelection returns
        for _ in range(40):
            _flush()
            selected_off = self._image("sel_off")
            if _differing(selected_off, unselected) > 0:
                break
        self.assertGreater(_differing(selected_off, unselected), 0, "selection not visible")
        self._cull(THRESHOLD)
        self.assertEqual(_differing(self._image("sel_on"), selected_off), 0, "selected link culled")

        Selection.clearSelection()
        for _ in range(40):
            _flush()
            if _differing(self._image("unsel_on"), empty) == 0:
                break
        self.assertEqual(_differing(self._image("unsel_on"), empty), 0, "link still drawn after deselect")

    def test_component_with_show_placement_is_never_culled(self):
        # A view provider with ShowPlacement on draws a placement indicator whose size follows the
        # view, so its whole component is exempt. The same box without it is culled at this zoom.
        self.link.ViewObject.Visibility = False
        self.box.ViewObject.Visibility = True
        self._orthographic(3000.0)
        empty = self._empty_box()
        self._cull(0)
        plain_off = self._image("plain_off")
        self.assertGreater(_differing(plain_off, empty), 0)
        self._cull(THRESHOLD)
        self.assertEqual(_differing(self._image("plain_on"), empty), 0, "plain box not culled")

        self.box.ViewObject.ShowPlacement = True
        _flush()
        self._cull(0)
        shown_off = self._image("sp_off")
        self._cull(THRESHOLD)
        self.assertEqual(_differing(self._image("sp_on"), shown_off), 0, "ShowPlacement box culled")

    def _empty_box(self):
        self.box.ViewObject.Visibility = False
        _flush()
        img = self._image("empty_box")
        self.box.ViewObject.Visibility = True
        _flush()
        return img
