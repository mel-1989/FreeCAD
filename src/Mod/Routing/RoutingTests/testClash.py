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
from unittest import mock

import FreeCAD
import Clash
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
        # the loop-back route has bends, so since R157 its volume is not reported (the kernel boolean is unreliable on bends)
        self.assertIsNone(pair["volume_mm3"])
        self.assertIn("unreliable on bends", pair["message"])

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


class TestR157(ClashCase):
    """R157 (run 150): the point witness, volumes on bends, mated pairs and shape and number refusals."""

    def elbow(self, kind="elbow90"):
        return makeFitting(kind, DN50, doc=self.doc, name="E")

    def frame(self, el):
        """Arc midpoint, in-plane radial unit vector, torus axis and in-plane tangent of an elbow at the root."""
        torus = [f for f in global_shape(el).Faces if f.Surface.__class__.__name__ == "Toroid"][0].Surface
        c, ax = torus.Center, torus.Axis
        ports = fitting_ports(el)
        u = (ports[0]["position"] - c) + (ports[1]["position"] - c)
        u.normalize()
        axis = V(ax)
        axis.normalize()
        return c + u * torus.MajorRadius, u, axis, axis.cross(u)

    def through(self, el, mode, off, name="X"):
        mid, u, axis, tang = self.frame(el)
        if mode == "perp":
            p, d = mid + u * off, axis
        else:
            p, d = mid + tang * off, u
        return self.route([p - d * 250, p + d * 250], name=name)

    def test_offset_zero_crossing_of_the_90_degree_elbow_is_a_clash(self):
        el = self.elbow()
        x = self.through(el, "perp", 0.0)
        for order in ([el, x], [x, el]):
            res = clash_check(order)
            self.assertEqual([p["kind"] for p in res["pairs"]], ["clash"], order)
            self.assertIsNone(res["pairs"][0]["volume_mm3"])
            self.assertIn("unreliable on bends", res["pairs"][0]["message"])

    def test_offset_zero_radial_crossing_of_the_45_degree_elbow_is_a_clash(self):
        el = self.elbow("elbow45")
        for mode in ("radial", "perp"):
            x = self.through(el, mode, 0.0, name="X" + mode)
            for order in ([el, x], [x, el]):
                res = clash_check(order)
                self.assertEqual([p["kind"] for p in res["pairs"]], ["clash"], (mode, order))
                self.assertIsNone(res["pairs"][0]["volume_mm3"])
            self.doc.removeObject(x.Name)

    def test_elbow_crossings_stay_clashes_at_every_offset(self):
        el = self.elbow()
        for off in (1e-6, 1e-3, 0.1, 10.0):
            for mode in ("perp", "radial"):
                x = self.through(el, mode, off)
                res = clash_check([el, x])
                self.assertEqual([p["kind"] for p in res["pairs"]], ["clash"], (mode, off))
                self.assertIsNone(res["pairs"][0]["volume_mm3"])
                self.doc.removeObject(x.Name)

    def test_pipe_tangent_to_the_elbow_is_a_touch_and_just_off_it_is_clear(self):
        el = self.elbow()
        for off, want in ((2 * RO, ["touch"]), (2 * RO + 1e-3, [])):
            x = self.through(el, "perp", off)
            res = clash_check([el, x])
            self.assertEqual([p["kind"] for p in res["pairs"]], want, off)
            self.doc.removeObject(x.Name)

    def test_torus_pair_volume_is_none_with_the_message_and_a_straight_pair_keeps_its_volume(self):
        el = self.elbow()
        x = self.through(el, "perp", 10.0)
        pair = clash_check([el, x])["pairs"][0]
        self.assertEqual(pair["kind"], "clash")
        self.assertIsNone(pair["volume_mm3"])
        self.assertEqual(pair["message"], "volume not reported: the kernel boolean is unreliable on bends")
        a, b = self.crossing(10.0)
        pair = clash_check([a, b])["pairs"][0]
        self.assertIsNone(pair["message"])
        self.assertLess(rel(pair["volume_mm3"], 5429.986), 1e-3)

    def test_in_place_duplicate_route_is_a_clash(self):
        a = self.route([V(0, 0, 0), V(400, 0, 0)], name="A")
        b = self.route([V(0, 0, 0), V(400, 0, 0)], name="B")
        res = clash_check([a, b])
        self.assertEqual(self.kinds(res), [("clash", "A", "B")])
        self.assertEqual(clash_check([b, a])["pairs"][0]["kind"], "clash")

    def test_end_on_grazes_down_to_1e_minus_3_mm_clash(self):
        tee = makeFitting("tee", DN50, doc=self.doc, name="T")
        p = [q for q in fitting_ports(tee) if q["name"] == "branch"][0]
        for depth in (1e-3, 1e-4):
            r = self.route([p["position"] - p["axis"] * depth, p["position"] + p["axis"] * 300], name="In")
            pair = clash_check([tee, r])["pairs"][0]
            self.assertEqual(pair["kind"], "clash", depth)
            self.assertLess(rel(pair["volume_mm3"], RING * depth), 1e-3, depth)
            self.doc.removeObject(r.Name)

    def test_end_on_graze_with_a_loose_mate_tol_is_a_clash(self):
        """A pair mated by tolerance skips the boolean, so only the point witness can see an end-on overlap of depth d."""
        for depth in (5e-4, 5e-3, 0.05, 0.5):
            a = self.route([V(0, 0, 0), V(300, 0, 0)], name="A")
            b = self.route([V(300 - depth, 0, 0), V(600, 0, 0)], name="B")
            for order in ((a, b), (b, a)):
                res = clash_check(list(order), mate_tol=2.0 * depth)
                self.assertEqual([p["kind"] for p in res["pairs"]], ["clash"], depth)
                self.assertTrue(res["pairs"][0]["mated"], depth)
            self.doc.removeObject(a.Name)
            self.doc.removeObject(b.Name)

    def test_mated_route_looping_back_through_the_elbow_arc_is_a_clash(self):
        el = self.elbow()
        mid, u, axis, _tang = self.frame(el)
        port = fitting_ports(el)[1]
        for name, d in (("radial", u), ("perp", axis)):
            x = self.route([port["position"], port["position"] + port["axis"] * 1000, mid - d * 200, mid + d * 200], name="X" + name)
            self.assertTrue(is_mated(el, x), name)
            for order in ((el, x), (x, el)):
                res = clash_check(list(order))
                self.assertEqual([p["kind"] for p in res["pairs"]], ["clash"], name)
                self.assertTrue(res["pairs"][0]["mated"], name)

    def test_routes_through_a_tee_a_reducer_and_a_flange_clash(self):
        for kind, size2 in (("tee", None), ("reducer", "DN40 Sch 40"), ("flange", None)):
            f = makeFitting(kind, DN50, size2, doc=self.doc, name="F" + kind)
            c = f.Shape.BoundBox.Center
            r = self.route([c - V(0, 300, 0), c + V(0, 300, 0)], name="R" + kind)
            res = clash_check([f, r])
            self.assertEqual([p["kind"] for p in res["pairs"]], ["clash"], kind)
            self.assertTrue(res["pairs"][0]["volume_mm3"] > 1000.0, kind)

    def test_mated_pairs_are_exempt_from_close_and_touch(self):
        a = self.route([V(0, 0, 0), V(500, 0, 0)], name="A")
        b = self.route([V(500, 0, 0), V(1000, 0, 0)], name="B")
        self.assertEqual(is_mated(a, b), [("end", "start")])
        for clearance in (0.0, 5.0, 100.0):
            self.assertEqual(clash_check([a, b], clearance=clearance)["pairs"], [], clearance)
        c = self.route([V(0, 2 * RO + 1.0, 0), V(500, 2 * RO + 1.0, 0)], name="C")
        kinds = {(p["a"], p["b"]): p["kind"] for p in clash_check([a, b, c], clearance=5.0)["pairs"]}
        self.assertNotIn(("A", "B"), kinds)
        self.assertEqual(kinds.get(("A", "C")), "close")

    def error_scene(self):
        """B crosses A at x=100 and D at x=200: two clash pairs 100 mm apart, B and D never meet."""
        a = self.route([V(0, 0, 0), V(300, 0, 0)], name="A")
        b = self.route([V(100, -200, 0), V(100, 200, 0)], name="B")
        d = self.route([V(200, -200, 0), V(200, 200, 0)], name="D")
        self.assertEqual([p["kind"] for p in clash_check([a, b, d])["pairs"]], ["clash", "clash"])
        return a, b, d

    def check_error_row(self, feats, stage):
        res = clash_check(feats)
        rows = {(p["a"], p["b"]): p for p in res["pairs"]}
        self.assertEqual(sorted(rows), [("A", "B"), ("A", "D")], stage)
        err = rows[("A", "B")]
        self.assertEqual(err["kind"], "error", stage)
        self.assertIsNone(err["volume_mm3"], stage)
        self.assertIn(stage + " raised", err["message"])
        self.assertIn("planted", err["message"])
        self.assertEqual(rows[("A", "D")]["kind"], "clash", stage)
        self.assertIsNotNone(rows[("A", "D")]["volume_mm3"], stage)

    def test_a_raising_distToShape_is_an_error_row_and_the_other_pairs_are_judged(self):
        a, b, d = self.error_scene()

        class Raising:
            """Stands in for the placed shape of the first feature (Part.Shape is an immutable type)."""

            def __init__(self, shape):
                self._shape = shape

            def __getattr__(self, name):
                return getattr(self._shape, name)

            def distToShape(self, other):
                raise RuntimeError("planted")

        real = Clash.global_shape
        with mock.patch.object(Clash, "global_shape", side_effect=lambda f: Raising(real(f)) if f.Name == "B" else real(f)):
            res = clash_check([b, a, d])
        rows = {(p["a"], p["b"]): p for p in res["pairs"]}
        self.assertEqual(sorted(rows), [("A", "D"), ("B", "A")])
        self.assertEqual(rows[("B", "A")]["kind"], "error")
        self.assertIn("distToShape raised", rows[("B", "A")]["message"])
        self.assertIn("planted", rows[("B", "A")]["message"])
        self.assertIsNone(rows[("B", "A")]["distance_mm"])
        self.assertEqual(rows[("A", "D")]["kind"], "clash")

    def test_a_raising_witness_is_an_error_row_and_the_other_pairs_are_judged(self):
        a, b, d = self.error_scene()
        real = Clash._witness

        def witness(pair):
            if pair.b.feature.Name == "B":
                raise RuntimeError("planted")
            return real(pair)

        with mock.patch.object(Clash, "_witness", side_effect=witness):
            self.check_error_row([a, b, d], "witness")

    def test_a_raising_boolean_with_a_silent_witness_is_an_error_row(self):
        a, b, d = self.error_scene()
        real_w, real_b = Clash._witness, Clash._boolean

        def witness(pair):
            return False if pair.b.feature.Name == "B" else real_w(pair)

        def boolean(pair):
            if pair.b.feature.Name == "B":
                raise RuntimeError("planted")
            return real_b(pair)

        with mock.patch.object(Clash, "_witness", side_effect=witness), mock.patch.object(Clash, "_boolean", side_effect=boolean):
            self.check_error_row([a, b, d], "boolean")

    def test_an_unusable_boolean_with_a_silent_witness_is_an_error_row(self):
        a, b, d = self.error_scene()
        real_w, real_b = Clash._witness, Clash._boolean

        def witness(pair):
            return False if pair.b.feature.Name == "B" else real_w(pair)

        def boolean(pair):
            return (-5.0, False, "volume is negative") if pair.b.feature.Name == "B" else real_b(pair)

        with mock.patch.object(Clash, "_witness", side_effect=witness), mock.patch.object(Clash, "_boolean", side_effect=boolean):
            res = clash_check([a, b, d])
        rows = {(p["a"], p["b"]): p for p in res["pairs"]}
        self.assertEqual(rows[("A", "B")]["kind"], "error")
        self.assertIn("boolean unusable", rows[("A", "B")]["message"])
        self.assertEqual(rows[("A", "D")]["kind"], "clash")

    def test_empty_or_invalid_shapes_are_refused(self):
        a, b = self.crossing(10.0)
        for shape in (Part.Compound([]), Part.makeCylinder(5, 10).Shells[0], Part.Shape()):
            b.Shape = shape
            with self.assertRaises(RoutingError):
                clash_check([a, b])
            with self.assertRaises(RoutingError):
                global_shape(b)

    def test_numeric_strings_are_refused(self):
        a, b = self.crossing(10.0)
        for kw in (dict(clearance="5"), dict(v_tol="0.001"), dict(d_tol="0"), dict(mate_tol="1e-6")):
            with self.assertRaises(RoutingError, msg=kw):
                clash_check([a, b], **kw)
        with self.assertRaises(RoutingError):
            is_mated(a, b, mate_tol="1e-6")

    def test_repeated_calls_on_an_elbow_crossing_are_equal(self):
        el = self.elbow()
        x = self.through(el, "perp", 0.0)
        self.assertEqual(clash_check([el, x]), clash_check([el, x]))


class TestClashHygiene(unittest.TestCase):
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def test_public_names_are_exported(self):
        import Routing

        for name in ("clash_check", "global_shape", "is_mated", "route_ports"):
            self.assertTrue(callable(getattr(Routing, name)), name)
        self.assertTrue(os.path.exists(os.path.join(self.ROOT, "Clash.py")))
