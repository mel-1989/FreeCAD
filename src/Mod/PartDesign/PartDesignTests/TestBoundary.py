# SPDX-License-Identifier: LGPL-2.1-or-later
"""Tests for the boundary boss, base and cut (cad-fork G15 slice 5a). Truth is by construction from closed forms
(Cavalieri's principle and the prismatoid formula), never from a build: a prism or cylinder A h, a cone frustum
pi h (R^2 + R r + r^2) / 3, a bowed square tower 200 * integral of a(t)^2 dt with a(t) the half-width, and the
section areas at a height."""

import math
import os
import tempfile
import time
import unittest.mock

import FreeCAD
import Part

import PartDesignFeatures as PF
from PartDesignTests.TestFeatureDepth import FeatureCase

V = FreeCAD.Vector
TOL = 0.001
BASE = 36000.0
Z0, Z1, H = 10.0, 60.0, 50.0
LIMIT = 30.0


def bow(a0, c, t):
    """Half-width of a quadratic Bezier with end half-widths ``a0`` and control half-width ``c`` at t."""
    return (1 - t) ** 2 * a0 + 2 * t * (1 - t) * c + t * t * a0


class TestBoundary(FeatureCase):
    # ---- builders
    def slab(self):
        body, _box = self.box("Slab", (60, 60, 10))
        return body

    def sketch(self, body, placement, geometry, name="Sk"):
        sk = body.newObject("Sketcher::SketchObject", name)
        sk.Placement = placement
        for g in geometry:
            sk.addGeometry(g)
        self.doc.recompute()
        return sk

    def square(self, body, side, z, centre=(30.0, 30.0), name="Sq"):
        h = side / 2.0
        c = centre
        pts = [V(c[0] - h, c[1] - h, 0), V(c[0] + h, c[1] - h, 0), V(c[0] + h, c[1] + h, 0), V(c[0] - h, c[1] + h, 0)]
        geo = [Part.LineSegment(pts[i], pts[(i + 1) % 4]) for i in range(4)]
        return self.sketch(body, FreeCAD.Placement(V(0, 0, z), FreeCAD.Rotation()), geo, name)

    def circle(self, body, r, z, name="Ci"):
        geo = [Part.Circle(V(30, 30, 0), V(0, 0, 1), r)]
        return self.sketch(body, FreeCAD.Placement(V(0, 0, z), FreeCAD.Rotation()), geo, name)

    def guide(self, body, angle, points, name="G", centre=(30.0, 30.0)):
        """A guide in the vertical plane through ``centre`` at ``angle`` degrees: ``points`` are (radius, z)
        poles, two for a line, three for a quadratic Bezier."""
        a = math.radians(angle)
        u = V(math.cos(a), math.sin(a), 0)
        ez = V(0, 0, 1)
        rot = FreeCAD.Rotation(u, ez, u.cross(ez), "XYZ")
        pl = FreeCAD.Placement(V(centre[0], centre[1], 0), rot)
        if len(points) == 2:
            geo = [Part.LineSegment(V(points[0][0], points[0][1], 0), V(points[1][0], points[1][1], 0))]
        else:
            bs = Part.BSplineCurve()
            bs.buildFromPolesMultsKnots([V(p[0], p[1], 0) for p in points], [3, 3], [0.0, 1.0], False, 2)
            geo = [bs]
        return self.sketch(body, pl, geo, name)

    def corner_guides(self, body, half0, half1, mid=None, which=(0, 1, 2, 3), z0=Z0, z1=Z1, centre=(30.0, 30.0), reverse=()):
        """Guides on the corners of squares of half-width ``half0`` (at z0) and ``half1`` (at z1); ``mid`` is the
        control half-width of a bow (z in the middle), else straight. The corners sit on the diagonals."""
        out = []
        s = math.sqrt(2.0)
        for k in range(4):
            ang = 45 + 90 * k
            if mid is not None and k in which:
                pts = [(half0 * s, z0), (mid * s, (z0 + z1) / 2.0), (half1 * s, z1)]
            else:
                pts = [(half0 * s, z0), (half1 * s, z1)]
            if k in reverse:
                pts = pts[::-1]
            out.append(self.guide(body, ang, pts, "Gc%d" % k, centre))
        return out

    def circle_guides(self, body, r0, r1, angles=(0, 90, 180, 270)):
        return [self.guide(body, a, [(r0, Z0), (r1, Z1)], "Gr%d" % a) for a in angles]

    # ---- checks
    def good(self, fp):
        self.assertNotIn("Invalid", fp.State, fp.getStatusString())
        self.assertFalse(fp.Shape.isNull())
        self.assertTrue(fp.Shape.isValid())
        self.assertEqual(len(fp.Shape.Solids), 1)

    def added(self, body, fp, volume, base=BASE):
        self.good(fp)
        self.assertAlmostEqual(body.Shape.Volume - base, volume, delta=TOL)
        self.assertEqual(body.Tip, fp)

    def section_area(self, fp, z):
        wires = fp.AddSubShape.slice(V(0, 0, 1), z)
        self.assertEqual(len(wires), 1)
        return Part.Face(wires[0]).Area

    def assert_sections(self, fp, truth, delta=TOL):
        for t in (0.25, 0.5, 0.75):
            self.assertAlmostEqual(self.section_area(fp, Z0 + H * t), truth(t), delta=delta, msg="t=%g" % t)

    def assert_on_boundary(self, fp, profiles, guides):
        """Every guide and every profile edge lies on the tool's boundary within 1e-6."""
        tool = fp.AddSubShape
        shell = tool.Shells[0]
        for sk in list(profiles) + list(guides):
            for e in sk.Shape.Edges:
                for p in e.discretize(Number=25):
                    self.assertLess(shell.distToShape(Part.Vertex(p))[0], 1e-6, sk.Name)

    def refused(self, fp, text):
        self.assertIn("Invalid", fp.State)
        self.assertTrue(fp.Shape.isNull())
        self.assertIn(text, fp.getStatusString())

    def make(self, body, profiles, guides, **kw):
        t = time.time()
        fp = PF.makeBoundary(body, profiles, guides, **kw)
        self.assertLess(time.time() - t, LIMIT)
        return fp

    # ---- B1 to B4: straight
    def test_b1_cylinder(self):
        body = self.slab()
        p = [self.circle(body, 10, Z0), self.circle(body, 10, Z1)]
        g = self.circle_guides(body, 10, 10)
        fp = self.make(body, p, g)
        self.added(body, fp, math.pi * 100 * H)
        self.assertGreater(len(fp.Shape.ElementMap), 0)
        self.assertTrue(fp.AddSubShape.isValid())
        self.assertAlmostEqual(fp.AddSubShape.Volume, math.pi * 100 * H, delta=TOL)
        self.assert_sections(fp, lambda t: math.pi * 100)
        self.assert_on_boundary(fp, p, g)
        self.assertEqual(fp.Proxy.__class__.__name__, "Boundary")
        self.assertEqual(fp.TypeId, "PartDesign::FeatureAdditivePython")
        self.assertTrue(fp.Subtractive is False)

    def test_b2_cone_frustum(self):
        body = self.slab()
        p = [self.circle(body, 10, Z0), self.circle(body, 5, Z1)]
        g = self.circle_guides(body, 10, 5)
        fp = self.make(body, p, g)
        self.added(body, fp, math.pi * H * (100 + 50 + 25) / 3.0)
        self.assert_sections(fp, lambda t: math.pi * (10 - 5 * t) ** 2)
        self.assert_on_boundary(fp, p, g)

    def test_b3_square_prism_corners_and_midpoints(self):
        body = self.slab()
        p = [self.square(body, 20, Z0), self.square(body, 20, Z1)]
        g = self.corner_guides(body, 10, 10)
        fp = self.make(body, p, g)
        self.added(body, fp, 20000.0)
        self.assert_sections(fp, lambda t: 400.0)
        self.assert_on_boundary(fp, p, g)
        # edge midpoints: the guides at 0, 90, 180 and 270 degrees through the middle of each side
        body = self.slab()
        p = [self.square(body, 20, Z0), self.square(body, 20, Z1)]
        g = self.circle_guides(body, 10, 10)
        fp = self.make(body, p, g)
        self.added(body, fp, 20000.0)
        self.assert_on_boundary(fp, p, g)

    def test_b4_square_frustum(self):
        body = self.slab()
        p = [self.square(body, 20, Z0), self.square(body, 10, Z1)]
        g = self.corner_guides(body, 10, 5)
        fp = self.make(body, p, g)
        self.added(body, fp, 50 * (400 + 100 + 200) / 3.0)
        self.assert_sections(fp, lambda t: (20 - 10 * t) ** 2)
        self.assert_on_boundary(fp, p, g)

    # ---- B5 to B7: guided
    def bowed_tower(self, mid=16.0, which=(0, 1, 2, 3)):
        body = self.slab()
        p = [self.square(body, 20, Z0), self.square(body, 20, Z1)]
        g = self.corner_guides(body, 10, 10, mid=mid, which=which)
        return body, p, g, self.make(body, p, g)

    def test_b5_bowed_square_tower(self):
        body, p, g, fp = self.bowed_tower()
        self.added(body, fp, 28960.0)
        self.assert_sections(fp, lambda t: (2 * (10 + 12 * t * (1 - t))) ** 2)
        for t, area in ((0.25, 600.25), (0.5, 676.0), (0.75, 600.25)):
            self.assertAlmostEqual(self.section_area(fp, Z0 + H * t), area, delta=TOL)
        self.assert_on_boundary(fp, p, g)
        # a two-section stock loft of the same squares ignores the guides
        loft = Part.makeLoft([p[0].Shape.Wires[0].copy(), p[1].Shape.Wires[0].copy()], True)
        self.assertAlmostEqual(abs(loft.Volume), 20000.0, delta=TOL)

    def test_b6_one_diagonal_bowed(self):
        body, p, g, fp = self.bowed_tower(which=(0, 2))
        self.added(body, fp, 24000.0)
        self.assert_sections(fp, lambda t: 40 * (10 + 12 * t * (1 - t)), delta=TOL)
        self.assert_on_boundary(fp, p, g)

    def test_b7_inward_bow_with_and_without_middle(self):
        body = self.slab()
        p = [self.square(body, 20, Z0), self.square(body, 12, 35), self.square(body, 20, Z1)]
        g = self.corner_guides(body, 10, 10, mid=2.0)
        fp = self.make(body, p, g)
        self.added(body, fp, 11040.0)
        self.assertAlmostEqual(self.section_area(fp, 35.0), 144.0, delta=TOL)
        self.assertAlmostEqual(self.section_area(fp, Z0 + H * 0.25), 196.0, delta=TOL)
        self.assert_on_boundary(fp, p, g)
        body = self.slab()
        p = [self.square(body, 20, Z0), self.square(body, 20, Z1)]
        g = self.corner_guides(body, 10, 10, mid=2.0)
        fp = self.make(body, p, g)
        self.added(body, fp, 11040.0)
        self.assertAlmostEqual(self.section_area(fp, 35.0), 144.0, delta=TOL)

    # ---- B8, B9: base and cut
    def test_b8_boundary_base(self):
        body = self.doc.addObject("PartDesign::Body", "Bare")
        p = [self.circle(body, 10, 0), self.circle(body, 10, 50)]
        g = [self.guide(body, a, [(10, 0), (10, 50)]) for a in (0, 90, 180, 270)]
        fp = self.make(body, p, g)
        self.good(fp)
        self.assertAlmostEqual(body.Shape.Volume, 15707.963268, delta=TOL)
        body = self.doc.addObject("PartDesign::Body", "Bare2")
        p = [self.square(body, 20, 0), self.square(body, 20, 50)]
        g = self.corner_guides(body, 10, 10, mid=16.0, z0=0, z1=50)
        fp = self.make(body, p, g)
        self.good(fp)
        self.assertAlmostEqual(body.Shape.Volume, 28960.0, delta=TOL)

    def cut_case(self, mid):
        body, _box = self.box("Block", (40, 40, 60))
        c = (20.0, 20.0)
        p = [self.square(body, 10, 5, c), self.square(body, 10, 55, c)]
        g = self.corner_guides(body, 5, 5, mid=mid, z0=5, z1=55, centre=c)
        return body, p, g

    def test_b9_cut(self):
        body, p, g = self.cut_case(None)
        fp = self.make(body, p, g, subtractive=True)
        self.good(fp)
        self.assertEqual(fp.TypeId, "PartDesign::FeatureSubtractivePython")
        self.assertAlmostEqual(body.Shape.Volume, 91000.0, delta=TOL)
        self.assertAlmostEqual(fp.AddSubShape.Volume, 5000.0, delta=TOL)
        body, p, g = self.cut_case(11.0)
        fp = self.make(body, p, g, subtractive=True)
        self.good(fp)
        self.assertAlmostEqual(body.Shape.Volume, 86040.0, delta=TOL)
        self.assertGreater(len(fp.Shape.ElementMap), 0)

    # ---- B10: refusals
    def straight_cylinder(self, body=None):
        body = body or self.slab()
        p = [self.circle(body, 10, Z0), self.circle(body, 10, Z1)]
        g = self.circle_guides(body, 10, 10)
        return body, p, g

    def test_b10_counts_and_wires(self):
        body, p, g = self.straight_cylinder()
        self.refused(self.make(body, p[:1], g), "at least two profiles")
        body, p, g = self.straight_cylinder()
        self.refused(self.make(body, p, g[:1]), "at least two guides")
        body, p, g = self.straight_cylinder()
        open_sk = self.sketch(body, FreeCAD.Placement(V(0, 0, Z1), FreeCAD.Rotation()), [Part.LineSegment(V(20, 30, 0), V(40, 30, 0)), Part.LineSegment(V(40, 30, 0), V(40, 40, 0))], "Open")
        self.refused(self.make(body, [p[0], open_sk], g), "each profile must be one closed planar wire")
        body, p, g = self.straight_cylinder()
        two = self.sketch(body, FreeCAD.Placement(V(0, 0, Z1), FreeCAD.Rotation()), [Part.Circle(V(30, 30, 0), V(0, 0, 1), 10), Part.Circle(V(30, 30, 0), V(0, 0, 1), 5)], "Two")
        self.refused(self.make(body, [p[0], two], g), "each profile must be one closed planar wire")

    def test_b10_guides(self):
        body, p, g = self.straight_cylinder()
        long_g = self.guide(body, 0, [(10, Z0), (10, Z1 + 5)], "Long")
        self.refused(self.make(body, p, [long_g] + g[1:]), "each guide must run from the first profile to the last")
        body, p, g = self.straight_cylinder()
        short_g = self.guide(body, 0, [(10, Z0), (10, Z1 - 5)], "Short")
        self.refused(self.make(body, p, [short_g] + g[1:]), "each guide must run from the first profile to the last")
        body, p, g = self.straight_cylinder()
        far = self.guide(body, 0, [(12, Z0), (10, Z1)], "Far")
        self.refused(self.make(body, p, [far] + g[1:]), "each guide must run from the first profile to the last")
        body, p, g = self.straight_cylinder()
        two = self.sketch(body, FreeCAD.Placement(), [Part.LineSegment(V(0, 0, 0), V(1, 0, 0)), Part.LineSegment(V(1, 0, 0), V(2, 1, 0))], "Chain")
        fp = self.make(body, p, [(two, ["Edge1"]), (two, ["Edge2"])])
        self.refused(fp, "each guide must run from the first profile to the last")

    def test_b10_order_and_network(self):
        body = self.slab()
        p = [self.square(body, 20, Z0), self.square(body, 12, 35), self.square(body, 20, Z1)]
        g = self.corner_guides(body, 10, 10, mid=2.0)
        # bottom, top, middle: the last profile is not where the guides end
        self.refused(self.make(body, [p[0], p[2], p[1]], g), "each guide must run from the first profile to the last")
        # a middle profile the guides do not reach
        body = self.slab()
        p = [self.square(body, 20, Z0), self.square(body, 30, 35), self.square(body, 20, Z1)]
        g = self.corner_guides(body, 10, 10)
        self.refused(self.make(body, p, g), "each guide must cross every profile in order")
        # two middle profiles listed against the order of the guides
        body = self.slab()
        p = [self.square(body, 20, Z0), self.square(body, 20, 25), self.square(body, 20, 45), self.square(body, 20, Z1)]
        g = self.corner_guides(body, 10, 10)
        self.refused(self.make(body, [p[0], p[2], p[1], p[3]], g), "each guide must cross every profile in order")
        # the same guide twice
        body = self.slab()
        p = [self.square(body, 20, Z0), self.square(body, 20, Z1)]
        g = self.corner_guides(body, 10, 10)
        self.refused(self.make(body, p, [g[0], g[0], g[2], g[3]]), "do not form a network")

    def test_b10_crossing_guides(self):
        body = self.slab()
        p = [self.square(body, 20, Z0), self.square(body, 20, Z1)]
        s = math.sqrt(2.0)
        g = [self.guide(body, 45 + 90 * k, [(10 * s, Z0), (-10 * s, Z1)], "X%d" % k) for k in range(4)]
        fp = self.make(body, p, g)
        self.assertIn("Invalid", fp.State)
        self.assertTrue(fp.Shape.isNull())
        self.assertIn("the boundary", fp.getStatusString())

    def test_b10_body_guards(self):
        body = self.slab()
        p = [self.circle(body, 10, 30), self.circle(body, 10, 80)]
        g = [self.guide(body, a, [(10, 30), (10, 80)]) for a in (0, 90, 180, 270)]
        self.refused(self.make(body, p, g), "the boundary is not connected to the body")
        body, p, g = self.straight_cylinder()
        # a void inside the slab touches nothing of it: z from 2 to 8 lies inside the box, so the cut removes volume; make one that misses
        miss_p = [self.circle(body, 10, 20), self.circle(body, 10, 70)]
        miss_g = [self.guide(body, a, [(10, 20), (10, 70)]) for a in (0, 90, 180, 270)]
        self.refused(self.make(body, miss_p, miss_g, subtractive=True), "the boundary does not touch the body")
        body = self.doc.addObject("PartDesign::Body", "NoBase")
        p = [self.circle(body, 10, 0), self.circle(body, 10, 50)]
        g = [self.guide(body, a, [(10, 0), (10, 50)]) for a in (0, 90, 180, 270)]
        self.refused(self.make(body, p, g, subtractive=True), "a boundary cut needs a base solid")

    def test_b10_surface_missing(self):
        body, p, g = self.straight_cylinder()
        with unittest.mock.patch.object(PF, "_load_surface", side_effect=ImportError("no")):
            fp = self.make(body, p, g)
        self.refused(fp, "the Surface module is not available")

    def test_b10_no_negative_volume(self):
        body, p, g = self.straight_cylinder()
        long_g = self.guide(body, 0, [(10, Z0), (10, Z1 + 5)], "Long")
        fp = self.make(body, p, [long_g] + g[1:])
        self.refused(fp, "each guide")
        for solid in body.Shape.Solids:
            self.assertGreater(solid.Volume, 0)
        self.assertAlmostEqual(body.Shape.Volume, BASE, delta=TOL)

    # ---- B11: honest limit
    def test_b11_two_and_three_guides_geometry(self):
        for angles in ((0, 180), (0, 120, 240)):
            body = self.slab()
            p = [self.circle(body, 10, Z0), self.circle(body, 10, Z1)]
            g = self.circle_guides(body, 10, 10, angles)
            fp = self.make(body, p, g)
            self.good(fp)
            n = 0
            for f in fp.AddSubShape.Faces:
                if type(f.Surface).__name__ == "Plane":
                    continue
                for u in range(15):
                    for v in range(15):
                        u0, u1, v0, v1 = f.ParameterRange
                        pt = f.valueAt(u0 + (u1 - u0) * (u + 0.5) / 15.0, v0 + (v1 - v0) * (v + 0.5) / 15.0)
                        self.assertAlmostEqual(math.hypot(pt.x - 30, pt.y - 30), 10.0, delta=1e-6)
                        n += 1
            self.assertGreaterEqual(n, 200)

    # ---- edits
    def test_edits_follow(self):
        body, p, g, fp = self.bowed_tower()
        self.added(body, fp, 28960.0)
        s = math.sqrt(2.0)
        for gs in g:
            gs.delGeometry(0)
            bs = Part.BSplineCurve()
            bs.buildFromPolesMultsKnots([V(10 * s, Z0, 0), V(22 * s, 35, 0), V(10 * s, Z1, 0)], [3, 3], [0.0, 1.0], False, 2)
            gs.addGeometry(bs)
        self.doc.recompute()
        self.added(body, fp, 39840.0)
        for gs in g:
            gs.delGeometry(0)
            bs = Part.BSplineCurve()
            bs.buildFromPolesMultsKnots([V(10 * s, Z0, 0), V(16 * s, 35, 0), V(10 * s, Z1, 0)], [3, 3], [0.0, 1.0], False, 2)
            gs.addGeometry(bs)
        self.doc.recompute()
        self.added(body, fp, 28960.0)

    def test_edit_top_square(self):
        body = self.slab()
        p = [self.square(body, 20, Z0), self.square(body, 10, Z1)]
        g = self.corner_guides(body, 10, 5)
        fp = self.make(body, p, g)
        self.added(body, fp, 11666.666667)
        top = self.square(body, 16, Z1, name="Top16")
        fp.Profiles = [p[0], top]
        s = math.sqrt(2.0)
        for gs in g:
            gs.moveGeometry(0, 2, V(8 * s, Z1, 0))
        self.doc.recompute()
        self.added(body, fp, 50 * (400 + 256 + 320) / 3.0)

    def test_deleted_guide_refuses_and_undo_restores(self):
        body = self.slab()
        p = [self.square(body, 20, Z0), self.square(body, 20, Z1)]
        g = self.corner_guides(body, 10, 10)
        fp = self.make(body, p, g)
        self.added(body, fp, 20000.0)
        self.doc.UndoMode = 1
        self.doc.openTransaction("delete guides")
        for gs in g[:3]:
            self.doc.removeObject(gs.Name)
        self.doc.commitTransaction()
        self.doc.recompute()
        self.assertIn("Invalid", fp.State)
        self.assertTrue(fp.Shape.isNull())
        self.assertTrue("at least two guides" in fp.getStatusString() or "each guide must run" in fp.getStatusString(), fp.getStatusString())
        self.doc.undo()
        self.doc.recompute()
        self.added(body, fp, 20000.0)

    # ---- placement
    def test_placement_carries_through(self):
        pl = FreeCAD.Placement(V(5, -7, 3), FreeCAD.Rotation(V(1, 2, 3), 37))
        for bowed in (False, True):
            if bowed:
                ref_body, _p, _g, ref = self.bowed_tower()
            else:
                ref_body, p, g = self.straight_cylinder()
                ref = self.make(ref_body, p, g)
            ref_vol = ref_body.Shape.Volume
            ref_shape = ref_body.Shape.copy()
            body = self.slab()
            if bowed:
                p = [self.square(body, 20, Z0), self.square(body, 20, Z1)]
                g = self.corner_guides(body, 10, 10, mid=16.0)
            else:
                _b, p, g = self.straight_cylinder(body)
            fp = self.make(body, p, g)
            body.Placement = pl
            self.doc.recompute()
            self.good(fp)
            self.assertAlmostEqual(body.Shape.Volume, ref_vol, delta=1e-9 * ref_vol)
            ref_shape.Placement = pl.multiply(ref_shape.Placement)
            a, b = body.Shape.BoundBox, ref_shape.BoundBox
            for attr in ("XMin", "XMax", "YMin", "YMax", "ZMin", "ZMax"):
                self.assertAlmostEqual(getattr(a, attr), getattr(b, attr), delta=1e-6)
            self.assertLess((body.Shape.Solids[0].CenterOfMass - ref_shape.Solids[0].CenterOfMass).Length, 1e-6)

    # ---- persistence
    def test_save_reopen_recompute(self):
        body, p, g, fp = self.bowed_tower()
        self.added(body, fp, 28960.0)
        cut_body, cp, cg = self.cut_case(11.0)
        cut = self.make(cut_body, cp, cg, subtractive=True)
        self.good(cut)
        names = (fp.Name, cut.Name, body.Name, cut_body.Name, [x.Name for x in g])
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "boundary.FCStd")
            self.doc.saveAs(path)
            FreeCAD.closeDocument(self.doc.Name)
            doc = FreeCAD.openDocument(path)
            self.doc = doc
            for o in doc.Objects:
                o.touch()
            doc.recompute()
            f1 = doc.getObject(names[0])
            f2 = doc.getObject(names[1])
            for f in (f1, f2):
                self.assertEqual(f.Proxy.__class__.__name__, "Boundary")
                self.assertNotIn("Invalid", f.State)
            self.assertAlmostEqual(doc.getObject(names[2]).Shape.Volume - BASE, 28960.0, delta=TOL)
            self.assertAlmostEqual(doc.getObject(names[3]).Shape.Volume, 86040.0, delta=TOL)
            self.assertTrue(f2.Subtractive)
            # a bow edit after reopening still recomputes
            s = math.sqrt(2.0)
            for gs in [doc.getObject(x) for x in names[4]]:
                gs.delGeometry(0)
                bs = Part.BSplineCurve()
                bs.buildFromPolesMultsKnots([V(10 * s, Z0, 0), V(22 * s, 35, 0), V(10 * s, Z1, 0)], [3, 3], [0.0, 1.0], False, 2)
                gs.addGeometry(bs)
            doc.recompute()
            self.assertAlmostEqual(doc.getObject(names[2]).Shape.Volume - BASE, 39840.0, delta=TOL)

    # ---- timing and misc
    def test_recompute_is_fast(self):
        body, p, g, fp = self.bowed_tower()
        t = time.time()
        fp.touch()
        self.doc.recompute()
        self.assertLess(time.time() - t, LIMIT)
        self.good(fp)

    def test_many_guides_on_a_circle(self):
        body = self.slab()
        p = [self.circle(body, 10, Z0), self.circle(body, 10, Z1)]
        g = self.circle_guides(body, 10, 10, tuple(range(0, 360, 30)))
        fp = self.make(body, p, g)
        self.added(body, fp, math.pi * 100 * H)

    def test_guide_given_as_edge_reference_and_either_direction(self):
        body = self.slab()
        p = [self.square(body, 20, Z0), self.square(body, 20, Z1)]
        g = self.corner_guides(body, 10, 10)
        rev = []
        for k, gs in enumerate(g):
            if k % 2:
                gs.delGeometry(0)
                # reversed: runs from the top to the bottom, in sketch coordinates
                gs.addGeometry(Part.LineSegment(V(math.sqrt(2) * 10, Z1, 0), V(math.sqrt(2) * 10, Z0, 0)))
            rev.append((gs, "Edge1"))
        self.doc.recompute()
        fp = self.make(body, p, rev)
        self.added(body, fp, 20000.0)
        self.assertEqual([tuple(x[1]) for x in fp.Guides], [("Edge1",)] * 4)

    def test_r1_reversed_and_permuted_guides(self):
        for profiles in (3, 2):
            body = self.slab()
            if profiles == 3:
                p = [self.square(body, 20, Z0), self.square(body, 12, 35), self.square(body, 20, Z1)]
            else:
                p = [self.square(body, 20, Z0), self.square(body, 20, Z1)]
            g = self.corner_guides(body, 10, 10, mid=2.0, reverse=(0, 2))
            fp = self.make(body, p, [(g[k], "Edge1") for k in (3, 1, 0, 2)])
            self.added(body, fp, 11040.0)
            self.assertAlmostEqual(self.section_area(fp, 35.0), 144.0, delta=TOL)
            self.assertAlmostEqual(self.section_area(fp, Z0 + H * 0.25), 196.0, delta=TOL)
            self.assert_on_boundary(fp, p, g)
        body = self.slab()
        p = [self.circle(body, 10, Z0), self.circle(body, 10, Z1)]
        g = self.circle_guides(body, 10, 10)
        g[1].delGeometry(0)
        g[1].addGeometry(Part.LineSegment(V(10, Z1, 0), V(10, Z0, 0)))
        self.doc.recompute()
        fp = self.make(body, p, [g[2], g[0], g[3], g[1]])
        self.added(body, fp, math.pi * 100 * H)
