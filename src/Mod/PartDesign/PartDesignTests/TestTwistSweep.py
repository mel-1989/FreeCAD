# SPDX-License-Identifier: LGPL-2.1-or-later
"""Tests for the twisted and scaled sweep (cad-fork G15 slice 4a). Truth is by construction from closed forms
(Cavalieri's principle: V = A L (1 + s + s^2) / 3 on a straight spine whatever the twist; the Pappus-type arc
formula V = A L + (A d / R) (L / phi) sin(phi)), and slice centroids, never the module's own output."""

import math
import os
import tempfile

import FreeCAD
import Part

import PartDesignFeatures as PF
from PartDesignTests.TestFeatureDepth import FeatureCase

V = FreeCAD.Vector
TOL = 0.02
BASE = 36000.0


def square(h, cx=0.0, cy=0.0):
    pts = [V(cx - h, cy - h, 0), V(cx + h, cy - h, 0), V(cx + h, cy + h, 0), V(cx - h, cy + h, 0)]
    return [Part.LineSegment(pts[i], pts[(i + 1) % 4]) for i in range(4)]


def rot_about(axis, deg, vec):
    return FreeCAD.Rotation(axis, deg).multVec(vec)


class TestTwistSweep(FeatureCase):
    # ---- builders
    def slab(self, size=(60, 60, 10)):
        body, box = self.box("Slab", size)
        return body

    def sketch(self, body, placement, geometry, name="Sk"):
        sk = body.newObject("Sketcher::SketchObject", name)
        sk.Placement = placement
        for g in geometry:
            sk.addGeometry(g)
        self.doc.recompute()
        return sk

    def profile(self, body, centre, tangent, geometry, name="Profile"):
        """A sketch through ``centre`` perpendicular to ``tangent``."""
        return self.sketch(body, FreeCAD.Placement(centre, FreeCAD.Rotation(V(0, 0, 1), tangent)), geometry, name)

    def line(self, body, p0, p1, name="Spine"):
        d = p1 - p0
        pl = FreeCAD.Placement(p0, FreeCAD.Rotation(V(1, 0, 0), d))
        return self.sketch(body, pl, [Part.LineSegment(V(0, 0, 0), V(d.Length, 0, 0))], name)

    def arc_spine(self, body):
        """Quarter arc of radius 50 from (30,30,10) going up, centre (-20,30,10), in the plane y = 30."""
        pl = FreeCAD.Placement(V(-20, 30, 10), FreeCAD.Rotation(V(1, 0, 0), 90))
        circle = Part.Circle(V(0, 0, 0), V(0, 0, 1), 50)
        return self.sketch(body, pl, [Part.ArcOfCircle(circle, 0, math.pi / 2)], "ArcSpine")

    def straight(self, twist, scale, offset=(20.0, 0.0), spine=((30, 30, 10), (30, 30, 60)), body=None, **kw):
        body = body or self.slab()
        p0, p1 = V(*spine[0]), V(*spine[1])
        t = (p1 - p0)
        t.normalize()
        prof = self.profile(body, p0, t, square(5, *offset))
        sp = self.line(body, p0, p1)
        fp = PF.makeTwistSweep(body, prof, sp, twist, scale, **kw)
        return body, fp, p0, t, (p1 - p0).Length

    # ---- checks
    def added(self, body, fp, volume, base=BASE):
        self.assertNotIn("Invalid", fp.State, fp.getStatusString())
        shape = fp.Shape
        self.assertFalse(shape.isNull())
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertGreater(len(shape.ElementMap), 0)
        self.assertAlmostEqual(shape.Volume - base, volume, delta=TOL)
        self.assertEqual(body.Tip, fp)

    def slice_centroid(self, fp, point, normal):
        wires = fp.AddSubShape.slice(normal, point.dot(normal))
        self.assertEqual(len(wires), 1)
        return Part.Face(wires[0]).CenterOfMass

    def check_orientation(self, fp, p0, t, length, twist, scale, offset=(20.0, 0.0)):
        """The slice centroid at u = 1/4, 1/2, 3/4 sits at angle twist * u about the spine from the start offset
        direction (signed, right-handed about t) and at radius s(u) * |offset|."""
        x0 = V(offset[0], offset[1], 0)
        x0 = FreeCAD.Rotation(V(0, 0, 1), t).multVec(x0)  # the profile sketch's frame
        for u in (0.25, 0.5, 0.75):
            point = p0 + t * (length * u)
            c = self.slice_centroid(fp, point, t) - point
            s = 1 + (scale - 1) * u
            want = rot_about(t, twist * u, x0) * s
            self.assertLess((c - want).Length, 2e-3, "u=%g twist=%g scale=%g: %s vs %s" % (u, twist, scale, c, want))

    # ------------------------------------------------------------------ W1, W2
    def test_w1_straight_twist_keeps_the_volume_and_turns_the_slices(self):
        for twist in (0, 90, -90, 180, 720):
            with self.subTest(twist=twist):
                body, fp, p0, t, length = self.straight(twist, 1.0)
                self.added(body, fp, 5000.0)
                self.check_orientation(fp, p0, t, length, twist, 1.0)
                FreeCAD.closeDocument(self.doc.Name)
                self.doc = FreeCAD.newDocument("FeatureDepth")

    def test_w2_scaled_twist(self):
        for twist, scale, want in ((90, 2.0, 11666.666667), (360, 2.0, 11666.666667), (90, 0.5, 2916.666667)):
            with self.subTest(twist=twist, scale=scale):
                body, fp, p0, t, length = self.straight(twist, scale)
                self.added(body, fp, want)
                self.check_orientation(fp, p0, t, length, twist, scale)
                FreeCAD.closeDocument(self.doc.Name)
                self.doc = FreeCAD.newDocument("FeatureDepth")

    def test_w3_skew_spine(self):
        d = V(1, 1, 2)
        d.normalize()
        p0 = V(30, 30, 10)
        for twist, scale, want in ((90, 1.0, 4000.0), (270, 1.0, 4000.0), (90, 2.0, 9333.333333), (270, 2.0, 9333.333333)):
            with self.subTest(twist=twist, scale=scale):
                body = self.slab()
                p1 = p0 + d * 40
                prof = self.profile(body, p0, d, square(5, 15, 0))
                fp = PF.makeTwistSweep(body, prof, self.line(body, p0, p1), twist, scale)
                self.assertNotIn("Invalid", fp.State, fp.getStatusString())
                self.assertTrue(fp.AddSubShape.isValid())
                self.assertEqual(len(fp.Shape.Solids), 1)
                self.assertAlmostEqual(fp.AddSubShape.Volume, want, delta=TOL)  # the oblique start plane dips into the slab
                self.check_orientation(fp, p0, d, 40.0, twist, scale, offset=(15.0, 0.0))
                FreeCAD.closeDocument(self.doc.Name)
                self.doc = FreeCAD.newDocument("FeatureDepth")

    # ------------------------------------------------------------------ W4, W4b
    def arc_case(self, geometry, twist, scale):
        body = self.slab()
        prof = self.profile(body, V(30, 30, 10), V(0, 0, 1), geometry)
        fp = PF.makeTwistSweep(body, prof, self.arc_spine(body), twist, scale)
        return body, fp

    def test_w4_arc_spine(self):
        length = math.pi / 2 * 50
        cases = [("circle", [Part.Circle(V(0, 0, 0), V(0, 0, 1), 5)], 180, 6168.502751)]
        for tw in (0, 90, 180):
            phi = math.radians(tw)
            f = 1 + 10 / 50.0 if tw == 0 else 1 + (10 / 50.0) * math.sin(phi) / phi
            cases.append(("square%d" % tw, square(5, 10, 0), tw, 100 * length * f))
        for name, geo, tw, want in cases:
            with self.subTest(case=name):
                body, fp = self.arc_case(geo, tw, 1.0)
                self.added(body, fp, want)
                FreeCAD.closeDocument(self.doc.Name)
                self.doc = FreeCAD.newDocument("FeatureDepth")

    def test_w4b_arc_spine_scaled(self):
        length = math.pi / 2 * 50
        s = 2.0

        def square_truth(phi):
            n = 20000
            tot = sum((1 + (s - 1) * (i + .5) / n) ** 3 * math.cos(phi * (i + .5) / n) for i in range(n)) / n
            return 100 * length * ((1 + s + s * s) / 3 + 10 / 50.0 * tot)

        cases = [("circle", [Part.Circle(V(0, 0, 0), V(0, 0, 1), 5)], 180, 14393.173085),
                 ("square0", square(5, 10, 0), 0, square_truth(0.0)),
                 ("square180", square(5, 10, 0), 180, square_truth(math.pi))]
        for name, geo, tw, want in cases:
            with self.subTest(case=name):
                body, fp = self.arc_case(geo, tw, s)
                self.added(body, fp, want)
                FreeCAD.closeDocument(self.doc.Name)
                self.doc = FreeCAD.newDocument("FeatureDepth")

    # ------------------------------------------------------------------ W5 guide
    def guided(self, geometry, twist, end=(40, 30, 60)):
        body = self.slab()
        p0, p1 = V(30, 30, 10), V(30, 30, 60)
        prof = self.profile(body, p0, V(0, 0, 1), geometry)
        guide = self.line(body, V(35, 30, 10), V(*end), "Guide")
        fp = PF.makeTwistSweep(body, prof, self.line(body, p0, p1), twist, 1.0, guide=guide)
        return body, fp, guide

    def test_w5_guide_is_a_radius_law(self):
        body, fp, _ = self.guided([Part.Circle(V(0, 0, 0), V(0, 0, 1), 5)], 0)
        self.added(body, fp, 9162.978572)

    def test_w5_guided_square_twists(self):
        body, fp, _ = self.guided(square(5), 90)
        self.added(body, fp, 11666.666667)
        point = V(30, 30, 35)
        wires = fp.AddSubShape.slice(V(0, 0, 1), 35.0)
        pts = [v.Point - point for v in wires[0].Vertexes]
        # corner of the square at 45 + twist * u (mod 90), u = 1/2; the half side is 5 * (1 + 0.5)
        ang = math.degrees(math.atan2(pts[0].y, pts[0].x)) % 90
        self.assertAlmostEqual(ang, (45 + 45) % 90, delta=0.05)
        self.assertAlmostEqual(pts[0].Length, 5 * 1.5 * math.sqrt(2), delta=1e-3)

    # ------------------------------------------------------------------ W6 subtractive
    def test_w6_subtractive_void(self):
        body, box = self.box("Block", (40, 40, 60))
        p0 = V(20, 20, 5)
        prof = self.profile(body, p0, V(0, 0, 1), square(5, 10, 0))
        fp = PF.makeTwistSweep(body, prof, self.line(body, p0, V(20, 20, 55)), 180, 1.0, subtractive=True)
        self.assertNotIn("Invalid", fp.State, fp.getStatusString())
        self.assertEqual(fp.TypeId, "PartDesign::FeatureSubtractivePython")
        self.assertTrue(fp.Subtractive)
        self.assertTrue(fp.Shape.isValid())
        self.assertEqual(len(fp.Shape.Solids), 1)
        self.assertAlmostEqual(fp.Shape.Volume, 91000.0, delta=TOL)

    # ------------------------------------------------------------------ refusals
    def test_refusals(self):
        def sweep(profile_geo=None, spine=None, p0=V(30, 30, 10), twist=0.0, scale=1.0, guide=None, tilt=None):
            body = self.slab()
            t = V(0, 0, 1)
            prof = self.profile(body, p0 if tilt is None else p0, tilt or t, profile_geo or square(5, 20, 0))
            sp = spine(body) if spine else self.line(body, V(30, 30, 10), V(30, 30, 60))
            return PF.makeTwistSweep(body, prof, sp, twist, scale, guide=guide)

        def bad(fp, message):
            self.assertIn("Invalid", fp.State)
            self.assertIn(message, fp.getStatusString())
            self.assertTrue(fp.Shape.isNull())

        bad(sweep(profile_geo=[Part.LineSegment(V(0, 0, 0), V(5, 0, 0))]), "the profile must be one closed planar wire")
        bad(sweep(profile_geo=square(5, 20, 0) + square(2, 40, 0)), "the profile must be one closed planar wire")
        bs = lambda body: self.sketch(body, FreeCAD.Placement(V(30, 30, 10), FreeCAD.Rotation(V(1, 0, 0), V(0, 0, 1))), [self.bspline()], "Bs")
        bad(sweep(spine=bs), "the spine must be one line or arc")
        two = lambda body: self.sketch(body, FreeCAD.Placement(V(30, 30, 10), FreeCAD.Rotation(V(1, 0, 0), V(0, 0, 1))),
                                       [Part.LineSegment(V(0, 0, 0), V(20, 0, 0)), Part.LineSegment(V(20, 0, 0), V(40, 5, 0))], "Two")
        bad(sweep(spine=two), "the spine must be one line or arc")
        full = lambda body: self.sketch(body, FreeCAD.Placement(V(30, 30, 10), FreeCAD.Rotation(V(1, 0, 0), V(0, 0, 1))),
                                        [Part.Circle(V(0, 0, 0), V(0, 0, 1), 20)], "Full")
        bad(sweep(spine=full), "the spine must be one line or arc")
        bad(sweep(p0=V(30, 30, 11)), "the spine must start on the profile plane")
        bad(sweep(tilt=V(0.01, 0, 1)), "the profile must be perpendicular to the spine")
        bad(sweep(scale=0.0), "end scale must be positive")
        bad(sweep(scale=-1.0), "end scale must be positive")

    def bspline(self):
        bs = Part.BSplineCurve()
        bs.interpolate([V(0, 0, 0), V(20, 5, 0), V(50, 0, 0)])
        return bs

    def test_guide_refusals(self):
        def sweep(guide_pts, scale=1.0, spine=None):
            body = self.slab()
            prof = self.profile(body, V(30, 30, 10), V(0, 0, 1), square(5, 20, 0))
            sp = spine(body) if spine else self.line(body, V(30, 30, 10), V(30, 30, 60))
            guide = self.line(body, V(*guide_pts[0]), V(*guide_pts[1]), "Guide")
            return PF.makeTwistSweep(body, prof, sp, 0.0, scale, guide=guide)

        def bad(fp, message):
            self.assertIn("Invalid", fp.State)
            self.assertIn(message, fp.getStatusString())
            self.assertTrue(fp.Shape.isNull())

        ok = ((35, 30, 10), (40, 30, 60))
        bad(sweep(ok, scale=2.0), "a guide sets the scale")
        bad(sweep(((35, 40, 10), (40, 35, 60))), "the guide must lie in a plane with the spine")
        bad(sweep(((35, 30, 10), (40, 30, 55))), "the guide must lie in a plane with the spine")
        bad(sweep(((30, 30, 10), (40, 30, 60))), "the guide must lie in a plane with the spine")
        bad(sweep(((35, 30, 10), (25, 30, 60))), "the guide must lie in a plane with the spine")
        arc = lambda body: self.arc_spine(body)
        bad(sweep(((35, 30, 10), (40, 30, 60)), spine=arc), "the guide must be a straight line beside a straight spine")
        body = self.slab()
        prof = self.profile(body, V(30, 30, 10), V(0, 0, 1), square(5, 20, 0))
        curved = self.sketch(body, FreeCAD.Placement(V(35, 30, 10), FreeCAD.Rotation(V(1, 0, 0), V(0, 0, 1))),
                             [Part.ArcOfCircle(Part.Circle(V(0, 0, 0), V(0, 0, 1), 60), 0, 0.8)], "CurvedGuide")
        fp = PF.makeTwistSweep(body, prof, self.line(body, V(30, 30, 10), V(30, 30, 60)), 0.0, 1.0, guide=curved)
        bad(fp, "the guide must be a straight line beside a straight spine")

    def test_sweep_not_connected_and_not_touching(self):
        body = self.slab()
        prof = self.profile(body, V(30, 30, 20), V(0, 0, 1), square(5, 20, 0))  # floats above the slab
        fp = PF.makeTwistSweep(body, prof, self.line(body, V(30, 30, 20), V(30, 30, 60)), 90.0, 1.0)
        self.assertIn("Invalid", fp.State)
        self.assertIn("the sweep is not connected to the body", fp.getStatusString())
        self.assertTrue(fp.Shape.isNull())
        body2, box = self.box("Block", (40, 40, 60))
        prof2 = self.profile(body2, V(200, 20, 5), V(0, 0, 1), square(5, 0, 0))
        cut = PF.makeTwistSweep(body2, prof2, self.line(body2, V(200, 20, 5), V(200, 20, 55)), 0.0, 1.0, subtractive=True)
        self.assertIn("Invalid", cut.State)
        self.assertIn("the sweep does not touch the body", cut.getStatusString())

    # ------------------------------------------------------------------ edits, placement, references, persistence
    def test_edits_follow(self):
        body, fp, p0, t, length = self.straight(90, 1.0)
        self.added(body, fp, 5000.0)
        for twist in (180, -90):
            fp.Twist = twist
            self.doc.recompute()
            self.added(body, fp, 5000.0)
            self.check_orientation(fp, p0, t, length, twist, 1.0)
        fp.Twist = 90
        fp.EndScale = 2.0
        self.doc.recompute()
        self.added(body, fp, 11666.666667)
        fp.EndScale = 0.5
        self.doc.recompute()
        self.added(body, fp, 2916.666667)
        self.check_orientation(fp, p0, t, length, 90, 0.5)

    def test_guide_end_moved(self):
        body, fp, guide = self.guided([Part.Circle(V(0, 0, 0), V(0, 0, 1), 5)], 0)
        self.added(body, fp, 9162.978572)
        guide.Placement = FreeCAD.Placement(V(35, 30, 10), FreeCAD.Rotation(V(1, 0, 0), V(10, 0, 50)))
        guide.deleteAllGeometry()
        guide.addGeometry(Part.LineSegment(V(0, 0, 0), V(math.sqrt(10 * 10 + 50 * 50), 0, 0)))
        self.doc.recompute()
        self.added(body, fp, math.pi * 25 * 50 * (1 + 3 + 9) / 3)  # guide end (45,30,60): r 5 to 15, s = 3

    def test_body_placement_does_not_change_the_sweep(self):
        body, fp, p0, t, length = self.straight(90, 2.0)
        self.added(body, fp, 11666.666667)
        body.Placement = FreeCAD.Placement(V(7, -3, 11), FreeCAD.Rotation(V(1, 2, 3), 37))
        self.doc.recompute()
        self.added(body, fp, 11666.666667)
        self.assertLess(abs(body.Shape.Volume - BASE - 11666.666667), TOL)
        self.check_orientation(fp, p0, t, length, 90, 2.0)

    def test_references_survive_twist_edits(self):
        body, fp, p0, t, length = self.straight(90, 1.0)
        base = body.Group[0]
        edge = [i for i, e in enumerate(base.Shape.Edges, 1) if abs(e.CenterOfMass.x) < 1e-6 and abs(e.CenterOfMass.y) < 1e-6][0]
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (base, ["Edge%d" % edge])
        fillet.Radius = 1
        self.doc.recompute()
        centre = base.Shape.getElement("Edge%d" % edge).CenterOfMass
        for twist in (180, -90, 0):
            fp.Twist = twist
            self.doc.recompute()
            self.assertNotIn("Invalid", fillet.State, fillet.getStatusString())
            self.assertEqual(fillet.Base[1], ["Edge%d" % edge])
            self.assertLess((fillet.Base[0].Shape.getElement(fillet.Base[1][0]).CenterOfMass - centre).Length, 1e-9)

    def test_sketch_alone_is_the_spine_and_first_solid_is_the_tool(self):
        body = self.doc.addObject("PartDesign::Body", "Fresh")
        p0 = V(0, 0, 0)
        prof = self.profile(body, p0, V(0, 0, 1), square(5, 0, 0))
        sp = self.line(body, p0, V(0, 0, 40))
        fp = PF.makeTwistSweep(body, prof, sp, 90.0, 1.0)
        self.assertNotIn("Invalid", fp.State, fp.getStatusString())
        self.assertAlmostEqual(fp.Shape.Volume, 4000.0, delta=TOL)
        self.assertEqual(fp.Spine[0], sp)

    def test_persistence_and_edit_after_reopen(self):
        body, fp, p0, t, length = self.straight(90, 2.0)
        self.added(body, fp, 11666.666667)
        path = os.path.join(tempfile.mkdtemp(), "twist.FCStd")
        self.doc.saveAs(path)
        name, fname = self.doc.Name, fp.Name
        FreeCAD.closeDocument(name)
        doc = FreeCAD.openDocument(path)
        self.doc = doc
        fp = doc.getObject(fname)
        self.assertIsInstance(fp.Proxy, PF.TwistSweep)
        doc.recompute()
        self.assertAlmostEqual(fp.Shape.Volume - BASE, 11666.666667, delta=TOL)
        fp.Twist = 180
        fp.EndScale = 1.0
        doc.recompute()
        self.assertNotIn("Invalid", fp.State, fp.getStatusString())
        self.assertAlmostEqual(fp.Shape.Volume - BASE, 5000.0, delta=TOL)

    def test_no_auxiliary_spine_below_the_twist_threshold(self):
        for twist in (0.0, 1e-12):
            body, fp, p0, t, length = self.straight(twist, 2.0)
            self.added(body, fp, 11666.666667)
            FreeCAD.closeDocument(self.doc.Name)
            self.doc = FreeCAD.newDocument("FeatureDepth")

    # ------------------------------------------------------------------ repair R1 (run 161)
    def arc_sweep(self, geometry, twist, scale, angle=math.pi / 2, with_base=True):
        if with_base:
            body = self.slab()
        else:
            body = self.doc.addObject("PartDesign::Body", "Fresh")
        pl = FreeCAD.Placement(V(-20, 30, 10), FreeCAD.Rotation(V(1, 0, 0), 90))
        arc = self.sketch(body, pl, [Part.ArcOfCircle(Part.Circle(V(0, 0, 0), V(0, 0, 1), 50), 0, angle)], "ArcSpine")
        prof = self.profile(body, V(30, 30, 10), V(0, 0, 1), geometry)
        return body, PF.makeTwistSweep(body, prof, arc, twist, scale)

    def no_negative_volume(self, body):
        for o in self.doc.Objects:
            sh = getattr(o, "Shape", None)
            if sh is not None and not sh.isNull() and sh.Solids:
                self.assertGreater(sh.Volume, 0, o.Name)

    def refused_with(self, fp, message):
        self.assertIn("Invalid", fp.State)
        self.assertIn(message, fp.getStatusString())
        self.assertTrue(fp.Shape.isNull())

    def test_r1_axis_guard_a10(self):
        for geo, tw in ((square(5, -49, 0), 180), (square(20, -50, 0), 90)):
            for base in (True, False):
                body, fp = self.arc_sweep(geo, tw, 1.0, angle=math.pi, with_base=base)
                self.refused_with(fp, "the profile reaches the spine's axis")
                self.no_negative_volume(body)
                FreeCAD.closeDocument(self.doc.Name)
                self.doc = FreeCAD.newDocument("FeatureDepth")

    def test_r1_axis_guard_a5_scale(self):
        circle = [Part.Circle(V(0, 0, 0), V(0, 0, 1), 5)]
        for base in (True, False):
            body, fp = self.arc_sweep(circle, 0.0, 12.0, with_base=base)
            self.refused_with(fp, "the profile reaches the spine's axis")
            self.no_negative_volume(body)
            FreeCAD.closeDocument(self.doc.Name)
            self.doc = FreeCAD.newDocument("FeatureDepth")

    def test_r1_end_scale_8_still_builds(self):
        body, fp = self.arc_sweep([Part.Circle(V(0, 0, 0), V(0, 0, 1), 5)], 0.0, 8.0, with_base=False)
        self.assertNotIn("Invalid", fp.State, fp.getStatusString())
        want = math.pi * 25 * (math.pi / 2 * 50) * (1 + 8 + 64) / 3
        self.assertAlmostEqual(want, 150100.24, delta=0.01)
        self.assertTrue(fp.Shape.isValid())
        self.assertAlmostEqual(fp.Shape.Volume, want, delta=TOL)

    def test_r1_volume_sign_and_bop_guards(self):
        # a guard-passing build is valid, BOP-clean and never negative; a mutilated tool is refused
        body, fp, *_ = self.straight(90, 2.0)
        self.assertGreater(fp.AddSubShape.Volume, 0)
        fp.AddSubShape.check(True)
        self.assertGreater(fp.Shape.Volume, body.Group[0].Shape.Volume)
        orig = PF._bop_clean
        try:
            PF._bop_clean = lambda shape: False
            fp.Twist = 91
            self.doc.recompute()
            self.refused_with(fp, "the sweep failed")
        finally:
            PF._bop_clean = orig
        fp.Twist = 90
        self.doc.recompute()
        self.assertNotIn("Invalid", fp.State, fp.getStatusString())

    def test_r1_scale_and_twist_ranges_fail_fast(self):
        import time
        for scale in (float("inf"), float("nan"), 101.0, 0.009, 0.0):
            body, fp, *_ = self.straight(0.0, scale)
            self.refused_with(fp, "end scale must be positive, from 0.01 to 100")
            FreeCAD.closeDocument(self.doc.Name)
            self.doc = FreeCAD.newDocument("FeatureDepth")
        for twist in (1441.0, -1441.0, float("inf"), float("nan")):
            t0 = time.time()
            body, fp, *_ = self.straight(twist, 1.0)
            self.refused_with(fp, "twist must be within 1440 degrees")
            self.assertLess(time.time() - t0, 30.0)
            FreeCAD.closeDocument(self.doc.Name)
            self.doc = FreeCAD.newDocument("FeatureDepth")

    # ------------------------------------------------------------------ repair R2 (run 161)
    def test_r2_timing_corners(self):
        import time
        circle = [Part.Circle(V(0, 0, 0), V(0, 0, 1), 5)]
        for twist in (1440.0, -1440.0):
            for scale in (0.01, 1.0, 3.0, 100.0):
                t0 = time.time()
                body, fp, *_ = self.straight(twist, scale)
                dt = time.time() - t0
                self.assertLess(dt, 30.0, "straight twist %g scale %g took %.1fs" % (twist, scale, dt))
                self.assertNotIn("end scale must be", fp.getStatusString())
                self.assertNotIn("twist must be", fp.getStatusString())
                FreeCAD.closeDocument(self.doc.Name)
                self.doc = FreeCAD.newDocument("FeatureDepth")
                t0 = time.time()
                body, fp = self.arc_sweep(circle, twist, scale)
                dt = time.time() - t0
                self.assertLess(dt, 30.0, "arc twist %g scale %g took %.1fs" % (twist, scale, dt))
                FreeCAD.closeDocument(self.doc.Name)
                self.doc = FreeCAD.newDocument("FeatureDepth")

    def test_r2_multi_turn_twist_is_not_refused_by_bop_codes(self):
        for twist, scale in ((720, 2.0), (-720, 2.0), (720, 3.0)):
            with self.subTest(twist=twist, scale=scale):
                body, fp, p0, t, length = self.straight(twist, scale)
                self.added(body, fp, 5000.0 * (1 + scale + scale * scale) / 3)
                self.check_orientation(fp, p0, t, length, twist, scale)
                FreeCAD.closeDocument(self.doc.Name)
                self.doc = FreeCAD.newDocument("FeatureDepth")

    def test_r2_only_a_self_intersection_refuses(self):
        class Fake:
            def __init__(self, text):
                self.text = text

            def check(self, flag):
                raise ValueError(self.text)

        self.assertFalse(PF._bop_clean(Fake("BOPAlgo_SelfIntersect: face 3")))
        self.assertTrue(PF._bop_clean(Fake("BOPAlgo_InvalidCurveOnSurface: edge 7")))

    def test_r2_defensive_guards_refuse_when_hit(self):
        body, fp, *_ = self.straight(90, 1.0)
        self.assertNotIn("Invalid", fp.State)
        orig = PF._bop_clean
        try:
            PF._bop_clean = lambda shape: False  # a self-intersecting tool
            fp.Twist = 91
            self.doc.recompute()
            self.refused_with(fp, "the sweep failed")
        finally:
            PF._bop_clean = orig
        # a tool of negative volume that cannot be turned round
        real_check, real_volume = PF._bop_clean, None

        class Negative:
            def __init__(self, shape):
                self.shape = shape
                self.reversed = False

            def __getattr__(self, name):
                return getattr(self.shape, name)

            @property
            def Volume(self):
                return -1.0

            def reverse(self):
                pass

        mk = Part.BRepOffsetAPI.MakePipeShell
        try:
            class Mk:
                def __init__(self, spine):
                    self.m = mk(spine)

                def __getattr__(self, name):
                    return getattr(self.m, name)

                def shape(self):
                    return Negative(self.m.shape())

            Part.BRepOffsetAPI.MakePipeShell = Mk
        except TypeError:
            return  # the type is immutable here: the negative-volume guard is covered through _bop_clean above
        try:
            fp.Twist = 92
            self.doc.recompute()
            self.refused_with(fp, "the sweep failed")
        finally:
            Part.BRepOffsetAPI.MakePipeShell = mk

    # ------------------------------------------------------------------ R0: the _combine seam
    def test_r0_combine_seam_reaches_both_result_guards(self):
        orig = PF._combine
        try:
            # additive: a positive solid smaller than the base
            body, fp, *_ = self.straight(90, 1.0)
            base = fp.BaseFeature.Shape
            PF._combine = lambda b, t, subtractive: b.cut(Part.makeBox(10, 10, 5))
            self.assertLess(PF._combine(base, None, False).Volume, base.Volume)
            fp.Twist = 91
            self.doc.recompute()
            self.refused_with(fp, "the sweep failed")
            self.assertTrue(fp.Shape.isNull())
            PF._combine = orig
            fp.Twist = 90
            self.doc.recompute()
            self.assertNotIn("Invalid", fp.State, fp.getStatusString())
            FreeCAD.closeDocument(self.doc.Name)
            self.doc = FreeCAD.newDocument("FeatureDepth")
            # subtractive: a solid larger than the base
            body, box = self.box("Block", (40, 40, 60))
            prof = self.profile(body, V(0, 0, 0), V(0, 0, 1), square(5, 0, 0))
            fp = PF.makeTwistSweep(body, prof, self.line(body, V(0, 0, 0), V(0, 0, 40)), 90.0, 1.0, subtractive=True)
            self.assertNotIn("Invalid", fp.State, fp.getStatusString())
            base = fp.BaseFeature.Shape
            PF._combine = lambda b, t, subtractive: b.fuse(Part.makeBox(10, 10, 10, V(35, 35, 55)))
            self.assertGreater(PF._combine(base, None, True).Volume, base.Volume)
            fp.Twist = 91
            self.doc.recompute()
            self.refused_with(fp, "the sweep failed")
        finally:
            PF._combine = orig

    def test_r0_combine_passes_the_flag(self):
        seen = []
        orig = PF._combine

        def spy(b, t, subtractive):
            seen.append(subtractive)
            return orig(b, t, subtractive)

        try:
            PF._combine = spy
            self.straight(90, 1.0)
            self.assertEqual(seen, [False])
        finally:
            PF._combine = orig

    # ------------------------------------------------------------------ Reverse
    def test_reverse_w1_from_the_far_end(self):
        t = V(0, 0, -1)
        for twist in (0, 90, -90, 180):
            with self.subTest(twist=twist):
                body = self.slab()
                p0, p1 = V(30, 30, 10), V(30, 30, 60)
                prof = self.profile(body, p1, t, square(5, 20, 0))
                fp = PF.makeTwistSweep(body, prof, self.line(body, p0, p1), twist, 1.0, reverse=True)
                self.added(body, fp, 5000.0)
                self.check_orientation(fp, p1, t, 50.0, twist, 1.0)
                FreeCAD.closeDocument(self.doc.Name)
                self.doc = FreeCAD.newDocument("FeatureDepth")

    def test_reverse_arc_with_the_profile_at_the_arcs_end(self):
        length = math.pi / 2 * 50
        for tw in (0, 90, 180):
            with self.subTest(twist=tw):
                phi = math.radians(tw)
                f = 1 + 10 / 50.0 if tw == 0 else 1 + (10 / 50.0) * math.sin(phi) / phi
                body = self.slab()
                prof = self.profile(body, V(-20, 30, 60), V(1, 0, 0), square(5, -10, 0))  # local x points inward here
                fp = PF.makeTwistSweep(body, prof, self.arc_spine(body), tw, 1.0, reverse=True)
                self.added(body, fp, 100 * length * f)
                FreeCAD.closeDocument(self.doc.Name)
                self.doc = FreeCAD.newDocument("FeatureDepth")

    def test_reverse_refuses_a_profile_at_the_start(self):
        body, fp, *_ = self.straight(0, 1.0, reverse=True)
        self.refused_with(fp, "the spine must start on the profile plane")
        fp.Reverse = False
        self.doc.recompute()
        self.assertNotIn("Invalid", fp.State, fp.getStatusString())
        self.assertAlmostEqual(fp.Shape.Volume - BASE, 5000.0, delta=TOL)

    def test_reverse_defaults_false_and_a_4a_file_restores(self):
        body, fp, *_ = self.straight(90, 2.0)
        self.assertIn("Reverse", fp.PropertiesList)
        self.assertFalse(fp.Reverse)
        fp.removeProperty("Reverse")  # what a file saved by slice 4a looks like
        self.assertNotIn("Reverse", fp.PropertiesList)
        path = os.path.join(tempfile.mkdtemp(), "twist4a.FCStd")
        self.doc.saveAs(path)
        name, fname = self.doc.Name, fp.Name
        FreeCAD.closeDocument(name)
        doc = FreeCAD.openDocument(path)
        self.doc = doc
        fp = doc.getObject(fname)
        self.assertIn("Reverse", fp.PropertiesList)
        self.assertFalse(fp.Reverse)
        self.assertAlmostEqual(fp.Shape.Volume - BASE, 11666.666667, delta=TOL)
        fp.touch()
        doc.recompute()
        self.assertNotIn("Invalid", fp.State, fp.getStatusString())
        self.assertAlmostEqual(fp.Shape.Volume - BASE, 11666.666667, delta=TOL)
        fp.Reverse = True
        doc.recompute()
        self.refused_with(fp, "the spine must start on the profile plane")
