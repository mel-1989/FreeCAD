# SPDX-License-Identifier: LGPL-2.1-or-later
"""Clash check tests (cad-fork G17 slice 5c-1): ports, mating, overlap volumes, touch, close, frames, errors, random poses.

Reference numbers come from the run 149 probe: DN50 Sch 40 has ro 30.1625 and ri 26.2505 mm; two such pipes crossing at
90 degrees overlap by 5429.986 mm3 at an axis distance of 10 mm (an independent integral gives 5430.146) and are tangent
at 60.325 mm; an end-on overlap of depth t is pi (ro^2 - ri^2) t."""

import math
import os
import subprocess
import sys
import tempfile
import unittest

import FreeCAD
import Part

from Routing import (
    RoutingError,
    clash_check,
    fit_route,
    fitting_ports,
    global_shape,
    is_mated,
    makeFitting,
    makeRoute,
    route_ports,
)

V = FreeCAD.Vector
DN50 = "DN50 Sch 40"
RO, RI = 30.1625, 26.2505
RING = math.pi * (RO * RO - RI * RI)
CORNER = [V(0, 0, 0), V(500, 0, 0), V(500, 500, 0), V(500, 500, 500)]
MIX = [V(0, 0, 0), V(600, 0, 0), V(600, 600, 0), V(600 + 700 * math.sqrt(0.5), 600 + 700 * math.sqrt(0.5), 0),
       V(600 + 700 * math.sqrt(0.5), 600 + 700 * math.sqrt(0.5), 500)]


def rel(a, b):
    return abs(a - b) / abs(b)


class ClashCase(unittest.TestCase):
    def setUp(self):
        self.doc = FreeCAD.newDocument("Clash")
        self.addCleanup(FreeCAD.closeDocument, self.doc.Name)

    def route(self, pts, spec=DN50, name="R", container=None):
        return makeRoute(pts, spec, "LR", doc=self.doc, name=name, container=container)

    def crossing(self, d, container=None, container2=None):
        a = self.route([V(-250, 0, 0), V(250, 0, 0)], name="A", container=container)
        b = self.route([V(0, -250, d), V(0, 250, d)], name="B", container=container2 if container2 is not None else container)
        return a, b

    def kinds(self, res):
        return [(p["kind"], p["a"], p["b"]) for p in res["pairs"]]


class TestPortsAndMating(ClashCase):
    def test_route_ports_are_outward(self):
        r = self.route([V(10, 0, 0), V(110, 0, 0), V(110, 100, 0)])
        s, e = route_ports(r)
        self.assertEqual((s["name"], e["name"]), ("start", "end"))
        self.assertLess((s["position"] - V(10, 0, 0)).Length, 1e-12)
        self.assertLess((s["axis"] - V(-1, 0, 0)).Length, 1e-12)
        self.assertLess((e["position"] - V(110, 100, 0)).Length, 1e-12)
        self.assertLess((e["axis"] - V(0, 1, 0)).Length, 1e-12)

    def test_route_ports_refuse_a_fitting(self):
        f = makeFitting("tee", DN50, doc=self.doc)
        with self.assertRaises(RoutingError):
            route_ports(f)

    def test_mated_neighbours_of_a_fitted_run_only(self):
        for pts in (CORNER, MIX):
            pcs = fit_route(pts, DN50, doc=self.doc)["pieces"]
            mated = [(i, j) for i in range(len(pcs)) for j in range(i + 1, len(pcs)) if is_mated(pcs[i], pcs[j])]
            self.assertEqual(mated, [(i, i + 1) for i in range(len(pcs) - 1)])
            res = clash_check(pcs)
            self.assertEqual(res["pairs"], [])
            self.assertEqual(res["total"], len(pcs) * (len(pcs) - 1) // 2)
            self.assertGreaterEqual(res["checked"], len(pcs) - 1)

    def test_is_mated_names_the_ports(self):
        pcs = fit_route(CORNER, DN50, doc=self.doc)["pieces"]
        self.assertEqual(is_mated(pcs[0], pcs[1]), [("end", "in")])
        self.assertEqual(is_mated(pcs[1], pcs[2]), [("out", "start")])
        self.assertEqual(is_mated(pcs[0], pcs[2]), [])

    def test_tee_branch_and_run_ports_mate_routes(self):
        tee = makeFitting("tee", DN50, doc=self.doc, name="T")
        routes = []
        for p in fitting_ports(tee):
            if p["name"] in ("branch", "run+"):
                routes.append(self.route([p["position"], p["position"] + p["axis"] * 300], name="R" + p["name"][:3].replace("+", "p")))
        self.assertEqual(len(routes), 2)
        for r in routes:
            self.assertEqual(len(is_mated(tee, r)), 1)
        res = clash_check([tee] + routes)
        self.assertEqual(res["pairs"], [])

    def test_mated_by_position_alone_is_not_mated(self):
        tee = makeFitting("tee", DN50, doc=self.doc, name="T")
        p = [q for q in fitting_ports(tee) if q["name"] == "branch"][0]
        back = self.route([p["position"], p["position"] - p["axis"] * 300], name="Back")
        self.assertEqual(is_mated(tee, back), [])


class TestOverlaps(ClashCase):
    def test_end_on_overlap_volume_is_exact(self):
        tee = makeFitting("tee", DN50, doc=self.doc, name="T")
        p = [q for q in fitting_ports(tee) if q["name"] == "branch"][0]
        for depth in (10.0, 1.0, 0.01):
            r = self.route([p["position"] - p["axis"] * depth, p["position"] + p["axis"] * 300], name="In")
            res = clash_check([tee, r])
            self.assertEqual(len(res["pairs"]), 1, depth)
            pair = res["pairs"][0]
            self.assertEqual(pair["kind"], "clash")
            self.assertFalse(pair["mated"])
            self.assertLess(rel(pair["volume_mm3"], RING * depth), 1e-4, depth)
            self.doc.removeObject(r.Name)

    def test_crossing_volumes(self):
        for d, vol, tol in ((10.0, 5429.986, 1e-3), (30.0, 3628.276, 1e-3), (60.225, 0.9467975, 1e-3)):
            a, b = self.crossing(d)
            res = clash_check([a, b])
            self.assertEqual(self.kinds(res), [("clash", a.Name, b.Name)], d)
            self.assertLess(rel(res["pairs"][0]["volume_mm3"], vol), tol, d)
            self.doc.removeObject(a.Name)
            self.doc.removeObject(b.Name)

    def test_mated_loop_back_still_clashes(self):
        a = self.route([V(0, 0, 0), V(500, 0, 0)], name="A")
        b = self.route([V(500, 0, 0), V(800, 0, 0), V(800, 300, 0), V(250, 300, 0), V(250, 0, 0)], name="B")
        self.assertEqual(is_mated(a, b), [("end", "start")])
        res = clash_check([a, b])
        self.assertEqual(len(res["pairs"]), 1)
        pair = res["pairs"][0]
        self.assertEqual(pair["kind"], "clash")
        self.assertTrue(pair["mated"])
        self.assertLess(rel(pair["volume_mm3"], 4795.06), 1e-4)

    def test_route_running_in_minus_x_is_judged_in_its_local_frame(self):
        a = self.route([V(500, 0, 0), V(-500, 0, 0)], name="A")
        b = self.route([V(0, -250, 10), V(0, 250, 10)], name="B")
        res = clash_check([a, b])
        self.assertEqual(self.kinds(res), [("clash", "A", "B")])
        # the kernel's own boolean returns 5440.17 here against 5430.15 analytic (0.19 percent, seam position): not ours
        self.assertLess(rel(res["pairs"][0]["volume_mm3"], 5430.146), 5e-3)


class TestTouchCloseClear(ClashCase):
    def test_tangent_crossing_is_a_touch_and_just_past_it_is_clear(self):
        a, b = self.crossing(2 * RO)
        res = clash_check([a, b])
        self.assertEqual(self.kinds(res), [("touch", "A", "B")])
        self.assertLessEqual(res["pairs"][0]["distance_mm"], 1e-6)
        self.assertEqual(res["pairs"][0]["volume_mm3"] is None or res["pairs"][0]["volume_mm3"] <= 1e-3, True)
        b.Points = [V(0, -250, 2 * RO + 1e-4), V(0, 250, 2 * RO + 1e-4)]
        self.doc.recompute()
        self.assertEqual(clash_check([a, b])["pairs"], [])
        b.Points = [V(0, -250, 2 * RO + 0.1), V(0, 250, 2 * RO + 0.1)]
        self.doc.recompute()
        self.assertEqual(clash_check([a, b])["pairs"], [])

    def test_touch_tolerance_brackets(self):
        a = self.route([V(0, 0, 0), V(500, 0, 0)], name="A")
        for gap, kind in ((5e-7, "touch"), (2e-6, None)):
            b = self.route([V(0, 2 * RO + gap, 0), V(500, 2 * RO + gap, 0)], name="B")
            res = clash_check([a, b])
            self.assertEqual([p["kind"] for p in res["pairs"]], [kind] if kind else [], gap)
            self.doc.removeObject(b.Name)

    def test_close_needs_a_clearance(self):
        a = self.route([V(0, 0, 0), V(500, 0, 0)], name="A")
        for gap, listed in ((1.0, True), (10.0, False)):
            b = self.route([V(0, 2 * RO + gap, 0), V(500, 2 * RO + gap, 0)], name="B")
            self.assertEqual(clash_check([a, b])["pairs"], [], gap)
            res = clash_check([a, b], clearance=2.0)
            self.assertEqual(len(res["pairs"]), 1 if listed else 0, gap)
            if listed:
                self.assertEqual(res["pairs"][0]["kind"], "close")
                self.assertAlmostEqual(res["pairs"][0]["distance_mm"], 1.0, delta=1e-6)
                self.assertIsNone(res["pairs"][0]["volume_mm3"])
            self.doc.removeObject(b.Name)

    def test_clearance_is_strict_and_mated_runs_are_not_close(self):
        a = self.route([V(0, 0, 0), V(500, 0, 0)], name="A")
        b = self.route([V(0, 2 * RO + 2.0, 0), V(500, 2 * RO + 2.0, 0)], name="B")
        self.assertEqual(clash_check([a, b], clearance=2.0)["pairs"], [])
        pcs = fit_route(CORNER, DN50, doc=self.doc)["pieces"]
        self.assertEqual(clash_check(pcs, clearance=50.0)["pairs"], [])

    def test_prefilter_counts_pairs_past_the_boxes(self):
        pcs = fit_route(MIX, DN50, doc=self.doc)["pieces"]
        near = clash_check(pcs)
        wide = clash_check(pcs, clearance=1000.0)
        self.assertLess(near["checked"], near["total"])
        self.assertGreater(wide["checked"], near["checked"])


class TestFrames(ClashCase):
    def part(self, name, base, axis=V(0, 0, 1), angle=0.0):
        p = self.doc.addObject("App::Part", name)
        p.Placement = FreeCAD.Placement(base, FreeCAD.Rotation(axis, angle))
        return p

    def test_global_shape_is_not_placed_twice(self):
        part = self.part("P", V(100, 0, 0), angle=90.0)
        pl = FreeCAD.Placement(V(10, 20, 30), FreeCAD.Rotation(V(1, 0, 0), 45))
        tee = makeFitting("tee", DN50, placement=pl, doc=self.doc, container=part)
        g = global_shape(tee)
        want = tee.Shape.copy()
        want.Placement = part.Placement.multiply(pl)
        self.assertLess((g.BoundBox.Center - want.BoundBox.Center).Length, 1e-9)
        self.assertLess(abs(g.BoundBox.XLength - want.BoundBox.XLength), 1e-9)
        self.assertIsNot(g, tee.Shape)
        self.assertLess((tee.Shape.Placement.Base - pl.Base).Length, 1e-12)

    def test_pairs_in_a_rotated_part_match_the_root_build(self):
        a, b = self.crossing(10.0)
        root = clash_check([a, b])["pairs"][0]
        part = self.part("P", V(100, 0, 0), angle=90.0)
        a2, b2 = self.crossing(10.0, container=part)
        res = clash_check([a2, b2])
        self.assertEqual(len(res["pairs"]), 1)
        self.assertEqual(res["pairs"][0]["kind"], root["kind"])
        self.assertLess(rel(res["pairs"][0]["volume_mm3"], root["volume_mm3"]), 1e-6)

    def test_a_pair_split_across_a_part_and_the_root(self):
        part = self.part("P", V(100, 0, 0), V(0, 0, 1), 90.0)
        a = self.route([V(-250, 0, 0), V(250, 0, 0)], name="A")
        # in the Part frame (turned 90 degrees about Z at x=100) this runs along the global y axis at x = 100, z = 10
        b = self.route([V(-250, 0, 10), V(250, 0, 10)], name="B", container=part)
        res = clash_check([a, b])
        self.assertEqual(len(res["pairs"]), 1)
        self.assertEqual(res["pairs"][0]["kind"], "clash")
        self.assertLess(rel(res["pairs"][0]["volume_mm3"], 5429.986), 1e-3)

    def test_mated_run_inside_a_turned_part(self):
        part = self.part("P", V(100, 50, 0), V(1, 1, 1), 70.0)
        pcs = fit_route(MIX, DN50, doc=self.doc, container=part)["pieces"]
        mated = [(i, j) for i in range(len(pcs)) for j in range(i + 1, len(pcs)) if is_mated(pcs[i], pcs[j])]
        self.assertEqual(mated, [(i, i + 1) for i in range(len(pcs) - 1)])
        self.assertEqual(clash_check(pcs)["pairs"], [])


class TestClashErrors(ClashCase):
    def setUp(self):
        super().setUp()
        self.a, self.b = self.crossing(10.0)

    def test_needs_two_distinct_routing_features(self):
        for bad in ([self.a], [], [self.a, self.a], [self.a, self.b, self.a], 5, None):
            with self.assertRaises(RoutingError):
                clash_check(bad)

    def test_refuses_other_objects(self):
        box = self.doc.addObject("Part::Box", "Box")
        with self.assertRaises(RoutingError):
            clash_check([self.a, box])
        with self.assertRaises(RoutingError):
            clash_check([self.a, "B"])
        with self.assertRaises(RoutingError):
            global_shape(box)
        with self.assertRaises(RoutingError):
            is_mated(self.a, box)

    def test_refuses_a_null_shape(self):
        self.b.Shape = Part.Shape()
        with self.assertRaises(RoutingError):
            clash_check([self.a, self.b])

    def test_refuses_bad_numbers(self):
        for kw in (dict(clearance=-1.0), dict(clearance=float("nan")), dict(clearance=float("inf")), dict(clearance=True),
                   dict(v_tol=0), dict(v_tol=-1.0), dict(v_tol=False), dict(d_tol=-1e-9),
                   dict(d_tol=float("nan")), dict(mate_tol=0), dict(mate_tol=True), dict(mate_tol=float("nan"))):
            with self.assertRaises(RoutingError, msg=kw):
                clash_check([self.a, self.b], **kw)
        with self.assertRaises(RoutingError):
            is_mated(self.a, self.b, mate_tol=0)

    def test_messages_are_plain(self):
        with self.assertRaises(RoutingError) as cm:
            clash_check([self.a, self.a])
        self.assertIn(self.a.Label, str(cm.exception))


class TestClashPurity(ClashCase):
    def test_no_side_effects_and_equal_calls(self):
        pcs = fit_route(CORNER, DN50, doc=self.doc)["pieces"]
        a, b = self.crossing(10.0)
        feats = pcs + [a, b]
        self.doc.recompute()
        breps = [f.Shape.exportBrepToString() for f in feats]
        count = len(self.doc.Objects)
        undo = self.doc.UndoCount
        mod = self.doc.Modified if hasattr(self.doc, "Modified") else None
        r1 = clash_check(feats, clearance=5.0)
        r2 = clash_check(feats, clearance=5.0)
        self.assertEqual(r1, r2)
        self.assertGreaterEqual(len(r1["pairs"]), 1)
        self.assertEqual(len(self.doc.Objects), count)
        self.assertEqual(self.doc.UndoCount, undo)
        if mod is not None:
            self.assertEqual(self.doc.Modified, mod)
        self.assertEqual([f.Shape.exportBrepToString() for f in feats], breps)

    def test_pairs_follow_input_order(self):
        a, b = self.crossing(10.0)
        res = clash_check([b, a])
        self.assertEqual((res["pairs"][0]["a"], res["pairs"][0]["b"]), (b.Name, a.Name))

    def test_survives_save_and_reload(self):
        a, b = self.crossing(10.0)
        first = clash_check([a, b])
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "c.FCStd")
            self.doc.saveCopy(path)
            doc2 = FreeCAD.openDocument(path)
            try:
                second = clash_check([doc2.getObject(a.Name), doc2.getObject(b.Name)])
            finally:
                FreeCAD.closeDocument(doc2.Name)
        self.assertEqual(first["pairs"], second["pairs"])


POSE_SCRIPT = """
import sys, random, math
import FreeCAD as App
from Routing import fit_route, clash_check, is_mated
V = App.Vector
seed = int(sys.argv[-1])
random.seed(seed)
c = math.sqrt(0.5)
loc = [V(0, 0, 0), V(600, 0, 0), V(600, 600, 0), V(600 + 700 * c, 600 + 700 * c, 0), V(600 + 700 * c, 600 + 700 * c, 500)]
if seed % 2:
    loc = loc[:1] + [V(500, 0, 0), V(500, 500, 0), V(500, 500, 500)]
rot = App.Rotation(V(random.uniform(-1, 1), random.uniform(-1, 1), random.uniform(-1, 1)), random.uniform(0, 360))
off = V(random.choice([0, 1e3, 1e4, 1e5]), random.choice([0, -2e3, 3e4]), random.choice([0, 500]))
key = random.choice(["DN15 Sch 80", "DN50 Sch 40", "DN100 Sch 40"])
doc = App.newDocument("pose")
pcs = fit_route([rot.multVec(p) + off for p in loc], key, doc=doc)["pieces"]
res = clash_check(pcs)
mated = [(i, j) for i in range(len(pcs)) for j in range(i + 1, len(pcs)) if is_mated(pcs[i], pcs[j])]
good = res["pairs"] == [] and mated == [(i, i + 1) for i in range(len(pcs) - 1)]
print("POSE_RESULT %d %s" % (seed, good))
sys.stdout.flush()
"""


class TestRandomPoses(unittest.TestCase):
    def test_random_poses_in_fresh_processes(self):
        exe = os.path.join(FreeCAD.getHomePath(), "bin", "FreeCADCmd")
        if not os.path.exists(exe):
            self.skipTest("no FreeCADCmd beside the home path")
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, FREECAD_USER_HOME=tmp)
            script = os.path.join(tmp, "pose.py")
            with open(script, "w") as fh:
                fh.write(POSE_SCRIPT)
            for seed in (1, 2, 3, 4):
                code = "import sys; sys.argv = ['x', '%d']; exec(open(%r).read())" % (seed, script)
                proc = subprocess.run([exe, "-c", code], capture_output=True, text=True, env=env, timeout=120,
                                      stdin=subprocess.DEVNULL)
                self.assertEqual(proc.returncode, 0, "seed %d: %s" % (seed, proc.stderr[-300:]))
                self.assertIn("POSE_RESULT %d True" % seed, proc.stdout, "seed %d" % seed)


class TestClashHygiene(unittest.TestCase):
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def test_public_names_are_exported(self):
        import Routing

        for name in ("clash_check", "global_shape", "is_mated", "route_ports"):
            self.assertTrue(callable(getattr(Routing, name)), name)
        self.assertTrue(os.path.exists(os.path.join(self.ROOT, "Clash.py")))
