# SPDX-License-Identifier: LGPL-2.1-or-later
"""G05 slice 4a: a suppressed top-level App::Link inside an assembly.

The reference is the same assembly with the touching joint suppressed and the component removed. A suppressed
link must give the same BOM rows, the same interference report and the same solved placements of the others.
"""

import unittest

import FreeCAD as App

import Interference
from AssemblyTests import configuration_corpus as C
from AssemblyTests.TestBom import _plain


def _placements(asm, skip=()):
    return {
        o.Name: o.Placement
        for o in asm.Group
        if o.TypeId == "App::Link" and o.Name not in skip
    }


def _pairs(asm):
    rep = Interference.check(asm)
    return sorted(sorted((p["a"]["path"], p["b"]["path"])) for p in rep["pairs"])


class TestSuppressedLinks(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SuppressedLinksA")
        self.ref = App.newDocument("SuppressedLinksB")

    def tearDown(self):
        App.closeDocument(self.doc.Name)
        App.closeDocument(self.ref.Name)

    def _build(self, doc):
        b = C.rig(doc)
        C.finish(b)
        return b

    def _suppressed_and_reference(self):
        b = self._build(self.doc)
        r = self._build(self.ref)
        b.links["B"].Suppressed = True
        r.doc.getObject("JB").Suppressed = True
        r.asm.removeObject(r.links["B"])
        r.doc.removeObject(r.links["B"].Name)
        for x in (b, r):
            x.doc.recompute()
            x.asm.solve()
            x.doc.recompute()
        return b, r

    def test_bom_equals_built_without(self):
        b, r = self._suppressed_and_reference()
        rows = _plain(b.doc, b.doc.getObject("BOM"))
        self.assertEqual(rows, _plain(r.doc, r.doc.getObject("BOM")))
        # Unsuppress: the component is counted again.
        b.links["B"].Suppressed = False
        full = _plain(b.doc, b.doc.getObject("BOM"))
        self.assertNotEqual(full, rows)

    def test_interference_equals_built_without(self):
        b, r = self._suppressed_and_reference()
        self.assertEqual(_pairs(b.asm), _pairs(r.asm))
        self.assertFalse(any("LB" in p[0] or "LB" in p[1] for p in _pairs(b.asm)))
        b.links["B"].Suppressed = False
        b.doc.recompute()
        self.assertTrue(any("LB" in p[0] or "LB" in p[1] for p in _pairs(b.asm)))

    def test_joint_to_suppressed_component_is_skipped(self):
        b, r = self._suppressed_and_reference()
        jb = b.doc.getObject("JB")
        self.assertFalse(jb.Suppressed)
        got = _placements(b.asm, skip=("LB",))
        want = _placements(r.asm)
        self.assertEqual(sorted(got), sorted(want))
        for name in got:
            self.assertTrue(
                got[name].isSame(want[name], 1e-9), "%s: %s vs %s" % (name, got[name], want[name])
            )

    def test_solved_placements_return_after_unsuppress(self):
        b = self._build(self.doc)
        before = _placements(b.asm)
        b.links["B"].Suppressed = True
        b.doc.recompute()
        b.asm.solve()
        b.links["B"].Suppressed = False
        b.doc.recompute()
        b.asm.solve()
        b.doc.recompute()
        after = _placements(b.asm)
        for name, pl in before.items():
            self.assertTrue(after[name].isSame(pl, 1e-9), name)


class TestSuppressedNestedJoint(unittest.TestCase):
    """R128: a joint whose reference path passes through a suppressed link is skipped like a joint to a suppressed component."""

    def setUp(self):
        self.doc = App.newDocument("SuppressedNestedA")
        self.ref = App.newDocument("SuppressedNestedB")

    def tearDown(self):
        App.closeDocument(self.doc.Name)
        App.closeDocument(self.ref.Name)

    def _scene(self, doc, suppress_link=False, suppress_joint=False):
        """GL grounded; X fixed on GL; Sub holds a link SLk to the sub-assembly Inner (which holds the component SL);
        the joint JS reaches SL through Sub -> SLk -> SL, and Sub starts away from where JS would put it."""
        asm, jg = C.new_assembly(doc)
        s_plate = C.src_box(doc, "PlateSrc", 100, 100, 10)
        s_cube = C.src_box(doc, "CubeSrc", 10, 10, 10)
        gl = asm.newObject("App::Link", "GL")
        gl.LinkedObject = s_plate
        C.ground(jg, gl)
        x = asm.newObject("App::Link", "X")
        x.LinkedObject = s_cube
        x.Placement = App.Placement(App.Vector(60, 60, 10), App.Rotation())
        C.jt(jg, "JX", "Fixed", gl, App.Placement(App.Vector(65, 65, 10), App.Rotation()),
             x, App.Placement(App.Vector(5, 5, 0), App.Rotation()))
        inner = doc.addObject("Assembly::AssemblyObject", "Inner")
        sl = inner.newObject("App::Link", "SL")
        sl.LinkedObject = s_cube
        sub = asm.newObject("Assembly::AssemblyObject", "Sub")
        slk = sub.newObject("App::Link", "SLk")
        slk.LinkedObject = inner
        sub.Placement = App.Placement(App.Vector(30, 20, 10), App.Rotation())
        doc.recompute()
        js = C.jt(jg, "JS", "Fixed", gl, App.Placement(App.Vector(15, 15, 10), App.Rotation()),
                  sub, App.Placement(App.Vector(5, 5, 0), App.Rotation()), sub2="SLk.SL.Face1")
        doc.recompute()
        # Creating a joint solves and so does a recompute, so set the flags first, then put Sub back where this
        # scene starts.
        slk.Suppressed = suppress_link
        js.Suppressed = suppress_joint
        sub.Placement = App.Placement(App.Vector(30, 20, 10), App.Rotation())
        doc.recompute()
        return asm, slk, js

    def _solve(self, doc, asm):
        doc.recompute()
        asm.solve()
        doc.recompute()
        return {o.Name: o.Placement for o in asm.Group if o.Name in ("GL", "X", "Sub")}

    def test_joint_through_suppressed_sub_assembly_link_is_skipped(self):
        asm, slk, _ = self._scene(self.doc, suppress_link=True)
        ref_asm, _, _ = self._scene(self.ref, suppress_joint=True)
        got = self._solve(self.doc, asm)
        want = self._solve(self.ref, ref_asm)
        self.assertEqual(sorted(got), sorted(want))
        for name in got:
            self.assertTrue(
                got[name].isSame(want[name], 1e-9), "%s: %s vs %s" % (name, got[name], want[name])
            )
        self.assertTrue(got["Sub"].isSame(App.Placement(App.Vector(30, 20, 10), App.Rotation()), 1e-9))
        # Unsuppress: the joint is live again and moves Sub, so the scene does exercise the joint.
        slk.Suppressed = False
        moved = self._solve(self.doc, asm)
        self.assertFalse(moved["Sub"].isSame(App.Placement(App.Vector(30, 20, 10), App.Rotation()), 1e-9))
