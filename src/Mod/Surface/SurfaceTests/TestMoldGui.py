# SPDX-License-Identifier: LGPL-2.1-or-later

"""GUI tests of the mould overlays, commands and panels (G17 slice 3).

Run with ``FreeCAD -t TestSurfaceGui`` (needs the GUI binary). Truth comes from direct ``MoldAnalysis``
and ``MoldTooling`` calls on the shape as it is shown. Public sources: generic mould-design practice for
draft, undercut and parting-line display; the Coin3D API documentation; FreeCAD's task dialog API.
"""

import json
import math
import os
import tempfile
import unittest

import FreeCAD
import FreeCADGui
import Part
from PySide import QtGui, QtWidgets

import MoldAnalysis as MA
import MoldBase as MB
import MoldGui
import MoldSideAction as MS
import MoldTooling as MT
import SurfaceAnalysisGui as SG
from SurfaceTests.TestMoldSideAction import _hook
from SurfaceTests.TestMoldTooling import _bore_cup, _holed, _icup, _sideways_cylinder
from SurfaceTests.TestSurfaceAnalysisGui import _child, _colors, _points, _pump

V = FreeCAD.Vector
Z = V(0, 0, 1)
TOL = 1e-9


def _side_bore():
    """The inverted cup with a bore from the side into its cavity: an undercut."""
    return _icup().cut(Part.makeCylinder(3, 12, V(-5, 15, 10), V(1, 0, 0)))


class _MoldGuiBase(unittest.TestCase):
    def setUp(self):
        self.doc = FreeCAD.newDocument("G17Gui")
        anchor = self.doc.addObject("Part::Feature", "Anchor")  # a document needs content before its view shows
        anchor.Shape = Part.makeBox(1, 1, 1, V(500, 500, 500))
        self.doc.recompute()
        FreeCADGui.ActiveDocument = FreeCADGui.getDocument(self.doc.Name)
        _pump()
        self.view = FreeCADGui.ActiveDocument.ActiveView
        self.assertIsNotNone(self.view, "no 3D view")
        self.ufs = SG._find_selection_node(self.view)
        self.base_children = self.ufs.getNumChildren()

    def tearDown(self):
        if FreeCADGui.Control.activeDialog():
            FreeCADGui.Control.closeDialog()
            _pump()
        FreeCADGui.Selection.clearSelection()
        SG.clear(self.view)
        FreeCAD.closeDocument(self.doc.Name)

    def obj(self, shape, name="Cup"):
        o = self.doc.addObject("Part::Feature", name)
        o.Shape = shape
        self.doc.recompute()
        _pump()
        return o

    def nested(self, shape, name="Cup", rotation=None):
        part = self.doc.addObject("App::Part", "Holder")
        part.Placement = FreeCAD.Placement(V(100, 0, 0), rotation or FreeCAD.Rotation(Z, 90))
        o = self.doc.addObject("Part::Feature", name)
        o.Shape = shape
        part.addObject(o)
        self.doc.recompute()
        _pump()
        return part, o

    def assertClean(self):
        self.assertEqual(self.ufs.getNumChildren(), self.base_children)


class TestMoldGuiOverlays(_MoldGuiBase):
    def _expected(self, shape, pull, min_draft=1.0, undercuts=True):
        classes = {r["index"]: r["cls"] for r in MA.draft_report(shape, pull, min_draft)}
        if undercuts:
            for i in MA.undercut_faces(shape, pull, 5, 5)["undercut"]:
                classes[i] = "undercut"
        return classes

    def test_classes_and_colours_equal_the_api(self):
        for shape in (_icup(), _holed([(3, 15, 15)]), _side_bore()):
            o = self.obj(shape)
            for pull in (Z, V(1, 2, 3)):
                h = MoldGui.show_mold(o, pull, view=self.view)
                self.assertEqual(h.classes, self._expected(shape, pull))
                self.assertEqual(h.kind, "mold")
                self.assertIsNone(h.range)
                for rec in h.vertices:
                    want = MoldGui.CLASS_COLOR[h.classes[rec["face"]]]
                    for a, b in zip(rec["color"], want):
                        self.assertLess(abs(a - b), TOL)
                SG.remove(h)
            self.assertClean()

    def test_side_bore_has_undercut_faces_and_the_flag_turns_them_off(self):
        o = self.obj(_side_bore())
        on = MoldGui.show_mold(o, Z, view=self.view)
        self.assertIn("undercut", on.classes.values())
        listed = set(MA.undercut_faces(o.Shape, Z, 5, 5)["undercut"])
        self.assertEqual({i for i, c in on.classes.items() if c == "undercut"}, listed)
        off = MoldGui.show_mold(o, Z, undercuts=False, view=self.view)
        self.assertNotIn("undercut", off.classes.values())
        self.assertEqual(off.classes, self._expected(o.Shape, Z, undercuts=False))
        self.assertEqual(len(self._legend_swatches(off)), 4)
        self.assertEqual(len(self._legend_swatches(on)), 5)

    def _legend_swatches(self, handle):
        out = []
        grp = handle.legend.getChild(0)
        for i in range(grp.getNumChildren()):
            ch = grp.getChild(i)
            if hasattr(ch, "getNumChildren") and _child(ch, "SoFaceSet") is not None:
                out.append(tuple(_child(ch, "SoMaterial").diffuseColor.getValues(0)[0].getValue()))
        return out

    def test_legend_swatch_colours(self):
        o = self.obj(_icup())
        h = MoldGui.show_mold(o, Z, view=self.view)
        got = self._legend_swatches(h)
        want = [MoldGui.CLASS_COLOR[c] for c in ("positive", "negative", "vertical", "mixed", "undercut")]
        for g, w in zip(got, want):
            for a, b in zip(g, w):
                self.assertLess(abs(a - b), 1e-6)
        self.assertEqual(h.legend.getName().getString(), "G09_LEGEND_mold")
        self.assertEqual(h.node.getName().getString(), "G09_OVERLAY_mold")

    def test_nested_part_is_analysed_where_it_is_shown(self):
        part, cup = self.nested(_icup())
        placed = SG.placed_shape(cup)
        pull = V(1, 0, 0)  # global +X: the cup's own frame sees it as -Y
        h = MoldGui.show_mold(cup, pull, view=self.view)
        self.assertEqual(h.classes, self._expected(placed, pull))
        local = MoldGui.show_mold(Part.Shape(cup.Shape), pull, view=self.view)
        self.assertNotEqual(local.classes, h.classes)
        for rec in h.vertices:
            self.assertLess(placed.distToShape(Part.Vertex(rec["point"]))[0], 0.2 * 40 + 1e-6)
        xs = [r["point"].x for r in h.vertices]
        self.assertGreater(min(xs), 60.0)  # drawn at the placed position (70..100), not at 0..30

    def test_parting_line_wires_and_polyline(self):
        o = self.obj(_icup())
        res = MA.parting_line(o.Shape, Z, 1.0)
        h = MoldGui.show_parting_line(o, Z, view=self.view)
        self.assertEqual(h.kind, "partingline")
        self.assertEqual(h.wires, len(res["wires"]))
        self.assertIsNone(h.legend)
        ls = _child(h.node, "SoLineSet")
        self.assertEqual([ls.numVertices[i] for i in range(ls.numVertices.getNum())], [5] * h.wires)
        length = sum((a - b).Length for a, b in zip(h.vertices, h.vertices[1:]))
        total = sum(res["length"])
        self.assertLessEqual(length, total + 1e-6)
        self.assertGreaterEqual(length, 0.99 * total)
        edges = [res["wires"][0].Edges]
        for q in h.vertices:
            self.assertLess(min(Part.Vertex(q).distToShape(e)[0] for e in edges[0]), 1e-6)
        self.assertEqual(h.node.getName().getString(), "G09_OVERLAY_partingline")
        for a, b in zip(_colors(h.node)[0], MoldGui.PARTING_COLOR):
            self.assertAlmostEqual(a, b, places=6)
        st = _child(h.node, "SoDrawStyle")
        self.assertAlmostEqual(st.lineWidth.getValue(), 3.0)

    def test_parting_line_of_a_ring_has_two_closed_wires(self):
        ring = Part.makeCone(20, 20 - 20 * math.tan(math.radians(3)), 20).cut(
            Part.makeCone(8 + 0.05, 8 - 21 * 0.05, 22, V(0, 0, -1))
        )
        o = self.obj(ring)
        h = MoldGui.show_parting_line(o, Z, view=self.view)
        self.assertEqual(h.wires, len(MA.parting_line(o.Shape, Z, 1.0)["wires"]))
        ls = _child(h.node, "SoLineSet")
        self.assertEqual(ls.numVertices.getNum(), h.wires)
        pts = h.vertices
        n0 = ls.numVertices[0]
        self.assertLess((pts[0] - pts[n0 - 1]).Length, 1e-9)  # a closed wire is drawn closed

    def test_no_parting_line_raises_and_adds_nothing(self):
        o = self.obj(_sideways_cylinder())
        with self.assertRaises(ValueError) as cm:
            MoldGui.show_parting_line(o, V(0, 0, 1), view=self.view)
        self.assertIn("no parting line", str(cm.exception))
        self.assertClean()

    def test_lifecycle_remove_and_clear(self):
        o = self.obj(_icup())
        a = MoldGui.show_mold(o, Z, view=self.view)
        b = MoldGui.show_parting_line(o, Z, view=self.view)
        self.assertEqual(self.ufs.getNumChildren(), self.base_children + 3)
        SG.remove(b)
        SG.remove(b)  # a second remove is a no-op
        self.assertEqual(self.ufs.getNumChildren(), self.base_children + 2)
        SG.remove(a)
        self.assertClean()
        no_legend = MoldGui.show_mold(o, Z, view=self.view, legend=False)
        self.assertIsNone(no_legend.legend)
        self.assertEqual(self.ufs.getNumChildren(), self.base_children + 1)
        MoldGui.show_mold(o, Z, view=self.view)
        MoldGui.show_parting_line(o, Z, view=self.view)
        SG.clear(self.view)
        self.assertClean()

    def test_bad_inputs_raise_and_add_nothing(self):
        o = self.obj(_icup())
        face_only = self.obj(Part.makePlane(5, 5), "Plane")
        for fn in (MoldGui.show_mold, MoldGui.show_parting_line):
            with self.assertRaises(ValueError):
                fn(o, V(0, 0, 0), view=self.view)
            with self.assertRaises(ValueError):
                fn(o, Z, min_draft=float("nan"), view=self.view)
            with self.assertRaises(ValueError):
                fn(face_only, Z, view=self.view)
        self.assertClean()

    def test_overlay_does_not_touch_the_document(self):
        o = self.obj(_icup())
        before = (list(self.doc.UndoNames), [x.Name for x in self.doc.Objects], o.ViewObject.Transparency)
        h = MoldGui.show_mold(o, Z, view=self.view)
        SG.remove(h)
        self.assertEqual(before, (list(self.doc.UndoNames), [x.Name for x in self.doc.Objects], o.ViewObject.Transparency))


COMMAND_TEXT = {
    "Surface_MoldAnalysis": "Mould analysis",
    "Surface_PartingSurface": "Parting surface",
    "Surface_Shutoffs": "Shut-off surfaces",
    "Surface_CoreCavity": "Core and cavity",
}
TRANSACTION = {
    "Surface_PartingSurface": "Parting surface",
    "Surface_Shutoffs": "Shut-off surfaces",
    "Surface_CoreCavity": "Core and cavity",
}


def _rel(a, b):
    return abs(a - b) / abs(b)


class _CommandBase(_MoldGuiBase):
    @classmethod
    def setUpClass(cls):
        FreeCADGui.activateWorkbench("SurfaceWorkbench")
        _pump()

    @classmethod
    def tearDownClass(cls):
        # no task dialog may outlive this class: the tests after it need the task view free
        if FreeCADGui.Control.activeDialog():
            FreeCADGui.Control.closeDialog()
        _pump()

    def tearDown(self):
        self._close()
        super().tearDown()

    # ---- helpers
    @property
    def mw(self):
        return FreeCADGui.getMainWindow()

    def _close(self):
        if FreeCADGui.Control.activeDialog():
            for _ in range(100):
                cancel = [b for b in self.mw.findChildren(QtWidgets.QPushButton)
                          if b.text().replace("&", "") == "Cancel" and b.isVisible()]
                if cancel:
                    cancel[0].click()
                    break
                _pump(1)
            _pump()
        for _ in range(50):
            if not FreeCADGui.Control.activeDialog():
                break
            _pump(1)
        if FreeCADGui.Control.activeDialog():
            FreeCADGui.Control.closeDialog()
            _pump()

    def _button(self, text):
        for _ in range(100):
            for b in self.mw.findChildren(QtWidgets.QPushButton):
                if b.text().replace("&", "") == text and b.isVisible():
                    return b
            _pump(1)
        self.fail("no %s button" % text)

    def _w(self, name):
        w = self.mw.findChild(QtWidgets.QWidget, name)
        self.assertIsNotNone(w, name)
        return w

    def _select(self, items):
        FreeCADGui.Selection.clearSelection()
        for obj, sub in items:
            FreeCADGui.Selection.addSelection(self.doc.Name, obj.Name, sub)
        _pump()

    def _active(self, name):
        return FreeCADGui.Command.get(name).isActive()

    def _set_pull(self, box_name, text):
        box = self._w(box_name)
        box.setCurrentIndex(box.findText(text))
        _pump()

    def _spin(self, name, value):
        self._w(name).setProperty("rawValue", value)
        _pump()

    def _overlays(self, kind):
        out = []
        for i in range(self.ufs.getNumChildren()):
            if self.ufs.getChild(i).getName().getString() == "G09_OVERLAY_" + kind:
                out.append(self.ufs.getChild(i))
        return out

    def _open_tool(self, command, items, margin=None, pull=None, allow=False):
        self._select(items)
        FreeCADGui.runCommand(command)
        _pump()
        self.assertTrue(FreeCADGui.Control.activeDialog())
        if pull is not None:
            self._set_pull("G17_ToolPull", pull)
        if margin is not None:
            self._spin("G17_ToolMargin", margin)
        if allow:
            self._w("G17_ToolAllowUndercuts").setChecked(True)
            _pump()

    def _ok(self):
        self._button("OK").click()
        _pump(8)

    def _names(self):
        return [o.Name for o in self.doc.Objects]


class TestMoldGuiCommands(_CommandBase):
    # ---- commands
    def test_commands_exist_with_text_icon_and_placement(self):
        toolbar = [t for t in self.mw.findChildren(QtWidgets.QToolBar) if t.windowTitle() == "Mould tools"]
        self.assertEqual(len(toolbar), 1)
        menu = [m for m in self.mw.findChildren(QtWidgets.QMenu) if m.title().replace("&", "") == "Mould"]
        self.assertEqual(len(menu), 1)
        for name, text in COMMAND_TEXT.items():
            acts = [a for a in self.mw.findChildren(QtGui.QAction) if a.objectName() == name]
            self.assertTrue(acts, name)
            a = acts[0]
            self.assertEqual(a.text().replace("&", ""), text)
            self.assertTrue(a.toolTip().strip() and a.statusTip().strip(), name)
            self.assertFalse(a.icon().isNull(), name)
            self.assertEqual(a.shortcut().toString(), "")
            self.assertIn(a, toolbar[0].actions())
            self.assertIn(a, menu[0].actions())

    def test_active_rules_in_five_contexts(self):
        names = list(COMMAND_TEXT)
        FreeCADGui.Selection.clearSelection()
        _pump()
        self.assertEqual([self._active(n) for n in names], [False] * 4)  # empty selection
        a = self.obj(_icup(), "A")
        b = self.obj(_holed([(3, 15, 15)]), "B")
        self._select([(a, "")])
        self.assertEqual([self._active(n) for n in names], [True] * 4)
        self._select([(a, ""), (b, "")])
        self.assertEqual([self._active(n) for n in names], [True, False, False, False])
        self._select([(self.doc.getObject("Anchor"), "")])  # a box is a solid too
        self.assertTrue(self._active(names[0]))
        self._select([(a, "")])
        FreeCADGui.runCommand("Surface_MoldAnalysis")
        _pump()
        self.assertTrue(FreeCADGui.Control.activeDialog())
        self.assertEqual([self._active(n) for n in names], [False] * 4)  # a task dialog is open

    def test_not_active_without_a_solid(self):
        face = self.obj(Part.makePlane(5, 5), "Plane")
        self._select([(face, "")])
        self.assertFalse(self._active("Surface_MoldAnalysis"))
        self.assertFalse(self._active("Surface_CoreCavity"))

    # ---- analysis panel
    def test_analysis_panel_follows_every_change(self):
        o = self.obj(_side_bore())
        self._select([(o, "")])
        FreeCADGui.runCommand("Surface_MoldAnalysis")
        _pump()
        before = (list(self.doc.UndoNames), self._names(), self.doc.Modified if hasattr(self.doc, "Modified") else None)
        for pull, draft in (("+Z", 1.0), ("+X", 3.0), ("-Z", 10.0), ("+Y", 0.5)):
            self._set_pull("G17_MoldPull", pull)
            self._spin("G17_MoldMinDraft", draft)
            vec = {"+Z": Z, "+X": V(1, 0, 0), "-Z": V(0, 0, -1), "+Y": V(0, 1, 0)}[pull]
            self.assertEqual(len(self._overlays("mold")), 1)
            self.assertEqual(len(self._overlays("partingline")), 1 if MA.parting_edges(o.Shape, vec, draft) else 0)
            want = MoldGui.show_mold(o, vec, draft, view=self.view)
            n_under = sum(1 for c in want.classes.values() if c == "undercut")
            SG.remove(want)
            self.assertEqual(self._w("G17_MoldUndercutStatus").text(), "Undercut faces: %d" % n_under)
        self._w("G17_MoldUndercuts").setChecked(False)
        _pump()
        self.assertEqual(self._w("G17_MoldUndercutStatus").text(), "Undercut faces: not checked")
        self._w("G17_MoldColourFaces").setChecked(False)
        _pump()
        self.assertEqual(self._overlays("mold"), [])
        self._w("G17_MoldPartingLine").setChecked(False)
        _pump()
        self.assertEqual(self._overlays("partingline"), [])
        self.assertEqual(self._w("G17_MoldLineStatus").text(), "Parting line: none")
        self.assertEqual(before[:2], (list(self.doc.UndoNames), self._names()))

    def test_analysis_panel_status_text_and_cancel_ok(self):
        o = self.obj(_icup())
        self._select([(o, "")])
        FreeCADGui.runCommand("Surface_MoldAnalysis")
        _pump()
        res = MA.parting_line(o.Shape, Z, 1.0)
        self.assertEqual(
            self._w("G17_MoldLineStatus").text(),
            "Parting line: %d wires, length %.3f mm" % (len(res["wires"]), sum(res["length"])),
        )
        self.assertEqual(self._w("G17_MoldUndercutStatus").text(), "Undercut faces: 0")
        self.assertEqual(self.ufs.getNumChildren(), self.base_children + 3)
        proxies = (o.ViewObject.Transparency, o.ViewObject.Visibility)
        self._button("Cancel").click()
        _pump()
        self.assertClean()
        self._select([(o, "")])
        FreeCADGui.runCommand("Surface_MoldAnalysis")
        _pump()
        self._ok()
        self.assertFalse(FreeCADGui.Control.activeDialog())
        self.assertEqual(self.ufs.getNumChildren(), self.base_children + 3)  # OK keeps the overlays
        self.assertEqual(proxies, (o.ViewObject.Transparency, o.ViewObject.Visibility))
        self.assertEqual(list(self.doc.UndoNames), [])

    def test_analysis_panel_on_a_nested_part_uses_the_placed_shape(self):
        part, cup = self.nested(_icup())
        self._select([(part, "Cup.")])
        FreeCADGui.runCommand("Surface_MoldAnalysis")
        _pump()
        self._set_pull("G17_MoldPull", "+X")
        node = self._overlays("mold")[0]
        self.assertEqual(len(self._overlays("mold")), 1)
        direct = MoldGui.show_mold(cup, V(1, 0, 0), view=self.view)
        self.assertEqual(_colors(node), _colors(direct.node))
        self.assertEqual(_points(node), _points(direct.node))
        self.assertGreater(min(p[0] for p in _points(node)), 60.0)  # drawn where the part is shown (x 70 to 100)

    # ---- tooling panels
    # ---- picks inside a PartDesign Body (R142)
    def _body(self, in_part):
        """A Body of a 20 x 20 x 10 Pad and then a 6 x 6 through Pocket (the Tip), with a non-identity Placement,
        at the document root or inside an App::Part at (100, 0, 0) turned 90 degrees about Z."""
        import Sketcher

        part = None
        if in_part:
            part = self.doc.addObject("App::Part", "Holder")
            part.Placement = FreeCAD.Placement(V(100, 0, 0), FreeCAD.Rotation(Z, 90))
        body = self.doc.addObject("PartDesign::Body", "Body")
        if part is not None:
            part.addObject(body)
        body.Placement = FreeCAD.Placement(V(7, -3, 2), FreeCAD.Rotation(Z, 30))
        xy = [o for o in body.Origin.OriginFeatures if o.Role == "XY_Plane"][0]

        def sketch(name, lo, hi, z):
            sk = body.newObject("Sketcher::SketchObject", name)
            sk.AttachmentSupport = (xy, [""])
            sk.MapMode = "FlatFace"
            sk.AttachmentOffset = FreeCAD.Placement(V(0, 0, z), FreeCAD.Rotation())
            pts = [V(lo, lo, 0), V(hi, lo, 0), V(hi, hi, 0), V(lo, hi, 0)]
            for i in range(4):
                sk.addGeometry(Part.LineSegment(pts[i], pts[(i + 1) % 4]))
            for i in range(4):
                sk.addConstraint(Sketcher.Constraint("Coincident", i, 2, (i + 1) % 4, 1))
            return sk

        pad = body.newObject("PartDesign::Pad", "Pad")
        pad.Profile = sketch("PadSketch", -10, 10, 0)
        pad.Length = 10
        self.doc.recompute()
        pocket = body.newObject("PartDesign::Pocket", "Pocket")
        pocket.Profile = sketch("PocketSketch", -3, 3, 10)
        pocket.Type = 1  # ThroughAll
        self.doc.recompute()
        _pump()
        self.assertTrue(body.Shape.isValid() and body.Tip is pocket)
        return part, body, pad, pocket

    def _tool_feature(self, command, items):
        """Run one tooling command on a selection with pull +Z and margin 10; return the one feature it made."""
        self.doc.clearUndos()  # the undo stack is capped, so count the steps of this one command from empty
        names = self._names()
        self._open_tool(command, items, margin=10.0, pull="+Z")
        self._ok()
        self.assertFalse(FreeCADGui.Control.activeDialog(), self._w("G17_ToolStatus").text()
                         if FreeCADGui.Control.activeDialog() else "")
        new = [self.doc.getObject(n) for n in self._names() if n not in names]
        self.assertEqual(len(new), 1, command)
        self.assertEqual(list(self.doc.UndoNames), [TRANSACTION[command]], command)
        return new[0]

    def _assert_body_picks_agree(self, part, body, picks):
        container = part
        for command in ("Surface_PartingSurface", "Surface_Shutoffs", "Surface_CoreCavity"):
            self.assertTrue(self._select_and_active(command, picks["body"]), command)
            for label, items in picks.items():
                self.assertTrue(self._select_and_active(command, items), (command, label))
            group = list(body.Group)
            made = {}
            for label, items in picks.items():
                f = self._tool_feature(command, items)
                made[label] = f
                self.assertEqual(f.Source, body, (command, label))
                self.assertEqual(list(body.Group), group, (command, label))
                self.assertNotIn(f, body.Group)
                self.assertIs(f.getParentGeoFeatureGroup(), container, (command, label))
                if container is None:
                    self.assertIn(f, self.doc.RootObjects)
            ref = SG.placed_shape(made["body"])
            self.assertGreater(ref.Area, 0.0)
            for label, f in made.items():
                shape = SG.placed_shape(f)
                self.assertLess(_rel(sum(x.Volume for x in shape.Solids) or 1.0, sum(x.Volume for x in ref.Solids) or 1.0), 1e-12)
                self.assertLess(_rel(shape.Area, ref.Area), 1e-12, (command, label))
                for attr in ("XMin", "XMax", "YMin", "YMax", "ZMin", "ZMax"):
                    self.assertAlmostEqual(getattr(shape.BoundBox, attr), getattr(ref.BoundBox, attr), delta=1e-6)
            if command == "Surface_CoreCavity":
                self.assertEqual(len(ref.Solids), 2)
            for f in made.values():
                self.doc.removeObject(f.Name)
            self.doc.recompute()

    def _select_and_active(self, command, items):
        self._select(items)
        return self._active(command)

    def test_face_pick_in_a_placed_body_in_a_placed_part(self):
        part, body, pad, pocket = self._body(True)
        self._assert_body_picks_agree(part, body, {
            "body": [(part, "Body.")],
            "tree": [(pad, "")],
            "face": [(part, "Body.Pad.Face1")],
            "two picks": [(part, "Body.Pad.Face1"), (part, "Body.Pocket.Face2")],
        })

    def test_non_tip_pick_in_a_placed_body_at_the_root(self):
        part, body, pad, pocket = self._body(False)
        self.assertIsNone(body.getParentGeoFeatureGroup())
        self._assert_body_picks_agree(None, body, {
            "body": [(body, "")],
            "non-Tip": [(body, "Pad.")],
            "face": [(body, "Pad.Face1")],
            "tip tree": [(pocket, "")],
        })
        # an empty Body is refused: no solid, no command
        empty = self.doc.addObject("PartDesign::Body", "Empty")
        self.doc.recompute()
        for command in ("Surface_PartingSurface", "Surface_Shutoffs", "Surface_CoreCavity"):
            self.assertFalse(self._select_and_active(command, [(empty, "")]), command)

    def test_tooling_ok_creates_one_feature_in_one_transaction(self):
        o = self.obj(_holed([(3, 9, 9), (2, 21, 9), (1.5, 15, 21)]))
        for command, make in (
            ("Surface_PartingSurface", MT.parting_surface),
            ("Surface_Shutoffs", None),
            ("Surface_CoreCavity", None),
        ):
            for margin in (10.0, 15.0):
                names = self._names()
                undo = list(self.doc.UndoNames)
                self._open_tool(command, [(o, "")], margin=margin)
                self._ok()
                self.assertFalse(FreeCADGui.Control.activeDialog())
                new = [n for n in self._names() if n not in names]
                self.assertEqual(len(new), 1, command)
                f = self.doc.getObject(new[0])
                self.assertEqual(len(self.doc.UndoNames), len(undo) + 1)
                self.assertEqual(self.doc.UndoNames[0], TRANSACTION[command])
                self.assertAlmostEqual(f.Margin.Value, margin)
                self.assertIsNotNone(f.ViewObject.Proxy)
                self.assertTrue(f.ViewObject.Visibility)
                self.assertTrue(f.isValid())
                if command == "Surface_CoreCavity":
                    ref = MT.split_block(o.Shape, Z, margin=margin)
                    self.assertEqual(f.ViewObject.Transparency, 50)
                    vols = [s.Volume for s in f.Shape.Solids]
                    self.assertLess(_rel(vols[0], ref["core"].Volume), 1e-12)
                    self.assertLess(_rel(vols[1], ref["cavity"].Volume), 1e-12)
                elif command == "Surface_Shutoffs":
                    self.assertEqual(len(f.Shape.Faces), 3)
                else:
                    ref = MT.parting_surface(o.Shape, Z, margin=margin)
                    self.assertLess(_rel(f.Shape.Area, ref.Area), 1e-12)
                self.assertTrue(o.ViewObject.Visibility)  # the source stays visible

    def test_tooling_cancel_creates_nothing(self):
        o = self.obj(_icup())
        names, undo = self._names(), list(self.doc.UndoNames)
        self._open_tool("Surface_CoreCavity", [(o, "")], margin=12.0)
        self._button("Cancel").click()
        _pump()
        self.assertFalse(FreeCADGui.Control.activeDialog())
        self.assertEqual((names, undo), (self._names(), list(self.doc.UndoNames)))

    def test_nested_core_and_cavity_is_placed_with_its_source(self):
        # the cup opens to -Z in its own frame: a Z turn keeps global +Z, a Y turn of 90 degrees makes global +X its pull
        for rotation, pull, vec in ((FreeCAD.Rotation(Z, 90), "+Z", Z), (FreeCAD.Rotation(V(0, 1, 0), 90), "+X", V(1, 0, 0))):
            part, cup = self.nested(_icup(), "Cup", rotation)
            names = self._names()
            self._open_tool("Surface_CoreCavity", [(part, "Cup.")], pull=pull)
            self._ok()
            self.assertFalse(FreeCADGui.Control.activeDialog(), self._w("G17_ToolStatus").text()
                             if FreeCADGui.Control.activeDialog() else "")
            new = [self.doc.getObject(n) for n in self._names() if n not in names]
            self.assertEqual(len(new), 1)
            f = new[0]
            self.assertIn(f, part.Group)
            local = rotation.inverted().multVec(vec)
            self.assertLess((f.Pull - local).Length, 1e-9)
            self.assertTrue(f.isValid())
            ref = MT.split_block(SG.placed_shape(cup), vec)
            placed = SG.placed_shape(f)
            core, cavity = placed.Solids
            self.assertLess(_rel(core.Volume, ref["core"].Volume), 1e-9)
            self.assertLess(_rel(cavity.Volume, ref["cavity"].Volume), 1e-9)
            for a, b in ((core.BoundBox, ref["core"].BoundBox), (cavity.BoundBox, ref["cavity"].BoundBox)):
                for attr in ("XMin", "XMax", "YMin", "YMax", "ZMin", "ZMax"):
                    self.assertAlmostEqual(getattr(a, attr), getattr(b, attr), delta=1e-6)
            self.doc.removeObject(f.Name)
            self.doc.removeObject(cup.Name)
            self.doc.removeObject(part.Name)

    def test_failing_ok_leaves_nothing_and_allow_undercuts_succeeds(self):
        o = self.obj(_side_bore())
        names, undo = self._names(), list(self.doc.UndoNames)
        self._open_tool("Surface_CoreCavity", [(o, "")])
        self._ok()
        self.assertTrue(FreeCADGui.Control.activeDialog())  # the panel stays open
        self.assertEqual((names, undo), (self._names(), list(self.doc.UndoNames)))
        self.assertIn("undercut", self._w("G17_ToolStatus").text())
        self._w("G17_ToolAllowUndercuts").setChecked(True)
        _pump()
        self._ok()
        self.assertFalse(FreeCADGui.Control.activeDialog())
        self.assertEqual(len(self._names()), len(names) + 1)
        self.assertEqual(self.doc.UndoNames[0], "Core and cavity")

    def test_margin_must_be_above_zero(self):
        o = self.obj(_icup())
        names, undo = self._names(), list(self.doc.UndoNames)
        self._open_tool("Surface_PartingSurface", [(o, "")], margin=0.0)
        self._ok()
        self.assertTrue(FreeCADGui.Control.activeDialog())
        self.assertIn("Margin", self._w("G17_ToolStatus").text())
        self.assertEqual((names, undo), (self._names(), list(self.doc.UndoNames)))

    def test_panels_label_every_input(self):
        o = self.obj(_icup())
        for command, ids in (
            ("Surface_MoldAnalysis", ("G17_MoldPull", "G17_MoldMinDraft")),
            ("Surface_CoreCavity", ("G17_ToolPull", "G17_ToolMargin")),
        ):
            self._select([(o, "")])
            FreeCADGui.runCommand(command)
            _pump()
            for name in ids:
                label = self._w(name + "_Label")
                self.assertTrue(label.text().strip())
                self.assertIs(label.buddy(), self._w(name))
            self._close()
        self._select([(o, "")])
        FreeCADGui.runCommand("Surface_CoreCavity")
        _pump()
        self.assertEqual(self._w("G17_ToolAllowUndercuts").text(), "Allow undercuts")
        self.assertEqual([self._w("G17_ToolPull").itemText(i) for i in range(6)], ["+X", "-X", "+Y", "-Y", "+Z", "-Z"])

    def test_features_persist_through_save_and_reopen(self):
        o = self.obj(_holed([(3, 15, 15)]))
        part, cup = self.nested(_icup(), "Cup2")
        for command, items in (
            ("Surface_PartingSurface", [(o, "")]),
            ("Surface_Shutoffs", [(o, "")]),
            ("Surface_CoreCavity", [(part, "Cup2.")]),
        ):
            self._open_tool(command, items)
            self._ok()
        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, "g17.FCStd")
        self.doc.saveAs(path)
        features = {n: self.doc.getObject(n).Shape.Volume for n in ("PartingSurface", "Shutoffs", "CoreCavity")}
        FreeCADGui.Selection.clearSelection()
        SG.clear(self.view)
        FreeCAD.closeDocument(self.doc.Name)
        self.doc = FreeCAD.openDocument(path)
        FreeCADGui.ActiveDocument = FreeCADGui.getDocument(self.doc.Name)
        _pump()
        self.view = FreeCADGui.ActiveDocument.ActiveView
        self.ufs = SG._find_selection_node(self.view)
        self.base_children = self.ufs.getNumChildren()
        for n in features:
            f = self.doc.getObject(n)
            self.assertIsNotNone(f.ViewObject.Proxy, n)
            self.assertTrue(f.ViewObject.Visibility)
        self.doc.recompute()
        self.assertFalse([x.Name for x in self.doc.Objects if not x.isValid()])
        for n, vol in features.items():
            self.assertLess(abs(self.doc.getObject(n).Shape.Volume - vol), 1e-9 * max(1.0, abs(vol)))


# --------------------------------------------------------------------------- slice 4c

NEW_COMMAND_TEXT = {"Surface_SideActions": "Side actions", "Surface_MouldBase": "Mould base"}


def _f32(v):
    """A pick coordinate rounded to float32, as a pick in a 3D view gives it."""
    import struct

    return struct.unpack("f", struct.pack("f", v))[0]


class TestMoldGuiSideActionsAndBase(_CommandBase):
    def _open(self, command, items):
        self._select(items)
        FreeCADGui.runCommand(command)
        _pump()
        self.assertTrue(FreeCADGui.Control.activeDialog())

    def corecavity(self, shape=None, nested=False):
        """A core and cavity feature (recomputed) and its container (None at the root)."""
        if nested:
            part, src = self.nested(shape if shape is not None else _icup(), "CupN")
        else:
            part, src = None, self.obj(shape if shape is not None else _icup(), "CupR")
        f = MT.makeCoreCavity(self.doc, src, Z, 10.0)
        if part is not None:
            part.addObject(f)
        self.doc.recompute()
        _pump()
        self.assertTrue(f.isValid())
        return f, part, src

    def _combo_items(self, name):
        box = self._w(name)
        return [box.itemData(i) for i in range(box.count())]

    def _expected_base(self, f, **kw):
        core, cavity = f.Shape.Solids
        return MB.mould_base(core, cavity, FreeCAD.Vector(f.Pull), **kw)

    # ---- commands
    def test_new_commands_exist_with_text_icon_and_placement_after_core_and_cavity(self):
        toolbar = [t for t in self.mw.findChildren(QtWidgets.QToolBar) if t.windowTitle() == "Mould tools"][0]
        menu = [m for m in self.mw.findChildren(QtWidgets.QMenu) if m.title().replace("&", "") == "Mould"][0]
        for container in (toolbar, menu):
            names = [a.objectName() for a in container.actions()]
            self.assertEqual(names[names.index("Surface_CoreCavity") + 1:][:2], ["Surface_SideActions", "Surface_MouldBase"])
        for name, text in NEW_COMMAND_TEXT.items():
            a = [x for x in self.mw.findChildren(QtGui.QAction) if x.objectName() == name][0]
            self.assertEqual(a.text().replace("&", ""), text)
            self.assertTrue(a.toolTip().strip() and a.statusTip().strip(), name)
            self.assertFalse(a.icon().isNull(), name)
            self.assertEqual(a.shortcut().toString(), "")

    def test_active_matrix_in_six_contexts(self):
        names = list(NEW_COMMAND_TEXT)
        FreeCADGui.Selection.clearSelection()
        _pump()
        self.assertEqual([self._active(n) for n in names], [False, False])  # empty selection
        a = self.obj(_icup(), "A")
        b = self.obj(_holed([(3, 15, 15)]), "B")
        self._select([(a, "")])
        self.assertEqual([self._active(n) for n in names], [True, False])  # one single-solid part
        self._select([(a, ""), (b, "")])
        self.assertEqual([self._active(n) for n in names], [False, False])  # two solid objects
        f, _, _ = self.corecavity()
        self._select([(f, "")])
        self.assertEqual([self._active(n) for n in names], [True, True])  # a core and cavity feature
        FreeCADGui.runCommand("Surface_MoldAnalysis")
        _pump()
        self.assertTrue(FreeCADGui.Control.activeDialog())
        self.assertEqual([self._active(n) for n in names], [False, False])  # a task dialog is open

    # ---- side actions panel
    def test_side_actions_ok_at_the_root(self):
        src = self.obj(_hook(), "Hook")
        undo = list(self.doc.UndoNames)
        self._open("Surface_SideActions", [(src, "")])
        self.assertEqual(self._w("G17_SideSource").text(), "Hook")
        self._set_pull("G17_SidePull", "+Z")
        self._spin("G17_SideClearance", 2.5)
        self._ok()
        self.assertFalse(FreeCADGui.Control.activeDialog())
        made = [o for o in self.doc.Objects if o.Name.startswith("SideActions")]
        self.assertEqual(len(made), 1)
        f = made[0]
        self.assertIsNone(f.getParentGeoFeatureGroup())
        self.assertEqual(self.doc.UndoNames[0], "Side actions")
        self.assertEqual(len(self.doc.UndoNames), len(undo) + 1)
        self.assertLess((FreeCAD.Vector(f.Pull) - Z).Length, 1e-9)
        direct = json.loads(json.dumps(MS._jsonable(MS.side_actions(src.Shape, Z, clearance=2.5))))
        self.assertEqual(json.loads(f.Report), direct)
        self.assertGreater(len(f.Shape.childShapes()), 0)
        self.assertIsNotNone(f.ViewObject.Proxy)
        self.assertTrue(f.ViewObject.Visibility)
        self.assertEqual(f.ViewObject.Transparency, 50)
        self.assertTrue(src.ViewObject.Visibility)

    def test_side_actions_nested_pull_is_turned_into_the_container_frame(self):
        part, src = self.nested(_hook(), "HookN")
        self._open("Surface_SideActions", [(part, "HookN.")])
        self._set_pull("G17_SidePull", "-X")
        self._ok()
        f = self.doc.getObject("SideActions")
        self.assertIsNotNone(f)
        self.assertIs(f.getParentGeoFeatureGroup(), part)
        local = FreeCAD.Rotation(Z, -90).multVec(V(-1, 0, 0))
        self.assertLess((FreeCAD.Vector(f.Pull) - local).Length, 1e-9)
        direct = json.loads(json.dumps(MS._jsonable(MS.side_actions(src.Shape, local, clearance=1.0))))
        self.assertEqual(json.loads(f.Report), direct)

    def test_side_actions_cancel_and_failing_ok_leave_nothing(self):
        src = self.obj(_hook(), "Hook")
        names, undo = self._names(), list(self.doc.UndoNames)
        self._open("Surface_SideActions", [(src, "")])
        self._button("Cancel").click()
        _pump(8)
        self.assertEqual((names, undo), (self._names(), list(self.doc.UndoNames)))
        face = self.obj(Part.makePlane(5, 5), "Plane")
        names, undo = self._names(), list(self.doc.UndoNames)
        import MoldCommands as MC

        FreeCADGui.Control.showDialog(MC.SideActionsPanel(face))
        _pump()
        self._ok()
        self.assertTrue(FreeCADGui.Control.activeDialog())  # the panel stays open
        self.assertTrue(self._w("G17_SideStatus").text().strip())
        self.assertEqual((names, undo), (self._names(), list(self.doc.UndoNames)))

    # ---- mould base panel
    def test_mould_base_panel_defaults_and_pillar_combo(self):
        f, _, _ = self.corecavity()
        self._open("Surface_MouldBase", [(f, "")])
        self.assertEqual(self._w("G17_BasePullValue").text(), "0.000, 0.000, 1.000")
        core, cavity = f.Shape.Solids
        plates = [self._w("G17_BasePlate").itemText(i) for i in range(self._w("G17_BasePlate").count())]
        self.assertEqual(plates, ["Automatic"] + [str(n) for n in MB.PLATE_SIZES])
        self.assertTrue(self._w("G17_BaseAutoStroke").isChecked())
        self.assertFalse(self._w("G17_BaseStroke").isEnabled())
        self.assertEqual(self._combo_items("G17_BaseReturnD").count(10.0), 1)
        self.assertEqual(self._w("G17_BaseReturnD").currentData(), 10.0)
        self.assertEqual(self._w("G17_BaseEjectorD").currentData(), 4.0)
        want = MB.fitting_pillar_sizes(core, cavity, Z, plate_size=None, stroke=None, ejector_d=4.0, return_d=10.0)
        self.assertEqual(self._combo_items("G17_BasePillar"), [float(d) for d in want])
        self.assertEqual(self._w("G17_BasePillar").currentData(), 20.0)
        res = MB.mould_base(core, cavity, Z, pillar_d=20)
        self.assertEqual(self._w("G17_BaseStatus").text(), "Builds: plate %g mm, stroke %g mm, 0 ejector pins" % (res["plate_size"], res["stroke"]))

    def test_mould_base_pillar_combo_follows_plate_and_stroke(self):
        f, _, _ = self.corecavity()
        core, cavity = f.Shape.Solids
        self._open("Surface_MouldBase", [(f, "")])
        for plate in MB.PLATE_SIZES:
            box = self._w("G17_BasePlate")
            box.setCurrentIndex(box.findData(float(plate)))
            _pump()
            want = MB.fitting_pillar_sizes(core, cavity, Z, plate_size=float(plate), stroke=None, ejector_d=4.0, return_d=10.0)
            self.assertEqual(self._combo_items("G17_BasePillar"), [float(d) for d in want], plate)
        self._w("G17_BaseAutoStroke").setChecked(False)
        _pump()
        self.assertTrue(self._w("G17_BaseStroke").isEnabled())
        self._spin("G17_BaseStroke", 40.0)
        self.assertIn("stroke 40 mm", self._w("G17_BaseStatus").text())
        want = MB.fitting_pillar_sizes(core, cavity, Z, plate_size=float(MB.PLATE_SIZES[-1]), stroke=40.0, ejector_d=4.0, return_d=10.0)
        self.assertEqual(self._combo_items("G17_BasePillar"), [float(d) for d in want])

    def test_mould_base_ok_equals_direct_build_and_is_one_step(self):
        f, _, _ = self.corecavity()
        undo = list(self.doc.UndoNames)
        self._open("Surface_MouldBase", [(f, "")])
        self._w("G17_BaseAutoStroke").setChecked(False)
        _pump()
        self._spin("G17_BaseStroke", 40.0)
        self._ok()
        self.assertFalse(FreeCADGui.Control.activeDialog())
        made = [o for o in self.doc.Objects if o.Name.startswith("MouldBase")]
        self.assertEqual(len(made), 1)
        base = made[0]
        self.assertEqual(self.doc.UndoNames[0], "Mould base")
        self.assertEqual(len(self.doc.UndoNames), len(undo) + 1)
        core, cavity = f.Shape.Solids
        res = MB.mould_base(core, cavity, Z, pillar_d=20, stroke=40.0)
        want = Part.makeCompound(MB._flat(res))
        self.assertEqual(len(base.Shape.Solids), len(want.Solids))
        for a, b in zip(base.Shape.Solids, want.Solids):
            self.assertLess(abs(a.Volume - b.Volume), 1e-12 * max(1.0, abs(b.Volume)))
        self.assertAlmostEqual(json.loads(base.Report)["stroke"], 40.0, delta=1e-9)
        self.assertIsNotNone(base.ViewObject.Proxy)
        self.assertTrue(base.ViewObject.Visibility)
        self.assertEqual(base.ViewObject.Transparency, 0)
        self.assertTrue(f.ViewObject.Visibility)

    def test_mould_base_picked_points_are_projected_and_listed(self):
        f, _, src = self.corecavity()
        core, _ = f.Shape.Solids
        self._open("Surface_MouldBase", [(f, "")])
        FreeCADGui.Selection.clearSelection()
        picks = [(15 + 8, 15, 40.0), (15 - 8, 15, 30.0), (15, 15 + 8, 22.0), (15, 15 - 8, 45.0)]
        for i, (x, y, z) in enumerate(picks):  # one face each: a pick is one point per sub-element
            FreeCADGui.Selection.addSelection(self.doc.Name, "CupR", "Face%d" % (i + 1), _f32(x), _f32(y), _f32(z))
        _pump()
        self._w("G17_BaseAddPicked").click()
        _pump()
        panel_points = self._w("G17_BasePoints")
        self.assertEqual(panel_points.count(), 4)
        for i, (x, y, z) in enumerate(picks):
            want = MB.project_to_core(core, Z, V(_f32(x), _f32(y), _f32(z)))
            got = [float(t) for t in panel_points.item(i).text().split(",")]
            for a, b in zip(got, (want.x, want.y, want.z)):
                self.assertAlmostEqual(a, b, delta=6e-4)  # the list shows %.3f
        self.assertEqual(self._w("G17_BaseStatus").text().split(",")[-1].strip(), "4 ejector pins")
        # a pick beside the core is skipped and says so
        FreeCADGui.Selection.clearSelection()
        FreeCADGui.Selection.addSelection(self.doc.Name, "CupR", "Face5", 90.0, 90.0, 30.0)
        _pump()
        self._w("G17_BaseAddPicked").click()
        _pump()
        self.assertEqual(panel_points.count(), 4)
        self.assertEqual(self._w("G17_BaseStatus").text(), "A picked point misses the core")
        panel_points.item(0).setSelected(True)
        self._w("G17_BaseRemove").click()
        _pump()
        self.assertEqual(panel_points.count(), 3)
        self.assertTrue(self._w("G17_BaseStatus").text().endswith("3 ejector pins"))
        self._w("G17_BaseClear").click()
        _pump()
        self.assertEqual(panel_points.count(), 0)
        self.assertTrue(self._w("G17_BaseStatus").text().endswith("0 ejector pins"))

    def test_mould_base_nested_ejector_tips_sit_at_the_global_points(self):
        f, part, src = self.corecavity(nested=True)
        core, _ = f.Shape.Solids
        self._open("Surface_MouldBase", [(f, "")])
        pl = part.Placement
        local_picks = [V(15 + 8, 15, 40.0), V(15 - 8, 15, 30.0)]
        FreeCADGui.Selection.clearSelection()
        for i, q in enumerate(local_picks):
            g = pl.multVec(q)
            FreeCADGui.Selection.addSelection(self.doc.Name, "Holder", "CupN.Face%d" % (i + 1), _f32(g.x), _f32(g.y), _f32(g.z))
        _pump()
        self._w("G17_BaseAddPicked").click()
        _pump()
        self.assertEqual(self._w("G17_BasePoints").count(), 2)
        self._ok()
        base = self.doc.getObject("MouldBase")
        self.assertIsNotNone(base)
        self.assertIs(base.getParentGeoFeatureGroup(), part)
        self.assertEqual(len(base.EjectorPoints), 2)
        for q, got in zip(local_picks, base.EjectorPoints):
            want = MB.project_to_core(core, Z, V(_f32(q.x), _f32(q.y), q.z))
            self.assertLess((V(got) - want).Length, 1e-4)  # global float32 picks turned back into the frame

    def test_mould_base_with_no_fitting_pillar_refuses_ok(self):
        big = Part.makeBox(100, 100, 20)
        f, _, _ = self.corecavity(big)
        self._open("Surface_MouldBase", [(f, "")])
        box = self._w("G17_BasePlate")
        box.setCurrentIndex(box.findData(float(MB.PLATE_SIZES[1])))
        _pump()
        self.assertEqual(self._w("G17_BasePillar").count(), 0)
        self.assertTrue(self._w("G17_BaseStatus").text().startswith("No guide pillar size fits: "))
        names, undo = self._names(), list(self.doc.UndoNames)
        self._ok()
        self.assertTrue(FreeCADGui.Control.activeDialog())
        self.assertEqual((names, undo), (self._names(), list(self.doc.UndoNames)))

    def test_mould_base_failing_ok_with_a_sloped_point_leaves_nothing(self):
        f, _, _ = self.corecavity()
        self._open("Surface_MouldBase", [(f, "")])
        FreeCADGui.Selection.clearSelection()
        FreeCADGui.Selection.addSelection(self.doc.Name, "CupR", "Face1", _f32(15 + 12.3), 15.0, 40.0)  # over the core's sloped side
        _pump()
        self._w("G17_BaseAddPicked").click()
        _pump()
        self.assertEqual(self._w("G17_BasePoints").count(), 1)
        message = self._w("G17_BaseStatus").text()
        self.assertTrue(message.startswith("ejector_points:"), message)
        names, undo = self._names(), list(self.doc.UndoNames)
        self._ok()
        self.assertTrue(FreeCADGui.Control.activeDialog())
        self.assertEqual(self._w("G17_BaseStatus").text(), message)
        self.assertEqual((names, undo), (self._names(), list(self.doc.UndoNames)))

    def test_mould_base_cancel_creates_nothing(self):
        f, _, _ = self.corecavity()
        names, undo = self._names(), list(self.doc.UndoNames)
        self._open("Surface_MouldBase", [(f, "")])
        self._button("Cancel").click()
        _pump(8)
        self.assertEqual((names, undo), (self._names(), list(self.doc.UndoNames)))

    def test_new_panels_label_every_input(self):
        src = self.obj(_hook(), "Hook")
        self._open("Surface_SideActions", [(src, "")])
        for name in ("G17_SidePull", "G17_SideClearance"):
            self.assertTrue(self._w(name + "_Label").text().strip())
            self.assertIs(self._w(name + "_Label").buddy(), self._w(name))
        self.assertEqual([self._w("G17_SidePull").itemText(i) for i in range(6)], ["+X", "-X", "+Y", "-Y", "+Z", "-Z"])
        self._close()
        f, _, _ = self.corecavity()
        self._open("Surface_MouldBase", [(f, "")])
        for name in ("G17_BasePullValue", "G17_BasePlate", "G17_BaseStroke", "G17_BaseReturnD", "G17_BaseEjectorD", "G17_BasePillar", "G17_BasePoints"):
            self.assertTrue(self._w(name + "_Label").text().strip(), name)
            self.assertIs(self._w(name + "_Label").buddy(), self._w(name), name)

    # ---- R145: gaps shown by mutants
    def _add_picks(self, picks):
        FreeCADGui.Selection.clearSelection()
        for i, (x, y, z) in enumerate(picks):
            FreeCADGui.Selection.addSelection(self.doc.Name, "CupR", "Face%d" % (i + 1), _f32(x), _f32(y), _f32(z))
        _pump()
        self._w("G17_BaseAddPicked").click()
        _pump()

    def test_mould_base_selector_pull_is_turned_for_a_source_without_pull(self):
        f, _, _ = self.corecavity()
        part = self.doc.addObject("App::Part", "Tilted")
        part.Placement = FreeCAD.Placement(V(0, 0, 0), FreeCAD.Rotation(V(1, 0, 0), 90))
        src = self.doc.addObject("Part::Feature", "TwoSolids")  # no Pull property: the selector shows
        src.Shape = f.Shape.copy()
        part.addObject(src)
        self.doc.recompute()
        _pump()
        self.assertFalse(hasattr(src, "Pull"))
        self._open("Surface_MouldBase", [(part, "TwoSolids.")])
        self.assertIsNotNone(self.mw.findChild(QtWidgets.QComboBox, "G17_BasePull"))
        self._set_pull("G17_BasePull", "-Y")
        self.assertGreater(self._w("G17_BasePillar").count(), 0)
        self._ok()
        base = self.doc.getObject("MouldBase")
        self.assertIsNotNone(base)
        self.assertIs(base.getParentGeoFeatureGroup(), part)
        self.assertLess((FreeCAD.Vector(base.Pull) - Z).Length, 1e-9)

    def test_mould_base_pillar_choice_is_kept_when_still_offered(self):
        f, _, _ = self.corecavity()
        core, cavity = f.Shape.Solids
        base = dict(stroke=None, ejector_d=4.0, return_d=10.0)
        auto = MB.fitting_pillar_sizes(core, cavity, Z, plate_size=None, **base)
        other = MB.fitting_pillar_sizes(core, cavity, Z, plate_size=float(MB.PLATE_SIZES[4]), **base)
        both = [d for d in auto if d in other and d != 20]
        self.assertTrue(both, (auto, other))
        keep = float(max(both))
        self._open("Surface_MouldBase", [(f, "")])
        box = self._w("G17_BasePillar")
        box.setCurrentIndex(box.findData(keep))
        _pump()
        self.assertEqual(box.currentData(), keep)
        plate = self._w("G17_BasePlate")
        plate.setCurrentIndex(plate.findData(float(MB.PLATE_SIZES[4])))
        _pump()
        self.assertEqual(self._w("G17_BasePillar").currentData(), keep)

    def test_mould_base_remove_takes_exactly_the_selected_rows(self):
        f, _, _ = self.corecavity()
        self._open("Surface_MouldBase", [(f, "")])
        self._add_picks([(15 + 8, 15, 40.0), (15 - 8, 15, 30.0), (15, 15 + 8, 22.0), (15, 15 - 8, 45.0)])
        lst = self._w("G17_BasePoints")
        texts = [lst.item(i).text() for i in range(4)]
        self.assertEqual(len(texts), 4)
        lst.item(0).setSelected(True)
        lst.item(2).setSelected(True)
        self._w("G17_BaseRemove").click()
        _pump()
        self.assertEqual([lst.item(i).text() for i in range(lst.count())], [texts[1], texts[3]])
        self.assertTrue(self._w("G17_BaseStatus").text().endswith("2 ejector pins"))

    def test_mould_base_status_says_pin_for_one_ejector_point(self):
        f, _, _ = self.corecavity()
        self._open("Surface_MouldBase", [(f, "")])
        self.assertTrue(self._w("G17_BaseStatus").text().endswith("0 ejector pins"))
        self._add_picks([(15 + 8, 15, 40.0)])
        self.assertEqual(self._w("G17_BasePoints").count(), 1)
        self.assertTrue(self._w("G17_BaseStatus").text().endswith(", 1 ejector pin"), self._w("G17_BaseStatus").text())

    def test_both_features_persist_through_save_and_reopen(self):
        part, hook = self.nested(_hook(), "HookN")
        f, part2, _ = self.corecavity(nested=False)
        self._open("Surface_SideActions", [(part, "HookN.")])
        self._ok()
        self._open("Surface_MouldBase", [(f, "")])
        self._ok()
        path = os.path.join(tempfile.mkdtemp(), "g17c.FCStd")
        self.doc.saveAs(path)
        vols = {n: self.doc.getObject(n).Shape.Volume for n in ("SideActions", "MouldBase")}
        FreeCADGui.Selection.clearSelection()
        SG.clear(self.view)
        FreeCAD.closeDocument(self.doc.Name)
        self.doc = FreeCAD.openDocument(path)
        FreeCADGui.ActiveDocument = FreeCADGui.getDocument(self.doc.Name)
        _pump()
        self.view = FreeCADGui.ActiveDocument.ActiveView
        self.ufs = SG._find_selection_node(self.view)
        self.base_children = self.ufs.getNumChildren()
        for n, vol in vols.items():
            o = self.doc.getObject(n)
            self.assertIsNotNone(o.ViewObject.Proxy, n)
            self.assertTrue(o.ViewObject.Visibility)
        self.doc.recompute()
        self.assertFalse([x.Name for x in self.doc.Objects if not x.isValid()])
        for n, vol in vols.items():
            self.assertLess(abs(self.doc.getObject(n).Shape.Volume - vol), 1e-9 * max(1.0, abs(vol)))
