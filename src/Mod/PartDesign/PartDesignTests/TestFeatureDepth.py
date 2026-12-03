# SPDX-License-Identifier: LGPL-2.1-or-later
"""Tests for dome, rib and indent (cad-fork G15 slice 3a). Truth is by construction: the spherical-cap and
ellipsoid volume formulas, wall and box volumes and the offset closed forms, never the module's output."""

import math
import os
import tempfile
import unittest

import FreeCAD
import Part
import Sketcher

import PartDesignFeatures as PF

V = FreeCAD.Vector
TOL = 1e-6


def cap_volume(r, h):
    big_r = (r * r + h * h) / (2 * h)
    return math.pi * h * h * (3 * big_r - h) / 3


class FeatureCase(unittest.TestCase):
    def setUp(self):
        self.doc = FreeCAD.newDocument("FeatureDepth")

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)

    # ---- builders
    def cylinder(self, name="Body", plane="XY_Plane", length=5.0, radius=10.0):
        body = self.doc.addObject("PartDesign::Body", name)
        sk = body.newObject("Sketcher::SketchObject", name + "Sketch")
        origin = [o for o in body.Origin.OriginFeatures if o.Role == plane][0]
        sk.AttachmentSupport = [(origin, "")]
        sk.MapMode = "FlatFace"
        sk.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), radius))
        sk.addConstraint(Sketcher.Constraint("Radius", 0, radius))
        sk.addConstraint(Sketcher.Constraint("Coincident", 0, 3, -1, 1))
        pad = body.newObject("PartDesign::Pad", name + "Pad")
        pad.Profile = sk
        pad.Length = length
        self.doc.recompute()
        return body, pad

    def box(self, name="Target", size=(40, 20, 10), at=(0, 0, 0)):
        body = self.doc.addObject("PartDesign::Body", name)
        box = body.newObject("PartDesign::AdditiveBox", name + "Box")
        box.Length, box.Width, box.Height = size
        box.Placement = FreeCAD.Placement(V(*at), FreeCAD.Rotation())
        self.doc.recompute()
        return body, box

    def pocketed(self):
        """Box (0,0,0)-(44,24,12) with a pocket x 2..42, y 2..22 from z=2 up: volume 4672."""
        body, box = self.box("RibBody", (44, 24, 12))
        pocket = body.newObject("PartDesign::SubtractiveBox", "Pocket")
        pocket.Length, pocket.Width, pocket.Height = 40, 20, 10
        pocket.Placement = FreeCAD.Placement(V(2, 2, 2), FreeCAD.Rotation())
        self.doc.recompute()
        self.assertAlmostEqual(body.Shape.Volume, 4672.0, delta=TOL)
        return body

    def line_sketch(self, body, placement, p0, p1, name="RibSketch"):
        sk = body.newObject("Sketcher::SketchObject", name)
        sk.Placement = placement
        sk.addGeometry(Part.LineSegment(V(*p0), V(*p1)))
        self.doc.recompute()
        return sk

    def sketch_y12(self, body, p0=(10, 7), p1=(30, 7)):
        """A sketch on the plane y = 12: local x is global x, local y is global z, normal -Y."""
        return self.line_sketch(body, FreeCAD.Placement(V(0, 12, 0), FreeCAD.Rotation(V(1, 0, 0), 90)), (*p0, 0), (*p1, 0))

    def sketch_z12(self, body):
        return self.line_sketch(body, FreeCAD.Placement(V(0, 0, 12), FreeCAD.Rotation()), (10, 12, 0), (30, 12, 0))

    # ---- checks
    def good(self, fp, volume, tol=TOL):
        self.assertNotIn("Invalid", fp.State, fp.getStatusString())
        self.assertFalse(fp.Shape.isNull())
        self.assertTrue(fp.Shape.isValid())
        self.assertEqual(len(fp.Shape.Solids), 1)
        self.assertAlmostEqual(fp.Shape.Volume, volume, delta=tol)
        self.assertGreater(len(fp.Shape.ElementMap), 0)

    def refused(self, fp, message):
        self.assertIn("Invalid", fp.State)
        self.assertIn(message, fp.getStatusString())
        self.assertTrue(fp.Shape.isNull())

    def two_boxes(self):
        target, _ = self.box("Target", (40, 20, 10))
        tool, _ = self.box("ToolBody", (10, 10, 10))
        tool.Placement = FreeCAD.Placement(V(15, 5, 5), FreeCAD.Rotation())
        self.doc.recompute()
        return target, tool

    def removed(self, fp, base=8000.0):
        self.assertNotIn("Invalid", fp.State, fp.getStatusString())
        return base - fp.Shape.Volume


class TestFeatureDepth(FeatureCase):
    # ------------------------------------------------------------------ dome
    def test_dome_spherical(self):
        body, pad = self.cylinder()
        self.assertAlmostEqual(pad.Shape.Volume, 1570.796327, delta=TOL)
        top = [i for i, f in enumerate(pad.Shape.Faces) if abs(f.CenterOfMass.z - 5) < 1e-9][0]
        d = PF.makeDome(body, (pad, "Face%d" % (top + 1)), 3)
        self.good(d, 2056.172392)
        self.assertEqual(body.Tip, d)
        self.assertEqual(d.TypeId, "PartDesign::FeatureAdditivePython")
        self.assertAlmostEqual(d.AddSubShape.Volume, cap_volume(10, 3), delta=TOL)
        d.Height = 10
        self.doc.recompute()
        self.good(d, 3665.191429)  # a hemisphere
        d.Height = 3
        self.doc.recompute()
        self.good(d, 2056.172392)

    def top_face(self, pad, z):
        return "Face%d" % ([i for i, f in enumerate(pad.Shape.Faces) if abs(f.CenterOfMass.z - z) < 1e-9][0] + 1)

    def test_dome_elliptical(self):
        body, pad = self.cylinder()
        face = (pad, self.top_face(pad, 5))
        for h, truth in ((3, 2199.114858), (10, 3665.191429), (12, 4084.070450)):
            d = PF.makeDome(body, face, h, elliptical=True, name="E%d" % h)
            self.good(d, truth)
            self.assertAlmostEqual(d.AddSubShape.Volume, 2.0 / 3.0 * math.pi * 100 * h, delta=TOL)
            self.doc.removeObject(d.Name)
            self.doc.recompute()

    def test_dent(self):
        body, pad = self.cylinder(length=15)
        d = PF.makeDome(body, (pad, self.top_face(pad, 15)), 3, reverse=True)
        self.assertEqual(d.TypeId, "PartDesign::FeatureSubtractivePython")
        self.good(d, 4227.012915)
        self.assertAlmostEqual(pad.Shape.Volume - d.Shape.Volume, cap_volume(10, 3), delta=TOL)

    def test_dome_and_dent_on_both_ends_along_x(self):
        body, pad = self.cylinder("Rod", plane="YZ_Plane", length=15)
        ends = {}
        for i, f in enumerate(pad.Shape.Faces):
            if type(f.Surface).__name__ == "Plane":
                ends["Face%d" % (i + 1)] = f.CenterOfMass.x
        self.assertEqual(len(ends), 2)
        for face, x in ends.items():
            dome = PF.makeDome(body, (pad, face), 3, name="Dome")
            self.good(dome, 5197.765045)
            bb = dome.Shape.BoundBox
            lo, hi = min(ends.values()), max(ends.values())
            if x == hi:
                self.assertAlmostEqual(bb.XMax, hi + 3, delta=1e-6)
                self.assertAlmostEqual(bb.XMin, lo, delta=1e-6)
            else:
                self.assertAlmostEqual(bb.XMin, lo - 3, delta=1e-6)
                self.assertAlmostEqual(bb.XMax, hi, delta=1e-6)
            self.doc.removeObject(dome.Name)
            self.doc.recompute()
            dent = PF.makeDome(body, (pad, face), 3, reverse=True, name="Dent")
            self.good(dent, 4227.012915)
            bb = dent.Shape.BoundBox
            self.assertAlmostEqual(bb.XMax - bb.XMin, 15, delta=1e-6)
            self.doc.removeObject(dent.Name)
            self.doc.recompute()

    def test_dome_refusals(self):
        body, pad = self.cylinder()
        top = (pad, self.top_face(pad, 5))
        side = [i for i, f in enumerate(pad.Shape.Faces) if type(f.Surface).__name__ == "Cylinder"][0]
        for args, kw, message in (
            (((pad, "Face%d" % (side + 1)), 3), {}, "the face is not planar"),
            ((top, 12), {}, "exceeds the face radius"),
            ((top, 0), {}, "dome height must be positive"),
            ((top, 8), {"reverse": True}, "the dent leaves the solid"),
        ):
            fp = PF.makeDome(body, *args, **kw)
            self.refused(fp, message)
            self.doc.removeObject(fp.Name)  # a failed feature stops the ones after it
            self.doc.recompute()
        rect, rbox = self.box("Rect", (40, 20, 10))
        ztop = [i for i, f in enumerate(rbox.Shape.Faces) if abs(f.CenterOfMass.z - 10) < 1e-9][0]
        self.refused(PF.makeDome(rect, (rbox, "Face%d" % (ztop + 1)), 3), "the face is not a single circle")

    def test_dome_in_a_placed_body(self):
        body, pad = self.cylinder()
        body.Placement = FreeCAD.Placement(V(7, -3, 11), FreeCAD.Rotation(V(1, 2, 3), 37))
        d = PF.makeDome(body, (pad, self.top_face(pad, 5)), 3)
        self.good(d, 2056.172392, 1e-9 * 2056.17)

    # ------------------------------------------------------------------ indent
    def test_indent_intersection(self):
        target, tool = self.two_boxes()
        ind = PF.makeIndent(target, tool, clearance=0.5)
        binder = ind.Tool
        self.assertEqual(binder.TypeId, "PartDesign::SubShapeBinder")
        self.assertEqual(binder.getParentGeoFeatureGroup(), target)
        self.assertEqual(ind.TypeId, "PartDesign::FeatureSubtractivePython")
        self.good(ind, 8000 - 665.5)
        self.assertEqual(target.Tip, ind)
        for c, truth in ((1, 864.0), (2, 1372.0), (0.5, 665.5)):
            ind.Clearance = c
            self.doc.recompute()
            self.good(ind, 8000 - truth)

    def test_indent_arc(self):
        target, tool = self.two_boxes()
        ind = PF.makeIndent(target, tool, clearance=0.5, join="Arc")
        for c, truth in ((0.5, 662.042772), (1, 849.218285), (2, 1305.250720)):
            ind.Clearance = c
            self.doc.recompute()
            self.good(ind, 8000 - truth)

    def test_indent_sphere(self):
        target, _ = self.box("Target")
        tool = self.doc.addObject("PartDesign::Body", "Ball")
        ball = tool.newObject("PartDesign::AdditiveSphere", "BallSphere")
        ball.Radius = 6
        tool.Placement = FreeCAD.Placement(V(20, 10, 11), FreeCAD.Rotation())
        self.doc.recompute()
        ind = PF.makeIndent(target, tool, clearance=1)
        self.good(ind, 8000 - 565.486678)

    def test_indent_wrap_and_zero_clearance(self):
        target, tool = self.two_boxes()
        ind = PF.makeIndent(target, tool, clearance=0.5, thickness=1)
        self.good(ind, 7767.5)
        ind.Thickness = 0
        ind.Clearance = 0
        self.doc.recompute()
        self.good(ind, 7500.0)

    def test_indent_follows_a_moved_tool_body(self):
        target, tool = self.two_boxes()
        ind = PF.makeIndent(target, tool, clearance=0)
        self.good(ind, 7500.0)
        tool.Placement = FreeCAD.Placement(V(15, 5, 8), FreeCAD.Rotation())
        self.doc.recompute()
        self.good(ind, 8000 - 200.0)
        self.assertEqual(len([o for o in target.Group if o.TypeId == "PartDesign::SubShapeBinder"]), 1)

    def test_indent_accepts_a_binder(self):
        target, tool = self.two_boxes()
        binder = target.newObject("PartDesign::SubShapeBinder", "MyBinder")
        binder.Support = [(tool, "")]
        self.doc.recompute()
        ind = PF.makeIndent(target, binder)
        self.assertEqual(ind.Tool, binder)
        self.good(ind, 7500.0)
        with self.assertRaises(ValueError):
            PF.makeIndent(target, self.doc.addObject("App::Origin", "Nope"))

    def test_indent_refusals(self):
        target, tool = self.two_boxes()
        far = PF.makeIndent(target, tool, clearance=0.5, name="Far")
        tool.Placement = FreeCAD.Placement(V(100, 0, 0), FreeCAD.Rotation())
        self.doc.recompute()
        self.refused(far, "the tool does not touch the target")
        tool.Placement = FreeCAD.Placement(V(15, 5, 5), FreeCAD.Rotation())
        self.doc.recompute()
        self.good(far, 8000 - 665.5)  # the refusal is lifted when the tool comes back
        self.doc.removeObject(far.Name)
        self.doc.recompute()
        for kw, name in (({"clearance": -1}, "Neg"), ({"thickness": -1}, "Neg2")):
            fp = PF.makeIndent(target, tool, name=name, **kw)
            self.refused(fp, "must not be negative")
            self.doc.removeObject(fp.Name)
            self.doc.recompute()
        empty = self.doc.addObject("PartDesign::Body", "Empty")
        self.refused(PF.makeIndent(target, empty, name="E"), "tool has no solid")

    # ------------------------------------------------------------------ rib
    def added(self, rib):
        """The material the rib adds: its result minus the base."""
        return rib.Shape.cut(rib.BaseFeature.Shape)

    def test_rib_parallel_wall_to_wall(self):
        body = self.pocketed()
        sk = self.sketch_y12(body)
        rib = PF.makeRib(body, sk, 3, reverse=True)
        self.good(rib, 4672 + 600.0)
        self.assertEqual(rib.TypeId, "PartDesign::FeatureAdditivePython")
        self.assertEqual(body.Tip, rib)
        self.assertGreaterEqual(rib.AddSubShape.Volume, 600.0)  # the tool also holds the part inside the walls
        bb = self.added(rib).BoundBox  # x 2..42 (the pocket), z 2..7, y 10.5..13.5
        self.assertAlmostEqual(bb.ZMin, 2.0, delta=1e-6)
        self.assertAlmostEqual(bb.ZMax, 7.0, delta=1e-6)
        self.assertAlmostEqual(bb.YMin, 10.5, delta=1e-6)
        self.assertAlmostEqual(bb.YMax, 13.5, delta=1e-6)

    def test_rib_ends_not_extended(self):
        body = self.pocketed()
        rib = PF.makeRib(body, self.sketch_y12(body), 3, reverse=True, extend_ends=False)
        self.good(rib, 4672 + 300.0)

    def test_rib_draft(self):
        body = self.pocketed()
        rib = PF.makeRib(body, self.sketch_y12(body), 3, reverse=True)
        for deg, truth in ((2, 634.920769), (5, 687.488664), (10, 776.326981)):
            rib.Draft = deg
            self.doc.recompute()
            self.good(rib, 4672 + truth)
            self.assertAlmostEqual(truth, 40 * 5 * (3 + 5 * math.tan(math.radians(deg))), delta=1e-6)

    def test_rib_thickness_and_sides(self):
        body = self.pocketed()
        sk = self.sketch_y12(body)
        rib = PF.makeRib(body, sk, 4, reverse=True)
        self.good(rib, 4672 + 800.0)
        rib.Thickness = 6
        self.doc.recompute()
        self.good(rib, 4672 + 1200.0)
        rib.Thickness = 3
        n = sk.Placement.Rotation.multVec(V(0, 0, 1))  # -Y
        self.assertAlmostEqual(n.y, -1.0, delta=1e-12)
        for side, lo, hi in (("One", 9.0, 12.0), ("Other", 12.0, 15.0), ("Both", 10.5, 13.5)):
            rib.Side = side
            self.doc.recompute()
            self.good(rib, 4672 + 600.0)
            bb = self.added(rib).BoundBox
            self.assertAlmostEqual(bb.YMin, lo, delta=1e-6, msg=side)
            self.assertAlmostEqual(bb.YMax, hi, delta=1e-6, msg=side)

    def test_rib_normal_direction(self):
        body = self.pocketed()
        rib = PF.makeRib(body, self.sketch_z12(body), 3, direction="Normal", reverse=True)
        self.good(rib, 4672 + 1200.0)
        bb = self.added(rib).BoundBox
        self.assertAlmostEqual(bb.YMin, 10.5, delta=1e-6)
        self.assertAlmostEqual(bb.ZMin, 2.0, delta=1e-6)
        rib.Side = "One"  # d = +Y for this sketch
        self.doc.recompute()
        self.good(rib, 4672 + 1200.0)
        self.assertAlmostEqual(self.added(rib).BoundBox.YMin, 12.0, delta=1e-6)

    def test_rib_reverse_toward_the_open_top_is_refused(self):
        body = self.pocketed()
        rib = PF.makeRib(body, self.sketch_y12(body), 3)  # grows toward +Z
        self.refused(rib, "rib does not meet the body")

    def test_rib_refusals(self):
        body = self.pocketed()
        sk = self.sketch_y12(body)
        cases = []
        far = self.line_sketch(body, FreeCAD.Placement(V(0, 100, 0), FreeCAD.Rotation(V(1, 0, 0), 90)), (10, 7, 0), (30, 7, 0), "Far")
        two = self.sketch_y12(body)
        two.addGeometry(Part.LineSegment(V(10, 9, 0), V(30, 9, 0)))
        arc = self.line_sketch(body, sk.Placement, (0, 0, 0), (1, 0, 0), "ArcSketch")
        arc.delGeometry(0)
        arc.addGeometry(Part.ArcOfCircle(Part.Circle(V(20, 7, 0), V(0, 0, 1), 5), 0, 3.0))
        empty = body.newObject("Sketcher::SketchObject", "EmptySketch")
        self.doc.recompute()
        for sketch, kw, message in (
            (two, {}, "single straight line"),
            (arc, {}, "single straight line"),
            (empty, {}, "single straight line"),
            (sk, {"thickness": 0}, "thickness must be positive"),
            (sk, {"draft": 45}, "draft angle"),
            (sk, {"draft": -1}, "draft angle"),
            (sk, {"draft": 5, "direction": "Normal"}, "draft angle"),
            (far, {}, "rib is outside the body"),
        ):
            kw.setdefault("thickness", 3)
            kw.setdefault("reverse", True)
            thick = kw.pop("thickness")
            rib = PF.makeRib(body, sketch, thick, **kw)
            self.refused(rib, message)
            self.doc.removeObject(rib.Name)
            self.doc.recompute()

    def test_rib_on_a_body_of_two_solids_is_refused_as_not_connected(self):
        body, box = self.box("Two", (30, 20, 10))
        gap = body.newObject("PartDesign::SubtractiveBox", "Gap")
        gap.Length, gap.Width, gap.Height = 10, 20, 10
        gap.Placement = FreeCAD.Placement(V(10, 0, 0), FreeCAD.Rotation())
        self.doc.recompute()
        self.assertEqual(len(body.Shape.Solids), 2)
        sk = self.line_sketch(body, FreeCAD.Placement(V(0, 10, 0), FreeCAD.Rotation(V(1, 0, 0), 90)), (1, 5, 0), (9, 5, 0), "Side")
        rib = PF.makeRib(body, sk, 2, reverse=True, extend_ends=False)
        self.refused(rib, "rib is not connected to the body")

    def test_rib_edit_and_placement(self):
        place = FreeCAD.Placement(V(5, -3, 12), FreeCAD.Rotation(V(1, 2, 3), 50))
        body = self.pocketed()
        body.Placement = place
        rib = PF.makeRib(body, self.sketch_y12(body), 3, reverse=True)
        self.good(rib, 4672 + 600.0, 1e-9 * 5272)
        rib.Thickness = 6
        self.doc.recompute()
        self.good(rib, 4672 + 1200.0, 1e-9 * 5872)

    def test_rib_save_and_reopen(self):
        body = self.pocketed()
        PF.makeRib(body, self.sketch_y12(body), 3, reverse=True, draft=5)
        path = os.path.join(tempfile.mkdtemp(), "rib.FCStd")
        self.doc.saveAs(path)
        FreeCAD.closeDocument(self.doc.Name)
        doc = FreeCAD.openDocument(path)
        try:
            for o in doc.Objects:
                o.touch()
            doc.recompute()
            rib = doc.getObject("Rib")
            self.assertIsInstance(rib.Proxy, PF.Rib)
            self.assertNotIn("Invalid", rib.State)
            self.assertAlmostEqual(rib.Shape.Volume - 4672.0, 687.488664, delta=TOL)
        finally:
            FreeCAD.closeDocument(doc.Name)
            self.doc = FreeCAD.newDocument("FeatureDepth")

    # ------------------------------------------------------------------ repair R1
    def circle_pocket_pad(self, depth=2):
        """Pad r10 L5 with a pocket r12 `depth` from the top: the pad's old top face is cut away."""
        body, pad = self.cylinder()
        face = (pad, self.top_face(pad, 5))
        sk = body.newObject("Sketcher::SketchObject", "PocketSketch")
        sk.Placement = FreeCAD.Placement(V(0, 0, 5), FreeCAD.Rotation())
        sk.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), 12))
        return body, pad, face, sk

    def test_dome_on_a_face_that_leaves_two_solids_is_refused(self):
        body, pad, face, sk = self.circle_pocket_pad()
        pocket = body.newObject("PartDesign::Pocket", "Pocket")
        pocket.Profile = sk
        pocket.Length = 2
        self.doc.recompute()
        self.assertEqual(len(pocket.Shape.Solids), 1)
        dome = PF.makeDome(body, face, 3)
        self.refused(dome, "the dome is not connected to the body")

    def test_dome_that_adds_nothing_is_refused(self):
        body, pad = self.cylinder()
        face = (pad, self.top_face(pad, 5))
        sk = body.newObject("Sketcher::SketchObject", "Top")
        sk.Placement = FreeCAD.Placement(V(0, 0, 5), FreeCAD.Rotation())
        sk.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), 10))
        pad2 = body.newObject("PartDesign::Pad", "Pad2")
        pad2.Profile = sk
        pad2.Length = 5
        self.doc.recompute()
        self.refused(PF.makeDome(body, face, 3), "the dome adds nothing")

    def test_indent_that_splits_the_target_is_refused(self):
        target, _ = self.box("Target", (40, 20, 10))
        tool, _ = self.box("Slot", (4, 20, 10))
        tool.Placement = FreeCAD.Placement(V(18, 0, 0), FreeCAD.Rotation())
        self.doc.recompute()
        self.refused(PF.makeIndent(target, tool), "the indent splits the target")

    def test_indent_refuses_the_target_itself_and_a_non_body(self):
        target, tool = self.two_boxes()
        n = len(self.doc.Objects)
        with self.assertRaises(ValueError) as cm:
            PF.makeIndent(target, target)
        self.assertIn("the tool is the target body", str(cm.exception))
        binder = target.newObject("PartDesign::SubShapeBinder", "Self")
        binder.Support = [(target, "")]
        n = len(self.doc.Objects)
        with self.assertRaises(ValueError) as cm:
            PF.makeIndent(target, binder)
        self.assertIn("the tool is the target body", str(cm.exception))
        self.assertEqual(len(self.doc.Objects), n)
        with self.assertRaises(ValueError):
            PF.makeIndent(self.doc.addObject("App::Part", "NotABody"), tool)
        with self.assertRaises(ValueError):
            PF.makeIndent(None, tool)

    def test_indent_refuses_a_tool_that_contains_the_target_body(self):
        """Repair R0: an App::Part holding the target is not a tool, as a binder support or as ``tool``."""
        target, tool = self.two_boxes()
        part = self.doc.addObject("App::Part", "Holder")
        part.addObject(target)
        part.addObject(tool)
        self.doc.recompute()
        n = len(self.doc.Objects)
        with self.assertRaises(ValueError) as cm:
            PF.makeIndent(target, part)
        self.assertIn("the tool contains the target body", str(cm.exception))
        self.assertEqual(len(self.doc.Objects), n)
        binder = target.newObject("PartDesign::SubShapeBinder", "Holding")
        binder.Support = [(part, "")]
        self.doc.recompute()
        fp = PF.makeIndent(target, binder, clearance=0.5)
        self.refused(fp, "the tool contains the target body")
        # a binder of the other body alone still works
        self.doc.removeObject(fp.Name)
        self.doc.removeObject(binder.Name)
        self.doc.recompute()
        ok = PF.makeIndent(target, tool, clearance=0.5, name="Fine")
        self.good(ok, 8000 - 665.5)

    def test_binder_support_of_a_nested_group_is_refused(self):
        target, tool = self.two_boxes()
        outer = self.doc.addObject("App::Part", "Outer")
        inner = self.doc.addObject("App::DocumentObjectGroup", "Inner")
        outer.addObject(inner)
        inner.addObject(target)
        self.doc.recompute()
        with self.assertRaises(ValueError) as cm:
            PF.makeIndent(target, outer)
        self.assertIn("the tool contains the target body", str(cm.exception))

    # ------------------------------------------------------------------ general
    def test_placement_of_the_target_body(self):
        place = FreeCAD.Placement(V(13, -8, 21), FreeCAD.Rotation(V(1, 2, 3), 41))
        body, pad = self.cylinder()
        body.Placement = place
        d = PF.makeDome(body, (pad, self.top_face(pad, 5)), 3)
        self.good(d, 2056.172392, 1e-9 * 2056.172392)
        target, tool = self.two_boxes()
        target.Placement = place
        tool.Placement = place.multiply(FreeCAD.Placement(V(15, 5, 5), FreeCAD.Rotation()))
        self.doc.recompute()
        ind = PF.makeIndent(target, tool, clearance=1)
        self.good(ind, 8000 - 864.0, 1e-9 * 7136)
        # moved after the feature exists: the target and the tool body move together
        shift = FreeCAD.Placement(V(-30, 4, 9), FreeCAD.Rotation(V(0, 1, 1), 63))
        target.Placement = shift.multiply(place)
        tool.Placement = shift.multiply(tool.Placement)
        self.doc.recompute()
        self.good(ind, 8000 - 864.0, 1e-9 * 7136)

    def test_save_and_reopen_restores_the_proxies(self):
        body, pad = self.cylinder(length=15)
        PF.makeDome(body, (pad, self.top_face(pad, 15)), 3, name="Dome")
        target, tool = self.two_boxes()
        PF.makeIndent(target, tool, clearance=1)
        path = os.path.join(tempfile.mkdtemp(), "features.FCStd")
        self.doc.saveAs(path)
        name = self.doc.Name
        FreeCAD.closeDocument(name)
        doc = FreeCAD.openDocument(path)
        try:
            for o in doc.Objects:
                o.touch()
            doc.recompute()
            for n, v in (("Dome", 5197.765045), ("Indent", 8000 - 864.0)):
                o = doc.getObject(n)
                self.assertIsInstance(o.Proxy, PF.Dome if n == "Dome" else PF.Indent)
                self.assertNotIn("Invalid", o.State)
                self.assertAlmostEqual(o.Shape.Volume, v, delta=TOL)
        finally:
            FreeCAD.closeDocument(doc.Name)
            self.doc = FreeCAD.newDocument("FeatureDepth")

    def test_fillet_on_an_original_edge_survives_a_parameter_edit(self):
        body, pad = self.cylinder(length=15)
        d = PF.makeDome(body, (pad, self.top_face(pad, 15)), 3)
        bottom = [i for i, e in enumerate(d.Shape.Edges) if abs(e.CenterOfMass.z) < 1e-9 and e.Length > 60][0]
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (d, ["Edge%d" % (bottom + 1)])
        fillet.Radius = 1
        self.doc.recompute()
        self.assertNotIn("Invalid", fillet.State)
        before = fillet.Shape.Volume
        d.Height = 8
        self.doc.recompute()
        self.assertNotIn("Invalid", fillet.State, fillet.getStatusString())
        self.assertAlmostEqual(before - fillet.Shape.Volume + (cap_volume(10, 8) - cap_volume(10, 3)) , 0.0, delta=1e-6)

    def test_features_use_the_view_proxy_only_in_the_gui(self):
        body, pad = self.cylinder()
        dome = PF.makeDome(body, (pad, self.top_face(pad, 5)), 3)
        rbody = self.pocketed()
        rib = PF.makeRib(rbody, self.sketch_y12(rbody), 3, reverse=True)
        target, tool = self.two_boxes()
        ind = PF.makeIndent(target, tool, clearance=1)
        for fp, cls in ((dome, PF.ViewProviderDome), (rib, PF.ViewProviderRib), (ind, PF.ViewProviderIndent)):
            if FreeCAD.GuiUp:
                self.assertIsInstance(fp.ViewObject.Proxy, cls)
            else:
                self.assertIsNone(getattr(fp, "ViewObject", None))


if __name__ == "__main__":
    unittest.main()
