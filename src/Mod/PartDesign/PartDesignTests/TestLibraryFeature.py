# SPDX-License-Identifier: LGPL-2.1-or-later
"""Tests for library features (cad-fork G15 slice 6a). Truth is by construction: a through hole is a cylinder
pi r^2 h taken out of the target (Pappus for the rim fillet), a prism is its footprint times its height, and a
hand-built twin (the same feature builders called directly in the target body) is the second, independent leg."""

import math
import os
import shutil
import tempfile
import time
import unittest

import FreeCAD
import Part
import Sketcher

import PartDesignLibrary as PL

V = FreeCAD.Vector
TOL = 1e-6
LIMIT = 30.0
FACE = "planar-face"


def sig(shape):
    box = shape.optimalBoundingBox(True, False)
    vol = sum(s.Volume for s in shape.Solids)
    com = V(0, 0, 0)
    for s in shape.Solids:
        com = com + s.CenterOfMass * s.Volume
    com = com * (1.0 / vol)
    return (shape.Volume, (box.XMin, box.YMin, box.ZMin, box.XMax, box.YMax, box.ZMax), (com.x, com.y, com.z))


def face_of(obj, normal):
    """Name of the planar face of ``obj`` (local shape) whose outward normal is ``normal``, the extreme one along it."""
    best = None
    for i, f in enumerate(obj.Shape.Faces, 1):
        if type(f.Surface).__name__ != "Plane":
            continue
        if (f.normalAt(0, 0) - V(*normal)).Length < 1e-9:
            d = f.CenterOfMass.dot(V(*normal))
            if best is None or d > best[0]:
                best = (d, "Face%d" % i)
    return best[1]


def vertex_at(obj, point):
    for i, v in enumerate(obj.Shape.Vertexes, 1):
        if (v.Point - V(*point)).Length < 1e-7:
            return "Vertex%d" % i
    raise AssertionError("no vertex at %s" % (point,))


class Builders:
    """The same feature builders for the source group and the hand-built twin."""

    @staticmethod
    def body(doc, name, dims, placement=None, box="Box"):
        body = doc.addObject("PartDesign::Body", name)
        if placement is not None:
            body.Placement = placement
        b = body.newObject("PartDesign::AdditiveBox", box)
        b.Length, b.Width, b.Height = dims
        doc.recompute()
        return body, b

    @staticmethod
    def hole(doc, body, face, tag="", r=5.0, centre=(8.0, 8.0), depth=None, fillet=False, radius_param=None):
        """Sketch on ``face`` with a circle, a through-all pocket (or ``depth``), optionally a fillet r1 on the rim."""
        sk = body.newObject("Sketcher::SketchObject", "Sk" + tag)
        sk.AttachmentSupport = [face]
        sk.MapMode = "FlatFace"
        sk.addGeometry(Part.Circle(V(centre[0], centre[1], 0), V(0, 0, 1), r))
        i = sk.addConstraint(Sketcher.Constraint("Radius", 0, r))
        if radius_param:
            sk.renameConstraint(i, "rr")
            sk.setExpression("Constraints.rr", radius_param)
        doc.recompute()
        pk = body.newObject("PartDesign::Pocket", "Pk" + tag)
        pk.Profile = sk
        if depth is None:
            pk.Type = 1
        else:
            pk.Type = 0
            if isinstance(depth, str):
                pk.setExpression("Length", depth)
            else:
                pk.Length = depth
        doc.recompute()
        out = [sk, pk]
        if fillet:
            rim = None
            for i, e in enumerate(pk.Shape.Edges, 1):
                c = e.Curve
                if type(c).__name__ == "Circle" and abs(c.Radius - r) < 1e-9:
                    z = sk.Placement.inverse().multVec(e.CenterOfMass).z
                    if abs(z) < 1e-9:
                        rim = "Edge%d" % i
            fl = body.newObject("PartDesign::Fillet", "Fl" + tag)
            fl.Base = (pk, [rim])
            fl.Radius = 1.0
            doc.recompute()
            out.append(fl)
        return out

    @staticmethod
    def boss(doc, body, face, tag="", fillet=False):
        """Rectangle (0, 0) to (20, 10) padded 8, optionally with a fillet r1 on the four top edges."""
        sk = body.newObject("Sketcher::SketchObject", "Sk" + tag)
        sk.AttachmentSupport = [face]
        sk.MapMode = "FlatFace"
        pts = [V(0, 0, 0), V(20, 0, 0), V(20, 10, 0), V(0, 10, 0)]
        for i in range(4):
            sk.addGeometry(Part.LineSegment(pts[i], pts[(i + 1) % 4]))
        doc.recompute()
        pd = body.newObject("PartDesign::Pad", "Pd" + tag)
        pd.Profile = sk
        pd.Length = 8
        doc.recompute()
        out = [sk, pd]
        if fillet:
            inv = sk.Placement.inverse()
            tops = ["Edge%d" % i for i, e in enumerate(pd.Shape.Edges, 1) if abs(inv.multVec(e.CenterOfMass).z - 8) < 1e-7]
            assert len(tops) == 4, tops
            fl = body.newObject("PartDesign::Fillet", "Fl" + tag)
            fl.Base = (pd, tops)
            fl.Radius = 1.0
            doc.recompute()
            out.append(fl)
        return out

    @staticmethod
    def boss_with_hole(doc, body, face, tag=""):
        """The boss, then a sketch on the pad's top face (an inside reference) with a circle r3 at its centre, pocket 5."""
        sk, pd = Builders.boss(doc, body, face, tag)
        top = None
        inv = sk.Placement.inverse()
        for i, f in enumerate(pd.Shape.Faces, 1):
            if type(f.Surface).__name__ == "Plane" and abs(inv.multVec(f.CenterOfMass).z - 8) < 1e-7:
                top = "Face%d" % i
        sk2 = body.newObject("Sketcher::SketchObject", "SkTop" + tag)
        sk2.AttachmentSupport = [(pd, top)]
        sk2.MapMode = "FlatFace"
        sk2.addGeometry(Part.Circle(V(10, 5, 0), V(0, 0, 1), 3))
        doc.recompute()
        pk = body.newObject("PartDesign::Pocket", "PkTop" + tag)
        pk.Profile = sk2
        pk.Type = 0
        pk.Length = 5
        doc.recompute()
        return [sk, pd, sk2, pk]

    @staticmethod
    def origin_pad(doc, body, tag=""):
        """Sketch on the body's XY plane, square (30, 20) to (40, 30), padded 25."""
        plane = [o for o in body.Origin.OriginFeatures if o.Role == "XY_Plane"][0]
        sk = body.newObject("Sketcher::SketchObject", "Sk" + tag)
        sk.AttachmentSupport = [(plane, "")]
        sk.MapMode = "FlatFace"
        pts = [V(30, 20, 0), V(40, 20, 0), V(40, 30, 0), V(30, 30, 0)]
        for i in range(4):
            sk.addGeometry(Part.LineSegment(pts[i], pts[(i + 1) % 4]))
        doc.recompute()
        pd = body.newObject("PartDesign::Pad", "Pd" + tag)
        pd.Profile = sk
        pd.Length = 25
        doc.recompute()
        return [sk, pd]


class TestLibraryFeature(Builders, unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="library-")
        self.before_docs = set(FreeCAD.listDocuments())
        self.doc = FreeCAD.newDocument("LibSource")

    def tearDown(self):
        for name in list(FreeCAD.listDocuments()):
            if name not in self.before_docs:
                FreeCAD.closeDocument(name)
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ---- helpers
    def lib(self, name):
        return os.path.join(self.tmp, name + ".FCStd")

    def source(self, make, name, dims=(60, 40, 10), face=(0, 0, 1)):
        body, box = self.body(self.doc, "Src" + name, dims, box="SrcBox" + name)
        group = make(self.doc, body, (box, face_of(box, face)), name)
        path = self.lib(name)
        info = PL.exportLibrary(group, path)
        return path, info, body, group

    def target(self, name="Tgt", dims=(80, 50, 15), placement=None, doc=None):
        doc = doc or self.doc
        return self.body(doc, name, dims, placement, box="TBox" + name)

    def put(self, path, body, box, normal=(0, 0, 1), **kw):
        t = time.time()
        out = PL.insertLibrary(body, path, picks={"face1": (box, face_of(box, normal))}, **kw)
        self.assertLess(time.time() - t, LIMIT)
        return out

    def check(self, body, volume, tol=TOL):
        self.assertTrue(body.Shape.isValid())
        self.assertEqual(len(body.Shape.Solids), 1)
        self.assertAlmostEqual(body.Shape.Volume, volume, delta=tol)

    def twin(self, body, builder, dims, normal, placement=None, tag="w", **kw):
        twin, box = self.body(self.doc, "Twin" + tag, dims, placement, box="WBox" + tag)
        builder(self.doc, twin, (box, face_of(box, normal)), tag, **kw)
        self.assertEqual(len(twin.Shape.Solids), 1)
        for a, b in zip(sig(body.Shape)[1] + sig(body.Shape)[2] + (sig(body.Shape)[0],), sig(twin.Shape)[1] + sig(twin.Shape)[2] + (sig(twin.Shape)[0],)):
            self.assertAlmostEqual(a, b, delta=1e-9)

    def state(self, body):
        return (len(self.doc.Objects), [o.Name for o in body.Group], body.Tip.Name if body.Tip else None, body.Shape.Volume, list(FreeCAD.listDocuments()),
                FreeCAD.ActiveDocument.Name)

    def refuse(self, body, message, *args, **kw):
        before = self.state(body)
        started = time.time()
        with self.assertRaises(ValueError) as cm:
            PL.insertLibrary(body, *args, **kw)
        self.assertLess(time.time() - started, LIMIT)
        for part in ([message] if isinstance(message, str) else message):
            self.assertIn(part, str(cm.exception))
        self.assertEqual(self.state(body), before)
        self.assertFalse(self.doc.HasPendingTransaction)
        self.assertIsNone(FreeCAD.getActiveTransaction())

    def hole_lib(self, name="hole", **kw):
        return self.source(lambda d, b, f, t: self.hole(d, b, f, t, **kw), name)

    # ---- L1: plain inserts
    def test_l1_through_hole_on_four_faces(self):
        path, info, _src, _g = self.hole_lib()
        self.assertEqual(info, {"roles": [("face1", FACE)], "params": {}, "members": ["Skhole", "Pkhole"]})
        a, abox = self.target("A", (60, 40, 10))
        out = self.put(path, a, abox)
        self.check(a, 24000 - 250 * math.pi)
        self.assertEqual([o.TypeId for o in out], ["Sketcher::SketchObject", "PartDesign::Pocket"])
        self.assertEqual(a.Tip, out[-1])
        sk = out[0]
        self.assertEqual(sk.AttachmentSupport[0][0], abox)
        self.assertEqual(sk.AttachmentSupport[0][1][0], face_of(abox, (0, 0, 1)))
        self.assertEqual(sk.MapMode, "FlatFace")
        cases = (((0, 0, 1), 60000 - 375 * math.pi), ((1, 0, 0), 60000 - 2000 * math.pi), ((0, -1, 0), 60000 - 1250 * math.pi))
        for k, (normal, volume) in enumerate(cases):
            body, box = self.target("B%d" % k)
            self.put(path, body, box, normal)
            self.check(body, volume)
            self.twin(body, lambda d, b, f, t: self.hole(d, b, f, t), (80, 50, 15), normal, tag="w%d" % k)

    def test_l1e_placed_target(self):
        path, _info, _s, _g = self.hole_lib()
        pl = FreeCAD.Placement(V(100, -30, 7), FreeCAD.Rotation(V(1, 2, 3), 37))
        body, box = self.target("Placed", placement=pl)
        self.put(path, body, box)
        self.check(body, 60000 - 375 * math.pi)
        self.twin(body, lambda d, b, f, t: self.hole(d, b, f, t), (80, 50, 15), (0, 0, 1), pl)

    # ---- L2: an inside reference
    def test_l2_rim_fillet_follows_the_face(self):
        path, _info, _s, _g = self.source(lambda d, b, f, t: self.hole(d, b, f, t, fillet=True), "rim")
        xbar = (10 - 3 * math.pi) / (3 * (4 - math.pi))
        removed = 2 * math.pi * (5 + xbar) * (1 - math.pi / 4)
        for normal, base in (((0, 0, 1), 60000 - 375 * math.pi), ((1, 0, 0), 60000 - 2000 * math.pi)):
            body, box = self.target("R%d" % int(sum(normal)))
            out = self.put(path, body, box, normal)
            self.check(body, base - removed)
            self.twin(body, lambda d, b, f, t: self.hole(d, b, f, t, fillet=True), (80, 50, 15), normal, tag="w%d" % int(sum(normal)))
            fillet, pocket = out[2], out[1]
            obj, subs = fillet.Base
            self.assertEqual(obj, pocket)
            edge = pocket.Shape.getElement(subs[0])
            self.assertEqual(type(edge.Curve).__name__, "Circle")
            self.assertAlmostEqual(edge.Curve.Radius, 5.0, delta=1e-9)
            local = out[0].Placement.inverse().multVec(edge.CenterOfMass)
            for got, want in zip((local.x, local.y, local.z), (8, 8, 0)):
                self.assertAlmostEqual(got, want, delta=1e-6)

    # ---- L3: parameters
    def param_source(self):
        vs = self.doc.addObject("App::VarSet", "Params")
        vs.addProperty("App::PropertyLength", "R", "Library", "radius")
        vs.addProperty("App::PropertyLength", "D", "Library", "depth")
        vs.R, vs.D = 5, 4
        body, box = self.body(self.doc, "SrcP", (60, 40, 10), box="SrcBoxP")
        group = self.hole(self.doc, body, (box, face_of(box, (0, 0, 1))), "P", centre=(20, 20), depth="Params.D", radius_param="Params.R")
        path = self.lib("param")
        return path, PL.exportLibrary(group, path), body, group

    def test_l3_parameters(self):
        path, info, _body, group = self.param_source()
        self.assertEqual(info["params"], {"Params.R": 5.0, "Params.D": 4.0})
        self.assertEqual(info["roles"], [("face1", FACE)])
        self.assertEqual(info["members"], ["Params", "SkP", "PkP"])
        a, abox = self.target("A")
        out = self.put(path, a, abox, params={"Params.R": 8})
        self.check(a, 60000 - 256 * math.pi)
        b, bbox = self.target("B")
        self.put(path, b, bbox)
        self.check(b, 60000 - 100 * math.pi)
        varset = [o for o in out if o.TypeId == "App::VarSet"][0]
        varset.R = 6
        self.doc.recompute()
        self.check(a, 60000 - 144 * math.pi)

    # ---- L4 and L5
    def test_l4_boss_and_filleted_boss(self):
        path, _i, _s, _g = self.source(lambda d, b, f, t: self.boss(d, b, f, t), "boss")
        fpath, _i, _s, _g = self.source(lambda d, b, f, t: self.boss(d, b, f, t, fillet=True), "fboss")
        removed = (1 - math.pi / 4) * (2 * 20 + 2 * 10) - 4 * (5.0 / 3 - math.pi / 2)
        for k, normal in enumerate(((0, 0, 1), (1, 0, 0))):
            body, box = self.target("P%d" % k)
            self.put(path, body, box, normal)
            self.check(body, 61600)
            body, box = self.target("F%d" % k)
            self.put(fpath, body, box, normal)
            self.check(body, 61600 - removed)
            self.twin(body, lambda d, b, f, t: self.boss(d, b, f, t, fillet=True), (80, 50, 15), normal, tag="w%d" % k)
            edges = [body.Tip.Base[1]][0]
            self.assertEqual(len(edges), 4)
            pad = body.Tip.Base[0]
            for name in edges:  # every named edge is a straight top edge of the inserted pad (8 above the sketch plane)
                e = pad.Shape.getElement(name)
                self.assertEqual(type(e.Curve).__name__, "Line")

    def test_l5_inside_sketch_on_the_pad_top(self):
        path, _i, _s, _g = self.source(self.boss_with_hole, "inner")
        for normal in ((0, 0, 1), (1, 0, 0)):
            body, box = self.target("I%d" % int(sum(normal)))
            self.put(path, body, box, normal)
            self.check(body, 61600 - 45 * math.pi)
            self.twin(body, self.boss_with_hole, (80, 50, 15), normal, tag="w%d" % int(sum(normal)))

    # ---- L6: position
    def test_l6_two_holes_at_vertices(self):
        path, _i, _s, _g = self.source(lambda d, b, f, t: self.hole(d, b, f, t, centre=(0.0, 0.0)), "origin")
        body, box = self.target("Two")
        top = face_of(box, (0, 0, 1))
        self.put(path, body, box, at=(box, vertex_at(box, (0, 0, 15))), offset=(20, 20))
        self.put(path, body, box, at=(box, vertex_at(box, (80, 50, 15))), offset=(-20, -20))
        self.check(body, 60000 - 750 * math.pi)
        for centre in ((20, 20), (60, 30)):
            self.assertFalse(body.Shape.isInside(V(centre[0], centre[1], 7), 1e-6, True))
            self.assertTrue(body.Shape.isInside(V(centre[0] + 6, centre[1], 7), 1e-6, True))
        self.assertTrue(body.Shape.isInside(V(40, 25, 7), 1e-6, True))
        self.assertEqual(top, face_of(box, (0, 0, 1)))

    def test_offset_only_moves_in_the_face_frame(self):
        path, _i, _s, _g = self.source(lambda d, b, f, t: self.hole(d, b, f, t, centre=(0.0, 0.0)), "origin2")
        body, box = self.target("Off")
        self.put(path, body, box, offset=(30, 10))
        self.assertFalse(body.Shape.isInside(V(30, 10, 7), 1e-6, True))
        self.assertTrue(body.Shape.isInside(V(10, 30, 7), 1e-6, True))

    # ---- L7: origin role
    def test_l7_origin_role_binds_to_the_target_body(self):
        body, _box = self.body(self.doc, "SrcO", (60, 40, 10), box="SrcBoxO")
        group = self.origin_pad(self.doc, body, "O")
        path = self.lib("origin")
        info = PL.exportLibrary(group, path)
        self.assertEqual(info["roles"], [("XY_Plane", "origin-plane")])
        pl = FreeCAD.Placement(V(5, 5, 5), FreeCAD.Rotation())
        target, box = self.target("TO", placement=pl)
        out = PL.insertLibrary(target, path)
        self.check(target, 61000)
        self.assertIn(out[0].AttachmentSupport[0][0], list(target.Origin.OriginFeatures))
        self.assertTrue(target.Shape.isInside(target.Placement.multVec(V(35, 25, 20)), 1e-6, True))
        self.assertFalse(target.Shape.isInside(target.Placement.multVec(V(45, 25, 20)), 1e-6, True))
        twin, _tb = self.target("TOw", placement=pl)
        self.origin_pad(self.doc, twin, "w")
        self.assertAlmostEqual(twin.Shape.Volume, target.Shape.Volume, delta=1e-9)
        self.assertEqual(sig(twin.Shape)[1], sig(target.Shape)[1])

    # ---- export
    def test_export_leaves_the_source_alone_and_reopens(self):
        body, box = self.body(self.doc, "SrcX", (60, 40, 10), box="SrcBoxX")
        group = self.hole(self.doc, body, (box, face_of(box, (0, 0, 1))), "X", fillet=True)
        snapshot = lambda: ([(o.Name, o.Label, list(o.State)) for o in self.doc.Objects], body.Tip.Name, [o.Name for o in body.Group])  # noqa: E731
        before = snapshot()
        path = self.lib("export")
        info = PL.exportLibrary(group, path, names={"face1": "mount"})
        self.assertEqual(snapshot(), before)
        self.assertEqual(info, {"roles": [("mount", FACE)], "params": {}, "members": ["SkX", "PkX", "FlX"]})
        self.assertEqual(PL.readLibrary(path), info)
        self.assertEqual(set(FreeCAD.listDocuments()), self.before_docs | {"LibSource"})
        doc = FreeCAD.openDocument(path, True)
        try:
            manifest = doc.getObject("Library")
            self.assertIsInstance(manifest.Proxy, PL.LibraryManifest)
            self.assertEqual(manifest.Kind, "PartDesignLibrary")
            self.assertEqual(list(manifest.Members), ["SkX", "PkX", "FlX"])
            self.assertEqual(doc.Meta.get("library"), "feature-library/1")
        finally:
            FreeCAD.closeDocument(doc.Name)
        target, tbox = self.target("TX")
        out = PL.insertLibrary(target, path, picks={"mount": (tbox, face_of(tbox, (0, 0, 1)))})
        self.assertEqual(len(out), 3)

    def test_export_refusals(self):
        body, box = self.body(self.doc, "SrcR", (60, 40, 10), box="SrcBoxR")
        sk, pk = self.hole(self.doc, body, (box, face_of(box, (0, 0, 1))), "R")
        path = self.lib("refuse")

        def refuse(members, *msgs, target=path):
            with self.assertRaises(ValueError) as cm:
                PL.exportLibrary(members, target)
            for msg in msgs:
                self.assertIn(msg, str(cm.exception))
            self.assertFalse(os.path.exists(target))

        refuse([sk], "a library needs at least one feature")
        refuse([sk, pk], "the library file must end in .FCStd", target=os.path.join(self.tmp, "x.fcstd"))
        other, obox = self.body(self.doc, "SrcR2", (20, 20, 20), box="SrcBoxR2")
        refuse([pk, obox], "the members must belong to one body")
        two = self.hole(self.doc, body, (box, face_of(box, (0, 0, 1))), "R2", centre=(30, 30))
        three = self.hole(self.doc, body, (box, face_of(box, (0, 0, 1))), "R3", centre=(45, 15))
        refuse([sk, pk, three[0], three[1]], "the members must be consecutive features of the body")
        # an outside edge: a fillet on a box edge
        fl = body.newObject("PartDesign::Fillet", "FlEdge")
        fl.Base = (box, ["Edge1"])
        fl.Radius = 1
        self.doc.recompute()
        refuse([fl, ], "cannot be a role", "FlEdge.Base")
        # an expression to an outside object that is no VarSet
        body2, box2 = self.body(self.doc, "SrcR4", (60, 40, 10), box="SrcBoxR4")
        s2, p2 = self.hole(self.doc, body2, (box2, face_of(box2, (0, 0, 1))), "E", depth="SrcBoxR4.Height")
        refuse([s2, p2], "an expression leaves the group", "PkE.Length")
        self.assertEqual(len(FreeCAD.listDocuments()), len(self.before_docs) + 1)
        self.assertIsNotNone(two)

    # ---- insert refusals and transactions
    def test_insert_refusals_leave_the_document_alone(self):
        path, _i, _s, _g = self.hole_lib()
        ppath, _pi, _ps, _pg = self.param_source()
        body, box = self.target("RT")
        top = (box, face_of(box, (0, 0, 1)))
        cyl = body.newObject("PartDesign::AdditiveCylinder", "Cyl")
        cyl.Radius, cyl.Height = 3, 30
        cyl.Placement = FreeCAD.Placement(V(200, 0, 0), FreeCAD.Rotation())
        self.doc.recompute()
        round_face = None
        for i, f in enumerate(cyl.Shape.Faces, 1):
            if type(f.Surface).__name__ == "Cylinder":
                round_face = "Face%d" % i
        body.Tip = box
        self.doc.recompute()
        self.refuse(body, "the role face1 has no pick", path)
        self.refuse(body, "the library has no role nope", path, picks={"face1": top, "nope": top})
        self.refuse(body, "the role face1 needs a planar face", path, picks={"face1": (cyl, round_face)})
        self.refuse(body, "the library has no parameter Params.X", ppath, picks={"face1": top}, params={"Params.X": 1})
        self.refuse(body, "the position vertex is not on the face", path, picks={"face1": top}, at=(box, vertex_at(box, (0, 0, 0))))
        self.refuse(body, "the library file must end in .FCStd", path[:-6] + ".fcstd", picks={"face1": top})
        self.refuse(body, ["the library feature failed", "PkP"], ppath, picks={"face1": top}, params={"Params.D": 0})
        # a pick on another body's face is not rebound into the target
        other, obox = self.target("Other", (30, 30, 30))
        self.refuse(body, "an outside reference was not rebound", path, picks={"face1": (obox, face_of(obox, (0, 0, 1)))})
        # an open transaction is never touched
        self.doc.openTransaction("caller")
        try:
            self.assertIsNotNone(FreeCAD.getActiveTransaction())
            with self.assertRaises(ValueError) as cm:
                PL.insertLibrary(body, path, picks={"face1": top})
            self.assertIn("a transaction is already open", str(cm.exception))
            self.assertIsNotNone(FreeCAD.getActiveTransaction())
        finally:
            self.doc.abortTransaction()

    def test_boss_that_falls_off_the_face_is_refused_after_copying(self):
        path, _i, _s, _g = self.source(lambda d, b, f, t: self.boss(d, b, f, t, fillet=True), "off")
        body, box = self.target("Off")
        self.refuse(body, "the profile does not lie on the target face", path, picks={"face1": (box, face_of(box, (0, 1, 0)))})

    def test_a_pocket_that_removes_nothing_is_refused(self):
        path, _i, _s, _g = self.hole_lib()
        body, box = self.target("None")
        self.refuse(body, ["the profile does not lie on the target face"], path, picks={"face1": (box, face_of(box, (0, 0, 1)))}, offset=(500, 500))

    def test_no_manifest_and_missing_descriptor(self):
        path, _i, _s, _g = self.source(lambda d, b, f, t: self.hole(d, b, f, t, fillet=True), "broken")
        bare = os.path.join(self.tmp, "bare.FCStd")
        lib = FreeCAD.openDocument(path, True)
        lib.removeObject("Library")
        lib.saveAs(bare)
        FreeCAD.closeDocument(lib.Name)
        FreeCAD.setActiveDocument(self.doc.Name)
        body, box = self.target("NM")
        top = (box, face_of(box, (0, 0, 1)))
        self.refuse(body, "the library has no Library manifest", bare, picks={"face1": top})
        lost = os.path.join(self.tmp, "lost.FCStd")
        lib = FreeCAD.openDocument(path, True)
        manifest = lib.getObject("Library")
        manifest.Descriptors = [t.replace('"radius": 5.0', '"radius": 6.0') for t in manifest.Descriptors]
        lib.saveAs(lost)
        FreeCAD.closeDocument(lib.Name)
        FreeCAD.setActiveDocument(self.doc.Name)
        self.refuse(body, ["an inside reference could not be found", "Fl"], lost, picks={"face1": top})

    def test_one_undo_removes_the_whole_insert(self):
        path, _i, _s, _g = self.param_source()
        body, box = self.target("U")
        before = self.state(body)
        out = self.put(path, body, box)
        marker = self.doc.getObject("LibraryInsert")
        self.assertIsNotNone(marker)
        self.assertEqual(marker.Source, path)
        self.assertEqual(list(marker.Members), out)
        self.assertEqual(list(marker.Bindings), ["face1|%s.%s" % (box.Name, face_of(box, (0, 0, 1)))])
        self.assertEqual(sorted(marker.Parameters), ["Params.D=4.0", "Params.R=5.0"])
        self.assertIsInstance(marker.Proxy, PL.LibraryInsert)
        self.doc.undo()
        self.assertEqual(self.state(body), before)
        self.assertIsNone(self.doc.getObject("LibraryInsert"))
        self.doc.redo()
        self.assertEqual(self.doc.getObject("LibraryInsert"), marker)

    # ---- edits follow, persistence
    def test_edits_follow(self):
        path, _i, _s, _g = self.hole_lib()
        fpath, _i, _s, _g = self.source(lambda d, b, f, t: self.hole(d, b, f, t, fillet=True), "edit")
        body, box = self.target("E1")
        self.put(path, body, box)
        box.Length = 90
        self.doc.recompute()
        self.check(body, 90 * 50 * 15 - 375 * math.pi)
        body, box = self.target("E2")
        self.put(fpath, body, box, (1, 0, 0))
        xbar = (10 - 3 * math.pi) / (3 * (4 - math.pi))
        box.Width = 60
        self.doc.recompute()
        self.check(body, 80 * 60 * 15 - 2000 * math.pi - 2 * math.pi * (5 + xbar) * (1 - math.pi / 4))
        self.assertNotIn("Invalid", body.Tip.State)

    def test_save_reopen_recompute(self):
        path, _i, _s, _g = self.param_source()
        body, box = self.target("PS")
        self.put(path, body, box, params={"Params.R": 8})
        saved = os.path.join(self.tmp, "target.FCStd")
        self.doc.saveAs(saved)
        name = self.doc.Name
        FreeCAD.closeDocument(name)
        doc = FreeCAD.openDocument(saved)
        self.doc = doc
        doc.recompute()
        target = doc.getObject("PS")
        self.assertAlmostEqual(target.Shape.Volume, 60000 - 256 * math.pi, delta=TOL)
        marker = doc.getObject("LibraryInsert")
        self.assertIsInstance(marker.Proxy, PL.LibraryInsert)
        self.assertEqual(marker.Source, path)

    def test_every_call_leaves_no_document_open(self):
        path, _i, _s, _g = self.hole_lib()
        docs = set(FreeCAD.listDocuments())
        active = FreeCAD.ActiveDocument.Name
        PL.readLibrary(path)
        body, box = self.target("D")
        self.put(path, body, box)
        with self.assertRaises(ValueError):
            PL.insertLibrary(body, path)
        self.assertEqual(set(FreeCAD.listDocuments()), docs)
        self.assertEqual(FreeCAD.ActiveDocument.Name, active)

    def test_library_open_elsewhere_stays_open(self):
        path, _i, _s, _g = self.hole_lib()
        held = FreeCAD.openDocument(path, True)
        body, box = self.target("H")
        self.put(path, body, box)
        PL.readLibrary(path)
        self.assertIn(held.Name, FreeCAD.listDocuments())

    # ---- R1: one anchor for export and insert, whatever carries the frame
    def cube(self, name, plane, offset=None):
        """A 20 mm cube centred on the origin of an empty body: square sketch on ``plane``, symmetric pad, fillet r1 on one top edge."""
        body = self.doc.addObject("PartDesign::Body", "Src" + name)
        origin = [o for o in body.Origin.OriginFeatures if o.Role == plane][0]
        sk = body.newObject("Sketcher::SketchObject", "Sk" + name)
        sk.AttachmentSupport = [(origin, "")]
        sk.MapMode = "FlatFace"
        if offset is not None:
            sk.AttachmentOffset = FreeCAD.Placement(V(*offset), FreeCAD.Rotation())
        pts = [V(-10, -10, 0), V(10, -10, 0), V(10, 10, 0), V(-10, 10, 0)]
        for i in range(4):
            sk.addGeometry(Part.LineSegment(pts[i], pts[(i + 1) % 4]))
        self.doc.recompute()
        pd = body.newObject("PartDesign::Pad", "Pd" + name)
        pd.Profile = sk
        pd.Length = 20
        pd.SideType = "Symmetric"
        self.doc.recompute()
        scored = [(e.CenterOfMass.x + 2.1 * e.CenterOfMass.y + 3.3 * e.CenterOfMass.z, i) for i, e in enumerate(pd.Shape.Edges, 1)]
        edge = max(scored)[1]
        fl = body.newObject("PartDesign::Fillet", "Fl" + name)
        fl.Base = (pd, ["Edge%d" % edge])
        fl.Radius = 1
        self.doc.recompute()
        return [sk, pd, fl], pd.Shape.Edges[edge - 1].CenterOfMass

    def test_l9_origin_attached_cube_keeps_its_fillet_edge(self):
        want = 8000 - (1 - math.pi / 4) * 20
        for plane, offset in (("XZ_Plane", None), ("YZ_Plane", None), ("XY_Plane", (0, 0, 5))):
            group, centre = self.cube(plane, plane, offset)
            path = self.lib("cube" + plane)
            info = PL.exportLibrary(group, path)
            self.assertEqual(info["roles"], [(plane, "origin-plane")])
            target = self.doc.addObject("PartDesign::Body", "Tgt" + plane)
            out = PL.insertLibrary(target, path)
            self.check(target, want)
            fillet = out[2]
            obj, subs = fillet.Base
            got = obj.Shape.getElement(subs[0]).CenterOfMass
            self.assertLess((got - centre).Length, 1e-6, plane)

    def test_l9_datum_plane_carries_the_frame_and_offset_moves_it(self):
        body, box = self.body(self.doc, "SrcD", (60, 40, 10), box="SrcBoxD")
        dp = body.newObject("PartDesign::Plane", "Dp")
        dp.AttachmentSupport = [(box, face_of(box, (0, 0, 1)))]
        dp.MapMode = "FlatFace"
        self.doc.recompute()
        sk = body.newObject("Sketcher::SketchObject", "SkD")
        sk.AttachmentSupport = [(dp, "")]
        sk.MapMode = "FlatFace"
        sk.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), 5))
        self.doc.recompute()
        pk = body.newObject("PartDesign::Pocket", "PkD")
        pk.Profile = sk
        pk.Type = 1
        self.doc.recompute()
        path = self.lib("datum")
        self.assertEqual(PL.exportLibrary([dp, sk, pk], path)["roles"], [("face1", FACE)])
        target, tbox = self.target("TD")
        PL.insertLibrary(target, path, picks={"face1": (tbox, face_of(tbox, (0, 0, 1)))}, offset=(30, 10))
        self.check(target, 60000 - 375 * math.pi)
        self.assertFalse(target.Shape.isInside(V(30, 10, 7), 1e-6, True))
        self.assertTrue(target.Shape.isInside(V(10, 30, 7), 1e-6, True))

    # ---- R1: a VarSet property is a parameter whatever its group
    def test_base_group_varset_property_is_a_parameter(self):
        vs = self.doc.addObject("App::VarSet", "Params")
        vs.addProperty("App::PropertyLength", "R", "Base", "radius")
        vs.addProperty("App::PropertyLength", "D", "", "depth")
        vs.R, vs.D = 5, 4
        body, box = self.body(self.doc, "SrcG", (60, 40, 10), box="SrcBoxG")
        group = self.hole(self.doc, body, (box, face_of(box, (0, 0, 1))), "G", centre=(20, 20), depth="Params.D", radius_param="Params.R")
        path = self.lib("basegroup")
        info = PL.exportLibrary(group, path)
        self.assertEqual(info["params"], {"Params.R": 5.0, "Params.D": 4.0})
        target, tbox = self.target("TG")
        self.put(path, target, tbox, params={"Params.R": 8, "Params.D": 2})
        self.check(target, 60000 - 128 * math.pi)

    # ---- R2: a library attaches outside through one sketch or datum plane only
    def test_r2_two_outside_attached_sketches_are_refused_at_export(self):
        message = "a library attaches outside through one sketch or datum plane"
        for shape in ("origin and face", "two origin"):
            body, box = self.body(self.doc, "SrcT" + shape[:3], (60, 40, 10), box="SrcBoxT" + shape[:3])
            plane = [o for o in body.Origin.OriginFeatures if o.Role == "XY_Plane"][0]
            first = body.newObject("Sketcher::SketchObject", "SkA" + shape[:3])
            first.AttachmentSupport = [(plane, "")]
            first.MapMode = "FlatFace"
            for i, (a, b) in enumerate(((0, 0), (10, 0), (10, 10), (0, 10))):
                c, d = ((10, 0), (10, 10), (0, 10), (0, 0))[i]
                first.addGeometry(Part.LineSegment(V(a, b, 0), V(c, d, 0)))
            self.doc.recompute()
            pad = body.newObject("PartDesign::Pad", "PdA" + shape[:3])
            pad.Profile = first
            pad.Length = 5
            self.doc.recompute()
            second = body.newObject("Sketcher::SketchObject", "SkB" + shape[:3])
            if shape == "two origin":
                second.AttachmentSupport = [(plane, "")]
            else:
                second.AttachmentSupport = [(box, face_of(box, (0, 0, 1)))]
            second.MapMode = "FlatFace"
            second.addGeometry(Part.Circle(V(30, 20, 0), V(0, 0, 1), 3))
            self.doc.recompute()
            pocket = body.newObject("PartDesign::Pocket", "PkB" + shape[:3])
            pocket.Profile = second
            pocket.Type = 1
            self.doc.recompute()
            before = [(o.Name, o.Label, list(o.State)) for o in self.doc.Objects]
            path = self.lib("r2" + shape[:3])
            with self.assertRaises(ValueError) as cm:
                PL.exportLibrary([first, pad, second, pocket], path)
            self.assertIn(message, str(cm.exception))
            self.assertIn(second.Name, str(cm.exception))
            self.assertFalse(os.path.exists(path))
            self.assertEqual([(o.Name, o.Label, list(o.State)) for o in self.doc.Objects], before)
            self.assertEqual(set(FreeCAD.listDocuments()), self.before_docs | {"LibSource"})

    def test_r2_up_to_face_role_is_not_an_attachment(self):
        body, box = self.body(self.doc, "SrcU", (60, 40, 10), box="SrcBoxU")
        sk = body.newObject("Sketcher::SketchObject", "SkU")
        sk.AttachmentSupport = [(box, face_of(box, (0, 0, 1)))]
        sk.MapMode = "FlatFace"
        for i, (a, b) in enumerate(((0, 0), (10, 0), (10, 10), (0, 10))):
            c, d = ((10, 0), (10, 10), (0, 10), (0, 0))[i]
            sk.addGeometry(Part.LineSegment(V(a, b, 0), V(c, d, 0)))
        self.doc.recompute()
        pd = body.newObject("PartDesign::Pad", "PdU")
        pd.Profile = sk
        pd.Type = 4
        pd.UpToFace = (box, [face_of(box, (0, 0, 1))])
        self.doc.recompute()
        info = PL.exportLibrary([sk, pd], self.lib("upto"))
        self.assertEqual([r[1] for r in info["roles"]], [FACE])

    # ---- slice 6b R0
    def test_r0_export_over_an_open_document_is_refused(self):
        body, box = self.body(self.doc, "SrcO", (60, 40, 10), box="SrcBoxO")
        group = self.hole(self.doc, body, (box, face_of(box, (0, 0, 1))), "O")
        model = self.lib("model")
        self.doc.saveAs(model)
        with open(model, "rb") as f:
            before = f.read()
        with self.assertRaises(ValueError) as cm:
            PL.exportLibrary(group, model)
        self.assertIn("the library file is open", str(cm.exception))
        with open(model, "rb") as f:
            self.assertEqual(f.read(), before)
        # the same file through a symbolic link is the same file
        link = os.path.join(self.tmp, "alias.FCStd")
        os.symlink(model, link)
        with self.assertRaises(ValueError) as cm:
            PL.exportLibrary(group, link)
        self.assertIn("the library file is open", str(cm.exception))
        with open(model, "rb") as f:
            self.assertEqual(f.read(), before)

    def test_r0_unreadable_library_and_bad_offset(self):
        body, box = self.target("TU")
        path, _info, _src, _g = self.hole_lib("offs")
        missing = self.lib("missing")
        state = self.state(body)
        with self.assertRaises(ValueError) as cm:
            PL.readLibrary(missing)
        self.assertIn("the library file could not be read", str(cm.exception))
        junk = self.lib("junk")
        with open(junk, "wb") as f:
            f.write(b"not a document")
        for path in (missing, junk):
            with self.assertRaises(ValueError) as cm:
                PL.insertLibrary(body, path, picks={"face1": (box, "Face1")})
            self.assertIn("the library file could not be read", str(cm.exception))
        with self.assertRaises(ValueError) as cm:
            PL.readLibrary(junk)
        self.assertIn("the library file could not be read", str(cm.exception))
        self.assertEqual(self.state(body), state)
        for bad in (5, (1,), (1, 2, 3), ("a", 2), (None, 1), (True, 2)):
            with self.assertRaises(ValueError) as cm:
                PL.insertLibrary(body, path, picks={"face1": (box, face_of(box, (0, 0, 1)))}, offset=bad)
            self.assertIn("the offset must be two numbers", str(cm.exception))
            self.assertEqual(self.state(body), state)
        self.assertFalse(self.doc.HasPendingTransaction)

    def test_r0_only_free_numbers_strings_and_booleans_are_parameters(self):
        vs = self.doc.addObject("App::VarSet", "Params")
        vs.addProperty("App::PropertyLength", "R", "Base", "radius")
        vs.addProperty("App::PropertyLength", "D", "Base", "depth")
        vs.addProperty("App::PropertyLength", "Driven", "Base", "driven by an expression")
        vs.addProperty("App::PropertyLength", "Fixed", "Base", "read-only")
        vs.addProperty("App::PropertyLength", "Secret", "Base", "hidden")
        vs.addProperty("App::PropertyVector", "Where", "Base", "a vector")
        vs.addProperty("App::PropertyBool", "Flag", "Base", "a switch")
        vs.addProperty("App::PropertyString", "Note", "Base", "text")
        vs.R, vs.D, vs.Fixed, vs.Secret = 5, 4, 2, 3
        vs.Where = V(1, 2, 3)
        vs.Flag = True
        vs.Note = "x"
        vs.setExpression("Driven", "Params.R * 2")
        vs.setPropertyStatus("Fixed", "ReadOnly")
        vs.setEditorMode("Secret", 2)
        body, box = self.body(self.doc, "SrcV", (60, 40, 10), box="SrcBoxV")
        group = self.hole(self.doc, body, (box, face_of(box, (0, 0, 1))), "V", centre=(20, 20), depth="Params.D", radius_param="Params.R")
        path = self.lib("params")
        info = PL.exportLibrary(group, path)
        self.assertEqual(info["params"], {"Params.R": 5.0, "Params.D": 4.0, "Params.Flag": True, "Params.Note": "x"})
        target, tbox = self.target("TV")
        self.put(path, target, tbox, params={"Params.R": 8})
        self.check(target, 60000 - 256 * math.pi)
        # the properties themselves are copied with the VarSet
        copy = [o for o in self.doc.Objects if o.TypeId == "App::VarSet" and o.Name != "Params"][0]
        for prop in ("Driven", "Fixed", "Secret", "Where"):
            self.assertIn(prop, copy.PropertiesList)
        self.assertEqual(copy.Where, V(1, 2, 3))

    def test_r0_library_members_follow_links_and_refuse(self):
        body, box = self.body(self.doc, "SrcM", (60, 40, 10), box="SrcBoxM")
        sk, pd, sk2, pk = self.boss_with_hole(self.doc, body, (box, face_of(box, (0, 0, 1))), "M")
        order = [sk, pd, sk2, pk]
        self.assertEqual(PL.libraryMembers([pd, pk]), order)
        self.assertEqual(PL.libraryMembers([pk, pd]), order)
        self.assertEqual(PL.libraryMembers([pd]), [sk, pd])
        self.assertEqual(PL.libraryMembers(order), order)
        # origin features and the base box are not pulled in, whatever the sketches attach to
        self.assertNotIn(box, PL.libraryMembers([pd, pk]))
        path = self.lib("members")
        selected = PL.exportLibrary(PL.libraryMembers([pd, pk]), path)
        self.assertEqual(selected, PL.exportLibrary(order, self.lib("full")))
        with self.assertRaises(ValueError) as cm:
            PL.libraryMembers([sk])
        self.assertIn("a library needs at least one feature", str(cm.exception))
        with self.assertRaises(ValueError):
            PL.libraryMembers([])
        other, obox = self.body(self.doc, "SrcM2", (20, 20, 20), box="SrcBoxM2")
        with self.assertRaises(ValueError) as cm:
            PL.libraryMembers([pd, obox])
        self.assertIn("the members must belong to one body", str(cm.exception))

    def test_r0_held_insert_runs_inside_the_callers_transaction(self):
        path, _info, _src, _g = self.hole_lib("held")
        target, tbox = self.target("TH")
        count, tip, volume = len(self.doc.Objects), target.Tip.Name, target.Shape.Volume
        self.doc.openTransaction("held")
        out = PL.insertLibraryHeld(target, path, picks={"face1": (tbox, face_of(tbox, (0, 0, 1)))})
        self.assertEqual(len(out), 2)
        self.assertEqual(self.doc.getObject("LibraryInsert") is not None, True)
        self.assertTrue(self.doc.HasPendingTransaction)
        self.doc.abortTransaction()
        self.assertEqual((len(self.doc.Objects), target.Tip.Name, target.Shape.Volume), (count, tip, volume))
        self.doc.openTransaction("held again")
        with self.assertRaises(ValueError):
            PL.insertLibraryHeld(target, path, picks={})
        self.doc.abortTransaction()
        self.assertEqual((len(self.doc.Objects), target.Tip.Name), (count, tip))
