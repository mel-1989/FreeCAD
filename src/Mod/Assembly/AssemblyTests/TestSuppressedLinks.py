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
