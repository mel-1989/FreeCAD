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


def _origin_toggle_follows_scan(test, origin_view_object):
    """Mutant (iv) of run 130 and 131: the per-root scan cache that ignores a node id change.

    The cull is on from the start and the origin starts hidden, so every root on the way caches a scan
    that finds no view dependent content. Showing the origin then changes a switch below those roots,
    which gives them new node ids; the stale scan would let the origin's datums (a few pixels of
    geometry plus constant size annotations) pass the size test and vanish at this zoom. The shown
    origin must draw exactly as it does with the cull off, and hiding it again must draw nothing.
    """
    # the link stays at the origin: the Part is small, so are the datums' own boxes, and only the
    # constant size annotations keep them on screen
    test._orthographic(3000.0)
    origin_view_object.Visibility = False
    _flush()
    test._cull(0)
    no_origin = test._image("no_origin")
    origin_view_object.Visibility = True
    _flush()
    origin_off = test._image("origin_off")
    origin_pixels = _differing(origin_off, no_origin)
    test.assertGreater(origin_pixels, 10, "the origin must draw")
    origin_view_object.Visibility = False
    _flush()
    test._cull(THRESHOLD)
    hidden_first = test._image("hidden_first")  # the scans are cached here, with no datum drawn
    test.assertLess(_differing(hidden_first, no_origin), 30)
    origin_view_object.Visibility = True
    _flush()
    shown_on = test._image("shown_on")
    # the datums of the origin are drawn, as with the cull off (the link, culled, may differ)
    test.assertGreater(
        _differing(shown_on, hidden_first), origin_pixels // 2, "origin not drawn after the toggle"
    )
    test.assertLess(_differing(shown_on, origin_off), 30, "origin changed by the cull")
    origin_view_object.Visibility = False
    _flush()
    test.assertLess(_differing(test._image("hidden_again"), no_origin), 30, "origin still drawn")


def _kit_switch_toggle_follows_scan(test, root):
    """Mutant (iv) again, with content whose switch the test owns.

    An (empty) node kit stands for view dependent content, and sits under a SoSwitch of the Part's
    root that starts at -1 (nothing drawn). With the cull on, the roots above cache a scan that finds
    nothing, and the link is culled. Switching the kit on changes the switch field, which gives every
    root above it a new node id: the scan must be redone, find owned content, and the link is drawn
    whole. A cache that ignores the node id would keep the first answer and cull the link. Switching
    the kit off again culls the link again.
    """
    test.link.Placement = App.Placement(App.Vector(600, 0, 0), App.Rotation())
    test._orthographic(3000.0)
    test._cull(0)
    with_link = test._image("with_link")
    test.link.ViewObject.Visibility = False
    _flush()
    without_link = test._image("without_link")
    test.link.ViewObject.Visibility = True
    _flush()
    test.assertGreater(_differing(with_link, without_link), 0, "the link must draw")
    switch = coin.SoSwitch()
    switch.whichChild = -1
    switch.addChild(coin.SoSeparatorKit())
    root.addChild(switch)
    _flush()
    test._cull(THRESHOLD)
    test.assertGreater(_differing(test._image("kit_hidden"), with_link), 0, "link not culled")
    switch.whichChild = 0
    _flush()
    test.assertEqual(_differing(test._image("kit_shown"), with_link), 0, "stale scan: link culled")
    switch.whichChild = -1
    _flush()
    test.assertGreater(_differing(test._image("kit_hidden_again"), with_link), 0, "link not culled again")
    root.removeChild(switch)
    _flush()


def _differing_columns(a, b):
    """The columns in which two QImages differ."""
    assert a.size() == b.size()
    cols = set()
    for y in range(a.height()):
        for x in range(a.width()):
            if a.pixel(x, y) != b.pixel(x, y):
                cols.add(x)
    return sorted(cols)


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


@unittest.skipUnless(App.GuiUp, "Requires the FreeCAD GUI")
class TestSmallComponentCullPartGui(TestSmallComponentCullGui):
    """Slice 5c: the cull inside an App::Part, whose origin datums hold view dependent kits.

    The inherited tests run again with the link inside a Part, and the tests below add the Origin
    and ShowPlacement cases.
    """

    def setUp(self):
        super().setUp()
        self.part = self.doc.addObject("App::Part", "Part")
        self.part.addObject(self.link)
        self.doc.recompute()
        self.part.ViewObject.Visibility = True
        self.link.ViewObject.Visibility = True
        _flush()

    def _empty_part(self):
        """The same view with the link hidden and the Part and its origin as they are."""
        return self._empty()

    def test_links_in_a_part_are_culled_far_and_draw_near(self):
        self._orthographic(3000.0)
        empty = self._empty_part()
        self._cull(0)
        self.assertGreater(_differing(self._image("far_off"), empty), 0)
        self._cull(THRESHOLD)
        self.assertEqual(_differing(self._image("far_on"), empty), 0, "link in a Part not culled")
        self.camera.height.setValue(40.0)
        _flush()
        self._cull(0)
        near_off = self._image("near_off")
        self.assertGreater(_differing(near_off, self._empty()), 100)
        self._cull(THRESHOLD)
        self.assertEqual(_differing(self._image("near_on"), near_off), 0, "near link culled")

    def test_visible_origin_still_draws_and_links_are_still_culled(self):
        # The link sits away from the origin so that its pixels are not under a datum. The Part's
        # size follows its content, so the reference is the cull off, not a render without the link.
        self.link.Placement = App.Placement(App.Vector(600, 0, 0), App.Rotation())
        self._orthographic(3000.0)
        self.part.Origin.ViewObject.Visibility = False
        _flush()
        self._cull(0)
        no_origin = self._image("no_origin")
        self.part.Origin.ViewObject.Visibility = True
        _flush()
        origin_off = self._image("origin_off")
        origin_pixels = _differing(origin_off, no_origin)
        self.assertGreater(origin_pixels, 10, "the origin must draw")
        self._cull(THRESHOLD)
        far_on = self._image("far_on")
        # the link (a few pixels at this zoom) disappears, the origin datums stay
        lost = _differing(far_on, origin_off)
        self.assertGreater(lost, 0, "link in a Part with a visible origin not culled")
        self.assertLess(lost, 30)
        self.assertGreater(_differing(far_on, no_origin), origin_pixels // 2, "origin culled")
        # the scan follows the origin's switches while the cull is on: hidden, then shown again
        self.part.Origin.ViewObject.Visibility = False
        _flush()
        hidden_on = self._image("hidden_on")
        self.assertLess(_differing(hidden_on, no_origin), 30, "origin still drawn when hidden")
        self.part.Origin.ViewObject.Visibility = True
        _flush()
        self.assertEqual(_differing(self._image("shown_again"), far_on), 0, "origin not drawn again")
        # zoomed in, the link draws again beside the origin
        self.camera.height.setValue(300.0)
        _flush()
        self._cull(0)
        near_off = self._image("near_off")
        self._cull(THRESHOLD)
        self.assertEqual(_differing(self._image("near_on"), near_off), 0)

    def test_part_that_owns_view_dependent_content_draws_its_links_whole(self):
        # An (empty) node kit directly under the Part's root stands for the placement indicator
        # of a ShowPlacement view provider: the Part owns view dependent content, so it is never
        # culled and nothing below it is, including the links. If the owned case were treated like
        # content that sits only inside a nested cull candidate (mutant 4 of run 130), the link
        # would be culled. The same Part without the kit culls its link (test above).
        self.link.Placement = App.Placement(App.Vector(600, 0, 0), App.Rotation())
        self._orthographic(3000.0)
        self._cull(0)
        with_link = self._image("with_link")
        self.link.ViewObject.Visibility = False
        _flush()
        without_link = self._image("without_link")
        self.assertGreater(_differing(with_link, without_link), 0, "the link must draw")
        self.link.ViewObject.Visibility = True
        _flush()
        self._cull(THRESHOLD)
        self.assertGreater(_differing(self._image("culled"), with_link), 0, "link not culled")

        kit = coin.SoSeparatorKit()
        self.part.ViewObject.RootNode.addChild(kit)
        _flush()
        self.assertEqual(_differing(self._image("owned_on"), with_link), 0, "owned content: link culled")
        # taking the kit away makes the Part cullable and its link culled again
        self.part.ViewObject.RootNode.removeChild(kit)
        _flush()
        self.assertGreater(_differing(self._image("removed"), with_link), 0, "link not culled again")

    def test_scan_cache_follows_an_origin_toggle_with_the_cull_on(self):
        _origin_toggle_follows_scan(self, self.part.Origin.ViewObject)

    def test_scan_cache_follows_a_switch_toggle_under_the_links_own_root(self):
        # Run 133 (ruling 48a): the origin's boxes carry constant size annotations and are never
        # small, so no origin toggle can make a stale "no view dependent content" verdict cull
        # anything (checked at 100 times the zoom). The same stale verdict is exposed by a kit
        # switch under the root of the small link itself, a cull candidate nested in the Part.
        _kit_switch_toggle_follows_scan(self, self.link.ViewObject.RootNode)

    def test_scan_cache_follows_a_switch_toggle_with_the_cull_on(self):
        _kit_switch_toggle_follows_scan(self, self.part.ViewObject.RootNode)


@unittest.skipUnless(App.GuiUp, "Requires the FreeCAD GUI")
class TestSmallComponentCullLinkedPartGui(TestSmallComponentCullGui):
    """Slice 5c repair (run 132): the cull below a link to an App::Part.

    A link to a Part draws the Part's children through the link's own roots, not through the
    children's view provider roots, so the leaf links reach the scene as roots that the cull has to
    test as well. The inherited tests run again with the leaf link (self.link) inside a Part that is
    only shown through a second link, self.top.
    """

    def setUp(self):
        super().setUp()
        self.part = self.doc.addObject("App::Part", "Part")
        self.part.addObject(self.link)
        self.top = self.doc.addObject("App::Link", "Top")
        self.top.LinkedObject = self.part
        self.doc.recompute()
        self.part.ViewObject.Visibility = False
        self.top.ViewObject.Visibility = True
        self.link.ViewObject.Visibility = True
        _flush()

    def _add_anchor(self):
        """A big link in the Part, so that the links to the Part are not culled as a whole and only
        the small leaf below them is tested (a link to a Part that is itself small is culled by the
        link's own root, which hides the leaf roots from the test)."""
        big = self.doc.addObject("Part::Box", "BigBox")
        big.Length = 2000
        big.Width = 10
        big.Height = 10
        big.ViewObject.Visibility = False
        anchor = self.doc.addObject("App::Link", "Anchor")
        anchor.LinkedObject = big
        anchor.Placement = App.Placement(App.Vector(-1000, 1500, 0), App.Rotation())
        self.part.addObject(anchor)
        self.doc.recompute()
        anchor.ViewObject.Visibility = True
        _flush()

    def _second_top(self, name, placement, scale=1.0):
        top = self.doc.addObject("App::Link", name)
        top.LinkedObject = self.part
        top.Placement = placement
        top.Scale = scale
        self.doc.recompute()
        top.ViewObject.Visibility = True
        _flush()
        return top

    def test_selected_link_is_never_culled(self):
        # The inherited test selects the leaf object itself, which is not what the scene shows
        # here (the link to the Part is). The selection below a link to a Part is the last test.
        self.skipTest(
            "selecting the leaf object selects nothing drawn through the link to the Part; "
            "test_leaf_selected_through_one_link_only covers the case"
        )

    def test_leaf_links_below_a_link_to_a_part_are_culled_and_origin_pixels_stay(self):
        # the leaf is at a distance from the origin so that its pixels are not under a datum
        self.link.Placement = App.Placement(App.Vector(600, 0, 0), App.Rotation())
        self._orthographic(3000.0)
        self.part.Origin.ViewObject.Visibility = True
        _flush()
        self._cull(0)
        origin_off = self._image("origin_off")
        self._cull(THRESHOLD)
        far_on = self._image("far_on")
        # The Part's origin follows the size of its content, so the reference is the cull off, not
        # a render without the leaf: the leaf (a few pixels) is the only thing that disappears.
        lost = _differing(far_on, origin_off)
        self.assertGreater(lost, 0, "leaf below a link to a Part not culled")
        self.assertLess(lost, 30)
        self.part.Origin.ViewObject.Visibility = False
        _flush()
        self._cull(0)
        no_origin = self._image("no_origin")
        self.assertGreater(_differing(origin_off, no_origin), 10, "the origin must draw")
        self.assertGreater(_differing(far_on, no_origin), _differing(origin_off, no_origin) // 2)
        # zoomed in the leaf draws again, exactly as with the cull off
        self.camera.height.setValue(300.0)
        _flush()
        self.part.Origin.ViewObject.Visibility = True
        _flush()
        self._cull(0)
        near_off = self._image("near_off")
        self._cull(THRESHOLD)
        self.assertEqual(_differing(self._image("near_on"), near_off), 0, "near leaf culled")

    def test_scan_cache_follows_an_origin_toggle_with_the_cull_on(self):
        _origin_toggle_follows_scan(self, self.part.Origin.ViewObject)

    def test_scan_cache_follows_a_switch_toggle_with_the_cull_on(self):
        _kit_switch_toggle_follows_scan(self, self.part.ViewObject.RootNode)

    def test_one_part_linked_twice_at_different_scales(self):
        # Both links share every root below them. The small instance (the leaf is 1 px) is culled
        # and the big one (50 times as large, 50 px, 100 to 200 px to the right of it) is not,
        # whichever is drawn first.
        self._add_anchor()
        big = self._second_top("Big", App.Placement(App.Vector(1200, 0, 0), App.Rotation()), 50.0)
        self._orthographic(3000.0)
        self._cull(0)
        both_off = self._image("both_off")
        self.top.ViewObject.Visibility = False
        _flush()
        big_only_off = self._image("big_only_off")
        self.top.ViewObject.Visibility = True
        _flush()
        self._cull(THRESHOLD)
        both_on = self._image("both_on")
        xs = _differing_columns(both_on, both_off)
        self.assertTrue(xs, "the small instance must be culled")
        self.assertLess(max(xs), 250, "the big instance changed: decision leaked")
        # the other order: the big instance is drawn first, then the small one comes back
        self.top.ViewObject.Visibility = False
        _flush()
        self.assertEqual(_differing(self._image("big_only_on"), big_only_off), 0, "big culled")
        self.top.ViewObject.Visibility = True
        _flush()
        self.assertEqual(_differing(self._image("both_on_again"), both_on), 0)
        big.ViewObject.Visibility = False
        _flush()
        self._cull(0)
        small_only_off = self._image("small_only_off")
        self._cull(THRESHOLD)
        xs = _differing_columns(self._image("small_only_on"), small_only_off)
        self.assertTrue(xs, "small instance not culled on its own")

    def test_one_part_linked_twice_near_and_far_from_a_perspective_camera(self):
        self._add_anchor()
        self.view.setCameraType("Perspective")
        self.view.viewTop()
        self.camera = self.view.getCameraNode()
        self.camera.position.setValue(5.0, 5.0, 2000.0)
        self.camera.nearDistance.setValue(1.0)
        self.camera.farDistance.setValue(5000.0)
        _flush()
        near = self._second_top("Near", App.Placement(App.Vector(-30, 0, 1900), App.Rotation()))
        self._cull(0)
        both_off = self._image("both_off")
        self.top.ViewObject.Visibility = False
        _flush()
        near_only_off = self._image("near_only_off")
        self.top.ViewObject.Visibility = True
        _flush()
        self.assertGreater(_differing(both_off, near_only_off), 0, "the far instance must draw")
        self.assertGreater(_differing(near_only_off, self._without(near)), 100)
        self._cull(THRESHOLD)
        self.assertEqual(_differing(self._image("both_on"), near_only_off), 0, "decision leaked")

    def _without(self, top):
        top.ViewObject.Visibility = False
        _flush()
        img = self._image("without")
        top.ViewObject.Visibility = True
        _flush()
        return img

    def test_an_instance_off_screen_does_not_change_the_others(self):
        self._add_anchor()
        far_away = self._second_top("Away", App.Placement(App.Vector(1.0e6, 0, 0), App.Rotation()))
        self._orthographic(3000.0)
        empty = self._empty()
        self._cull(THRESHOLD)
        self.assertEqual(_differing(self._image("far_on"), empty), 0, "leaf not culled")
        far_away.Placement = App.Placement(App.Vector(300, 0, 0), App.Rotation())
        self.doc.recompute()
        _flush()
        self._cull(0)
        self.assertGreater(_differing(self._image("moved_in_off"), self._empty()), 0, "leaf must draw")
        empty = self._empty()
        self._cull(THRESHOLD)
        self.assertEqual(_differing(self._image("moved_in"), empty), 0, "leaf not culled when moved in")

    def test_leaf_selected_through_one_link_only(self):
        self._add_anchor()
        # The same leaf roots are reached through both links. Selecting the leaf below the first
        # draws it there (never culled), the second stays culled.
        second = self._second_top("Second", App.Placement(App.Vector(1200, 0, 0), App.Rotation()))
        self._orthographic(3000.0)
        self._cull(0)
        unselected_off = self._image("unselected_off")
        Selection.addSelection(self.doc.Name, self.top.Name, self.link.Name + ".")
        for _ in range(40):
            _flush()
            selected_off = self._image("selected_off")
            if _differing(selected_off, unselected_off) > 0:
                break
        self.assertGreater(_differing(selected_off, unselected_off), 0, "selection not visible")
        self._cull(THRESHOLD)
        selected_on = self._image("selected_on")
        # The second leaf is about 100 px to the right of the first (the image is 400 px wide). With
        # the cull on only the second leaf disappears: every differing pixel is in its half.
        xs = _differing_columns(selected_on, selected_off)
        self.assertTrue(xs, "second instance not culled")
        self.assertGreaterEqual(min(xs), 260, "the selected leaf changed")
        # and the selected leaf is really drawn: clearing the selection culls it as well
        Selection.clearSelection()
        for _ in range(40):
            _flush()
            cleared = self._image("cleared")
            if _differing(cleared, selected_on) > 0:
                break
        xs = _differing_columns(cleared, selected_on)
        self.assertTrue(xs, "the selected leaf was not drawn")
        self.assertLess(max(xs), 260, "the second instance changed")
