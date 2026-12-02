# SPDX-License-Identifier: LGPL-2.1-or-later
"""Fitting tests (cad-fork G17 slice 5b): tables, closed forms, ports, placement, the fitted route and the BOM."""

import ast
import json
import math
import os
import re
import shutil
import tempfile
import unittest

import FreeCAD
import Part

import FitSpec
import Route
from Routing import (
    RoutingError,
    bom_rows,
    build_fitting,
    fit_route,
    fitting_ports,
    fitting_spec,
    is_fitting,
    makeFitting,
    makeRoute,
    pipe_spec,
)
from RoutingTests.testRoute import ROUTE11, ring_area

V = FreeCAD.Vector

CORNER = [V(0, 0, 0), V(500, 0, 0), V(500, 500, 0), V(500, 500, 500)]
KEYS = ("DN50 Sch 40", "DN15 Sch 80")


def _ro_ri(key):
    sp = pipe_spec(key)
    return sp["od"] / 2.0, sp["od"] / 2.0 - sp["wall"]


def _rel(a, b):
    return abs(a - b) / abs(b)


def _ring_radii(shape, centre):
    """Sorted radii of the circular edges of the planar face centred at ``centre``."""
    for fc in shape.Faces:
        if fc.Surface.__class__.__name__ == "Plane" and (fc.CenterOfMass - centre).Length < 1e-6 and len(fc.Edges) == 2:
            return sorted(e.Curve.Radius for e in fc.Edges)
    raise AssertionError("no ring face at %r" % (centre,))


def _piece_ends(piece):
    """(start, end) ports of a piece of a fitted run as (position, outward axis) pairs, in the container frame."""
    if is_fitting(piece):
        ports = fitting_ports(piece)
        return (ports[0]["position"], ports[0]["axis"]), (ports[1]["position"], ports[1]["axis"])
    pts = [V(p) for p in piece.Points]
    d = pts[-1] - pts[0]
    d.normalize()
    return (pts[0], d * -1.0), (pts[-1], d)


def _piece_closed_form(piece):
    if is_fitting(piece):
        import FitGeom

        return FitGeom.fitting_volume(FitSpec.fitting_spec(piece.Kind, piece.Spec, piece.Spec2 or None))
    return ring_area(pipe_spec(piece.Spec)) * (V(piece.Points[-1]) - V(piece.Points[0])).Length


class TestFitTables(unittest.TestCase):
    def test_tables(self):
        self.assertEqual(FitSpec.ELBOW_A90, FitSpec.ELBOW_LR)
        dns = [15, 20, 25, 32, 40, 50, 65, 80, 100]
        for t in (FitSpec.ELBOW_B45, FitSpec.TEE_C, FitSpec.FLANGE_150):
            self.assertEqual(sorted(t), dns)
        self.assertEqual(FitSpec.ELBOW_B45[50], 34.925)
        self.assertEqual(FitSpec.TEE_C[100], 104.775)
        for t in (FitSpec.ELBOW_B45, FitSpec.TEE_C):
            for v in t.values():
                self.assertAlmostEqual(v / 25.4 * 8.0, round(v / 25.4 * 8.0), places=9)
        self.assertEqual(len(FitSpec.REDUCER_L), 26)
        for pair in ((100, 32), (100, 25), (80, 25), (100, 15), (50, 15), (65, 20)):
            self.assertNotIn(pair, FitSpec.REDUCER_L)
        self.assertEqual(FitSpec.REDUCER_L[(50, 25)], 76.2)
        self.assertEqual(FitSpec.REDUCER_L[(20, 15)], 38.1)
        self.assertEqual(FitSpec.FLANGE_150[50], (152.4, 17.526, 91.948, 77.724, 61.976, 120.65, 4, 19.05))
        self.assertEqual(FitSpec.FLANGE_150[100][6], 8)
        self.assertEqual(FitSpec.RF_HEIGHT, 1.6)

    def test_spec_strings_and_ports(self):
        s = fitting_spec("elbow90", "DN50 Sch 40")
        self.assertEqual(s["description"], "Steel elbow 90 deg DN50 Sch 40, long radius, centre to end 76.200 mm")
        self.assertEqual((s["kind"], s["variant"], s["family"], s["size"], s["dn2"]), ("elbow", "elbow90", "Steel elbow 90 deg", "DN50 Sch 40", None))
        self.assertEqual([p["name"] for p in s["ports"]], ["in", "out"])
        self.assertEqual(fitting_spec("tee", "DN50 Sch 40")["description"], "Steel tee DN50 Sch 40, equal, centre to end 63.500 mm")
        r = fitting_spec("reducer", "DN50 Sch 40", "DN25 Sch 40")
        self.assertEqual(r["size"], "DN50 x DN25 Sch 40")
        self.assertEqual(r["description"], "Steel reducer DN50 x DN25 Sch 40, concentric, length 76.200 mm")
        self.assertEqual(r["dn2"], 25)
        f = fitting_spec("flange", "DN50 Sch 40")
        self.assertEqual(f["size"], "DN50 Sch 40 Class 150")
        self.assertEqual(f["description"], "Steel weld-neck flange DN50 Sch 40 Class 150, raised face")
        self.assertAlmostEqual(f["ports"][1]["position"][2], 1.6 + 61.976, places=9)
        self.assertEqual(fitting_spec("elbow45", "DN50 Sch 40")["family"], "Steel elbow 45 deg")

    def test_spec_refusals(self):
        bad = [
            lambda: fitting_spec("elbow60", "DN50 Sch 40"),
            lambda: fitting_spec("tee", "25 x 2 mm"),
            lambda: fitting_spec("tee", "DN90 Sch 40"),
            lambda: fitting_spec("tee", "DN50 Sch 40", "DN25 Sch 40"),
            lambda: fitting_spec("reducer", "DN50 Sch 40"),
            lambda: fitting_spec("reducer", "DN50 Sch 40", "DN25 Sch 80"),
            lambda: fitting_spec("reducer", "DN25 Sch 40", "DN50 Sch 40"),
            lambda: fitting_spec("reducer", "DN50 Sch 40", "DN50 Sch 40"),
            lambda: fitting_spec("reducer", "DN100 Sch 40", "DN15 Sch 40"),
            lambda: fitting_spec("reducer", "DN100 Sch 40", "DN32 Sch 40"),
            lambda: fitting_spec("flange", True),
        ]
        for call in bad:
            with self.assertRaises(RoutingError):
                call()
        for pair in ((100, 32), (100, 25), (80, 25)):
            with self.assertRaises(RoutingError) as cm:
                fitting_spec("reducer", "DN%d Sch 40" % pair[0], "DN%d Sch 40" % pair[1])
            self.assertIn("single-source", str(cm.exception))
            self.assertIn("DN%d x DN%d" % pair, str(cm.exception))


class TestFitSolids(unittest.TestCase):
    def _check(self, solid, expected, tol=1e-9):
        self.assertTrue(solid.isValid())
        self.assertEqual(len(solid.Solids), 1)
        solid.check(True)
        self.assertLess(_rel(solid.Volume, expected), tol)

    def test_elbows(self):
        for key in KEYS:
            ro, ri = _ro_ri(key)
            dn = pipe_spec(key)["dn"]
            r = FitSpec.ELBOW_LR[dn]
            for kind, deg, a in (("elbow90", 90.0, r), ("elbow45", 45.0, FitSpec.ELBOW_B45[dn])):
                spec = fitting_spec(kind, key)
                s = 0.0 if deg == 90.0 else a - r * math.tan(math.radians(22.5))
                self.assertGreaterEqual(s, 0.0)
                self._check(build_fitting(spec), math.pi * (ro * ro - ri * ri) * (2 * s + r * math.radians(deg)))
                tx = math.cos(math.radians(deg))
                ty = math.sin(math.radians(deg))
                pin, pout = spec["ports"]
                self.assertEqual(pin["position"], (-a, 0.0, 0.0))
                self.assertEqual(pin["axis"], (-1.0, 0.0, 0.0))
                self.assertLess(max(abs(x - y) for x, y in zip(pout["position"], (a * tx, a * ty, 0.0))), 1e-9)
                self.assertLess(max(abs(x - y) for x, y in zip(pout["axis"], (tx, ty, 0.0))), 1e-9)

    def test_elbow_end_rings_sit_on_the_ports(self):
        key = "DN50 Sch 40"
        ro, ri = _ro_ri(key)
        spec = fitting_spec("elbow45", key)
        solid = build_fitting(spec)
        for p in spec["ports"]:
            radii = _ring_radii(solid, V(*p["position"]))
            self.assertAlmostEqual(radii[1], ro, places=6)
            self.assertAlmostEqual(radii[0], ri, places=6)

    def test_tee_every_size(self):
        for dn in FitSpec.PIPE_SIZES:
            for sch in (40, 80):
                key = "DN%d Sch %d" % (dn, sch)
                ro, ri = _ro_ri(key)
                c = FitSpec.TEE_C[dn]

                def body(r):
                    return math.pi * r * r * 3 * c - 8.0 / 3.0 * r ** 3

                spec = fitting_spec("tee", key)
                self._check(build_fitting(spec), body(ro) - body(ri))
        spec = fitting_spec("tee", "DN50 Sch 40")
        self.assertEqual(spec["ports"][2]["position"], (0.0, 63.5, 0.0))
        self.assertEqual(spec["ports"][2]["axis"], (0.0, 1.0, 0.0))
        solid = build_fitting(spec)
        self.assertGreater(solid.BoundBox.YMax, 63.4)
        self.assertGreater(solid.BoundBox.YMin, -30.2)

    def test_reducers_every_pair_and_end_rings(self):
        for (large, small), length in FitSpec.REDUCER_L.items():
            sch = 40
            spec = fitting_spec("reducer", "DN%d Sch %d" % (large, sch), "DN%d Sch %d" % (small, sch))
            ol, il = _ro_ri("DN%d Sch %d" % (large, sch))
            os_, is_ = _ro_ri("DN%d Sch %d" % (small, sch))

            def fr(a, b):
                return math.pi * length / 3.0 * (a * a + a * b + b * b)

            solid = build_fitting(spec)
            self._check(solid, fr(ol, os_) - fr(il, is_))
            self.assertEqual(spec["ports"][1]["position"], (length, 0.0, 0.0))
        spec = fitting_spec("reducer", "DN20 Sch 80", "DN15 Sch 80")
        solid = build_fitting(spec)
        for centre, key in ((V(0, 0, 0), "DN20 Sch 80"), (V(38.1, 0, 0), "DN15 Sch 80")):
            ro, ri = _ro_ri(key)
            radii = _ring_radii(solid, centre)
            self.assertAlmostEqual(radii[1], ro, places=6)
            self.assertAlmostEqual(radii[0], ri, places=6)

    def test_flanges(self):
        for key in ("DN15 Sch 40", "DN50 Sch 40", "DN100 Sch 40"):
            ro, ri = _ro_ri(key)
            dn = pipe_spec(key)["dn"]
            o, t, rf, x, l2, bc, nh, dh = FitSpec.FLANGE_150[dn]
            spec = fitting_spec("flange", key)
            solid = build_fitting(spec)
            hub = l2 - t
            expected = (
                math.pi * ((o / 2) ** 2 - ri * ri) * t + math.pi * ((rf / 2) ** 2 - ri * ri) * 1.6
                + math.pi * hub / 3 * ((x / 2) ** 2 + x / 2 * ro + ro * ro) - math.pi * ri * ri * hub - nh * math.pi * (dh / 2) ** 2 * t
            )
            self._check(solid, expected)
            self.assertAlmostEqual(spec["ports"][1]["position"][2], 1.6 + l2, places=9)
            radii = _ring_radii(solid, V(0, 0, 1.6 + l2))
            self.assertAlmostEqual(radii[1], ro, places=6)
            self.assertAlmostEqual(radii[0], ri, places=6)
            holes = [fc for fc in solid.Faces if fc.Surface.__class__.__name__ == "Cylinder" and abs(fc.Surface.Radius - dh / 2) < 1e-9]
            self.assertEqual(len(holes), nh)
            angles = sorted(round(math.degrees(math.atan2(fc.Surface.Center.y, fc.Surface.Center.x)) % 360.0, 6) for fc in holes)
            self.assertEqual(angles, [round(180.0 / nh + 360.0 * k / nh, 6) for k in range(nh)])
            for fc in holes:
                self.assertAlmostEqual(math.hypot(fc.Surface.Center.x, fc.Surface.Center.y), bc / 2, places=6)
            self.assertAlmostEqual(solid.BoundBox.ZMin, 0.0, places=9)
            raised = [fc for fc in solid.Faces if fc.Surface.__class__.__name__ == "Cylinder" and abs(fc.Surface.Radius - rf / 2) < 1e-9]
            self.assertEqual(len(raised), 1)
            self.assertAlmostEqual(raised[0].BoundBox.ZLength, 1.6, places=9)

    def test_kernel_and_spec_garbage_is_a_routing_error(self):
        for bad in (None, {}, {"variant": "tee"}, {"variant": "tee", "size": 5}, {"variant": "reducer", "size": "DN50 Sch 40"}):
            with self.assertRaises(RoutingError):
                build_fitting(bad)


class TestFitFeature(unittest.TestCase):
    def test_make_fitting_refusals_add_nothing(self):
        doc = FreeCAD.newDocument("FitRefuse")
        try:
            cases = [
                dict(kind="elbow99", size="DN50 Sch 40"),
                dict(kind="tee", size="25 x 2 mm"),
                dict(kind="reducer", size="DN100 Sch 40", size2="DN25 Sch 40"),
                dict(kind="tee", size="DN50 Sch 40", placement="not a placement"),
                dict(kind="tee", size="DN50 Sch 40", placement=FreeCAD.Placement(V(float("nan"), 0, 0), FreeCAD.Rotation())),
                dict(kind=True, size="DN50 Sch 40"),
            ]
            for kw in cases:
                with self.assertRaises(RoutingError):
                    makeFitting(doc=doc, **kw)
                self.assertEqual(len(doc.Objects), 0)
        finally:
            FreeCAD.closeDocument(doc.Name)

    def test_placement_and_ports(self):
        doc = FreeCAD.newDocument("FitPlace")
        try:
            pl = FreeCAD.Placement(V(1000, 200, 50), FreeCAD.Rotation(V(0, 0, 1), 90))
            f = makeFitting("tee", "DN50 Sch 40", placement=pl, doc=doc, name="T")
            self.assertEqual(f.TypeId, "Part::FeaturePython")
            self.assertEqual((f.Kind, f.Spec, f.Spec2), ("tee", "DN50 Sch 40", ""))
            ports = {p["name"]: p for p in fitting_ports(f)}
            exp = {"run-": ((1000, 136.5, 50), (0, -1, 0)), "run+": ((1000, 263.5, 50), (0, 1, 0)), "branch": ((936.5, 200, 50), (-1, 0, 0))}
            for name, (pos, ax) in exp.items():
                self.assertLess((ports[name]["position"] - V(*pos)).Length, 1e-9, name)
                self.assertLess((ports[name]["axis"] - V(*ax)).Length, 1e-9, name)
                self.assertAlmostEqual(ports[name]["axis"].Length, 1.0, places=12)
            local = build_fitting(fitting_spec("tee", "DN50 Sch 40"))
            self.assertAlmostEqual(f.Shape.Volume, local.Volume, delta=1e-9 * local.Volume)
            self.assertLess((f.Shape.CenterOfMass - pl.multVec(local.CenterOfMass)).Length, 1e-6)
            self.assertEqual(json.loads(f.Report)["variant"], "tee")
        finally:
            FreeCAD.closeDocument(doc.Name)

    def test_in_a_rotated_part(self):
        doc = FreeCAD.newDocument("FitPart")
        try:
            part = doc.addObject("App::Part", "Part")
            part.Placement = FreeCAD.Placement(V(10, 20, 30), FreeCAD.Rotation(V(0, 0, 1), 90))
            own = FreeCAD.Placement(V(5, 0, 0), FreeCAD.Rotation())
            f = makeFitting("elbow90", "DN50 Sch 40", placement=own, doc=doc, container=part)
            self.assertIs(f.getParentGeoFeatureGroup(), part)
            ports = fitting_ports(f)
            self.assertLess((ports[0]["position"] - V(5 - 76.2, 0, 0)).Length, 1e-9)
            placed = f.Shape.copy()
            placed.Placement = part.Placement.multiply(f.Placement)
            ref = build_fitting(fitting_spec("elbow90", "DN50 Sch 40"))
            ref.Placement = part.Placement.multiply(own)
            self.assertLess((placed.CenterOfMass - ref.CenterOfMass).Length, 1e-6)
            self.assertAlmostEqual(placed.Volume, ref.Volume, delta=1e-6)
            self.assertLess((placed.BoundBox.Center - ref.BoundBox.Center).Length, 1e-6)
        finally:
            FreeCAD.closeDocument(doc.Name)

    def test_save_reopen_recompute(self):
        tmp = tempfile.mkdtemp()
        try:
            doc = FreeCAD.newDocument("FitSave")
            fit_route(CORNER, "DN50 Sch 40", doc=doc)
            makeFitting("reducer", "DN50 Sch 40", "DN25 Sch 40", doc=doc, placement=FreeCAD.Placement(V(0, 0, 300), FreeCAD.Rotation()))
            makeFitting("flange", "DN50 Sch 40", doc=doc)
            vols = {o.Name: o.Shape.Volume for o in doc.Objects}
            rows = bom_rows(doc)
            path = os.path.join(tmp, "run.FCStd")
            doc.saveAs(path)
            FreeCAD.closeDocument(doc.Name)
            doc2 = FreeCAD.openDocument(path)
            self.assertEqual(sum(1 for o in doc2.Objects if is_fitting(o)), 4)
            doc2.recompute()
            self.assertEqual([o.Name for o in doc2.Objects if "Invalid" in o.State or "Error" in o.State], [])
            for o in doc2.Objects:
                self.assertAlmostEqual(o.Shape.Volume, vols[o.Name], delta=1e-12 * vols[o.Name])
            rows2 = bom_rows(doc2)
            self.assertEqual(len(rows), len(rows2))
            for a, b in zip(rows, rows2):
                for k in Route.KEYS:
                    if isinstance(a[k], float):
                        self.assertAlmostEqual(a[k], b[k], delta=1e-9 * max(1.0, abs(a[k])))
                    elif k != "document":
                        self.assertEqual(a[k], b[k])
            FreeCAD.closeDocument(doc2.Name)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestFitRoute(unittest.TestCase):
    def _run(self, points, key="DN50 Sch 40", **kw):
        doc = FreeCAD.newDocument("FitRun")
        self.addCleanup(FreeCAD.closeDocument, doc.Name)
        return doc, fit_route(points, key, doc=doc, **kw)

    def _assert_chain(self, res):
        pieces = res["pieces"]
        for a, b in zip(pieces, pieces[1:]):
            pa, aa = _piece_ends(a)[1]
            pb, ab = _piece_ends(b)[0]
            self.assertLess((pa - pb).Length, 1e-9)
            self.assertLess((aa + ab).Length, 1e-9)
        fused = pieces[0].Shape.multiFuse([p.Shape for p in pieces[1:]])
        self.assertTrue(fused.isValid())
        self.assertEqual(len(fused.Solids), 1)
        total = sum(_piece_closed_form(p) for p in pieces)
        self.assertLess(_rel(sum(p.Shape.Volume for p in pieces), total), 1e-9)
        self.assertLess(_rel(fused.Volume, total), 1e-9)

    def test_corner_run(self):
        for key, take in (("DN50 Sch 40", 76.2), ("DN15 Sch 80", 38.1)):
            doc, res = self._run(CORNER, key)
            self.assertEqual(len(res["pieces"]), 5)
            self.assertEqual([is_fitting(p) for p in res["pieces"]], [False, True, False, True, False])
            self.assertLess(max(abs(a - b) for a, b in zip(res["cuts_mm"], [500 - take, 500 - 2 * take, 500 - take])), 1e-9)
            self.assertLess(res["end_offset_mm"], 1e-9)
            self.assertEqual([round(p.Shape.Volume - _piece_closed_form(p), 6) for p in res["pieces"]], [0.0] * 5)
            self._assert_chain(res)
        doc, res = self._run(CORNER)
        self.assertEqual(res["cuts_mm"], [423.8, 347.6, 423.8])

    def test_45_then_90_and_mixed_route(self):
        pts = [V(0, 0, 0), V(500, 0, 0), V(800, 300, 0), V(800, 300, 400)]
        doc, res = self._run(pts)
        self.assertLess(max(abs(a - b) for a, b in zip(res["cuts_mm"], [465.075, 313.1391, 323.8])), 1e-3)
        self.assertEqual([p.Kind for p in res["pieces"] if is_fitting(p)], ["elbow45", "elbow90"])
        self.assertLess(res["end_offset_mm"], 1e-9)
        self._assert_chain(res)
        # five turns of 90 and 45 degrees
        s = math.sqrt(0.5)
        dirs = [V(1, 0, 0), V(0, 1, 0), V(s, s, 0), V(0, 0, 1), V(s, 0, s), V(0, 1, 0)]
        p = V(0, 0, 0)
        mixed = [p]
        for d in dirs:
            p = p + d * 600.0
            mixed.append(p)
        doc2, res2 = self._run(mixed, "DN80 Sch 40")
        self.assertEqual(len(res2["pieces"]), 11)
        self.assertEqual(sorted(p.Kind for p in res2["pieces"] if is_fitting(p)), ["elbow45", "elbow45", "elbow90", "elbow90", "elbow90"])
        self.assertLess(res2["end_offset_mm"], 1e-9)
        self._assert_chain(res2)

    def test_turn_refusals_add_nothing(self):
        doc = FreeCAD.newDocument("FitTurn")
        try:
            with self.assertRaises(RoutingError) as cm:
                fit_route(ROUTE11, "DN50 Sch 40", doc=doc)
            self.assertIn("point 3", str(cm.exception))
            self.assertIn("90 or 45", str(cm.exception))
            for tol in (0, 1.5, True, -1, float("nan"), "x"):
                with self.assertRaises(RoutingError):
                    fit_route(CORNER, "DN50 Sch 40", doc=doc, turn_tol_deg=tol)
            for bad_size in ("25 x 2 mm", "DN90 Sch 40", None):
                with self.assertRaises(RoutingError):
                    fit_route(CORNER, bad_size, doc=doc)
            with self.assertRaises(RoutingError):
                fit_route(CORNER, "DN50 Sch 40", doc=doc, min_straight=True)
            # a leg shorter than two elbow take-offs
            with self.assertRaises(RoutingError) as cm:
                fit_route([V(0, 0, 0), V(500, 0, 0), V(500, 150, 0), V(500, 150, 500)], "DN50 Sch 40", doc=doc)
            self.assertIn("segment 2", str(cm.exception))
            for pts in ([V(0, 0, 0)], [V(0, 0, 0), V(0, 0, 0)], [V(0, 0, 0), V(100, 0, 0), V(0, 0, 0)],
                        [V(0, 0, 0), V(300, 0, 0), V(300, 300, 0), V(0, 0, 0)], [V(0, 0, 0), (float("nan"), 0, 0)],
                        [V(0, 0, 0), (True, 0, 0)]):
                with self.assertRaises(RoutingError):
                    fit_route(pts, "DN50 Sch 40", doc=doc)
            self.assertEqual(len(doc.Objects), 0)
        finally:
            FreeCAD.closeDocument(doc.Name)

    def test_turn_tolerance_and_end_offset(self):
        def pts(delta):
            d = math.radians(delta)
            p2 = V(500, 0, 0) + V(-math.sin(d), math.cos(d), 0) * 500
            return [V(0, 0, 0), V(500, 0, 0), p2, V(p2.x, p2.y, 500)]

        doc, res = self._run(pts(0.005))
        self.assertGreater(res["end_offset_mm"], 1e-3)
        self.assertLessEqual(res["end_offset_mm"], 0.1)
        fused = res["pieces"][0].Shape.multiFuse([p.Shape for p in res["pieces"][1:]])
        self.assertTrue(fused.isValid())
        self.assertEqual(len(fused.Solids), 1)
        doc2 = FreeCAD.newDocument("FitTol")
        try:
            with self.assertRaises(RoutingError):
                fit_route(pts(0.02), "DN50 Sch 40", doc=doc2)
            self.assertEqual(len(doc2.Objects), 0)
            res3 = fit_route(pts(0.02), "DN50 Sch 40", doc=doc2, turn_tol_deg=0.05)
            self.assertEqual(len(res3["pieces"]), 5)
        finally:
            FreeCAD.closeDocument(doc2.Name)

    def test_straight_run_and_container(self):
        doc = FreeCAD.newDocument("FitCont")
        try:
            part = doc.addObject("App::Part", "Part")
            part.Placement = FreeCAD.Placement(V(10, 20, 30), FreeCAD.Rotation(V(0, 0, 1), 90))
            res = fit_route([V(0, 0, 0), V(300, 0, 0)], "DN25 Sch 40", doc=doc, container=part)
            self.assertEqual(len(res["pieces"]), 1)
            self.assertEqual(res["cuts_mm"], [300.0])
            res2 = fit_route(CORNER, "DN25 Sch 40", container=part)
            for piece in res["pieces"] + res2["pieces"]:
                self.assertIs(piece.getParentGeoFeatureGroup(), part)
        finally:
            FreeCAD.closeDocument(doc.Name)


class TestFitMate(unittest.TestCase):
    def test_route_from_a_tee_branch_and_a_flange_on_its_end(self):
        doc = FreeCAD.newDocument("FitMate")
        try:
            tee = makeFitting("tee", "DN50 Sch 40", doc=doc, placement=FreeCAD.Placement(V(100, 50, 0), FreeCAD.Rotation(V(0, 0, 1), 90)))
            br = [p for p in fitting_ports(tee) if p["name"] == "branch"][0]
            end = br["position"] + br["axis"] * 300.0
            route = makeRoute([br["position"], end], "DN50 Sch 40", "LR", doc=doc)
            d = br["axis"]
            rot = FreeCAD.Rotation(V(0, 0, 1), d * -1.0)
            y = 1.6 + FitSpec.FLANGE_150[50][4]
            flange = makeFitting("flange", "DN50 Sch 40", doc=doc, placement=FreeCAD.Placement(end + d * y, rot))
            weld = [p for p in fitting_ports(flange) if p["name"] == "weld"][0]
            self.assertLess((weld["position"] - end).Length, 1e-9)
            self.assertLess((weld["axis"] + d).Length, 1e-9)
            self.assertLess((br["position"] - V(route.Points[0])).Length, 1e-9)
            fused = tee.Shape.fuse([route.Shape, flange.Shape])
            self.assertTrue(fused.isValid())
            self.assertEqual(len(fused.Solids), 1)
            fused.Solids[0].check(True)
            total = tee.Shape.Volume + route.Shape.Volume + flange.Shape.Volume
            self.assertLess(_rel(fused.Volume, total), 1e-9)
        finally:
            FreeCAD.closeDocument(doc.Name)


class TestFitBom(unittest.TestCase):
    def _doc(self):
        doc = FreeCAD.newDocument("FitBom")
        fit_route(CORNER, "DN50 Sch 40", doc=doc)
        makeFitting("tee", "DN50 Sch 40", doc=doc)
        makeFitting("reducer", "DN50 Sch 40", "DN25 Sch 40", doc=doc)
        makeFitting("flange", "DN50 Sch 40", doc=doc)
        makeFitting("elbow45", "DN50 Sch 40", doc=doc)
        return doc

    def test_rows(self):
        doc = self._doc()
        try:
            rows = bom_rows(doc)
            self.assertEqual(rows, bom_rows(doc))
            self.assertEqual([list(r) for r in rows], [Route.KEYS] * len(rows))
            self.assertEqual([r["item"] for r in rows], list(range(1, len(rows) + 1)))
            self.assertEqual([r["description"] for r in rows], [
                "Steel pipe DN50 Sch 40, cut 423.800 mm, 0 bends",
                "Steel elbow 90 deg DN50 Sch 40, long radius, centre to end 76.200 mm",
                "Steel pipe DN50 Sch 40, cut 347.600 mm, 0 bends",
                "Steel tee DN50 Sch 40, equal, centre to end 63.500 mm",
                "Steel reducer DN50 x DN25 Sch 40, concentric, length 76.200 mm",
                "Steel weld-neck flange DN50 Sch 40 Class 150, raised face",
                "Steel elbow 45 deg DN50 Sch 40, long radius, centre to end 34.925 mm",
            ])
            self.assertEqual([r["quantity"] for r in rows], [2, 2, 1, 1, 1, 1, 1])
            self.assertEqual([r["kind"] for r in rows], ["pipe", "elbow", "pipe", "tee", "reducer", "flange", "elbow"])
            for r in rows:
                self.assertAlmostEqual(r["mass_kg"], r["mass_each_kg"] * r["quantity"], places=12)
                self.assertEqual(r["material"], "Steel")
                self.assertIsNone(r["start_angle_deg"])
                self.assertIsNone(r["end_angle_deg"])
                if r["kind"] in ("pipe", "tube"):
                    self.assertAlmostEqual(r["total_length_mm"], r["length_mm"] * r["quantity"], places=9)
                else:
                    self.assertIsNone(r["length_mm"])
                    self.assertIsNone(r["total_length_mm"])
            elbow = [o for o in doc.Objects if is_fitting(o) and o.Kind == "elbow90"][0]
            self.assertLess(_rel(rows[1]["mass_each_kg"], elbow.Shape.Volume * 7.85e-6), 1e-9)
        finally:
            FreeCAD.closeDocument(doc.Name)

    def test_stale_fitting_is_refused(self):
        doc = FreeCAD.newDocument("FitStale")
        try:
            f = makeFitting("tee", "DN50 Sch 40", doc=doc)
            bom_rows(doc)
            f.Spec = "DN40 Sch 40"
            with self.assertRaises(RoutingError) as cm:
                bom_rows(doc)
            self.assertIn(f.Label, str(cm.exception))
            doc.recompute()
            self.assertEqual(bom_rows(doc)[0]["size"], "DN40 Sch 40")
            f.Placement = FreeCAD.Placement(V(5, 5, 5), FreeCAD.Rotation())
            self.assertEqual(len(bom_rows(doc)), 1)  # a placement is not a stale shape
            f.Report = "junk"
            self.assertEqual(len(bom_rows(doc)), 1)
        finally:
            FreeCAD.closeDocument(doc.Name)


class TestFitHygiene(unittest.TestCase):
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    FILES = ("FitSpec.py", "FitGeom.py", "Fitting.py", "Route.py", "Routing.py", "Clash.py", "RouteSource.py", "Mating.py", "Harness.py", "Nailboard.py", "RoutingViewProviders.py", "RoutingCommands.py", "RoutingPanels.py", "RoutingSelection.py", "InitGui.py", "TestRoutingGui.py", "RoutingGuiTests/__init__.py", "RoutingGuiTests/fixture.py", "RoutingGuiTests/test_registration.py", "RoutingGuiTests/test_panels.py", "RoutingGuiTests/test_pipework.py", "RoutingGuiTests/test_nailboard.py")
    FORBIDDEN = re.compile(r"\b(ASME|ANSI|ISO|DIN|EN|MSS|ASTM|API|B16|B36|lb)\b|150#|Texas|Wermac|Engineers|ToolBox")

    def test_spdx_headers(self):
        for name in self.FILES + ("RoutingTests/testFitting.py", "RoutingTests/testRepair.py", "RoutingTests/testRepair3.py", "RoutingTests/testClash.py", "RoutingTests/testSource.py", "RoutingTests/testMating.py", "RoutingTests/testRepair4.py", "RoutingTests/testHarness.py", "RoutingTests/testNailboard.py"):
            with open(os.path.join(self.ROOT, name)) as fh:
                self.assertEqual(fh.readline().strip(), "# SPDX-License-Identifier: LGPL-2.1-or-later", name)

    def test_no_standard_or_site_names_in_strings(self):
        for name in self.FILES:
            with open(os.path.join(self.ROOT, name)) as fh:
                tree = ast.parse(fh.read())
            docs = set()
            for node in ast.walk(tree):
                if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)) and node.body and isinstance(node.body[0], ast.Expr):
                    docs.add(id(node.body[0].value))
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
                    self.assertIsNone(self.FORBIDDEN.search(node.value), "%s: %r" % (name, node.value))

    def test_spec_strings_and_messages_are_clean(self):
        texts = []
        for kind, size, size2 in (("elbow90", "DN50 Sch 40", None), ("elbow45", "DN15 Sch 80", None), ("tee", "DN50 Sch 40", None),
                                  ("reducer", "DN50 Sch 40", "DN25 Sch 40"), ("flange", "DN50 Sch 40", None)):
            s = fitting_spec(kind, size, size2)
            texts += [s["family"], s["size"], s["description"]]
        for call in (lambda: fitting_spec("elbow60", "DN50 Sch 40"), lambda: fitting_spec("reducer", "DN100 Sch 40", "DN25 Sch 40"),
                     lambda: fitting_spec("tee", "25 x 2 mm"), lambda: fit_route([V(0, 0, 0)], "DN50 Sch 40"),
                     lambda: fit_route(ROUTE11, "DN50 Sch 40", doc=FreeCAD.newDocument("FitMsg"))):
            try:
                call()
            except RoutingError as e:
                texts.append(str(e))
        for doc in list(FreeCAD.listDocuments().values()):
            if doc.Name.startswith("FitMsg"):
                FreeCAD.closeDocument(doc.Name)
        self.assertEqual(len(texts), 20)
        for t in texts:
            self.assertIsNone(self.FORBIDDEN.search(t), t)
