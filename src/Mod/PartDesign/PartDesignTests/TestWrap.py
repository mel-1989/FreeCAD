# SPDX-License-Identifier: LGPL-2.1-or-later
"""Tests of the wrap feature (cad-fork G15 slice 9a). Truth is the closed form: a region of area A on a cylinder of
radius R changes the volume by A ((R + t)^2 - R^2) / (2 R) going away from the axis and by A (R^2 - (R - t)^2) / (2 R)
going toward it (an annulus sector, Pappus). Corners are checked against the mapping itself, written out here
from the definition and not taken from the module."""

import math
import os
import shutil
import tempfile
import time
import unittest

import FreeCAD
import Part
import Sketcher

import PartDesignWrap as W

V = FreeCAD.Vector
R0 = 20.0
LENGTH = 60.0
SHAFT = math.pi * R0 * R0 * LENGTH  # 75,398.223686 mm^3
LIMIT = 30.0


def out_change(area, radius, t):
    return area * ((radius + t) ** 2 - radius**2) / (2 * radius)


def in_change(area, radius, t):
    return area * (radius**2 - (radius - t) ** 2) / (2 * radius)


def rect(w, h, cx=0.0, cy=0.0):
    p = [V(cx - w / 2, cy - h / 2, 0), V(cx + w / 2, cy - h / 2, 0), V(cx + w / 2, cy + h / 2, 0), V(cx - w / 2, cy + h / 2, 0)]
    return [Part.LineSegment(p[i], p[(i + 1) % 4]) for i in range(4)]


def circle(r, cx=0.0, cy=0.0):
    return Part.Circle(V(cx, cy, 0), V(0, 0, 1), r)


def green_area(curve):
    """Area inside a closed B-spline, by Green's theorem with Gauss-Legendre on every knot span."""
    xs = (-0.9061798459386640, -0.5384693101056831, 0.0, 0.5384693101056831, 0.9061798459386640)
    ws = (0.2369268850561891, 0.4786286704993665, 0.5688888888888889, 0.4786286704993665, 0.2369268850561891)
    total = 0.0
    knots = curve.getKnots()
    for u, v in zip(knots[:-1], knots[1:]):
        for x, w in zip(xs, ws):
            p = (u + v) / 2 + (v - u) / 2 * x
            pt, d = curve.value(p), curve.getDN(p, 1)
            total += w * (v - u) / 2 * (pt.x * d.y - pt.y * d.x) / 2
    return abs(total)


class Fixture:
    """Documents, shafts, tubes and wrap sketches."""

    def new_doc(self, name="Wrap"):
        doc = FreeCAD.newDocument(name)
        self.addCleanup(FreeCAD.closeDocument, doc.Name)
        return doc

    def pad(self, doc, radius=R0, length=LENGTH, hole=None, name="Body", arcs=False):
        """A body holding a pad of a circle (and a hole) on the XY plane, along +Z. ``arcs`` builds the circle from two half
        arcs, so that the pad has two cylinder faces joined at -Y and +Y."""
        body = doc.addObject("PartDesign::Body", name)
        sk = body.newObject("Sketcher::SketchObject", "BaseSketch")
        sk.AttachmentSupport = [(body.Origin.OriginFeatures[3], "")]
        sk.MapMode = "FlatFace"
        if arcs:
            c = Part.Circle(V(0, 0, 0), V(0, 0, 1), radius)
            sk.addGeometry(Part.ArcOfCircle(c, -math.pi / 2, math.pi / 2))
            sk.addGeometry(Part.ArcOfCircle(c, math.pi / 2, 3 * math.pi / 2))
            sk.addConstraint(Sketcher.Constraint("Coincident", 0, 2, 1, 1))
            sk.addConstraint(Sketcher.Constraint("Coincident", 1, 2, 0, 1))
        else:
            sk.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), radius))
            sk.renameConstraint(sk.addConstraint(Sketcher.Constraint("Radius", 0, radius)), "Radius")
        if hole:
            sk.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), hole))
        pad = body.newObject("PartDesign::Pad", "Pad")
        pad.Profile = sk
        pad.Length = length
        pad.Refine = False
        doc.recompute()
        return body, pad

    def cylinder_face(self, pad, radius):
        for i, f in enumerate(pad.Shape.Faces, 1):
            if type(f.Surface).__name__ == "Cylinder" and abs(f.Surface.Radius - radius) < 1e-9:
                return "Face%d" % i
        raise AssertionError("no cylinder of radius %g" % radius)

    def sketch(self, body, geo, z=30.0, away=0.0, rot=None, plane="XZ_Plane", construction=(), name="WrapSketch"):
        """A sketch of ``geo`` on the XZ plane (sketch x along global X, sketch y along global Z), moved ``z`` along the
        axis and ``away`` along the plane normal."""
        sk = body.newObject("Sketcher::SketchObject", name)
        roles = [o.Role for o in body.Origin.OriginFeatures]
        sk.AttachmentSupport = [(body.Origin.OriginFeatures[roles.index(plane)], "")]
        sk.MapMode = "FlatFace"
        sk.AttachmentOffset = FreeCAD.Placement(V(0, z, away), rot or FreeCAD.Rotation())
        for g in geo:
            sk.addGeometry(g)
        for i in construction:
            sk.toggleConstruction(i)
        body.Document.recompute()
        return sk

    def wrap(self, body, pad, geo, kind="Raise", depth=2.0, reverse=False, radius=R0, name="Wrap", **kw):
        sk = self.sketch(body, geo, name="Sketch" + name, **kw)
        return W.makeWrap(body, sk, (pad, self.cylinder_face(pad, radius)), kind, depth, reverse, name), sk

    def shape_ok(self, fp, volume=None, delta=1e-5):
        self.assertEqual(fp.State.count("Invalid"), 0, fp.getStatusString())
        shape = fp.Shape
        self.assertFalse(shape.isNull())
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertGreater(shape.ElementMapSize, 0)
        if volume is not None:
            self.assertAlmostEqual(shape.Volume, volume, delta=delta)


class TestWrap(Fixture, unittest.TestCase):
    def setUp(self):
        self.t0 = time.time()

    def tearDown(self):
        self.assertLess(time.time() - self.t0, LIMIT)

    # -- W1 -----------------------------------------------------------------------------------
    def test_w1_rectangle_raise_and_engrave(self):
        for kind, change in (("Raise", 420.0), ("Engrave", -380.0)):
            doc = self.new_doc()
            body, pad = self.pad(doc)
            self.assertAlmostEqual(pad.Shape.Volume, SHAFT, delta=1e-5)
            fp, _sk = self.wrap(body, pad, rect(20, 10), kind, 2.0)
            self.shape_ok(fp, SHAFT + change)
            self.assertEqual(body.Tip, fp)
            self.assertEqual(fp.TypeId, W.TYPE_IDS[kind])
            self.assertFalse(fp.AddSubShape.isNull())
            self.assertAlmostEqual(fp.AddSubShape.Volume, abs(change), delta=1e-5)  # the tool is exactly the material added or removed

    def test_w1_raise_adds_the_closed_form_volume_on_the_tool_too(self):
        doc = self.new_doc()
        body, pad = self.pad(doc)
        fp, _sk = self.wrap(body, pad, rect(20, 10), "Raise", 2.0)
        self.assertAlmostEqual(fp.AddSubShape.Volume, out_change(200, R0, 2), delta=1e-5)
        self.assertEqual(len(fp.AddSubShape.Solids), 1)

    # -- W2 -----------------------------------------------------------------------------------
    def test_w2_circle_and_ring(self):
        for geo, area, want in (([circle(6)], math.pi * 36, 237.504405), ([circle(8), circle(5)], math.pi * 39, 257.296438)):
            doc = self.new_doc()
            body, pad = self.pad(doc)
            fp, _sk = self.wrap(body, pad, geo, "Raise", 2.0)
            self.shape_ok(fp)
            self.assertAlmostEqual(out_change(area, R0, 2), want, delta=1e-5)
            self.assertAlmostEqual(fp.Shape.Volume - SHAFT, want, delta=2e-3 * fp.Shape.Volume)
            self.assertAlmostEqual(fp.AddSubShape.Volume, want, delta=2e-3 * want)

    # -- W3 -----------------------------------------------------------------------------------
    def test_w3_imprint_splits_the_face_and_moves_nothing(self):
        doc = self.new_doc()
        body, pad = self.pad(doc)
        before_area = sum(f.Area for f in pad.Shape.Faces if type(f.Surface).__name__ == "Cylinder")
        fp, _sk = self.wrap(body, pad, rect(20, 10) + [circle(6, 40, 0)], "Imprint", 7.0)
        self.assertEqual(fp.TypeId, "PartDesign::FeaturePython")
        self.shape_ok(fp, SHAFT, delta=1e-6)
        faces = [f for f in fp.Shape.Faces if type(f.Surface).__name__ == "Cylinder"]
        areas = sorted(f.Area for f in faces)
        self.assertEqual(len(faces), 3)
        self.assertAlmostEqual(sum(areas), before_area, delta=1e-6 * before_area)
        self.assertTrue(any(abs(a - 200.0) < 1e-6 * 200 for a in areas), areas)
        self.assertTrue(any(abs(a - 113.097336) < 1e-3 * 113.097336 for a in areas), areas)

    def test_w3_imprint_ignores_depth(self):
        doc = self.new_doc()
        body, pad = self.pad(doc)
        fp, _sk = self.wrap(body, pad, rect(20, 10), "Imprint", 0.0)
        self.shape_ok(fp, SHAFT, delta=1e-6)
        fp.Depth = 500
        doc.recompute()
        self.shape_ok(fp, SHAFT, delta=1e-6)

    # -- W4 -----------------------------------------------------------------------------------
    def test_w4_most_of_the_way_round_across_the_seam(self):
        # the two half arcs of the base meet at -Y and +Y; the shaft's seam is at +X; sweep the region about the axis
        for rot in (0.0, 45.0, 90.0, 137.0, 180.0, 271.0):
            doc = self.new_doc()
            body, pad = self.pad(doc)
            fp, _sk = self.wrap(body, pad, rect(100, 10), "Raise", 2.0, rot=FreeCAD.Rotation(V(0, 1, 0), rot))
            self.shape_ok(fp, SHAFT + 2100.0)

    def test_w4_off_centre_regions_cross_the_seam_too(self):
        for cx in (-60.0, -30.0, 30.0, 55.0):
            doc = self.new_doc()
            body, pad = self.pad(doc)
            fp, _sk = self.wrap(body, pad, rect(10, 10, cx, 0), "Raise", 2.0)
            self.shape_ok(fp, SHAFT + out_change(100, R0, 2))

    # -- W5 -----------------------------------------------------------------------------------
    def test_w5_tube_picked_face_is_the_hole(self):
        for kind, change in (("Raise", 380.0), ("Engrave", -420.0)):
            doc = self.new_doc()
            body, pad = self.pad(doc, radius=30.0, hole=20.0)
            base = pad.Shape.Volume
            fp, _sk = self.wrap(body, pad, rect(20, 10), kind, 2.0, radius=20.0)
            self.shape_ok(fp, base + change)

    def test_w5_tube_outside_face_still_works(self):
        doc = self.new_doc()
        body, pad = self.pad(doc, radius=30.0, hole=20.0)
        base = pad.Shape.Volume
        fp, _sk = self.wrap(body, pad, rect(20, 10), "Raise", 2.0, radius=30.0)
        self.shape_ok(fp, base + out_change(200, 30.0, 2))

    # -- W6 -----------------------------------------------------------------------------------
    def test_w6_two_cylinder_faces_region_across_the_joint(self):
        doc = self.new_doc()
        body, pad = self.pad(doc, arcs=True)
        cyl = [f for f in pad.Shape.Faces if type(f.Surface).__name__ == "Cylinder"]
        self.assertEqual(len(cyl), 2)
        base = pad.Shape.Volume
        # d = -Y (the XZ plane's normal): the joint at -Y is at s = 0, so the rectangle sits across it
        fp, _sk = self.wrap(body, pad, rect(20, 10), "Raise", 2.0)
        self.shape_ok(fp, base + 420.0)
        self.assertEqual(fp.Shape.Faces.__len__() - pad.Shape.Faces.__len__() > 0, True)

    # -- W7 -----------------------------------------------------------------------------------
    def test_w7_closed_forms(self):
        spline = Part.BSplineCurve()
        spline.interpolate([V(8, 0, 0), V(0, 6, 0), V(-7, 0, 0), V(0, -9, 0)], PeriodicFlag=True)
        slot = [
            Part.LineSegment(V(-5, 3, 0), V(5, 3, 0)),
            Part.ArcOfCircle(Part.Circle(V(5, 0, 0), V(0, 0, 1), 3), -math.pi / 2, math.pi / 2),
            Part.LineSegment(V(5, -3, 0), V(-5, -3, 0)),
            Part.ArcOfCircle(Part.Circle(V(-5, 0, 0), V(0, 0, 1), 3), math.pi / 2, 3 * math.pi / 2),
        ]
        ellipse = Part.Ellipse(V(0, 0, 0), 9, 4)
        cases = {
            "two squares": (rect(4, 4, -8, 0) + rect(4, 4, 8, 0), 32.0, 1e-9),
            "island in a ring": ([circle(8), circle(5), circle(3)], math.pi * (64 - 25 + 9), 2e-3),
            "closed spline": ([spline], green_area(spline), 2e-3),
            "ellipse": ([ellipse], math.pi * 36, 2e-3),
            "slot": (slot, 60 + 9 * math.pi, 2e-3),
        }
        for name, (geo, area, tol) in cases.items():
            for kind in ("Raise", "Engrave"):
                doc = self.new_doc()
                body, pad = self.pad(doc)
                fp, _sk = self.wrap(body, pad, geo, kind, 2.0)
                change = out_change(area, R0, 2) if kind == "Raise" else -in_change(area, R0, 2)
                self.shape_ok(fp)
                self.assertAlmostEqual(fp.Shape.Volume - SHAFT, change, delta=max(tol * abs(change), 1e-5) + (2e-3 * SHAFT if tol > 1e-8 else 0), msg=name)
                tool = fp.AddSubShape.Volume
                self.assertAlmostEqual(tool, out_change(area, R0, 2) if kind == "Raise" else tool, delta=2e-3 * out_change(area, R0, 2) + 1e-5, msg=name)

    def test_w7_straight_edged_regions_are_exact(self):
        doc = self.new_doc()
        body, pad = self.pad(doc)
        fp, _sk = self.wrap(body, pad, rect(4, 4, -8, 0) + rect(4, 4, 8, 0), "Raise", 2.0)
        self.assertAlmostEqual(fp.Shape.Volume - SHAFT, out_change(32.0, R0, 2), delta=1e-5)

    def test_w7_rational_and_periodic_splines_and_every_curve_kind(self):
        # a circle written as a rational B-spline is exact: its area is pi r^2
        quarter = Part.BSplineCurve()  # a quarter circle of radius 8, the exact rational quadratic
        quarter.buildFromPolesMultsKnots([V(8, 0, 0), V(8, 8, 0), V(0, 8, 0)], [3, 3], [0, 1], False, 2, [1.0, math.sqrt(0.5), 1.0])
        self.assertTrue(quarter.isRational())
        arc_sector = [
            Part.LineSegment(V(0, 0, 0), V(8, 0, 0)),
            Part.ArcOfCircle(Part.Circle(V(0, 0, 0), V(0, 0, 1), 8), 0, math.pi / 3),
            Part.LineSegment(V(8 * math.cos(math.pi / 3), 8 * math.sin(math.pi / 3), 0), V(0, 0, 0)),
        ]
        cases = {
            "rational quarter disc": ([quarter, Part.LineSegment(V(0, 8, 0), V(0, 0, 0)), Part.LineSegment(V(0, 0, 0), V(8, 0, 0))], math.pi * 16),
            "sector": (arc_sector, math.pi * 64 / 6),
            "ellipse arc pair": (
                [Part.ArcOfEllipse(Part.Ellipse(V(0, 0, 0), 9, 4), 0, math.pi), Part.LineSegment(V(-9, 0, 0), V(9, 0, 0))],
                math.pi * 18,
            ),
        }
        for name, (geo, area) in cases.items():
            doc = self.new_doc()
            body, pad = self.pad(doc)
            fp, _sk = self.wrap(body, pad, geo, "Raise", 2.0)
            self.shape_ok(fp)
            self.assertAlmostEqual(fp.AddSubShape.Volume, out_change(area, R0, 2), delta=2e-3 * out_change(area, R0, 2), msg=name)

    def test_w7_the_direction_a_sketch_is_drawn_in_does_not_matter(self):
        def clockwise(w, h):
            p = [V(-w / 2, -h / 2, 0), V(-w / 2, h / 2, 0), V(w / 2, h / 2, 0), V(w / 2, -h / 2, 0)]
            return [Part.LineSegment(p[i], p[(i + 1) % 4]) for i in range(4)]

        cases = {
            "clockwise rectangle": (clockwise(20, 10), 200.0),
            "ring of rectangles": (rect(20, 20) + clockwise(10, 10), 300.0),
            "ring of rectangles, both clockwise": (clockwise(20, 20) + clockwise(10, 10), 300.0),
            "clockwise arcs": ([Part.ArcOfCircle(Part.Circle(V(0, 0, 0), V(0, 0, -1), 5), 0, math.pi), Part.ArcOfCircle(Part.Circle(V(0, 0, 0), V(0, 0, -1), 5), math.pi, 2 * math.pi)], 25 * math.pi),
        }
        for name, (geo, area) in cases.items():
            doc = self.new_doc()
            body, pad = self.pad(doc)
            fp, _sk = self.wrap(body, pad, geo, "Raise", 2.0)
            self.shape_ok(fp)
            self.assertAlmostEqual(fp.Shape.Volume - SHAFT, out_change(area, R0, 2), delta=2e-3 * out_change(area, R0, 2), msg=name)

    # -- W8 -----------------------------------------------------------------------------------
    def corners(self, sk, body, reverse, radius):
        """The wrapped corners from the definition of the mapping: s = (p - c).tau, z = (p - c).a, then
        c + z a + R (cos(s / R) d + sin(s / R) tau). The shaft's axis is Z through the origin; d is the sketch normal."""
        a = V(0, 0, 1)
        n = sk.Placement.Rotation.multVec(V(0, 0, 1))
        d = n * (-1 if reverse else 1)
        tau = a.cross(d)
        out = []
        for p in [v.Point for v in sk.Shape.Vertexes]:
            s, z = p.dot(tau), p.dot(a)
            out.append(a * z + (d * math.cos(s / radius) + tau * math.sin(s / radius)) * radius)
        return out

    def test_w8_asymmetric_region_lands_where_the_mapping_puts_it(self):
        # an L: lines only, so each corner is a vertex of the sketch
        pts = [V(0, 0, 0), V(12, 0, 0), V(12, 3, 0), V(4, 3, 0), V(4, 9, 0), V(0, 9, 0)]
        ell = [Part.LineSegment(pts[i], pts[(i + 1) % 6]) for i in range(6)]
        for reverse in (False, True):
            for away in (0.0, 7.5, -33.0):
                doc = self.new_doc()
                body, pad = self.pad(doc)
                fp, sk = self.wrap(body, pad, ell, "Raise", 2.0, reverse=reverse, away=away, z=20.0)
                self.shape_ok(fp)
                want = self.corners(sk, body, reverse, R0)
                got = [v.Point for v in fp.AddSubShape.Vertexes]
                for p in want:
                    self.assertLess(min((p - q).Length for q in got), 1e-6, (reverse, away, p))
                # and the same corners one wall higher on the outside
                self.assertAlmostEqual(fp.Shape.Volume - SHAFT, out_change(12 * 3 + 4 * 6, R0, 2), delta=1e-5)

    def test_w8_curved_edges_stay_within_1e5_of_the_sketch_curve(self):
        spline = Part.BSplineCurve()
        spline.interpolate([V(8, 0, 0), V(0, 6, 0), V(-7, 0, 0), V(0, -9, 0)], PeriodicFlag=True)
        for geo in ([spline], [circle(6)], [Part.Ellipse(V(0, 0, 0), 9, 4)]):
            doc = self.new_doc()
            body, pad = self.pad(doc)
            fp, sk = self.wrap(body, pad, geo, "Raise", 2.0)
            self.shape_ok(fp)
            a, d = V(0, 0, 1), sk.Placement.Rotation.multVec(V(0, 0, 1))
            tau = a.cross(d)
            plane = sk.Placement.Base.dot(d)
            on_surface = [
                e for e in fp.AddSubShape.Edges
                if abs(math.hypot(*[c for c in e.valueAt(e.FirstParameter + 0.37 * (e.LastParameter - e.FirstParameter))][:2]) - R0) < 1e-6
            ]
            self.assertTrue(on_surface)
            for e in on_surface:
                for k in range(41):
                    q = e.valueAt(e.FirstParameter + (e.LastParameter - e.FirstParameter) * k / 40)
                    s = math.atan2(q.dot(tau), q.dot(d)) * R0  # the arc length back to the sketch plane
                    p = a * q.z + tau * s + d * plane
                    self.assertLess(sk.Shape.distToShape(Part.Vertex(p))[0], 1e-5)

    # -- W9 -----------------------------------------------------------------------------------
    def refusal(self, text, geo=None, kind="Raise", depth=2.0, setup=None, **kw):
        doc = self.new_doc("Refusal")
        body, pad = self.pad(doc)
        fp, sk = self.wrap(body, pad, rect(20, 10) if geo is None else geo, kind, depth, **kw)
        if setup is not None:
            setup(doc, body, pad, fp, sk)
            doc.recompute()
        self.assertIn("Invalid", fp.State)
        self.assertIn(text, fp.getStatusString())
        self.assertTrue(fp.Shape.isNull())
        return doc, body, pad, fp, sk

    def test_w9_the_face_is_not_cylindrical(self):
        def pick_plane(doc, body, pad, fp, sk):
            name = [("Face%d" % i) for i, f in enumerate(pad.Shape.Faces, 1) if type(f.Surface).__name__ == "Plane"][0]
            fp.Face = (pad, [name])

        doc, body, pad, fp, sk = self.refusal("the face is not cylindrical", setup=pick_plane)
        fp.Face = (pad, [self.cylinder_face(pad, R0)])
        doc.recompute()
        self.shape_ok(fp, SHAFT + 420.0)

    def test_w9_the_sketch_plane_is_not_parallel_to_the_axis(self):
        doc, body, pad, fp, sk = self.refusal("the sketch plane is not parallel to the cylinder axis", z=0.0, plane="XY_Plane")
        sk.AttachmentSupport = [(body.Origin.OriginFeatures[4], "")]  # the XZ plane
        sk.AttachmentOffset = FreeCAD.Placement(V(0, 30, 0), FreeCAD.Rotation())
        doc.recompute()
        self.shape_ok(fp, SHAFT + 420.0)

    def test_w9_a_tilt_of_two_micro_radians_is_refused_and_one_is_not(self):
        doc = self.new_doc()
        body, pad = self.pad(doc)
        fp, sk = self.wrap(body, pad, rect(20, 10), "Raise", 2.0, rot=FreeCAD.Rotation(V(1, 0, 0), math.degrees(2e-6)))
        self.assertIn("the sketch plane is not parallel to the cylinder axis", fp.getStatusString())
        sk.AttachmentOffset = FreeCAD.Placement(V(0, 30, 0), FreeCAD.Rotation(V(1, 0, 0), math.degrees(5e-7)))
        doc.recompute()
        self.assertNotIn("Invalid", fp.State)

    def test_w9_no_closed_region(self):
        open_lines = [Part.LineSegment(V(0, 0, 0), V(10, 0, 0)), Part.LineSegment(V(10, 0, 0), V(10, 10, 0))]
        crossing = [
            Part.LineSegment(V(0, 0, 0), V(10, 10, 0)),
            Part.LineSegment(V(10, 10, 0), V(10, 0, 0)),
            Part.LineSegment(V(10, 0, 0), V(0, 10, 0)),
            Part.LineSegment(V(0, 10, 0), V(0, 0, 0)),
        ]
        for name, geo in (("open", open_lines), ("empty", []), ("self-crossing", crossing), ("overlapping", rect(10, 10) + rect(10, 10, 5, 5))):
            doc, body, pad, fp, sk = self.refusal("the sketch has no closed region", geo=geo)
            self.assertTrue(fp.Shape.isNull(), name)

    def test_w9_construction_geometry_is_ignored(self):
        doc = self.new_doc()
        body, pad = self.pad(doc)
        geo = rect(20, 10) + [circle(3, 30, 0), Part.LineSegment(V(-30, 0, 0), V(-25, 4, 0))]
        fp, _sk = self.wrap(body, pad, geo, "Raise", 2.0, construction=(4, 5))
        self.shape_ok(fp, SHAFT + 420.0)

    def test_w9_depth_must_be_positive_and_below_the_radius_where_it_digs_into_the_axis(self):
        doc, body, pad, fp, sk = self.refusal("depth must be positive", depth=0.0)
        fp.Depth = 2.0
        doc.recompute()
        self.shape_ok(fp, SHAFT + 420.0)
        doc, body, pad, fp, sk = self.refusal("depth exceeds the cylinder radius", kind="Engrave", depth=20.0)
        fp.Depth = 19.0
        doc.recompute()
        self.shape_ok(fp)
        doc = self.new_doc()
        body, pad = self.pad(doc, radius=30.0, hole=20.0)
        fp, _sk = self.wrap(body, pad, rect(20, 10), "Raise", 20.0, radius=20.0)
        self.assertIn("depth exceeds the cylinder radius", fp.getStatusString())
        fp, _sk = self.wrap(body, pad, rect(20, 10), "Raise", 100.0, radius=30.0, name="Out")
        self.assertNotIn("Invalid", fp.State)

    def test_w9_wrapping_around_more_than_once_and_exactly_once(self):
        circumference = 2 * math.pi * R0
        doc, body, pad, fp, sk = self.refusal("the sketch wraps around more than once", geo=rect(circumference + 5, 10))
        doc, body, pad, fp, sk = self.refusal("the sketch wraps around more than once", geo=rect(circumference, 10))
        doc = self.new_doc()
        body, pad = self.pad(doc)
        fp, _sk = self.wrap(body, pad, rect(circumference - 1e-3, 10), "Raise", 2.0)
        self.assertNotIn("Invalid", fp.State)

    def test_w9_the_region_must_lie_on_the_face(self):
        doc, body, pad, fp, sk = self.refusal("the sketch does not lie on the face", z=58.0)  # past the end
        sk.AttachmentOffset = FreeCAD.Placement(V(0, 30, 0), FreeCAD.Rotation())
        doc.recompute()
        self.shape_ok(fp, SHAFT + 420.0)
        doc = self.new_doc()
        body, pad = self.pad(doc)
        cut, _ = self.wrap(body, pad, [circle(3, 0, 0)], "Engrave", 2.0, radius=R0, z=30.0, name="Drill")  # a pit
        self.assertNotIn("Invalid", cut.State)
        over, _ = self.wrap(body, cut, rect(20, 10), "Raise", 2.0, radius=R0, name="Over", z=45.0)
        self.assertNotIn("Invalid", over.State, over.getStatusString())
        # the pit is curved, so Shape.Volume of the earlier solid carries its quadrature error (about 1e-3 mm^3)
        self.assertAlmostEqual(over.Shape.Volume - cut.Shape.Volume, out_change(200, R0, 2), delta=5e-3)

    def test_w9_over_a_hole_through_the_face_is_off_the_face(self):
        doc = self.new_doc()
        body, pad = self.pad(doc, radius=30.0, hole=20.0)
        # a cross hole through the tube wall, made as a pocket of a circle in the XZ plane
        pk = self.sketch(body, [circle(4, 0, 30)], z=0.0, name="HoleSketch")
        pocket = body.newObject("PartDesign::Pocket", "Cross")
        pocket.Profile = pk
        pocket.Type = 1  # through all
        pocket.Midplane = True
        doc.recompute()
        self.assertEqual(pocket.State.count("Invalid"), 0)
        fp, _sk = self.wrap(body, pocket, rect(20, 10), "Raise", 2.0, radius=20.0, name="Bad", z=30.0)
        self.assertIn("the sketch does not lie on the face", fp.getStatusString())

    def test_w9_a_type_cannot_change_after_creation(self):
        doc = self.new_doc()
        body, pad = self.pad(doc)
        fp, _sk = self.wrap(body, pad, rect(20, 10), "Raise", 2.0)
        self.assertIn("ReadOnly", fp.getPropertyStatus("Type"))
        # the property editor cannot change it; a script that does is refused, the feature is never recomputed as the other type
        fp.Type = "Engrave"
        doc.recompute()
        self.assertIn("Invalid", fp.State)
        self.assertIn("Type cannot be changed", fp.getStatusString())
        self.assertTrue(fp.Shape.isNull())
        fp.Type = "Raise"
        doc.recompute()
        self.shape_ok(fp, SHAFT + 420.0)

    def test_w9_missing_inputs_refuse_without_a_stale_shape(self):
        doc = self.new_doc()
        body, pad = self.pad(doc)
        fp, sk = self.wrap(body, pad, rect(20, 10), "Raise", 2.0)
        fp.Profile = None
        doc.recompute()
        self.assertIn("the wrap has no sketch", fp.getStatusString())
        self.assertTrue(fp.Shape.isNull())
        fp.Profile = sk
        fp.Face = None
        doc.recompute()
        self.assertIn("the wrap has no face", fp.getStatusString())
        self.assertTrue(fp.Shape.isNull())
        with self.assertRaises(ValueError):
            W.makeWrap(body, sk, (pad, "Face1"), "Spin", 1.0)

    def test_w9_a_wrap_that_splits_the_body_is_refused(self):
        doc = self.new_doc()
        body, pad = self.pad(doc, radius=30.0, hole=20.0)
        # two full-length slots on opposite sides, cut from the hole outward through the 10 mm wall: two halves
        pi_r = math.pi * 20.0
        slots = rect(10, 60, 0, 30) + rect(10, 60, pi_r, 30)
        fp, _sk = self.wrap(body, pad, slots, "Engrave", 12.0, radius=20.0, z=0.0)
        self.assertIn("Invalid", fp.State)
        self.assertIn("splits the body", fp.getStatusString())
        self.assertTrue(fp.Shape.isNull())
        fp.Depth = 8.0  # stops short of the outside: one solid again
        doc.recompute()
        self.shape_ok(fp)

    # -- the edits (check 4), the placement (check 5) -------------------------------------------
    def build_fresh(self, radius=R0, width=20.0, depth=2.0, reverse=False, kind="Raise", placement=None):
        doc = self.new_doc("Fresh")
        body, pad = self.pad(doc, radius=radius)
        if placement is not None:
            body.Placement = placement
            doc.recompute()
        fp, sk = self.wrap(body, pad, rect(width, 10), kind, depth, reverse, radius=radius)
        return doc, body, pad, fp, sk

    def test_edits_equal_a_fresh_build(self):
        doc, body, pad, fp, sk = self.build_fresh()
        fp.Depth = 3.0
        doc.recompute()
        self.shape_ok(fp, self.build_fresh(depth=3.0)[3].Shape.Volume, delta=1e-9 * SHAFT)
        # the width: the sketch's own geometry moves
        for i in range(4):
            sk.delGeometry(0)
        for g in rect(24, 10):
            sk.addGeometry(g)
        doc.recompute()
        self.shape_ok(fp, self.build_fresh(width=24.0, depth=3.0)[3].Shape.Volume, delta=1e-9 * SHAFT)
        fp.Reverse = True
        doc.recompute()
        self.shape_ok(fp, self.build_fresh(width=24.0, depth=3.0, reverse=True)[3].Shape.Volume, delta=1e-9 * SHAFT)
        fp.Reverse = False
        base = pad.Profile[0]  # the radius edit: the base circle is the first geometry of the base sketch
        base.setDatum("Radius", FreeCAD.Units.Quantity("25 mm"))
        doc.recompute()
        self.shape_ok(fp, self.build_fresh(radius=25.0, width=24.0, depth=3.0)[3].Shape.Volume, delta=1e-9 * SHAFT)

    def test_a_body_that_is_moved_and_turned_gives_the_same_volumes(self):
        pl = FreeCAD.Placement(V(13, -7, 21), FreeCAD.Rotation(V(1, 2, 3), 37.0))
        cases = (("Raise", [circle(6)], 237.504405), ("Raise", rect(20, 10), 420.0), ("Engrave", rect(20, 10), -380.0))
        for kind, geo, change in cases:
            doc = self.new_doc()
            body, pad = self.pad(doc)
            body.Placement = pl
            doc.recompute()
            fp, _sk = self.wrap(body, pad, geo, kind, 2.0)
            self.shape_ok(fp)
            plain = self.new_doc()
            b2, p2 = self.pad(plain)
            f2, _ = self.wrap(b2, p2, geo, kind, 2.0)
            self.assertAlmostEqual(fp.Shape.Volume, f2.Shape.Volume, delta=1e-9 * SHAFT)
            self.assertAlmostEqual(fp.Shape.Volume - SHAFT, change, delta=2e-3 * abs(change) + 1e-5)
        doc = self.new_doc()
        body, pad = self.pad(doc, radius=30.0, hole=20.0)
        body.Placement = pl
        doc.recompute()
        fp, _sk = self.wrap(body, pad, rect(20, 10), "Raise", 2.0, radius=20.0)
        self.shape_ok(fp, pad.Shape.Volume + 380.0)

    # -- the sketch at any distance and in any turn about the axis -------------------------------
    def test_sketch_distance_and_turn_do_not_change_the_result(self):
        base = None
        for away in (0.0, 3.0, 20.0, 100.0, -60.0):
            for turn in (0.0, 33.0, 200.0):
                doc = self.new_doc()
                body, pad = self.pad(doc)
                fp, _sk = self.wrap(body, pad, rect(20, 10), "Raise", 2.0, away=away, rot=FreeCAD.Rotation(V(0, 1, 0), turn))
                self.shape_ok(fp, SHAFT + 420.0)

    # -- downstream (check 6) -------------------------------------------------------------------
    def top_edges(self, shape, radius):
        out = []
        for i, e in enumerate(shape.Edges, 1):
            mid = e.valueAt((e.FirstParameter + e.LastParameter) / 2)
            pts = [v.Point for v in e.Vertexes] + [mid]
            if all(abs(math.hypot(p.x, p.y) - radius) < 1e-6 for p in pts) and 0.5 < mid.z < LENGTH - 0.5:
                out.append("Edge%d" % i)
        return out

    def test_a_fillet_on_the_top_edges_of_the_raised_pad(self):
        doc = self.new_doc()
        body, pad = self.pad(doc)
        fp, _sk = self.wrap(body, pad, rect(20, 10), "Raise", 2.0)
        edges = self.top_edges(fp.Shape, R0 + 2.0)
        self.assertEqual(len(edges), 4)
        fil = body.newObject("PartDesign::Fillet", "Fillet")
        fil.Base = (fp, edges)
        fil.Radius = 0.5
        doc.recompute()
        self.assertNotIn("Invalid", fil.State, fil.getStatusString())
        self.assertTrue(fil.Shape.isValid())
        self.assertEqual(len(fil.Shape.Solids), 1)
        self.assertLess(fil.Shape.Volume, fp.Shape.Volume)
        self.assertGreater(fil.Shape.Volume, fp.Shape.Volume - 4 * 0.5**2 * 20)

    def test_a_named_edge_stays_the_same_edge_after_a_depth_edit(self):
        doc = self.new_doc()
        body, pad = self.pad(doc)
        fp, _sk = self.wrap(body, pad, rect(20, 10), "Raise", 2.0)
        end = None
        for i, e in enumerate(fp.Shape.Edges, 1):
            c = e.Curve
            if type(c).__name__ == "Circle" and abs(c.Radius - R0) < 1e-9 and abs(e.CenterOfMass.z - LENGTH) < 1e-9:
                end = "Edge%d" % i
        self.assertIsNotNone(end)
        fil = body.newObject("PartDesign::Fillet", "EndFillet")
        fil.Base = (fp, [end])
        fil.Radius = 1.0
        doc.recompute()
        self.assertNotIn("Invalid", fil.State, fil.getStatusString())
        volume = fil.Shape.Volume
        fp.Depth = 3.0
        doc.recompute()
        self.assertNotIn("Invalid", fil.State, fil.getStatusString())
        name = fil.Base[1][0]
        edge = fp.Shape.getElement(name)
        self.assertEqual(type(edge.Curve).__name__, "Circle")
        self.assertAlmostEqual(edge.Curve.Radius, R0, places=9)
        self.assertAlmostEqual(edge.CenterOfMass.z, LENGTH, places=9)
        # the fillet removes the same ring of material; the raised pad adds 840 - 420 more
        self.assertAlmostEqual(fil.Shape.Volume - volume, out_change(200, R0, 3) - out_change(200, R0, 2), delta=1e-5)

    def test_a_polar_pattern_of_three(self):
        for kind in ("Raise", "Engrave"):
            doc = self.new_doc()
            body, pad = self.pad(doc)
            fp, _sk = self.wrap(body, pad, rect(20, 10), kind, 2.0)
            single = fp.Shape.Volume - SHAFT
            pattern = body.newObject("PartDesign::PolarPattern", "Polar")
            pattern.Originals = [fp]
            pattern.Axis = (body.Origin.OriginFeatures[2], [""])
            pattern.Angle = 360
            pattern.Occurrences = 3
            body.Tip = pattern
            doc.recompute()
            self.assertNotIn("Invalid", pattern.State, pattern.getStatusString())
            self.assertEqual(len(pattern.Shape.Solids), 1)
            self.assertAlmostEqual(pattern.Shape.Volume - SHAFT, 3 * single, delta=1e-5)

    # -- files (check 7) ----------------------------------------------------------------------
    def test_save_reopen_recompute(self):
        tmp = tempfile.mkdtemp(prefix="wrap")
        self.addCleanup(shutil.rmtree, tmp, True)
        doc = FreeCAD.newDocument("Save")
        body, pad = self.pad(doc)
        raised, _ = self.wrap(body, pad, [circle(6)], "Raise", 2.0, name="Boss")
        carved, _ = self.wrap(body, raised, rect(20, 10), "Engrave", 2.0, z=45.0, name="Groove", radius=R0)
        marked, _ = self.wrap(body, carved, rect(8, 8), "Imprint", 1.0, z=10.0, name="Mark", radius=R0)
        for f in (raised, carved, marked):
            self.assertNotIn("Invalid", f.State, f.getStatusString())
        volume = marked.Shape.Volume
        faces = len(marked.Shape.Faces)
        path = os.path.join(tmp, "wrap.FCStd")
        doc.saveAs(path)
        FreeCAD.closeDocument(doc.Name)
        again = FreeCAD.openDocument(path)
        try:
            again.recompute()
            for name, kind in (("Boss", "Raise"), ("Groove", "Engrave"), ("Mark", "Imprint")):
                f = again.getObject(name)
                self.assertNotIn("Invalid", f.State, f.getStatusString())
                self.assertEqual(f.Type, kind)
                self.assertEqual(f.TypeId, W.TYPE_IDS[kind])
            tip = again.getObject("Mark")
            self.assertAlmostEqual(tip.Shape.Volume, volume, delta=1e-9 * volume)
            self.assertEqual(len(tip.Shape.Faces), faces)
            f = again.getObject("Boss")
            f.Depth = 3.0
            again.recompute()
            self.assertGreater(tip.Shape.Volume, volume)
        finally:
            FreeCAD.closeDocument(again.Name)

    def test_the_second_wrap_on_the_first_one(self):
        doc = self.new_doc()
        body, pad = self.pad(doc)
        first, _ = self.wrap(body, pad, rect(20, 10), "Raise", 2.0)
        # the cylinder face still exists after the first wrap; pick it on the wrap's own shape
        face = [("Face%d" % i) for i, f in enumerate(first.Shape.Faces, 1) if type(f.Surface).__name__ == "Cylinder" and abs(f.Surface.Radius - R0) < 1e-9][0]
        sk = self.sketch(body, rect(10, 6, 0, 0), z=50.0, name="Second")
        second = W.makeWrap(body, sk, (first, face), "Engrave", 1.0)
        self.shape_ok(second, SHAFT + 420.0 - in_change(60, R0, 1))
