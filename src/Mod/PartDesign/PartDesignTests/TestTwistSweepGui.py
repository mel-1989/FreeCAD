# SPDX-License-Identifier: LGPL-2.1-or-later
"""GUI tests of the twisted-sweep commands and panel (cad-fork G15 slice 4b).

Run from TestPartDesignGui. Truth is by construction (the slice 4a closed-form volumes) or a direct call of
``makeTwistSweep`` on the same inputs, never the panel's own output.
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
from PartDesignTests.TestFeatureDepth import FeatureCase

V = FreeCAD.Vector
BASE = 36000.0
TOL = 0.02
NAMES = ("PartDesign_TwistSweep", "PartDesign_SubtractiveTwistSweep")


def pump(n=3):
    for _ in range(n):
        QtWidgets.QApplication.processEvents()


def square(h, cx=0.0, cy=0.0):
    pts = [V(cx - h, cy - h, 0), V(cx + h, cy - h, 0), V(cx + h, cy + h, 0), V(cx - h, cy + h, 0)]
    return [Part.LineSegment(pts[i], pts[(i + 1) % 4]) for i in range(4)]


class TestTwistSweepGui(FeatureCase):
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
        pump()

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

    def spin(self, name, value):
        self.widget(QtWidgets.QDoubleSpinBox, name).setValue(value)
        pump()

    def text(self, name):
        return self.widget(QtWidgets.QLineEdit, name).text()

    def pick_for(self, name=None):
        combo = self.widget(QtWidgets.QComboBox, "pickFor")
        if name is not None:
            combo.setCurrentText(name)
            pump()
        return combo.currentText()

    def sketch(self, body, placement, geometry, name):
        sk = body.newObject("Sketcher::SketchObject", name)
        sk.Placement = placement
        for g in geometry:
            sk.addGeometry(g)
        self.doc.recompute()
        return sk

    def profile(self, body, centre, tangent, geometry, name="Profile"):
        return self.sketch(body, FreeCAD.Placement(centre, FreeCAD.Rotation(V(0, 0, 1), tangent)), geometry, name)

    def line(self, body, p0, p1, name="Spine"):
        d = p1 - p0
        pl = FreeCAD.Placement(p0, FreeCAD.Rotation(V(1, 0, 0), d))
        return self.sketch(body, pl, [Part.LineSegment(V(0, 0, 0), V(d.Length, 0, 0))], name)

    def arc_spine(self, body):
        pl = FreeCAD.Placement(V(-20, 30, 10), FreeCAD.Rotation(V(1, 0, 0), 90))
        return self.sketch(body, pl, [Part.ArcOfCircle(Part.Circle(V(0, 0, 0), V(0, 0, 1), 50), 0, math.pi / 2)], "ArcSpine")

    def w1(self):
        """Slab with the W1 profile (square 5, offset 20) at (30,30,10) and the spine up to z=60."""
        body, _ = self.box("Slab", (60, 60, 10))
        self.activate(body)
        p0, p1 = V(30, 30, 10), V(30, 30, 60)
        prof = self.profile(body, p0, V(0, 0, 1), square(5, 20, 0))
        spine = self.line(body, p0, p1)
        return body, prof, spine

    def state(self):
        return (
            sorted(o.Name for o in self.doc.Objects),
            {o.Name: o.ViewObject.Visibility for o in self.doc.Objects if getattr(o, "ViewObject", None)},
            list(self.doc.UndoNames),
        )

    def sweeps(self):
        return [o for o in self.doc.Objects if isinstance(getattr(o, "Proxy", None), PF.TwistSweep)]

    def direct(self, body, prof, spine, twist, scale=1.0, **kw):
        """A direct makeTwistSweep volume on a copy of the same inputs, then undone by deleting it."""
        fp = PF.makeTwistSweep(body, prof, spine, twist, scale, **kw)
        vol = fp.Shape.Volume
        body.removeObject(fp)
        self.doc.removeObject(fp.Name)
        self.doc.recompute()
        return vol

    # ---- commands
    def test_commands_have_texts_icons_and_no_shortcut(self):
        texts = {"PartDesign_TwistSweep": "Twisted sweep", "PartDesign_SubtractiveTwistSweep": "Twisted sweep cut"}
        for name in NAMES:
            info = FreeCADGui.Command.get(name).getInfo()
            self.assertEqual(info["menuText"], texts[name])
            self.assertTrue(info["toolTip"] and info["statusTip"], name)
            self.assertFalse(info.get("shortcut"), name)
            self.assertFalse(FreeCADGui.getIcon(info["pixmap"]).isNull(), name)

    def test_commands_sit_after_indent(self):
        FreeCADGui.activateWorkbench("PartDesignWorkbench")
        pump()
        mw = FreeCADGui.getMainWindow()
        names = ["Indent", "Twisted sweep", "Twisted sweep cut"]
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
        self.assertIsNotNone(G.active_panel)
        self.assertIs(G.active_panel.body, body)
        for name in NAMES:
            self.assertFalse(self.active(name), name)  # a task dialog is open

    # ---- create
    def test_w1_profile_selected_then_spine_picked(self):
        body, prof, spine = self.w1()
        n0, tip0 = len(self.doc.Objects), body.Tip
        want = self.direct(body, prof, spine, 90)
        self.select((prof.Name,))
        self.command(NAMES[0])
        p = self.panel()
        self.assertIsNone(p.feature)
        self.assertEqual(self.text("profile"), prof.Label)
        self.assertEqual(self.pick_for(), "Spine")
        self.assertIn("select a line or arc as the spine", self.status())
        self.assertFalse(p.accept())
        self.select((spine.Name,))
        self.assertIsNotNone(p.feature)
        self.assertEqual(self.text("spine"), spine.Label)
        self.assertEqual(self.pick_for(), "Guide")
        self.assertEqual((self.spin_value("twist"), self.spin_value("endScale")), (0.0, 1.0))
        self.assertFalse(self.widget(QtWidgets.QCheckBox, "reverse").isChecked())
        self.spin("twist", 90)
        self.assertEqual(self.status(), "")
        self.assertTrue(p.accept())
        pump(5)
        self.assertIsNone(G.active_panel)
        self.assertAlmostEqual(body.Shape.Volume - BASE, 5000.0, delta=TOL)
        self.assertAlmostEqual(body.Shape.Volume, want, delta=1e-9 * want)
        self.assertEqual(len(self.sweeps()), 1)
        self.assertEqual(self.doc.UndoNames[0], "Twisted sweep")
        self.assertTrue(body.Tip.ViewObject.Visibility)
        self.assertFalse(tip0.ViewObject.Visibility)
        self.assertFalse(prof.ViewObject.Visibility or spine.ViewObject.Visibility)
        self.assertIsInstance(body.Tip.ViewObject.Proxy, PF.ViewProviderTwistSweep)
        self.doc.undo()
        self.assertEqual(len(self.doc.Objects), n0)
        self.assertEqual(body.Tip, tip0)

    def spin_value(self, name):
        return self.widget(QtWidgets.QDoubleSpinBox, name).value()

    def test_w2_end_scale_and_ranges_and_defaults(self):
        body, prof, spine = self.w1()
        self.select((prof.Name,), (spine.Name,))
        self.command(NAMES[0])
        p = self.panel()
        self.assertIsNotNone(p.feature)  # both picks came with the command
        tw, sc = self.widget(QtWidgets.QDoubleSpinBox, "twist"), self.widget(QtWidgets.QDoubleSpinBox, "endScale")
        self.assertEqual((tw.minimum(), tw.maximum(), sc.minimum(), sc.maximum()), (-1440.0, 1440.0, 0.01, 100.0))
        self.assertFalse(tw.keyboardTracking() or sc.keyboardTracking())
        self.spin("twist", 5000)
        self.assertEqual(tw.value(), 1440.0)
        self.spin("twist", 360)
        self.spin("endScale", 2)
        self.assertAlmostEqual(body.Shape.Volume - BASE, 11666.666667, delta=TOL)
        self.assertTrue(p.accept())
        pump(5)
        self.assertEqual(self.doc.UndoNames[0], "Twisted sweep")

    def test_w4_arc_spine(self):
        body, _ = self.box("Slab", (60, 60, 10))
        self.activate(body)
        prof = self.profile(body, V(30, 30, 10), V(0, 0, 1), square(5, 10, 0))
        arc = self.arc_spine(body)
        length = math.pi / 2 * 50
        phi = math.pi / 2
        want = 100 * length * (1 + (10 / 50.0) * math.sin(phi) / phi)
        self.select((prof.Name,), (arc.Name,))
        self.command(NAMES[0])
        self.spin("twist", 90)
        self.assertEqual(self.status(), "")
        self.assertAlmostEqual(body.Shape.Volume - BASE, want, delta=TOL)
        self.assertTrue(self.panel().accept())
        pump(5)

    def test_spine_as_a_sketch_edge_and_as_a_feature_edge(self):
        body, prof, spine = self.w1()
        post = body.newObject("PartDesign::AdditiveBox", "Post")
        post.Length, post.Width, post.Height = 5, 5, 50
        post.Placement = FreeCAD.Placement(V(30, 30, 10), FreeCAD.Rotation())
        self.doc.recompute()
        base_vol = body.Shape.Volume
        edge, flip = None, False
        for i, e in enumerate(post.Shape.Edges, 1):
            a, b = e.Vertexes[0].Point, e.Vertexes[1].Point
            if abs(a.x - 30) < 1e-9 and abs(a.y - 30) < 1e-9 and abs(b.x - 30) < 1e-9 and abs(b.y - 30) < 1e-9 and abs(a.z - b.z) > 1:
                edge = "Edge%d" % i
                flip = abs(PF._edge_geometry(e)[1].z - 60) < 1e-9  # a feature edge follows its own orientation: Reverse turns it round
        self.assertIsNotNone(edge)
        for kind, item in (("sketch edge", (spine.Name, "Edge1")), ("feature edge", (post.Name, edge))):
            with self.subTest(kind=kind):
                self.select((prof.Name,))
                self.command(NAMES[0])
                self.select(item)
                p = self.panel()
                self.assertIsNotNone(p.feature)
                if item[0] == post.Name and flip:
                    self.assertFalse(self.widget(QtWidgets.QCheckBox, "reverse").isChecked())
                    self.assertIn("the spine must start on the profile plane", self.status())
                    self.widget(QtWidgets.QCheckBox, "reverse").setChecked(True)
                    pump()
                self.assertEqual(self.text("spine"), "%s:%s" % (item[0] if item[0] == spine.Name else post.Label, item[1]))
                self.assertEqual(self.status(), "")
                self.assertAlmostEqual(body.Shape.Volume - base_vol, 5000.0, delta=TOL)
                p.reject()
                pump(5)

    def test_w5_guide_disables_end_scale_and_clear_guide_restores_it(self):
        body, prof, spine = self.w1()
        circle = self.profile(body, V(30, 30, 10), V(0, 0, 1), [Part.Circle(V(0, 0, 0), V(0, 0, 1), 5)], "Round")
        guide = self.line(body, V(35, 30, 10), V(40, 30, 60), "Guide")
        self.select((circle.Name,), (spine.Name,))
        self.command(NAMES[0])
        p = self.panel()
        self.assertTrue(self.widget(QtWidgets.QDoubleSpinBox, "endScale").isEnabled())
        self.assertFalse(self.widget(QtWidgets.QPushButton, "clearGuide").isEnabled())
        self.pick_for("Guide")
        self.select((guide.Name,))
        self.assertEqual(self.text("guide"), guide.Label)
        sc = self.widget(QtWidgets.QDoubleSpinBox, "endScale")
        self.assertFalse(sc.isEnabled())
        self.assertEqual(sc.value(), 1.0)
        self.assertEqual(p.feature.EndScale, 1.0)
        self.assertEqual(self.status(), "")
        self.assertAlmostEqual(body.Shape.Volume - BASE, 9162.978572, delta=TOL)
        self.widget(QtWidgets.QPushButton, "clearGuide").click()
        pump()
        self.assertTrue(sc.isEnabled())
        self.assertEqual((sc.value(), self.text("guide")), (1.0, ""))
        self.assertFalse(p.feature.Guide and p.feature.Guide[0])
        self.assertEqual(self.status(), "")
        self.assertAlmostEqual(body.Shape.Volume - BASE, math.pi * 25 * 50, delta=TOL)  # a round profile, no taper
        self.assertTrue(p.accept())
        pump(5)

    # ---- subtractive
    def test_subtractive_command(self):
        body, _ = self.box("Block", (40, 40, 60))
        self.activate(body)
        prof = self.profile(body, V(20, 20, 0), V(0, 0, 1), square(5))
        spine = self.line(body, V(20, 20, 0), V(20, 20, 40))
        self.select((prof.Name,), (spine.Name,))
        self.command(NAMES[1])
        p = self.panel()
        self.assertEqual(p.feature.TypeId, "PartDesign::FeatureSubtractivePython")
        self.spin("twist", 90)
        self.assertAlmostEqual(body.Shape.Volume, 96000.0 - 4000.0, delta=TOL)
        self.assertTrue(p.accept())
        pump(5)
        self.assertEqual(self.doc.UndoNames[0], "Twisted sweep cut")
        self.assertIsInstance(body.Tip.ViewObject.Proxy, PF.ViewProviderTwistCut)

    # ---- reverse
    def test_reverse_through_the_panel(self):
        body, _ = self.box("Slab", (60, 60, 10))
        self.activate(body)
        prof = self.profile(body, V(30, 30, 60), V(0, 0, -1), square(5, 20, 0))
        spine = self.line(body, V(30, 30, 10), V(30, 30, 60))
        self.select((prof.Name,), (spine.Name,))
        self.command(NAMES[0])
        p = self.panel()
        self.assertIn("the spine must start on the profile plane", self.status())
        self.assertFalse(p.accept())
        self.widget(QtWidgets.QCheckBox, "reverse").setChecked(True)
        pump()
        self.assertEqual(self.status(), "")
        self.assertAlmostEqual(body.Shape.Volume - BASE, 5000.0, delta=TOL)
        self.spin("twist", 90)
        self.assertAlmostEqual(body.Shape.Volume - BASE, 5000.0, delta=TOL)
        self.assertTrue(p.feature.Reverse)
        self.assertTrue(p.accept())
        pump(5)

    def test_start_profile_with_reverse_is_refused_and_the_panel_stays_open(self):
        body, prof, spine = self.w1()
        self.select((prof.Name,), (spine.Name,))
        self.command(NAMES[0])
        p = self.panel()
        n = len(self.doc.Objects)
        self.widget(QtWidgets.QCheckBox, "reverse").setChecked(True)
        pump()
        self.assertIn("the spine must start on the profile plane", self.status())
        self.assertFalse(p.accept())
        self.assertIsNotNone(G.active_panel)
        self.assertEqual(len(self.doc.Objects), n)

    # ---- refusals and gate
    def test_arc_axis_refusal_keeps_the_panel_open(self):
        body, _ = self.box("Slab", (60, 60, 10))
        self.activate(body)
        prof = self.profile(body, V(30, 30, 10), V(0, 0, 1), square(5, 10, 0))
        arc = self.arc_spine(body)
        self.select((prof.Name,), (arc.Name,))
        self.command(NAMES[0])
        self.spin("endScale", 12)
        self.assertIn("the profile reaches the spine's axis", self.status())
        self.assertFalse(self.panel().accept())
        self.assertIsNotNone(G.active_panel)
        self.spin("endScale", 1)
        self.assertEqual(self.status(), "")
        self.assertTrue(self.panel().accept())
        pump(5)

    def test_gate_refuses_what_the_pick_cannot_use(self):
        body, prof, spine = self.w1()
        later = body.newObject("PartDesign::AdditiveBox", "Later")
        later.Length, later.Width, later.Height = 2, 2, 2
        other, obox = self.box("Other", (10, 10, 10), (100, 0, 0))
        self.doc.recompute()
        self.activate(body)
        slab = body.Group[0]
        body.Tip = slab
        self.doc.recompute()
        self.select((prof.Name,))
        self.command(NAMES[0])
        p = self.panel()
        self.assertEqual(self.pick_for(), "Spine")
        bad = [(spine.Name, "Vertex1"), (spine.Name, "H_Axis"), (slab.Name, "Face1"), (slab.Name,), (later.Name, "Edge1"), (obox.Name, "Edge1"), (prof.Name,), (prof.Name, "Edge1")]
        for item in bad:
            self.select(item)
            self.assertEqual(p.spine, None, item)
            self.assertEqual([s.ObjectName for s in FreeCADGui.Selection.getSelectionEx()], [], item)
        self.select((slab.Name, "Edge1"))
        self.assertIsNotNone(p.spine)  # an edge of an earlier feature is admitted
        self.pick_for("Guide")
        p.spine = None
        self.select((spine.Name,))
        self.assertIsNone(p.guide)  # a guide needs a spine first
        self.pick_for("Profile")
        self.select((slab.Name, "Edge1"))
        self.assertEqual(p.profile, prof)  # a feature edge is no profile
        self.select((prof.Name, "InternalFace1"))
        self.assertEqual(p.profile, prof)  # admitted, resolved to the sketch: nothing changes

    def test_gate_refuses_the_sweeps_own_edges_in_edit_mode(self):
        body, prof, spine = self.w1()
        fp = PF.makeTwistSweep(body, prof, spine, 90, 1.0)
        pump()
        self.gdoc.setEdit(fp)
        pump()
        p = self.panel()
        before = (p.profile, p.spine)
        self.pick_for("Spine")
        self.select((fp.Name, "Edge1"))
        self.assertEqual((p.profile, p.spine), before)
        self.assertEqual(list(fp.Spine[1]), [])

    def test_cancel_restores_everything(self):
        body, prof, spine = self.w1()
        for name in NAMES[:1]:
            before, mod = self.state(), self.gdoc.Modified
            tip = body.Tip
            self.select((prof.Name,), (spine.Name,))
            self.command(name)
            self.spin("twist", 90)
            self.assertEqual(len(self.sweeps()), 1)
            self.assertTrue(self.panel().reject())
            pump(5)
            self.assertIsNone(G.active_panel)
            self.assertEqual(self.state(), before)
            self.assertEqual(body.Tip, tip)
            self.assertEqual(self.gdoc.Modified, mod)
            self.assertEqual(self.sweeps(), [])

    def test_closing_the_document_with_the_panel_open(self):
        body, prof, spine = self.w1()
        self.select((prof.Name,), (spine.Name,))
        self.command(NAMES[0])
        self.assertIsNotNone(G.active_panel)
        FreeCAD.closeDocument(self.doc.Name)
        pump(5)
        self.assertIsNone(G.active_panel)
        self.doc = FreeCAD.newDocument("FeatureDepth")

    # ---- edit mode and persistence
    def test_edit_mode_ok_and_cancel(self):
        body, prof, spine = self.w1()
        guide = self.line(body, V(35, 30, 10), V(40, 30, 60), "Guide")
        fp = PF.makeTwistSweep(body, prof, spine, 90, 2.0)
        pump()
        self.gdoc.setEdit(fp)
        pump()
        p = self.panel()
        self.assertEqual(p.feature, fp)
        self.assertEqual(self.text("profile"), prof.Label)
        self.assertEqual((self.spin_value("twist"), self.spin_value("endScale")), (90.0, 2.0))
        self.spin("twist", 180)
        self.spin("endScale", 3)
        self.assertTrue(p.accept())
        pump(5)
        self.assertIsNone(self.gdoc.getInEdit())
        self.assertEqual(self.doc.UndoNames[0], "Edit twisted sweep")
        self.assertAlmostEqual(fp.Twist.Value, 180.0)
        want = self.direct(body, prof, spine, 180, 3.0)
        self.assertAlmostEqual(fp.Shape.Volume, want, delta=1e-9 * want)
        # Cancel after a change, a guide and a cleared guide
        before = (fp.Twist.Value, fp.EndScale, fp.Reverse)
        self.assertTrue(fp.ViewObject.doubleClicked())
        pump()
        p = self.panel()
        self.spin("twist", -90)
        self.pick_for("Guide")
        self.select((guide.Name,))
        self.assertEqual(fp.EndScale, 1.0)
        self.assertTrue(p.reject())
        pump(5)
        self.assertEqual((fp.Twist.Value, fp.EndScale, fp.Reverse), before)
        self.assertFalse(fp.Guide and fp.Guide[0])
        self.assertIsNone(self.gdoc.getInEdit())

    def test_saved_reopened_and_double_clicked(self):
        body, prof, spine = self.w1()
        self.select((prof.Name,), (spine.Name,))
        self.command(NAMES[0])
        self.spin("twist", 90)
        self.assertTrue(self.panel().accept())
        pump(5)
        name = self.sweeps()[0].Name
        vol = body.Shape.Volume
        path = os.path.join(tempfile.mkdtemp(), "twist.FCStd")
        self.doc.saveAs(path)
        FreeCAD.closeDocument(self.doc.Name)
        pump()
        self.doc = FreeCAD.openDocument(path)
        self.gdoc = FreeCADGui.getDocument(self.doc.Name)
        FreeCADGui.ActiveDocument = self.gdoc
        pump()
        fp = self.doc.getObject(name)
        self.assertIsInstance(fp.Proxy, PF.TwistSweep)
        self.assertEqual(self.doc.recompute(), 0)
        self.assertAlmostEqual(fp.Shape.Volume, vol, delta=1e-12 * vol)
        self.assertTrue(fp.ViewObject.doubleClicked())
        pump()
        self.assertEqual(self.panel().feature, fp)
        self.assertEqual(self.spin_value("twist"), 90.0)
