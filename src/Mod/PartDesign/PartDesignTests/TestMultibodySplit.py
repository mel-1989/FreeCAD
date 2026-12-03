# SPDX-License-Identifier: LGPL-2.1-or-later
"""Tests for the multibody split (cad-fork G15 slice 1): split_shape, the Split body feature and
pieceToBody. Truth is by construction (box, cylinder and plane volumes), never the module's output."""

import math
import os
import tempfile
import unittest

import FreeCAD
import Part

import PartDesignMultibody as MB
from PartDesignMultibody import _body_of

V = FreeCAD.Vector
REL = 1e-9


def near(a, b, rel=REL):
    return abs(a - b) <= rel * max(abs(a), abs(b), 1.0)


def plane_face(point, normal, size=1000.0):
    """A large planar face through ``point`` with ``normal``."""
    n = V(normal)
    n.normalize()
    face = Part.makePlane(size, size, V(0, 0, 0), V(0, 0, 1))
    face.translate(V(-size / 2, -size / 2, 0))
    rot = FreeCAD.Rotation(V(0, 0, 1), n)
    face.Placement = FreeCAD.Placement(V(point), rot).multiply(face.Placement)
    return face


class TestSplitShape(unittest.TestCase):
    """The headless API."""

    def setUp(self):
        self.box = Part.makeBox(40, 20, 10)  # 8000 mm3

    def volumes(self, pieces):
        return [p.Volume for p in pieces]

    def assertTruth(self, pieces, truth):
        self.assertEqual(len(pieces), len(truth))
        for p, t in zip(pieces, truth):
            self.assertTrue(p.isValid())
            self.assertTrue(near(p.Volume, t), "%r != %r" % (p.Volume, t))

    def test_one_plane(self):
        pieces = MB.split_shape(self.box, [plane_face(V(15, 0, 0), V(1, 0, 0))])
        self.assertTruth(pieces, [3000.0, 5000.0])

    def test_two_parallel_planes(self):
        tools = [plane_face(V(10, 0, 0), V(1, 0, 0)), plane_face(V(30, 0, 0), V(1, 0, 0))]
        pieces = MB.split_shape(self.box, tools)
        self.assertTruth(pieces, [2000.0, 4000.0, 2000.0])

    def test_two_crossing_planes(self):
        tools = [plane_face(V(10, 0, 0), V(1, 0, 0)), plane_face(V(0, 5, 0), V(0, 1, 0))]
        pieces = MB.split_shape(self.box, tools)
        self.assertEqual(len(pieces), 4)
        self.assertTrue(near(sum(self.volumes(pieces)), 8000.0))

    def test_crossing_planes_exact(self):
        tools = [plane_face(V(10, 0, 0), V(1, 0, 0)), plane_face(V(0, 5, 0), V(0, 1, 0))]
        vols = sorted(self.volumes(MB.split_shape(self.box, tools)))
        truth = sorted([10 * 5 * 10, 30 * 5 * 10, 10 * 15 * 10, 30 * 15 * 10])
        for v, t in zip(vols, truth):
            self.assertTrue(near(v, t))

    def test_skew_plane_halves(self):
        # a plane through the centre with normal (1, 1, 0) halves the box by symmetry
        c = V(20, 10, 5)
        pieces = MB.split_shape(self.box, [plane_face(c, V(1, 1, 0))])
        self.assertEqual(len(pieces), 2)
        self.assertTrue(near(sum(self.volumes(pieces)), 8000.0))
        self.assertTrue(all(p.isValid() for p in pieces))

    def test_cylinder_across_and_along(self):
        cyl = Part.makeCylinder(5, 20)  # axis z, 0..20
        v = math.pi * 25 * 20
        across = MB.split_shape(cyl, [plane_face(V(0, 0, 8), V(0, 0, 1))])
        self.assertTruth(across, [math.pi * 25 * 8, math.pi * 25 * 12])
        along = MB.split_shape(cyl, [plane_face(V(0, 0, 0), V(1, 0, 0))])
        self.assertEqual(len(along), 2)
        self.assertTrue(near(sum(self.volumes(along)), v))
        self.assertTrue(near(along[0].Volume, v / 2))

    def test_holed_plate(self):
        plate = Part.makeBox(40, 20, 4).cut(Part.makeCylinder(4, 4, V(20, 10, 0)))
        pieces = MB.split_shape(plate, [plane_face(V(20, 0, 0), V(1, 0, 0))])
        self.assertEqual(len(pieces), 2)
        self.assertTrue(near(pieces[0].Volume, pieces[1].Volume))
        self.assertTrue(near(sum(self.volumes(pieces)), plate.Volume))

    def test_curved_tool_cylinder_face(self):
        cyl = Part.makeCylinder(8, 30, V(20, 10, -10))
        tool = cyl.Faces[0]
        pieces = MB.split_shape(self.box, [tool])
        inside = math.pi * 64 * 10
        self.assertEqual(len(pieces), 2)
        self.assertTrue(near(sum(self.volumes(pieces)), 8000.0))
        self.assertTrue(any(near(v, inside) for v in self.volumes(pieces)))

    def test_sphere_face_inside(self):
        sph = Part.makeSphere(4, V(20, 10, 5))
        pieces = MB.split_shape(self.box, list(sph.Faces))
        ball = 4.0 / 3.0 * math.pi * 64
        self.assertEqual(len(pieces), 2)
        self.assertTrue(any(near(v, ball) for v in self.volumes(pieces)))
        self.assertTrue(near(sum(self.volumes(pieces)), 8000.0))

    def test_order_rule_and_repeatable(self):
        tools = [plane_face(V(10, 0, 0), V(1, 0, 0)), plane_face(V(30, 0, 0), V(1, 0, 0))]
        a = MB.split_shape(self.box, tools)
        xs = [p.CenterOfMass.x for p in a]
        self.assertEqual(xs, sorted(xs))
        for _ in range(3):
            b = MB.split_shape(self.box, tools)
            self.assertEqual([round(p.Volume, 6) for p in b], [round(p.Volume, 6) for p in a])

    def test_refusals(self):
        far = plane_face(V(15, 0, 0), V(1, 0, 0), 10)
        far.translate(V(0, 100, 0))
        edge_touch = Part.makePlane(10, 10, V(40, -10, 5), V(1, 0, 0))
        cases = [
            [plane_face(V(40, 0, 0), V(1, 0, 0))],  # tangent to a face
            [far],  # misses
            [Part.makePlane(10, 10, V(10, 5, 5), V(1, 0, 0))],  # sheet inside the solid
            [edge_touch],  # touches only along an edge or not at all
        ]
        for tools in cases:
            with self.assertRaises(ValueError):
                MB.split_shape(self.box, tools)
        with self.assertRaises(ValueError):
            MB.split_shape(self.box, [])
        with self.assertRaises(ValueError):
            MB.split_shape(Part.makePlane(5, 5), [plane_face(V(1, 0, 0), V(1, 0, 0))])

    def test_input_not_modified(self):
        tool = plane_face(V(15, 0, 0), V(1, 0, 0))
        before = (self.box.exportBrepToString(), tool.exportBrepToString())
        MB.split_shape(self.box, [tool])
        self.assertEqual(before, (self.box.exportBrepToString(), tool.exportBrepToString()))

    def test_placed_shape_order(self):
        pl = FreeCAD.Placement(V(7, -3, 2), FreeCAD.Rotation(V(1, 2, 3), 40))
        box = Part.makeBox(40, 20, 10)
        box.Placement = pl
        tool = plane_face(V(15, 0, 0), V(1, 0, 0))
        tool.Placement = pl.multiply(tool.Placement)
        pieces = MB.split_shape(box, [tool])
        self.assertEqual(len(pieces), 2)
        self.assertTrue(near(pieces[0].Volume + pieces[1].Volume, 8000.0))
        keys = [MB._order_key(p) for p in pieces]
        self.assertEqual(keys, sorted(keys))


class BodyCase(unittest.TestCase):
    def setUp(self):
        self.doc = FreeCAD.newDocument("MultibodySplit")
        self.body = self.doc.addObject("PartDesign::Body", "Body")
        self.box = self.body.newObject("PartDesign::AdditiveBox", "Box")
        self.box.Length, self.box.Width, self.box.Height = 40, 20, 10
        self.doc.recompute()

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)

    def origin(self, role):
        for o in self.body.Origin.OriginFeatures:
            if o.Role == role:
                return o

    def datum(self, x, body=None):
        body = body or self.body
        o = [f for f in body.Origin.OriginFeatures if f.Role == "YZ_Plane"][0]
        d = body.newObject("PartDesign::Plane", "Datum%g" % x)
        d.AttachmentSupport = [(o, "")]
        d.MapMode = "FlatFace"
        d.AttachmentOffset = FreeCAD.Placement(V(0, 0, x), FreeCAD.Rotation())
        self.doc.recompute()
        return d

    def vol(self, o):
        return o.Shape.Volume


class TestMultibodySplit(BodyCase):
    def test_feature_keep_variants(self):
        d = self.datum(15)
        sp = MB.makeSplit(self.body, [d])
        self.assertEqual(sp.PieceCount, 2)
        self.assertEqual(self.body.Tip, sp)
        self.assertTrue(near(self.body.Shape.Volume, 8000.0))
        self.assertEqual(len(self.body.Shape.Solids), 2)
        for keep, truth in (([1], 3000.0), ([2], 5000.0), ([1, 2], 8000.0), ([], 8000.0)):
            sp.Keep = keep
            self.doc.recompute()
            self.assertEqual(sp.State.count("Invalid"), 0, keep)
            self.assertTrue(near(self.body.Shape.Volume, truth), keep)

    def test_bad_keep_fails_naming_index(self):
        sp = MB.makeSplit(self.body, [self.datum(15)])
        for bad in (0, 3):
            sp.Keep = [bad]
            self.doc.recompute()
            self.assertIn("Invalid", sp.State)
            self.assertIn(str(bad), sp.getStatusString())
        sp.Keep = [1]
        self.doc.recompute()
        self.assertNotIn("Invalid", sp.State)

    def test_tool_move_follows(self):
        d = self.datum(15)
        sp = MB.makeSplit(self.body, [d], keep=[1])
        self.assertTrue(near(self.vol(sp), 3000.0))
        d.AttachmentOffset = FreeCAD.Placement(V(0, 0, 25), FreeCAD.Rotation())
        self.doc.recompute()
        self.assertTrue(near(self.vol(sp), 5000.0))

    def test_divides_nothing_fails(self):
        sp = MB.makeSplit(self.body, [self.datum(100)])
        self.assertIn("Invalid", sp.State)
        self.assertIn("do not divide", sp.getStatusString())
        self.assertTrue(self.body.Shape.isNull() or not near(self.body.Shape.Volume, 8000.0) or "Invalid" in sp.State)

    def test_piece_count_read_only(self):
        sp = MB.makeSplit(self.body, [self.datum(15)])
        self.assertIn("ReadOnly", sp.getPropertyStatus("PieceCount"))

    def test_tool_forms_no_scope_warnings(self):
        # tool 1: the origin XY plane of a body padded symmetrically about it
        mid = self.doc.addObject("PartDesign::Body", "Mid")
        sk = mid.newObject("Sketcher::SketchObject", "Sketch")
        sk.AttachmentSupport = [(mid.Origin.OriginFeatures[3], "")]
        sk.MapMode = "FlatFace"
        pts = [V(0, 0, 0), V(40, 0, 0), V(40, 20, 0), V(0, 20, 0)]
        for i in range(4):
            sk.addGeometry(Part.LineSegment(pts[i], pts[(i + 1) % 4]))
        pad = mid.newObject("PartDesign::Pad", "Pad")
        pad.Profile, pad.Length, pad.SideType = sk, 10, "Symmetric"
        self.doc.recompute()
        xy = [f for f in mid.Origin.OriginFeatures if f.Role == "XY_Plane"][0]
        sp0 = MB.makeSplit(mid, [xy])
        self.assertEqual(sp0.PieceCount, 2)
        self.assertTrue(near(sp0.Shape.Volume, 8000.0))
        self.assertTrue(near(sp0.Shape.Solids[0].Volume, 4000.0))
        sp = MB.makeSplit(self.body, [self.datum(15)])
        self.assertEqual(sp.PieceCount, 2)
        # tool 2: a datum plane in the same body
        sp.Tools = [(self.datum(10), [""])]
        self.doc.recompute()
        self.doc.recompute()
        self.assertEqual(sp.PieceCount, 2)
        # tool 3: a shape binder of a face of another body
        other = self.doc.addObject("PartDesign::Body", "Other")
        ob = other.newObject("PartDesign::AdditiveBox", "OBox")
        ob.Length, ob.Width, ob.Height = 15, 50, 50
        self.doc.recompute()
        sb = self.body.newObject("PartDesign::ShapeBinder", "Binder")
        sb.Support = [(ob, "Face2")]  # Face2 of the other box: its x = 15 face
        self.doc.recompute()
        self.doc.recompute()
        sp.Tools = [(sb, [""])]
        self.doc.recompute()
        self.assertNotIn("Invalid", sp.State, sp.getStatusString())
        # tool 4: a sub shape binder of a Part::Plane
        pp = self.doc.addObject("Part::Plane", "Sheet")
        pp.Length, pp.Width = 100, 100
        pp.Placement = FreeCAD.Placement(V(14, -40, 60), FreeCAD.Rotation(V(0, 1, 0), 90))
        self.doc.recompute()
        ssb = self.body.newObject("PartDesign::SubShapeBinder", "SubBinder")
        ssb.Support = [(pp, "")]
        self.doc.recompute()
        sp.Tools = [(ssb, [""])]
        self.doc.recompute()
        self.assertNotIn("Invalid", sp.State, sp.getStatusString())
        self.assertEqual(sp.PieceCount, 2)
        self.assertTrue(near(sp.Shape.Volume, 8000.0))

    def test_piece_to_body_and_pads(self):
        sp = MB.makeSplit(self.body, [self.datum(15)], keep=[1])
        b1 = MB.pieceToBody(sp, 1)
        b2 = MB.pieceToBody(sp, 2)
        self.assertTrue(near(b1.Shape.Volume, 3000.0))
        self.assertTrue(near(b2.Shape.Volume, 5000.0))
        for b, vol in ((b1, 3000.0), (b2, 5000.0)):
            sk = b.newObject("Sketcher::SketchObject", "Sketch")
            sk.AttachmentSupport = [(b.Origin.OriginFeatures[3], "")]  # XY plane
            sk.MapMode = "FlatFace"
            sk.addGeometry(Part.LineSegment(V(12, 2, 0), V(18, 2, 0)))
            sk.addGeometry(Part.LineSegment(V(18, 2, 0), V(18, 8, 0)))
            sk.addGeometry(Part.LineSegment(V(18, 8, 0), V(12, 8, 0)))
            sk.addGeometry(Part.LineSegment(V(12, 8, 0), V(12, 2, 0)))
            pad = b.newObject("PartDesign::Pad", "Pad")
            pad.Profile = sk
            pad.Length = 4
            pad.Reversed = True
            self.doc.recompute()
            self.assertEqual(len(b.Shape.Solids), 1)
            self.assertTrue(b.Shape.isValid())
        self.assertEqual(len(b1.Shape.Solids), 1)
        self.assertEqual(len(b2.Shape.Solids), 1)
        # moving the tool moves both bases
        d = [o for o in self.body.Group if o.Name.startswith("Datum")][0]
        d.AttachmentOffset = FreeCAD.Placement(V(0, 0, 25), FreeCAD.Rotation())
        self.doc.recompute()
        self.assertTrue(near(b1.BaseFeature.Shape.Volume, 5000.0))
        self.assertTrue(near(b2.BaseFeature.Shape.Volume, 3000.0))

    def test_piece_index_disappears(self):
        d = self.datum(15)
        d2 = self.datum(30)
        sp = MB.makeSplit(self.body, [d, d2])
        self.assertEqual(sp.PieceCount, 3)
        b = MB.pieceToBody(sp, 3)
        self.assertTrue(near(b.Shape.Volume, 2000.0))
        sp.Tools = [(d, [""])]
        self.doc.recompute()
        piece = b.BaseFeature
        self.assertIn("Invalid", piece.State)
        self.assertIn("3", piece.getStatusString())

    def test_reference_survival(self):
        d = self.datum(15)
        sp = MB.makeSplit(self.body, [d], keep=[1, 2])
        b1 = MB.pieceToBody(sp, 2)
        # a fillet on the vertical edge of piece 2 at the far end, found by geometry
        piece = b1.Group[0]  # the body's own BaseFeature object
        edge = None
        for i, e in enumerate(piece.Shape.Edges):
            p0, p1 = e.Vertexes[0].Point, e.Vertexes[-1].Point
            if abs(p0.x - 40) < 1e-6 and abs(p1.x - 40) < 1e-6 and abs(p0.y - 20) < 1e-6 and abs(p1.y - 20) < 1e-6 and abs(p0.z - p1.z) > 1:
                edge = "Edge%d" % (i + 1)
        self.assertIsNotNone(edge)
        fil = b1.newObject("PartDesign::Fillet", "Fillet")
        fil.Base = (piece, [edge])
        fil.Radius = 2
        self.doc.recompute()
        v0 = b1.Shape.Volume
        self.assertTrue(near(v0, 5000.0 - (4 - math.pi) * 10))
        # shift the tool inside the piece: the far edge stays the filleted one
        d.AttachmentOffset = FreeCAD.Placement(V(0, 0, 20), FreeCAD.Rotation())
        self.doc.recompute()
        self.assertTrue(near(b1.Shape.Volume, 4000.0 - (4 - math.pi) * 10))

    def test_persistence(self):
        sp = MB.makeSplit(self.body, [self.datum(15)], keep=[2])
        b = MB.pieceToBody(sp, 1)
        sp_name, b_name = sp.Name, b.Name
        path = os.path.join(tempfile.mkdtemp(), "split.FCStd")
        self.doc.saveAs(path)
        name = self.doc.Name
        FreeCAD.closeDocument(name)
        self.doc = FreeCAD.openDocument(path)
        self.doc.recompute()
        sp2 = self.doc.getObject(sp_name)
        self.assertEqual(sp2.TypeId, "PartDesign::FeaturePython")
        self.assertIsInstance(sp2.Proxy, MB.Split)
        self.assertEqual(sp2.PieceCount, 2)
        self.assertEqual(list(sp2.Keep), [2])
        self.assertTrue(near(sp2.Shape.Volume, 5000.0))
        b2 = self.doc.getObject(b_name)
        self.assertIsInstance(b2.BaseFeature.Proxy, MB.SplitPiece)
        self.assertTrue(near(b2.Shape.Volume, 3000.0))
        self.body = self.doc.getObject("Body")

    def test_placed_body_matches_origin_body(self):
        sp = MB.makeSplit(self.body, [self.datum(15)])
        ref = [(p.Volume, p.CenterOfMass) for p in sp.Shape.Solids]
        pl = FreeCAD.Placement(V(10, 5, -3), FreeCAD.Rotation(V(1, 1, 0), 33))
        self.body.Placement = pl
        self.doc.recompute()
        self.assertEqual(sp.PieceCount, 2)
        got = [(p.Volume, p.CenterOfMass) for p in sp.Shape.Solids]
        for (va, ca), (vb, cb) in zip(got, ref):
            self.assertTrue(near(va, vb))
            self.assertLess((ca - cb).Length, 1e-6)
        # the body's own shape is the same solids moved by the placement
        moved = [pl.multVec(c) for _, c in ref]
        for p, c in zip(self.body.Shape.Solids, moved):
            self.assertLess((p.CenterOfMass - c).Length, 1e-6)

    def test_second_body_fuse_not_forced(self):
        # a Pad on the split body that keeps both pieces fuses them: documented behaviour, pieces go to bodies
        sp = MB.makeSplit(self.body, [self.datum(15)])
        self.assertEqual(len(self.body.Shape.Solids), 2)
        b = MB.pieceToBody(sp, 1)
        self.assertEqual(len(b.Shape.Solids), 1)
        self.assertEqual(len(self.body.Shape.Solids), 2)

    # ---- repair R1: placed bases, piece position, null shape on failure ----

    def place_box(self, x):
        self.box.AttachmentSupport = [(self.origin("XY_Plane"), "")]
        self.box.MapMode = "FlatFace"
        self.box.AttachmentOffset = FreeCAD.Placement(V(x, 0, 0), FreeCAD.Rotation())
        self.doc.recompute()

    def test_offset_additive_box_split_by_datum(self):
        self.place_box(10)
        self.assertTrue(near(self.body.Shape.BoundBox.XMin, 10.0))
        sp = MB.makeSplit(self.body, [self.datum(30)])
        self.assertEqual(sp.State.count("Invalid"), 0, sp.getStatusString())
        self.assertEqual(sp.PieceCount, 2)
        vols = [p.Volume for p in sp.Shape.Solids]
        self.assertTrue(near(vols[0], 4000.0) and near(vols[1], 4000.0), vols)
        bb = [(p.BoundBox.XMin, p.BoundBox.XMax) for p in sp.Shape.Solids]
        self.assertTrue(near(bb[0][0], 10.0) and near(bb[0][1], 30.0) and near(bb[1][0], 30.0) and near(bb[1][1], 50.0), bb)

    def test_offset_box_origin_plane_and_stored_shape(self):
        self.place_box(-20)
        sp = MB.makeSplit(self.body, [self.origin("YZ_Plane")])
        self.assertEqual(sp.PieceCount, 2)
        vols = [p.Volume for p in sp.Shape.Solids]
        self.assertTrue(near(vols[0], 4000.0) and near(vols[1], 4000.0), vols)
        self.assertTrue(near(self.body.Shape.BoundBox.XMin, -20.0) and near(self.body.Shape.BoundBox.XMax, 20.0))

    def test_placed_part_box_base_feature_rotated(self):
        pl = FreeCAD.Placement(V(20, 5, -4), FreeCAD.Rotation(V(0, 0, 1), 90))
        doc = FreeCAD.newDocument("PlacedBase")
        try:
            bf = doc.addObject("Part::Box", "Base")
            bf.Length, bf.Width, bf.Height = 40, 20, 10
            bf.Placement = pl
            body = doc.addObject("PartDesign::Body", "Body")
            body.BaseFeature = bf
            doc.recompute()
            # box x 40 along global +y after the 90 degree turn: y 5..45, x 0..20
            yz = [f for f in body.Origin.OriginFeatures if f.Role == "XZ_Plane"][0]
            d = body.newObject("PartDesign::Plane", "D")
            d.AttachmentSupport = [(yz, "")]
            d.MapMode = "FlatFace"
            d.AttachmentOffset = FreeCAD.Placement(V(0, 0, -25), FreeCAD.Rotation())  # XZ plane normal is -y: y = 25
            doc.recompute()
            sp = MB.makeSplit(body, [d])
            self.assertEqual(sp.State.count("Invalid"), 0, sp.getStatusString())
            self.assertEqual(sp.PieceCount, 2)
            vols = sorted(p.Volume for p in sp.Shape.Solids)
            self.assertTrue(near(vols[0], 4000.0) and near(vols[1], 4000.0), vols)
            self.assertTrue(near(body.Shape.BoundBox.YMin, 5.0) and near(body.Shape.BoundBox.YMax, 45.0), body.Shape.BoundBox)
        finally:
            FreeCAD.closeDocument(doc.Name)

    def test_placed_base_with_hole(self):
        self.place_box(10)
        cy = self.body.newObject("PartDesign::SubtractiveCylinder", "Hole")
        cy.Radius, cy.Height = 2, 10
        cy.AttachmentSupport = [(self.origin("XY_Plane"), "")]
        cy.MapMode = "FlatFace"
        cy.AttachmentOffset = FreeCAD.Placement(V(40, 10, 0), FreeCAD.Rotation())
        self.doc.recompute()
        hole = math.pi * 4 * 10
        sp = MB.makeSplit(self.body, [self.datum(30)])
        self.assertEqual(sp.PieceCount, 2)
        vols = [p.Volume for p in sp.Shape.Solids]
        self.assertTrue(near(vols[0], 4000.0) and near(vols[1], 4000.0 - hole), vols)

    def test_piece_to_body_from_placed_body_keeps_global_position(self):
        pl = FreeCAD.Placement(V(5, -3, 7), FreeCAD.Rotation(V(1, 2, 3), 143))
        self.body.Placement = pl
        self.doc.recompute()
        sp = MB.makeSplit(self.body, [self.datum(15)])
        glob = [p.copy() for p in sp.Shape.Solids]
        for p in glob:
            p.transformShape(pl.toMatrix())
        for i in (1, 2):
            nb = MB.pieceToBody(sp, i)
            piece = nb.BaseFeature
            self.assertEqual(piece.State.count("Invalid"), 0)
            for shape in (piece.Shape, nb.Shape):
                gb = shape.BoundBox
                tb = glob[i - 1].BoundBox
                for a in ("XMin", "XMax", "YMin", "YMax", "ZMin", "ZMax"):
                    self.assertLess(abs(getattr(gb, a) - getattr(tb, a)), 1e-9, (i, a))
                self.assertLess((shape.CenterOfMass - glob[i - 1].CenterOfMass).Length, 1e-9)

    def test_tilted_datum_far_from_origin(self):
        self.body.Placement = FreeCAD.Placement(V(5000, 0, 0), FreeCAD.Rotation())
        self.doc.recompute()
        o = self.origin("YZ_Plane")
        d = self.body.newObject("PartDesign::Plane", "Tilt")
        d.AttachmentSupport = [(o, "")]
        d.MapMode = "FlatFace"
        # a plane through the box's centre (20, 10, 5), tilted 30 degrees about the body z axis
        d.AttachmentOffset = FreeCAD.Placement(V(10, 5, 20), FreeCAD.Rotation(V(0, 1, 0), 30))
        self.doc.recompute()
        sp = MB.makeSplit(self.body, [d])
        self.assertEqual(sp.State.count("Invalid"), 0, sp.getStatusString())
        self.assertEqual(sp.PieceCount, 2)
        vols = [p.Volume for p in sp.Shape.Solids]
        self.assertTrue(near(vols[0] + vols[1], 8000.0))
        # a plane through the centre of a box halves it by symmetry
        self.assertLess(abs(vols[0] - 4000.0), 1e-6, vols)

    def test_failed_features_leave_null_shape(self):
        sp = MB.makeSplit(self.body, [self.datum(15)])
        self.assertFalse(sp.Shape.isNull())
        sp.Keep = [3]
        self.doc.recompute()
        self.assertIn("Invalid", sp.State)
        self.assertTrue(sp.Shape.isNull())
        sp.Keep = []
        self.doc.recompute()
        self.assertFalse(sp.Shape.isNull())
        b2 = MB.pieceToBody(sp, 2)
        piece = b2.BaseFeature
        self.assertFalse(piece.Shape.isNull())
        piece.Index = 9
        self.doc.recompute()
        self.assertIn("Invalid", piece.State)
        self.assertTrue(piece.Shape.isNull())
        piece.Index = 1
        sp.Tools = []
        self.doc.recompute()
        self.assertTrue(sp.Shape.isNull())
        self.assertTrue(piece.Shape.isNull())


class TestMultibodyContainer(BodyCase):
    """Slice 2: the Container frame of SplitPiece and the LinkedSolid of insert into new part."""

    def global_bbox(self, obj):
        s = obj.Shape.copy()
        s.Placement = FreeCAD.Placement()
        s.transformShape(obj.getGlobalPlacement().toMatrix())
        return s.BoundBox

    def assertBoxes(self, a, b, tol):
        for k in ("XMin", "XMax", "YMin", "YMax", "ZMin", "ZMax"):
            self.assertLess(abs(getattr(a, k) - getattr(b, k)), tol, k)

    def nested(self):
        part = self.doc.addObject("App::Part", "Part")
        part.Placement = FreeCAD.Placement(V(100, 0, 0), FreeCAD.Rotation(V(0, 0, 1), 30))
        body = self.doc.addObject("PartDesign::Body", "Nested")
        part.addObject(body)
        box = body.newObject("PartDesign::AdditiveBox", "NestedBox")
        box.Length, box.Width, box.Height = 40, 20, 10
        self.doc.recompute()
        return part, body

    def source_piece_box(self, split, i):
        c = split.Shape.Solids[i].copy()
        c.transformShape(_body_of(split).getGlobalPlacement().toMatrix())
        return c.BoundBox

    def test_container_frame_survives_part_and_body_moves(self):
        part, body = self.nested()
        sp = MB.makeSplit(body, [self.datum(15, body)])
        nb = MB.pieceToBody(sp, 2, container=part)
        piece = nb.BaseFeature
        self.assertEqual(piece.Container, part)
        self.assertEqual(nb.getParentGeoFeatureGroup(), part)
        self.assertEqual(piece.getParentGeoFeatureGroup(), part)
        self.assertBoxes(self.global_bbox(nb), self.source_piece_box(sp, 1), 1e-6)
        part.Placement = FreeCAD.Placement(V(-20, 50, 7), FreeCAD.Rotation(V(1, 1, 0), 70))
        self.doc.recompute()
        self.assertBoxes(self.global_bbox(nb), self.source_piece_box(sp, 1), 1e-6)
        body.Placement = FreeCAD.Placement(V(3, 4, 5), FreeCAD.Rotation(V(0, 1, 0), 20))
        self.doc.recompute()
        self.assertEqual(piece.State.count("Invalid"), 0)
        self.assertBoxes(self.global_bbox(nb), self.source_piece_box(sp, 1), 1e-6)
        self.assertTrue(near(nb.Shape.Volume, 5000.0))

    def test_container_persists_and_empty_container_is_global(self):
        part, body = self.nested()
        sp = MB.makeSplit(body, [self.datum(15, body)])
        nb = MB.pieceToBody(sp, 2, container=part)
        free = MB.pieceToBody(sp, 1)
        self.assertIsNone(free.BaseFeature.Container)
        self.assertEqual(free.getParentGeoFeatureGroup(), None)
        self.assertBoxes(self.global_bbox(free), self.source_piece_box(sp, 0), 1e-6)
        path = os.path.join(tempfile.mkdtemp(), "c.FCStd")
        self.doc.saveAs(path)
        piece_name, body_name = nb.BaseFeature.Name, nb.Name
        FreeCAD.closeDocument(self.doc.Name)
        self.doc = FreeCAD.openDocument(path)
        piece = self.doc.getObject(piece_name)
        self.assertEqual(piece.Container.Name, "Part")
        self.doc.recompute()
        self.assertEqual([o.Name for o in self.doc.Objects if "Invalid" in o.State], [])
        self.assertBoxes(self.global_bbox(self.doc.getObject(body_name)), self.source_piece_box(self.doc.getObject("Split"), 1), 1e-6)

    def test_nested_piece_recomputes_clean(self):
        part, body = self.nested()
        sp = MB.makeSplit(body, [self.datum(15, body)])
        FreeCAD.Console.PrintMessage("")
        MB.pieceToBody(sp, 2, container=part)
        self.doc.recompute()
        self.assertEqual([o.Name for o in self.doc.Objects if "Invalid" in o.State], [])

    def close_reopened(self, reopened):
        """Close the reopened new part and the source it pulled in, and give tearDown a document to close."""
        for name in (reopened.Name, "source"):
            if name in FreeCAD.listDocuments():
                FreeCAD.closeDocument(name)
        self.doc = FreeCAD.newDocument("MultibodySplit")

    def saved_source(self):
        self.src_dir = tempfile.mkdtemp()
        self.src_path = os.path.join(self.src_dir, "source.FCStd")
        self.sp = MB.makeSplit(self.body, [self.datum(15)])
        self.b2 = MB.pieceToBody(self.sp, 2)
        self.doc.saveAs(self.src_path)

    def test_insert_into_new_part_refusals(self):
        with self.assertRaises(ValueError):
            MB.insertIntoNewPart(self.body, os.path.join(tempfile.mkdtemp(), "x.FCStd"))
        self.saved_source()
        empty = self.doc.addObject("PartDesign::Body", "Empty")
        before = len(FreeCAD.listDocuments())
        with self.assertRaises(ValueError):
            MB.insertIntoNewPart(empty, os.path.join(self.src_dir, "x.FCStd"))
        self.assertEqual(len(FreeCAD.listDocuments()), before)
        self.assertFalse(os.path.exists(os.path.join(self.src_dir, "x.FCStd")))

    def test_linked_solid_is_global_follows_edits_and_reopens(self):
        self.saved_source()
        self.body.Placement = FreeCAD.Placement(V(5, -3, 7), FreeCAD.Rotation(V(1, 2, 3), 40))
        self.doc.recompute()
        path = os.path.join(self.src_dir, "new.FCStd")
        new = MB.insertIntoNewPart(self.b2, path)
        nb = new.getObject("Body")
        linked = new.getObject("LinkedSolid")
        self.assertEqual(linked.Proxy.__class__.__name__, "LinkedSolid")
        want = self.global_bbox(self.b2)
        self.assertTrue(near(nb.Shape.Volume, self.b2.Shape.Volume))
        self.assertBoxes(nb.Shape.BoundBox, want, 1e-6)
        # an edit of the source's tool moves the piece; recompute both documents
        tool = [o for o in self.body.Group if o.Name == "Datum15"][0]
        tool.AttachmentOffset = FreeCAD.Placement(V(0, 0, 25), FreeCAD.Rotation())
        self.doc.recompute()
        self.assertTrue(near(self.b2.Shape.Volume, 3000.0))
        new.recompute()
        self.assertTrue(near(nb.Shape.Volume, 3000.0))
        self.assertBoxes(nb.Shape.BoundBox, self.global_bbox(self.b2), 1e-6)
        new.saveAs(path)
        self.doc.save()
        FreeCAD.closeDocument(new.Name)
        FreeCAD.closeDocument(self.doc.Name)
        reopened = FreeCAD.openDocument(path)
        try:
            self.assertIn("source", FreeCAD.listDocuments())  # the source loaded with it
            obj = reopened.getObject("LinkedSolid")
            obj.touch()
            reopened.recompute()
            self.assertEqual(obj.State.count("Invalid"), 0)
            self.assertTrue(near(reopened.getObject("Body").Shape.Volume, 3000.0))
        finally:
            self.close_reopened(reopened)

    def test_linked_solid_without_its_source_fails_loudly(self):
        self.saved_source()
        path = os.path.join(self.src_dir, "new.FCStd")
        new = MB.insertIntoNewPart(self.b2, path)
        self.assertFalse(new.getObject("LinkedSolid").Shape.isNull())
        FreeCAD.closeDocument(new.Name)
        FreeCAD.closeDocument(self.doc.Name)
        os.rename(self.src_path, self.src_path + ".moved")
        reopened = FreeCAD.openDocument(path)
        try:
            obj = reopened.getObject("LinkedSolid")
            obj.touch()
            reopened.recompute()
            self.assertIn("Invalid", obj.State)
            self.assertIn("source", obj.getStatusString().lower())
            self.assertTrue(obj.Shape.isNull())
        finally:
            self.close_reopened(reopened)


    def test_boolean_with_the_piece_body_has_no_cycle_and_follows_the_body(self):
        sp = MB.makeSplit(self.body, [self.datum(15)])
        nb = MB.pieceToBody(sp, 2)
        cut = self.body.newObject("PartDesign::Boolean", "Cut")
        cut.Type = "Cut"
        cut.setObjects([nb])
        self.doc.recompute()
        self.assertEqual([o.Name for o in self.doc.Objects if "Invalid" in o.State], [])
        self.assertTrue(near(cut.Shape.Volume, 3000.0))
        self.body.Placement = FreeCAD.Placement(V(7, 8, 9), FreeCAD.Rotation(V(0, 0, 1), 25))
        self.doc.recompute()
        want = sp.Shape.Solids[1].copy()
        want.transformShape(self.body.getGlobalPlacement().toMatrix())
        got = nb.Shape.BoundBox
        for k in ("XMin", "XMax", "YMin", "YMax", "ZMin", "ZMax"):
            self.assertLess(abs(getattr(got, k) - getattr(want.BoundBox, k)), 1e-6, k)


    def test_linked_solid_follows_the_containers_of_the_source(self):
        self.src_dir = tempfile.mkdtemp()
        part = self.doc.addObject("App::Part", "P")
        part.addObject(self.body)
        self.doc.recompute()
        self.doc.saveAs(os.path.join(self.src_dir, "source.FCStd"))
        new = MB.insertIntoNewPart(self.body, os.path.join(self.src_dir, "new.FCStd"))
        nb = new.getObject("Body")
        try:
            for label, move in (
                ("body", lambda: setattr(self.body, "Placement", FreeCAD.Placement(V(10, 0, 0), FreeCAD.Rotation()))),
                ("part", lambda: setattr(part, "Placement", FreeCAD.Placement(V(0, 100, 0), FreeCAD.Rotation(V(0, 0, 1), 20)))),
                ("outer", None),
            ):
                if move is None:
                    outer = self.doc.addObject("App::Part", "O")
                    outer.addObject(part)
                    outer.Placement = FreeCAD.Placement(V(0, 0, 50), FreeCAD.Rotation(V(1, 0, 0), 30))
                else:
                    move()
                self.doc.recompute()
                new.recompute()
                self.assertBoxes(nb.Shape.BoundBox, self.global_bbox(self.body), 1e-6)
        finally:
            FreeCAD.closeDocument(new.Name)

    def test_insert_into_new_part_refuses_an_open_documents_file(self):
        self.saved_source()
        before = os.path.getsize(self.src_path)
        with self.assertRaises(ValueError):
            MB.insertIntoNewPart(self.b2, self.src_path)
        other = FreeCAD.newDocument("OtherOpen")
        other_path = os.path.join(self.src_dir, "other.FCStd")
        other.saveAs(other_path)
        try:
            with self.assertRaises(ValueError):
                MB.insertIntoNewPart(self.b2, os.path.join(self.src_dir, ".", "other.FCStd"))
            self.assertNotIn("source", [d for d in FreeCAD.listDocuments() if d == "source"])
        finally:
            FreeCAD.closeDocument(other.Name)
        self.assertEqual(os.path.getsize(self.src_path), before)
        # the same file under another case (case-insensitive file systems) is refused too, nothing written
        files = sorted(os.listdir(self.src_dir))
        swapped = os.path.join(self.src_dir, os.path.basename(self.src_path).swapcase())
        with self.assertRaises(ValueError):
            MB.insertIntoNewPart(self.b2, swapped)
        self.assertEqual(sorted(os.listdir(self.src_dir)), files)
        self.assertEqual(os.path.getsize(self.src_path), before)
        # a path that exists but is open nowhere is overwritten
        old = os.path.join(self.src_dir, "old.FCStd")
        open(old, "w").write("x")
        new = MB.insertIntoNewPart(self.b2, old)
        FreeCAD.closeDocument(new.Name)
        self.assertGreater(os.path.getsize(old), 10)


if __name__ == "__main__":
    unittest.main()
