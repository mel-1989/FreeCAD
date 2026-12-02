# SPDX-License-Identifier: LGPL-2.1-or-later
"""Routing tests (cad-fork G17 slice 5a): closed forms and cases written from the frozen spec."""

import ast
import json
import math
import os
import re
import shutil
import tempfile
import time
import unittest

import FreeCAD

import Route
import RouteSpec
from Routing import RoutingError, bend_table, bom_rows, build_route, makeRoute, pipe_spec, plan_route, tube_spec

V = FreeCAD.Vector

ROUTE11 = [
    V(0, 0, 0), V(200, 0, 0), V(200, 150, 0), V(200, 150, 180), V(320, 230, 260), V(320, 330, 260),
    V(450, 330, 330), V(450, 330, 500), V(380, 260, 560), V(380, 100, 560), V(250, 100, 640), V(250, -60, 640),
]
CUT11 = 1594.484483244162
L_ROUTE = [V(0, 0, 0), V(100, 0, 0), V(100, 100, 0)]
CORNER = [V(0, 0, 0), V(100, 0, 0), V(100, 100, 0), V(100, 100, 100)]
BIG_CORNER = [V(0, 0, 0), V(400, 0, 0), V(400, 400, 0), V(400, 400, 400)]


def zigzag(mid, first=100.0):
    return [V(0, 0, 0), V(first, 0, 0), V(first, mid, 0), V(first + 100.0, mid, 0)]


def ring_area(spec):
    ro = spec["od"] / 2.0
    return math.pi * (ro * ro - (ro - spec["wall"]) ** 2)


class TestTables(unittest.TestCase):
    def test_pipe_table_and_keys(self):
        self.assertEqual(sorted(RouteSpec.PIPE_SIZES), [15, 20, 25, 32, 40, 50, 65, 80, 100])
        self.assertEqual(len(RouteSpec.pipe_keys()), 18)
        sp = pipe_spec("DN50 Sch 40")
        self.assertEqual(sp, {"kind": "pipe", "family": "Steel pipe", "size": "DN50 Sch 40", "od": 60.325, "wall": 3.912, "dn": 50})
        self.assertEqual(pipe_spec("DN15 Sch 80")["wall"], 3.734)
        for bad in ("DN90 Sch 40", "DN50 Sch 10", "DN50", "dn50 Sch 40", ""):
            with self.assertRaises(RoutingError):
                pipe_spec(bad)

    def test_elbow_radii_follow_the_rules(self):
        for dn, (nps, _od, _w40, _w80) in RouteSpec.PIPE_SIZES.items():
            val = sum(float(eval(x)) for x in nps.split())
            self.assertAlmostEqual(RouteSpec.ELBOW_3R[dn], 3.0 * val * 25.4, places=9)
            self.assertAlmostEqual(RouteSpec.ELBOW_LR[dn], max(38.1, 1.5 * val * 25.4), places=9)

    def test_bend_radius(self):
        sp = pipe_spec("DN50 Sch 40")
        self.assertEqual(RouteSpec.bend_radius(sp, "LR"), 76.2)
        self.assertEqual(RouteSpec.bend_radius(sp, "3R"), 152.4)
        self.assertEqual(RouteSpec.bend_radius(sp, 55), 55.0)
        tb = tube_spec(24, 3)
        self.assertAlmostEqual(RouteSpec.bend_radius(tb, "2.5D"), 60.0, places=9)
        for spec, how in ((tb, "LR"), (tb, "3R"), (tb, "xD"), (tb, "2.5"), (sp, "2D"), (sp, 0), (sp, -3), (tb, float("nan"))):
            with self.assertRaises(RoutingError):
                RouteSpec.bend_radius(spec, how)

    def test_tube_spec_range(self):
        self.assertEqual(tube_spec(25, 2)["size"], "25 x 2 mm")
        self.assertEqual(tube_spec(24.5, 2.25)["size"], "24.5 x 2.25 mm")
        for od, wall in ((2.9, 0.3), (150.1, 2), (25, 0.29), (25, 12.4), (25, 12.5), (float("inf"), 1), (25, float("nan"))):
            with self.assertRaises(RoutingError):
                tube_spec(od, wall)


class TestPlan(unittest.TestCase):
    def test_cut_length_L(self):
        p = plan_route(L_ROUTE, 20)
        self.assertAlmostEqual(p["cut_length"], 160.0 + 10.0 * math.pi, places=9)
        self.assertEqual(p["bend_count"], 1)
        self.assertEqual(p["rotations_deg"], [None])

    def test_cut_length_11_segments(self):
        p = plan_route(ROUTE11, 40)
        self.assertLess(abs(p["cut_length"] - CUT11) / CUT11, 1e-9)
        self.assertEqual(p["bend_count"], 10)
        self.assertAlmostEqual(sum(p["straights"]) + 40 * sum(math.radians(t) for t in p["thetas_deg"]), p["cut_length"], places=9)

    def test_corner_straights_angles_rotation(self):
        p = plan_route(CORNER, 10)
        for got, want in zip(p["straights"], (90, 80, 90)):
            self.assertAlmostEqual(got, want, places=9)
        self.assertEqual([round(t, 9) for t in p["thetas_deg"]], [90.0, 90.0])
        self.assertIsNone(p["rotations_deg"][0])
        self.assertAlmostEqual(p["rotations_deg"][1], 90.0, places=9)

    def test_u_and_s_rotation(self):
        u = [V(0, 0, 0), V(100, 0, 0), V(100, 100, 0), V(0, 100, 0)]
        s = [V(0, 0, 0), V(100, 0, 0), V(100, 100, 0), V(200, 100, 0)]
        self.assertAlmostEqual(plan_route(u, 10)["rotations_deg"][1], 0.0, places=9)
        self.assertAlmostEqual(plan_route(s, 10)["rotations_deg"][1], 180.0, places=9)

    def test_rotation_against_dihedral(self):
        p = plan_route(ROUTE11, 40)
        pts = p["points"]
        for i in range(1, len(p["rotations_deg"])):
            b1, b2, b3 = pts[i] - pts[i - 1], pts[i + 1] - pts[i], pts[i + 2] - pts[i + 1]
            n1, n2 = b1.cross(b2), b2.cross(b3)
            dih = math.degrees(math.atan2(n2.dot(n1.cross(b2)) / b2.Length, n1.dot(n2)))
            want = -dih
            if want <= -180 + 1e-9:
                want = 180.0
            self.assertAlmostEqual(p["rotations_deg"][i], want, places=6)

    def test_fit_threshold_is_the_straight_not_the_tangent_sum(self):
        for mid, ok in ((61, True), (60.001, True), (60, False), (59.9, False)):
            if ok:
                self.assertEqual(plan_route(zigzag(mid), 30)["bend_count"], 2, mid)
            else:
                with self.assertRaises(RoutingError) as cm:
                    plan_route(zigzag(mid), 30)
                self.assertIn("segment 2", str(cm.exception))
        for first, ok in ((40, True), (30.001, True), (30, False), (29.9, False)):
            if ok:
                plan_route(zigzag(100, first), 30)
            else:
                with self.assertRaises(RoutingError) as cm:
                    plan_route(zigzag(100, first), 30)
                self.assertIn("segment 1", str(cm.exception))

    def test_unequal_angles_threshold(self):
        # 60 degree then 120 degree turn at R 30: tangents R tan 30 + R tan 60 = 69.282...
        def pts(mid):
            u1 = V(math.cos(math.radians(60)), math.sin(math.radians(60)), 0)
            p1 = V(100, 0, 0)
            p2 = p1 + u1 * mid
            return [V(0, 0, 0), p1, p2, p2 + V(-100, 0, 0)]
        self.assertEqual(plan_route(pts(69.292), 30)["bend_count"], 2)
        with self.assertRaises(RoutingError):
            plan_route(pts(69.272), 30)

    def test_min_straight_parameter(self):
        self.assertEqual(plan_route(zigzag(60.5), 30, min_straight=0.4)["bend_count"], 2)
        with self.assertRaises(RoutingError):
            plan_route(zigzag(60.5), 30, min_straight=0.6)

    def test_inputs_unchanged(self):
        pts = [V(p) for p in ROUTE11]
        plan_route(pts, 40)
        for a, b in zip(pts, ROUTE11):
            self.assertEqual(tuple(a), tuple(b))


class TestDegenerate(unittest.TestCase):
    def test_collinear_point_is_merged(self):
        with_mid = [V(0, 0, 0), V(50, 0, 0), V(100, 0, 0), V(100, 100, 0)]
        a, b = plan_route(with_mid, 20), plan_route(L_ROUTE, 20)
        self.assertEqual(a["bend_count"], 1)
        self.assertEqual(len(a["points"]), 3)
        self.assertAlmostEqual(a["cut_length"], b["cut_length"], places=9)

    def test_refusals(self):
        cases = {
            "duplicate": [V(0, 0, 0), V(100, 0, 0), V(100, 0, 0), V(100, 100, 0)],
            "hairpin": [V(0, 0, 0), V(100, 0, 0), V(0, 0.001, 0)],
            "closed": [V(0, 0, 0), V(100, 0, 0), V(100, 100, 0), V(0, 0, 0)],
            "one point": [V(0, 0, 0)],
            "nothing": [],
            "nan": [V(0, 0, 0), V(float("nan"), 0, 0)],
            "inf": [V(0, 0, 0), V(float("inf"), 0, 0)],
            "reversal": [V(0, 0, 0), V(100, 0, 0), V(50, 0, 0)],
        }
        for name, pts in cases.items():
            with self.assertRaises(RoutingError, msg=name):
                plan_route(pts, 10)
        for bad in (0, -5, float("nan")):
            with self.assertRaises(RoutingError):
                plan_route(L_ROUTE, bad)

    def test_two_points_make_a_straight_tube(self):
        sp = tube_spec(24, 3)
        s = build_route([V(0, 0, 0), V(0, 0, 250)], sp, 50)
        self.assertAlmostEqual(s.Volume, ring_area(sp) * 250, delta=1e-6 * s.Volume)
        self.assertTrue(s.isValid())
        self.assertEqual(plan_route([V(0, 0, 0), V(0, 0, 250)], 50)["straights"], [250.0])


class TestBuild(unittest.TestCase):
    def test_volume_and_validity_11_segments(self):
        sp = tube_spec(24, 3)
        t0 = time.time()
        s = build_route(ROUTE11, sp, 40)
        self.assertLess(time.time() - t0, 0.5)
        self.assertEqual(s.ShapeType, "Solid")
        self.assertTrue(s.isValid())
        s.check(True)
        self.assertLess(abs(s.Volume - ring_area(sp) * CUT11) / (ring_area(sp) * CUT11), 1e-9)

    def test_pipe_volume(self):
        sp = pipe_spec("DN50 Sch 40")
        pts = [V(0, 0, 0), V(300, 0, 0), V(300, 300, 0), V(300, 300, 300)]
        s = build_route(pts, sp, 76.2)
        want = ring_area(sp) * plan_route(pts, 76.2)["cut_length"]
        self.assertLess(abs(s.Volume - want) / want, 1e-9)
        s.check(True)

    def test_radius_against_tube(self):
        sp = tube_spec(24, 3)
        pts = [V(0, 0, 0), V(200, 0, 0), V(200, 200, 0)]
        for r in (13, 12.02):
            build_route(pts, sp, r).check(True)
        for r in (12.01, 12, 11.9, 6):
            with self.assertRaises(RoutingError):
                build_route(pts, sp, r)

    def test_skipped_fillet_is_refused(self):
        sp = tube_spec(24, 3)
        with self.assertRaises(RoutingError):
            build_route(zigzag(60), sp, 30)

    def test_fit_boundary_builds(self):
        sp = tube_spec(24, 3)
        s = build_route(zigzag(60.001), sp, 30)
        want = ring_area(sp) * plan_route(zigzag(60.001), 30)["cut_length"]
        self.assertLess(abs(s.Volume - want) / want, 1e-6)


class TestErrors(unittest.TestCase):
    def test_every_error_raises_and_adds_nothing(self):
        doc = FreeCAD.newDocument("RouteErrors")
        try:
            sp = tube_spec(24, 3)
            bad = [
                (L_ROUTE[:1], sp, 20), ([V(0, 0, 0), V(0, 0, 0)], sp, 20), (L_ROUTE, sp, 12),
                (L_ROUTE, sp, -1), (L_ROUTE, "DN90 Sch 40", 20), (L_ROUTE, "7 x 4 mm", 20),
                (L_ROUTE, sp, "LR"), (L_ROUTE, "DN50 Sch 40", "2D"), (zigzag(60), sp, 30),
                ([V(0, 0, 0), V(100, 0, 0), V(100, 100, 0), V(0, 0, 0)], sp, 20),
            ]
            for pts, spec, rad in bad:
                before = [V(p) for p in pts]
                with self.assertRaises(RoutingError):
                    makeRoute(pts, spec, rad, doc)
                for a, b in zip(before, pts):
                    self.assertEqual(tuple(a), tuple(b))
            self.assertEqual(len(doc.Objects), 0)
            self.assertTrue(issubclass(RoutingError, ValueError))
        finally:
            FreeCAD.closeDocument(doc.Name)


class TestFeature(unittest.TestCase):
    def test_make_route_and_properties(self):
        doc = FreeCAD.newDocument("RouteFeat")
        try:
            f = makeRoute(ROUTE11, "DN15 Sch 80", 38.1, doc, name="Run")
            self.assertEqual(f.TypeId, "Part::FeaturePython")
            self.assertEqual(f.Spec, "DN15 Sch 80")
            self.assertEqual(len(f.Points), 12)
            self.assertAlmostEqual(f.Radius.Value, 38.1)
            self.assertEqual(json.loads(f.Report)["bend_count"], 10)
            self.assertAlmostEqual(f.Length.Value, plan_route(ROUTE11, 38.1)["cut_length"], places=9)
            doc.recompute()
            self.assertEqual(f.State.count("Invalid"), 0)
            sp = pipe_spec("DN15 Sch 80")
            self.assertAlmostEqual(f.Shape.Volume, ring_area(sp) * f.Length.Value, delta=1e-9 * f.Shape.Volume)
            # end face ring: outer and inner circle radii of the face at the start
            ring = [fc for fc in f.Shape.Faces if fc.Surface.__class__.__name__ == "Plane"]
            self.assertEqual(len(ring), 2)
            start = [fc for fc in ring if (fc.CenterOfMass - ROUTE11[0]).Length < 1e-6][0]
            radii = sorted(e.Curve.Radius for e in start.Edges)
            self.assertAlmostEqual(radii[1], sp["od"] / 2.0, places=6)
            self.assertAlmostEqual(radii[1] - radii[0], sp["wall"], places=6)
        finally:
            FreeCAD.closeDocument(doc.Name)

    def test_in_a_rotated_part(self):
        doc = FreeCAD.newDocument("RoutePart")
        try:
            part = doc.addObject("App::Part", "Part")
            part.Placement = FreeCAD.Placement(V(10, 20, 30), FreeCAD.Rotation(V(0, 0, 1), 90))
            f = makeRoute(BIG_CORNER, "DN50 Sch 40", 76.2, doc, container=part)
            doc.recompute()
            self.assertIs(f.getParentGeoFeatureGroup(), part)
            self.assertIn(f, part.Group)
            placed = f.Shape.copy()
            placed.Placement = part.Placement.multiply(f.Placement)
            moved = [part.Placement.multVec(p) for p in BIG_CORNER]
            ref = build_route(moved, pipe_spec("DN50 Sch 40"), 76.2)
            self.assertAlmostEqual(placed.Volume, ref.Volume, delta=1e-6)
            self.assertLess((placed.CenterOfMass - ref.CenterOfMass).Length, 1e-6)
        finally:
            FreeCAD.closeDocument(doc.Name)

    def test_bend_table(self):
        doc = FreeCAD.newDocument("RouteTable")
        try:
            f = makeRoute(CORNER, tube_spec(10, 1), 10, doc)
            rows = bend_table(f)
            self.assertEqual([r["item"] for r in rows], [1, 2, 3])
            self.assertEqual(set(rows[0]), {"item", "straight_mm", "rotation_deg", "bend_deg"})
            self.assertIsNone(rows[0]["rotation_deg"])
            self.assertIsNone(rows[-1]["bend_deg"])
            self.assertAlmostEqual(rows[1]["rotation_deg"], 90.0, places=9)
            self.assertAlmostEqual(rows[0]["bend_deg"], 90.0, places=9)
            self.assertAlmostEqual(sum(r["straight_mm"] for r in rows) + f.Radius.Value * math.pi, f.Length.Value, places=9)
        finally:
            FreeCAD.closeDocument(doc.Name)

    def test_save_reopen_recompute(self):
        tmp = tempfile.mkdtemp()
        try:
            doc = FreeCAD.newDocument("RouteSave")
            f = makeRoute(ROUTE11, tube_spec(24, 3), "2D", doc)
            name = f.Name
            vol, rows = f.Shape.Volume, bom_rows(doc)
            path = os.path.join(tmp, "run.FCStd")
            doc.saveAs(path)
            FreeCAD.closeDocument(doc.Name)
            doc2 = FreeCAD.openDocument(path)
            g = doc2.getObject(name)
            self.assertEqual(g.Proxy.__class__.__name__, "Route")
            doc2.recompute()
            self.assertEqual([o.Name for o in doc2.Objects if "Invalid" in o.State or "Error" in o.State], [])
            self.assertAlmostEqual(g.Shape.Volume, vol, delta=1e-12 * vol)
            rows2 = bom_rows(doc2)
            self.assertEqual(len(rows2), len(rows))
            for a, b in zip(rows, rows2):
                for k in Route.KEYS:
                    if isinstance(a[k], float):
                        self.assertAlmostEqual(a[k], b[k], delta=1e-6 * max(1.0, abs(a[k])))
                    elif k != "document":
                        self.assertEqual(a[k], b[k])
            FreeCAD.closeDocument(doc2.Name)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestBom(unittest.TestCase):
    def _doc(self):
        doc = FreeCAD.newDocument("RouteBom")
        a = [V(0, 0, 0), V(300, 0, 0), V(300, 300, 0)]
        b = [V(0, 0, 0), V(0, 300, 0), V(0, 300, 300)]
        makeRoute(a, "DN50 Sch 40", 76.2, doc)
        makeRoute(b, "DN50 Sch 40", 76.2, doc)
        makeRoute([V(0, 0, 0), V(250, 0, 0)], tube_spec(25, 2), 40, doc)
        makeRoute(a, "DN40 Sch 80", 57.15, doc)
        return doc

    def test_rows(self):
        doc = self._doc()
        try:
            rows = bom_rows(doc)
            self.assertEqual(rows, bom_rows(doc))
            self.assertEqual([list(r) for r in rows], [Route.KEYS] * 3)
            self.assertEqual([r["item"] for r in rows], [1, 2, 3])
            self.assertEqual([r["kind"] for r in rows], ["pipe", "tube", "pipe"])
            self.assertEqual(rows[0]["quantity"], 2)
            self.assertEqual(rows[1]["size"], "25 x 2 mm")
            self.assertEqual(rows[1]["family"], "Steel tube")
            for r in rows:
                self.assertAlmostEqual(r["total_length_mm"], r["length_mm"] * r["quantity"], places=9)
                self.assertAlmostEqual(r["mass_kg"], r["mass_each_kg"] * r["quantity"], places=12)
                self.assertEqual(r["material"], "Steel")
                self.assertIsNone(r["start_angle_deg"])
                self.assertIsNone(r["end_angle_deg"])
            self.assertEqual(rows[0]["description"], "Steel pipe DN50 Sch 40, cut %.3f mm, 1 bends" % rows[0]["length_mm"])
        finally:
            FreeCAD.closeDocument(doc.Name)

    def test_keys_match_weldment_when_present(self):
        try:
            import WeldBOM
        except ImportError:
            self.skipTest("Weldment not installed")
        self.assertEqual(Route.KEYS, WeldBOM.KEYS)

    def test_mass(self):
        doc = FreeCAD.newDocument("RouteMass")
        try:
            sp = tube_spec(24, 3)
            makeRoute(ROUTE11, sp, 40, doc)
            row = bom_rows(doc)[0]
            self.assertLess(abs(row["mass_each_kg"] - ring_area(sp) * CUT11 * 7.85e-6) / row["mass_each_kg"], 1e-9)
            handbook = (24 - 3) * 3 * 0.0246615 * CUT11 / 1000.0
            self.assertLess(abs(row["mass_each_kg"] - handbook) / handbook, 1e-6)
        finally:
            FreeCAD.closeDocument(doc.Name)


class TestKernelErrorsWrapped(unittest.TestCase):
    """Run 145 verifier M3 and L2: only RoutingError leaves the API, for near-straight turns and bad points."""

    def test_tiny_turns_raise_only_routing_error(self):
        spec = tube_spec(24, 3)
        for deg in (1e-6, 1e-5, 1e-4, 3e-4, 1e-3):
            y = 100.0 * math.tan(math.radians(deg))
            pts = [FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(100, 0, 0), FreeCAD.Vector(200, y, 0)]
            try:
                build_route(pts, spec, 40.0)
            except RoutingError:
                pass

    def test_make_route_bad_points(self):
        doc = FreeCAD.newDocument("RouteBadPoints")
        try:
            for pts in ([(0, 0), (100, 0)], "abc", None, [None, (1, 2, 3)]):
                with self.assertRaises(RoutingError):
                    makeRoute(pts, tube_spec(24, 3), 40.0, doc=doc)
            self.assertEqual(len(doc.Objects), 0)
        finally:
            FreeCAD.closeDocument(doc.Name)


class TestHygiene(unittest.TestCase):
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    FORBIDDEN = re.compile(r"\b(ASME|ISO|DIN|EN|B36|B16|ANSI|Texas|Wermac|Engineers Edge|Parker|Swagelok)\b")

    def _sources(self):
        for name in ("RouteSpec.py", "RouteGeom.py", "Route.py", "Routing.py", "Clash.py", "RouteSource.py", "Mating.py", "Harness.py", "Nailboard.py", "RoutingViewProviders.py", "RoutingCommands.py", "RoutingPanels.py", "RoutingSelection.py", "InitGui.py", "TestRoutingGui.py", "RoutingGuiTests/__init__.py", "RoutingGuiTests/fixture.py", "RoutingGuiTests/test_registration.py", "RoutingGuiTests/test_panels.py", "RoutingGuiTests/test_pipework.py", "RoutingGuiTests/test_nailboard.py", "Init.py", "TestRouting.py"):
            yield name, os.path.join(self.ROOT, name)

    def test_spdx_headers(self):
        for name, path in self._sources():
            with open(path) as fh:
                self.assertEqual(fh.readline().strip(), "# SPDX-License-Identifier: LGPL-2.1-or-later", name)

    def test_no_standard_or_vendor_in_strings(self):
        for name, path in self._sources():
            with open(path) as fh:
                tree = ast.parse(fh.read())
            doc_nodes = set()
            for node in ast.walk(tree):
                if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)) and node.body and isinstance(node.body[0], ast.Expr):
                    doc_nodes.add(id(node.body[0].value))
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in doc_nodes:
                    self.assertIsNone(self.FORBIDDEN.search(node.value), "%s: %r" % (name, node.value))

    def test_error_messages_are_clean(self):
        msgs = []
        for call in (lambda: pipe_spec("DN90 Sch 40"), lambda: tube_spec(1, 1), lambda: plan_route(zigzag(60), 30),
                     lambda: build_route(L_ROUTE, tube_spec(24, 3), 12)):
            try:
                call()
            except RoutingError as e:
                msgs.append(str(e))
        self.assertEqual(len(msgs), 4)
        for m in msgs:
            self.assertIsNone(self.FORBIDDEN.search(m), m)
