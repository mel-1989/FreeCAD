# SPDX-License-Identifier: LGPL-2.1-or-later

"""GUI tests of the mould overlays, commands and panels (G17 slice 3).

Run with ``FreeCAD -t TestSurfaceGui`` (needs the GUI binary). Truth comes from direct ``MoldAnalysis``
and ``MoldTooling`` calls on the shape as it is shown. Public sources: generic mould-design practice for
draft, undercut and parting-line display; the Coin3D API documentation; FreeCAD's task dialog API.
"""

import math
import unittest

import FreeCAD
import FreeCADGui
import Part

import MoldAnalysis as MA
import MoldGui
import SurfaceAnalysisGui as SG
from SurfaceTests.TestMoldTooling import _bore_cup, _holed, _icup, _sideways_cylinder
from SurfaceTests.TestSurfaceAnalysisGui import _child, _colors, _pump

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

    def nested(self, shape, name="Cup"):
        part = self.doc.addObject("App::Part", "Holder")
        part.Placement = FreeCAD.Placement(V(100, 0, 0), FreeCAD.Rotation(Z, 90))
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
