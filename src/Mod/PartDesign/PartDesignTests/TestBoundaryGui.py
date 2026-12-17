# SPDX-License-Identifier: LGPL-2.1-or-later
"""GUI tests of the boundary commands and panel (cad-fork G15 slice 5b).

Run from TestPartDesignGui. Truth is by construction (the slice 5a closed-form volumes) or a direct call of
``makeBoundary`` on the same inputs, never the panel's own output.
"""

import math
import os
import tempfile

import FreeCAD
import FreeCADGui
import Part
from PySide import QtWidgets

import PartDesignFeatures as PF
import PartDesignFeaturesGui as G
import PartDesignTests.TestBoundary as _tb
from PartDesignTests.TestFeatureDepth import FeatureCase

V = FreeCAD.Vector
BASE = 36000.0
TOL = 0.001
NAMES = ("PartDesign_Boundary", "PartDesign_SubtractiveBoundary")
Z0, Z1 = 10.0, 60.0


def pump(n=3):
    for _ in range(n):
        QtWidgets.QApplication.processEvents()


class TestBoundaryGui(FeatureCase):
    slab = _tb.TestBoundary.slab
    sketch = _tb.TestBoundary.sketch
    square = _tb.TestBoundary.square
    circle = _tb.TestBoundary.circle
    guide = _tb.TestBoundary.guide
    corner_guides = _tb.TestBoundary.corner_guides
    cut_case = _tb.TestBoundary.cut_case

    def setUp(self):
        super().setUp()
        self.gdoc = FreeCADGui.getDocument(self.doc.Name)
        FreeCADGui.ActiveDocument = self.gdoc
        pump()

    def tearDown(self):
        if G.active_panel is not None:
            G.active_panel.reject()
        if FreeCADGui.Control.activeDialog():
            FreeCADGui.Control.closeDialog()
        pump()
        FreeCADGui.Selection.clearSelection()
        for name in list(FreeCAD.listDocuments()):
            FreeCAD.closeDocument(name)

    # ---- helpers
    def activate(self, body):
        self.gdoc.ActiveView.setActiveObject("pdbody", body)
        pump()

    def select(self, *items):
        FreeCADGui.Selection.clearSelection()
        for item in items:
            FreeCADGui.Selection.addSelection(self.doc.Name, *item)
        pump(5)

    def command(self, name):
        FreeCADGui.runCommand(name)
        pump()

    def active(self, name):
        return FreeCADGui.Command.get(name).isActive()

    def panel(self):
        self.assertIsNotNone(G.active_panel, "no panel is open")
        return G.active_panel

    def widget(self, cls, name):
        w = self.panel().form.findChild(cls, name)
        self.assertIsNotNone(w, name)
        return w

    def status(self):
        return self.widget(QtWidgets.QLabel, "status").text()

    def rows(self, name):
        w = self.widget(QtWidgets.QListWidget, name)
        return [w.item(i).text() for i in range(w.count())]

    def click(self, name, row=None, which="profiles"):
        if row is not None:
            self.widget(QtWidgets.QListWidget, which).setCurrentRow(row)
        self.widget(QtWidgets.QPushButton, name).click()
        pump()

    def pick_for(self, name=None):
        combo = self.widget(QtWidgets.QComboBox, "pickFor")
        if name is not None:
            combo.setCurrentText(name)
            pump()
        return combo.currentText()

    def state(self):
        return (
            sorted(o.Name for o in self.doc.Objects),
            {o.Name: o.ViewObject.Visibility for o in self.doc.Objects if getattr(o, "ViewObject", None)},
            list(self.doc.UndoNames),
        )

    def boundaries(self):
        return [o for o in self.doc.Objects if isinstance(getattr(o, "Proxy", None), PF.Boundary)]

    def direct(self, body, profiles, guides, **kw):
        """The volume of a direct makeBoundary on the same inputs, removed again."""
        tip = body.Tip
        fp = PF.makeBoundary(body, profiles, guides, **kw)
        vol = body.Shape.Volume
        self.doc.removeObject(fp.Name)
        body.Tip = tip
        self.doc.recompute()
        return vol

    def tower(self):
        """B5: slab, squares at z=10 and z=60, four corner guides bowed to control half-width 16 (added 28960)."""
        body = self.slab()
        self.activate(body)
        p = [self.square(body, 20, Z0), self.square(body, 20, Z1)]
        g = self.corner_guides(body, 10, 10, mid=16.0)
        return body, p, g

    def whole(self, *objs):
        return [(o.Name,) for o in objs]

    # ---- commands
    def test_commands_have_texts_icons_and_no_shortcut(self):
        texts = {NAMES[0]: "Boundary", NAMES[1]: "Boundary cut"}
        for name in NAMES:
            info = FreeCADGui.Command.get(name).getInfo()
            self.assertEqual(info["menuText"], texts[name])
            self.assertTrue(info["toolTip"] and info["statusTip"], name)
            self.assertFalse(info.get("shortcut"), name)
            self.assertFalse(FreeCADGui.getIcon(info["pixmap"]).isNull(), name)
            self.assertTrue(os.path.exists(os.path.join(FreeCAD.getHomePath(), "Mod", "PartDesign", "MultibodyIcons", name + ".svg")), name)

    def test_commands_sit_after_the_twisted_sweeps(self):
        FreeCADGui.activateWorkbench("PartDesignWorkbench")
        pump()
        mw = FreeCADGui.getMainWindow()
        names = ["Twisted sweep", "Twisted sweep cut", "Boundary", "Boundary cut"]
        bars = [t for t in mw.findChildren(QtWidgets.QToolBar) if all(any(a.text() == n for a in t.actions()) for n in names)]
        self.assertEqual([t.windowTitle() for t in bars], ["Part Design Modeling Features"])
        self.assertEqual([a.text() for a in bars[0].actions() if a.text() in names], names)
        found = []
        for top in mw.menuBar().actions():
            menu = top.menu()
            if menu is not None and all(any(a.text() == n for a in menu.actions()) for n in names):
                found.append((top.text().replace("&", ""), [a.text() for a in menu.actions() if a.text() in names]))
        self.assertEqual(found, [("Part Design", names)])

    def test_command_activity_rules(self):
        self.assertFalse(self.active(NAMES[0]) or self.active(NAMES[1]))  # an empty document
        empty = self.doc.addObject("PartDesign::Body", "Empty")
        self.activate(empty)
        self.assertTrue(self.active(NAMES[0]))
        self.assertFalse(self.active(NAMES[1]))  # no solid at the tip
        body, pad = self.cylinder()
        self.activate(body)
        self.assertTrue(self.active(NAMES[0]) and self.active(NAMES[1]))
        self.activate(empty)
        self.select((pad.Name, "Face1"))  # a feature of a non-active body: it is the target
        self.assertTrue(self.active(NAMES[0]) and self.active(NAMES[1]))
        self.command(NAMES[0])
        self.assertIs(G.active_panel.body, body)
        for name in NAMES:
            self.assertFalse(self.active(name), name)  # a task dialog is open

    # ---- create
    def test_b5_two_profiles_selected_then_guides_picked(self):
        body, p, g = self.tower()
        n0, tip0 = len(self.doc.Objects), body.Tip
        want = self.direct(body, p, g)
        self.select((p[0].Name,), (p[1].Name,))
        self.command(NAMES[0])
        panel = self.panel()
        self.assertIsNone(panel.feature)
        self.assertEqual(self.rows("profiles"), [p[0].Label, p[1].Label])
        self.assertEqual(self.pick_for(), "Guide")
        self.assertIn("select at least two guide edges", self.status())
        for k, gs in enumerate(g):
            self.select((gs.Name,))
            self.assertEqual(panel.feature is None, k < 1, k)
        self.assertEqual(self.rows("guides"), ["%s:Edge1" % gs.Label for gs in g])
        self.assertEqual(self.status(), "")
        self.assertAlmostEqual(body.Shape.Volume - BASE, 28960.0, delta=TOL)
        self.assertEqual(len(self.boundaries()), 1)
        self.assertTrue(panel.accept())
        pump(5)
        self.assertIsNone(G.active_panel)
        self.assertAlmostEqual(body.Shape.Volume, want, delta=1e-9 * want)
        self.assertEqual(self.doc.UndoNames[0], "Boundary")
        self.assertTrue(body.Tip.ViewObject.Visibility)
        self.assertFalse(tip0.ViewObject.Visibility)
        self.assertFalse(any(o.ViewObject.Visibility for o in p + g))
        self.assertIsInstance(body.Tip.ViewObject.Proxy, PF.ViewProviderBoundary)
        self.doc.undo()
        self.assertEqual(len(self.doc.Objects), n0)
        self.assertEqual(body.Tip, tip0)

    def test_nothing_is_created_below_the_minimums(self):
        body, p, g = self.tower()
        n0 = len(self.doc.Objects)
        self.select((p[0].Name,))
        self.command(NAMES[0])
        panel = self.panel()
        self.assertIn("select at least two closed sketches as profiles", self.status())
        self.assertFalse(panel.accept())
        self.assertEqual(self.pick_for(), "Profile")
        self.select((p[1].Name,))
        self.assertEqual(self.pick_for(), "Guide")
        self.select((g[0].Name,))
        self.assertIn("select at least two guide edges", self.status())
        self.assertFalse(panel.accept())
        self.assertIsNone(panel.feature)
        self.assertEqual((len(self.doc.Objects), self.boundaries()), (n0, []))
        self.assertIsNotNone(G.active_panel)

    def test_b1_guides_as_two_whole_sketches_of_two_edges(self):
        body = self.slab()
        self.activate(body)
        p = [self.circle(body, 10, Z0), self.circle(body, 10, Z1)]
        sketches = []
        for k, angles in enumerate(((0, 180), (90, 270))):
            geo = []
            for a in angles:
                sign = 1.0 if a in (0, 90) else -1.0
                geo.append(Part.LineSegment(V(sign * 10, Z0, 0), V(sign * 10, Z1, 0)))
            u = V(math.cos(math.radians(90 * k)), math.sin(math.radians(90 * k)), 0)
            ez = V(0, 0, 1)
            pl = FreeCAD.Placement(V(30, 30, 0), FreeCAD.Rotation(u, ez, u.cross(ez), "XYZ"))
            sketches.append(self.sketch(body, pl, geo, "GS%d" % k))
        want = self.direct(body, p, sketches)
        self.select((p[0].Name,), (p[1].Name,))
        self.command(NAMES[0])
        self.select((sketches[0].Name,))
        self.assertEqual(self.rows("guides"), ["%s:Edge1" % sketches[0].Label, "%s:Edge2" % sketches[0].Label])
        self.select((sketches[1].Name,))
        self.assertEqual(len(self.rows("guides")), 4)
        self.assertEqual(self.status(), "")
        self.assertAlmostEqual(body.Shape.Volume - BASE, math.pi * 100 * 50, delta=0.02)
        self.assertTrue(self.panel().accept())
        pump(5)
        self.assertAlmostEqual(body.Shape.Volume, want, delta=1e-9 * want)
        self.assertEqual(self.doc.UndoNames[0], "Boundary")

    def test_b7_three_profiles_picked_in_order(self):
        body = self.slab()
        self.activate(body)
        p = [self.square(body, 20, Z0), self.square(body, 12, 35), self.square(body, 20, Z1)]
        g = self.corner_guides(body, 10, 10, mid=2.0)
        self.select((p[0].Name,))
        self.command(NAMES[0])
        self.select((p[1].Name,))
        self.assertEqual(self.pick_for(), "Guide")
        self.pick_for("Profile")
        self.select((p[2].Name,))
        self.assertEqual(self.rows("profiles"), [x.Label for x in (p[0], p[1], p[2])])
        # the middle profile was the second pick: the order the user picked is the order of the list
        self.click("profileDown", 1)
        self.assertEqual(self.rows("profiles"), [p[0].Label, p[2].Label, p[1].Label])
        self.click("profileUp", 2)
        self.pick_for("Guide")
        for gs in g:
            self.select((gs.Name,))
        self.assertEqual(self.status(), "")
        self.assertAlmostEqual(body.Shape.Volume - BASE, 11040.0, delta=TOL)
        self.assertTrue(self.panel().accept())
        pump(5)

    def test_post_case_with_feature_edges_as_guides(self):
        body = self.doc.addObject("PartDesign::Body", "PostBody")
        post = body.newObject("PartDesign::AdditiveBox", "Post")
        post.Length, post.Width, post.Height = 20, 20, 40
        self.doc.recompute()
        self.activate(body)
        p = [self.square(body, 20, 0.0, (10.0, 10.0), "T0"), self.square(body, 20, 40.0, (10.0, 10.0), "T1")]
        want = self.direct(body, p, [(post, [n]) for n in ("Edge1", "Edge3", "Edge5", "Edge7")])
        self.select((p[0].Name,), (p[1].Name,))
        self.command(NAMES[0])
        for n in ("Edge1", "Edge3", "Edge5", "Edge7"):
            self.select((post.Name, n))
        self.assertEqual(self.rows("guides"), ["%s:%s" % (post.Label, n) for n in ("Edge1", "Edge3", "Edge5", "Edge7")])
        self.assertAlmostEqual(body.Shape.Volume, 16000.0, delta=TOL)
        self.assertTrue(self.panel().accept())
        pump(5)
        self.assertAlmostEqual(body.Shape.Volume, want, delta=1e-9 * want)

    # ---- subtractive
    def test_subtractive_b9_bowed_cut(self):
        body, p, g = self.cut_case(11.0)
        self.activate(body)
        self.select(*self.whole(*p), *self.whole(*g))
        self.command(NAMES[1])
        panel = self.panel()
        self.assertEqual(panel.feature.TypeId, "PartDesign::FeatureSubtractivePython")
        self.assertEqual(self.status(), "")
        self.assertAlmostEqual(body.Shape.Volume, 86040.0, delta=TOL)
        self.assertTrue(panel.accept())
        pump(5)
        self.assertEqual(self.doc.UndoNames[0], "Boundary cut")
        self.assertIsInstance(body.Tip.ViewObject.Proxy, PF.ViewProviderBoundaryCut)

    # ---- lists
    def test_lists_on_b7(self):
        body = self.slab()
        self.activate(body)
        p = [self.square(body, 20, Z0), self.square(body, 12, 35), self.square(body, 20, Z1)]
        g = self.corner_guides(body, 10, 10, mid=2.0)
        self.select(*self.whole(*p), *self.whole(*g))
        self.command(NAMES[0])
        panel = self.panel()
        self.assertEqual(self.status(), "")
        self.assertAlmostEqual(body.Shape.Volume - BASE, 11040.0, delta=TOL)
        self.click("profileDown", 1)
        self.assertIn("each guide must run from the first profile to the last", self.status())
        self.assertFalse(panel.accept())
        self.assertIsNotNone(G.active_panel)
        self.click("profileUp", 2)
        self.assertEqual(self.status(), "")
        self.assertAlmostEqual(body.Shape.Volume - BASE, 11040.0, delta=TOL)
        self.click("profileRemove", 1)
        self.assertEqual(self.rows("profiles"), [p[0].Label, p[2].Label])
        self.assertEqual(self.status(), "")
        self.assertAlmostEqual(body.Shape.Volume - BASE, 11040.0, delta=TOL)
        for _ in range(3):
            self.click("guideRemove", 0, "guides")
        self.assertEqual(len(self.rows("guides")), 1)
        self.assertIn("at least two guides", self.status())
        self.assertFalse(panel.accept())
        self.pick_for("Guide")
        for gs in g[:3]:
            self.select((gs.Name,))
        self.assertEqual(len(self.rows("guides")), 4)
        self.assertEqual(self.status(), "")
        self.assertAlmostEqual(body.Shape.Volume - BASE, 11040.0, delta=TOL)
        self.select((g[0].Name,))  # a row already listed is refused
        self.assertEqual(len(self.rows("guides")), 4)
        self.assertEqual(len(self.boundaries()), 1)
        self.assertTrue(panel.accept())
        pump(5)

    # ---- gate
    def test_gate_refuses_what_the_pick_cannot_use(self):
        body, p, g = self.tower()
        open_sk = self.sketch(body, FreeCAD.Placement(V(0, 0, Z0), FreeCAD.Rotation()), [Part.LineSegment(V(5, 5, 0), V(15, 5, 0))], "OpenSk")
        circle = self.circle(body, 3, 30.0, "RoundSk")
        other, obox = self.box("Other", (10, 10, 10), (100, 0, 0))
        slab = body.Group[0]
        self.activate(body)
        later = body.newObject("PartDesign::AdditiveBox", "Later")
        later.Length, later.Width, later.Height = 2, 2, 2
        body.Tip = slab
        self.doc.recompute()
        self.select((p[0].Name,))
        self.command(NAMES[0])
        panel = self.panel()
        profile_bad = [(g[0].Name,), (open_sk.Name,), (p[0].Name, "Vertex1"), (g[0].Name, "H_Axis"), (g[0].Name, "RootPoint"), (slab.Name, "Face1"),
                       (slab.Name,), (slab.Name, "Edge1"), (body.Name,), (body.Origin.OriginFeatures[3].Name,), (obox.Name, "Edge1"), (p[0].Name,)]
        for item in profile_bad:
            self.select(item)
            self.assertEqual(panel.profiles, [p[0]], item)
            self.assertEqual([s.ObjectName for s in FreeCADGui.Selection.getSelectionEx()], [], item)
        self.select((p[1].Name, "InternalFace1"))  # admitted, resolved to the sketch
        self.assertEqual(panel.profiles, [p[0], p[1]])
        self.pick_for("Guide")
        guide_bad = [(g[0].Name, "Vertex1"), (g[0].Name, "H_Axis"), (slab.Name, "Face1"), (slab.Name,), (body.Name,), (later.Name, "Edge1"),
                     (obox.Name, "Edge1"), (p[0].Name,), (circle.Name, "Edge1"), (body.Origin.OriginFeatures[3].Name,)]
        for item in guide_bad:
            self.select(item)
            self.assertEqual(panel.guides, [], item)
            self.assertEqual([s.ObjectName for s in FreeCADGui.Selection.getSelectionEx()], [], item)
        self.select((slab.Name, "Edge1"))
        self.assertEqual(len(panel.guides), 1)  # an edge of an earlier feature is admitted
        self.select((slab.Name, "Edge1"))
        self.assertEqual(len(panel.guides), 1)
        self.pick_for("Profile")
        self.select((g[1].Name,))  # a sketch that is listed as a guide is no profile once it is one
        self.assertEqual(len(panel.profiles), 2)

    def test_gate_refuses_the_boundarys_own_edges_in_edit_mode(self):
        body, p, g = self.tower()
        fp = PF.makeBoundary(body, p, g)
        pump()
        self.gdoc.setEdit(fp)
        pump()
        panel = self.panel()
        before = (list(panel.profiles), list(panel.guides))
        self.pick_for("Guide")
        self.select((fp.Name, "Edge1"))
        self.assertEqual((panel.profiles, panel.guides), before)

    # ---- cancel and close
    def test_cancel_restores_everything(self):
        body, p, g = self.tower()
        before, mod, tip = self.state(), self.gdoc.Modified, body.Tip
        self.select(*self.whole(*p), *self.whole(*g))
        self.command(NAMES[0])
        self.assertEqual(len(self.boundaries()), 1)
        self.click("guideRemove", 0, "guides")
        self.assertTrue(self.panel().reject())
        pump(5)
        self.assertIsNone(G.active_panel)
        self.assertEqual(self.state(), before)
        self.assertEqual((body.Tip, self.gdoc.Modified, self.boundaries()), (tip, mod, []))

    def test_closing_the_document_with_the_panel_open(self):
        body, p, g = self.tower()
        self.select(*self.whole(*p), *self.whole(*g))
        self.command(NAMES[0])
        self.assertIsNotNone(G.active_panel)
        FreeCAD.closeDocument(self.doc.Name)
        pump(5)
        self.assertIsNone(G.active_panel)
        self.doc = FreeCAD.newDocument("FeatureDepth")

    # ---- edit mode and persistence
    def test_edit_mode_ok_and_cancel(self):
        body = self.slab()
        self.activate(body)
        p = [self.square(body, 20, Z0), self.square(body, 12, 35), self.square(body, 20, Z1)]
        g = self.corner_guides(body, 10, 10, mid=2.0)
        want = self.direct(body, [p[0], p[2]], g[:3])
        fp = PF.makeBoundary(body, p, g)
        pump()
        self.gdoc.setEdit(fp)
        pump()
        panel = self.panel()
        self.assertEqual(panel.feature, fp)
        self.assertEqual(self.rows("profiles"), [x.Label for x in p])
        self.assertEqual(self.rows("guides"), ["%s:Edge1" % x.Label for x in g])
        self.click("profileRemove", 1)
        self.click("guideRemove", 3, "guides")
        self.assertTrue(panel.accept())
        pump(5)
        self.assertIsNone(self.gdoc.getInEdit())
        self.assertEqual(self.doc.UndoNames[0], "Edit boundary")
        self.assertEqual([o.Name for o in fp.Profiles], [p[0].Name, p[2].Name])
        self.assertEqual(len(fp.Guides), 3)
        self.assertAlmostEqual(body.Shape.Volume, want, delta=1e-9 * want)
        # Cancel after a change
        before = ([o.Name for o in fp.Profiles], [(o.Name, tuple(s)) for o, s in fp.Guides])
        self.assertTrue(fp.ViewObject.doubleClicked())
        pump()
        panel = self.panel()
        self.pick_for("Guide")
        self.select((g[3].Name,))
        self.assertEqual(len(fp.Guides), 4)
        self.click("profileRemove", 0)
        self.assertTrue(panel.reject())
        pump(5)
        self.assertEqual(([o.Name for o in fp.Profiles], [(o.Name, tuple(s)) for o, s in fp.Guides]), before)
        self.assertIsNone(self.gdoc.getInEdit())

    def test_edit_mode_of_a_cut_opens_the_cut_panel(self):
        body, p, g = self.cut_case(11.0)
        self.activate(body)
        fp = PF.makeBoundary(body, p, g, subtractive=True)
        pump()
        self.gdoc.setEdit(fp)
        pump()
        self.assertIsInstance(self.panel(), G.BoundaryCutPanel)
        self.assertTrue(self.panel().accept())
        pump(5)
        self.assertEqual(self.doc.UndoNames[0], "Edit boundary")

    def test_saved_reopened_and_double_clicked(self):
        body, p, g = self.tower()
        self.select(*self.whole(*p), *self.whole(*g))
        self.command(NAMES[0])
        self.assertTrue(self.panel().accept())
        pump(5)
        name = self.boundaries()[0].Name
        vol = body.Shape.Volume
        path = os.path.join(tempfile.mkdtemp(), "boundary.FCStd")
        self.doc.saveAs(path)
        FreeCAD.closeDocument(self.doc.Name)
        pump()
        self.doc = FreeCAD.openDocument(path)
        self.gdoc = FreeCADGui.getDocument(self.doc.Name)
        FreeCADGui.ActiveDocument = self.gdoc
        pump()
        fp = self.doc.getObject(name)
        self.assertIsInstance(fp.Proxy, PF.Boundary)
        self.assertEqual(self.doc.recompute(), 0)
        self.assertAlmostEqual(fp.Shape.Volume, vol, delta=1e-12 * vol)
        self.assertTrue(fp.ViewObject.doubleClicked())
        pump()
        self.assertEqual(self.panel().feature, fp)
        self.assertEqual(len(self.rows("guides")), 4)

    # ---- R0 (slice 6a): iii and iv, a whole closed sketch picked under Guide is a profile; ii, a dependent is refused
    def test_r0_whole_closed_sketch_under_guide_is_a_profile(self):
        body, p, g = self.tower()
        extra = self.square(body, 12, 35.0, name="Mid")
        self.select(*self.whole(*p), *self.whole(*g))
        self.command(NAMES[0])
        panel = self.panel()
        self.assertEqual(self.pick_for(), "Guide")
        guides = list(panel.guides)
        self.select((extra.Name,))
        self.assertEqual(panel.profiles, [p[0], extra, p[1]])
        self.assertEqual(panel.guides, guides)
        self.assertEqual(self.pick_for(), "Guide")
        self.assertFalse(panel._guide_rows(extra, ""))

    def test_r0_dependent_sketch_refused_with_status(self):
        body, p, g = self.tower()
        fp = PF.makeBoundary(body, p, g)
        pump()
        self.gdoc.setEdit(fp)
        pump()
        panel = self.panel()
        dep = body.newObject("Sketcher::SketchObject", "DepSk")
        dep.AttachmentSupport = [(fp, "Face1")]
        dep.MapMode = "FlatFace"
        dep.addGeometry(Part.LineSegment(V(0, 0, 0), V(5, 5, 0)))
        self.doc.recompute()
        self.assertIn(fp, dep.OutListRecursive)
        before = (list(panel.profiles), list(panel.guides))
        for mode in ("Guide", "Profile"):
            self.pick_for(mode)
            panel.say("")
            self.assertFalse(panel.admits(dep, "Edge1"))
            self.assertIn("depends on the boundary", self.status())
            self.select((dep.Name, "Edge1"))
            self.assertEqual((panel.profiles, panel.guides), before)
