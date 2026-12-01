# SPDX-License-Identifier: LGPL-2.1-or-later
"""Point witness (R160): crossings, containment, tangency, and the budget, on Part primitives only."""

import unittest

import FreeCAD
import Part

from AgentCore.verify import witness

V = FreeCAD.Vector


def _torus():
    return Part.makeTorus(76.2, 30.1625, V(0, 0, 0), V(0, 0, 1), -180, 180, 90)


def _cyl(r, h, pos, d=V(0, 0, 1)):
    return Part.makeCylinder(r, h, pos, d)


class TestWitness(unittest.TestCase):
    def test_crossing_through_torus_both_orders(self):
        t = _torus()
        c = _cyl(30.1625, 400, V(53.88, 53.88, -200), V(0, 0, 1))
        self.assertTrue(witness.witness(t, c))
        self.assertTrue(witness.witness(c, t))

    def test_contained_solid_needs_both_directions(self):
        outer = Part.makeBox(40, 40, 40)
        inner = Part.makeBox(10, 10, 10, V(15, 15, 15))
        self.assertTrue(witness.witness(outer, inner))
        self.assertTrue(witness.witness(inner, outer))

    def test_shared_face_and_tangent_are_not_hits(self):
        a = Part.makeBox(10, 10, 10)
        self.assertFalse(witness.witness(a, Part.makeBox(10, 10, 10, V(10, 0, 0))))
        self.assertFalse(witness.witness(a, Part.makeBox(10, 10, 10, V(10.001, 0, 0))))

    def test_depth_rule(self):
        a = Part.makeBox(10, 10, 10)
        self.assertFalse(witness.witness(a, Part.makeBox(10, 10, 10, V(10 - 5e-5, 0, 0))))
        self.assertTrue(witness.witness(a, Part.makeBox(10, 10, 10, V(10 - 5e-3, 0, 0))))

    def test_spacing_rule(self):
        self.assertEqual(witness.spacing(Part.makeBox(100, 100, 100)), 2.0)
        thin = Part.makeBox(100, 100, 0.1)
        self.assertEqual(witness.spacing(thin), witness.SPACING_MIN)

    def test_budget_raises(self):
        a = Part.makeBox(100, 100, 100)
        b = Part.makeBox(100, 100, 100, V(100, 0, 0))
        self.assertFalse(witness.witness(a, b))
        b2 = Part.makeBox(100, 100, 100, V(50, 50, 50))
        with self.assertRaises(witness.WitnessBudgetError):
            witness.witness(a, Part.makeBox(100, 100, 100, V(-0.0, 0, 0)).translated(V(0, 0, 0)), budget=0)
        self.assertTrue(witness.witness(a, b2))

    def test_has_toroidal_face(self):
        self.assertTrue(witness.has_toroidal_face(_torus()))
        self.assertFalse(witness.has_toroidal_face(Part.makeBox(1, 1, 1)))

    def test_trim_guard_rod_in_pipe_bore_and_box_in_ring_hole(self):
        pipe = Part.makeCylinder(30, 100).cut(Part.makeCylinder(25, 100))
        rod = Part.makeCylinder(20, 100)
        self.assertFalse(witness.witness(pipe, rod))
        self.assertFalse(witness.witness(rod, pipe))
        ring = Part.makeBox(100, 100, 10).cut(Part.makeBox(40, 40, 10, V(30, 30, 0)))
        plug = Part.makeBox(20, 20, 10, V(40, 40, 0))
        self.assertFalse(witness.witness(ring, plug))
        self.assertFalse(witness.witness(plug, ring))
        self.assertTrue(witness.witness(pipe, Part.makeCylinder(27, 100)))

    def test_budget_constant(self):
        self.assertEqual(witness.BUDGET, 200000)
