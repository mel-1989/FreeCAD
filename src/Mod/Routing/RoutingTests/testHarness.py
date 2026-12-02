# SPDX-License-Identifier: LGPL-2.1-or-later
"""Wire harness tests (cad-fork G17 slice 6a): bundles, tables, model checks, plan, solids, feature and rows."""

import copy
import itertools
import json
import math
import os
import random
import tempfile
import time
import unittest

import FreeCAD

from Routing import (
    WIRE_OD_THIN,
    RoutingError,
    awg_diameter,
    bom_rows,
    build_harness,
    bundle_od,
    check_harness,
    harness_rows,
    is_harness,
    makeHarness,
    makeRoute,
    plan_harness,
    wire_list,
    wire_od,
)

V = FreeCAD.Vector


def y8():
    ods = [1.4, 1.6, 1.9, 2.1, 1.5 + 0.9, 1.6, 1.4, 1.9]
    pairs = [("J1", "J2")] * 4 + [("J1", "J3")] * 3 + [("J2", "J3")]
    return {
        "nodes": [
            {"name": "J1", "kind": "connector", "point": [0, 0, 0]},
            {"name": "B", "kind": "breakout", "point": [220, 0, 0]},
            {"name": "J2", "kind": "connector", "point": [420, 110, 0]},
            {"name": "J3", "kind": "connector", "point": [380, -130, 60]},
        ],
        "segments": [
            {"name": "s1", "a": "J1", "b": "B", "via": [[110, 35, 0]]},
            {"name": "s2", "a": "B", "b": "J2", "via": [[330, 40, 30]]},
            {"name": "s3", "a": "B", "b": "J3", "via": [[300, -70, 20]]},
        ],
        "wires": [{"name": "W%d" % (i + 1), "from": a, "to": b, "od": ods[i], "size": ""} for i, (a, b) in enumerate(pairs)],
    }


def t6():
    nodes = {"J0": (0, 0, 0), "B1": (150, 0, 0), "B2": (350, 20, 0), "B3": (550, 0, 20), "L1": (150, 200, 40),
             "L2": (190, -190, 0), "L3": (360, 230, 0), "L4": (380, -200, -30), "L5": (720, 120, 40), "L6": (720, -120, 0)}
    edges = [("J0", "B1"), ("B1", "B2"), ("B2", "B3"), ("B1", "L1"), ("B1", "L2"), ("B2", "L3"), ("B2", "L4"), ("B3", "L5"), ("B3", "L6")]
    segs = []
    for i, (a, b) in enumerate(edges):
        m = [(nodes[a][j] + nodes[b][j]) / 2 for j in range(3)]
        m[2] += 15 * (1 if i % 2 else -1)
        segs.append({"name": "s%d" % (i + 1), "a": a, "b": b, "via": [m]})
    rnd = random.Random(7)
    terms = ["J0", "L1", "L2", "L3", "L4", "L5", "L6"]
    wires = []
    for i in range(30):
        a, b = rnd.sample(terms, 2)
        wires.append({"name": "W%d" % (i + 1), "from": a, "to": b, "od": rnd.choice([1.4, 1.6, 1.9, 2.1, 2.4, 3.0]), "size": "0.5 mm2"})
    return {
        "nodes": [{"name": n, "kind": "connector" if n[0] in "JL" else "breakout", "point": list(p)} for n, p in nodes.items()],
        "segments": segs,
        "wires": wires,
    }


def random_tree(seed):
    rnd = random.Random(seed)
    n_seg = rnd.randint(4, 12)
    pts = {"N0": (0.0, 0.0, 0.0)}
    parent = {}
    for i in range(1, n_seg + 1):
        p = rnd.randrange(0, i) if i > 1 else 0
        parent["N%d" % i] = "N%d" % p
        base = pts["N%d" % p]
        pts["N%d" % i] = (base[0] + rnd.uniform(-300, 300), base[1] + rnd.uniform(-300, 300), base[2] + rnd.uniform(-100, 100))
    degree = {n: 0 for n in pts}
    for c, p in parent.items():
        degree[c] += 1
        degree[p] += 1
    nodes = [{"name": n, "kind": "connector" if degree[n] == 1 else "breakout", "point": list(pts[n])} for n in pts]
    segs = []
    for c, p in parent.items():
        a, b = pts[p], pts[c]
        mid = [(a[i] + b[i]) / 2 + rnd.uniform(-20, 20) for i in range(3)]
        segs.append({"name": "S_" + c, "a": p, "b": c, "via": [mid]})
    leaves = [n for n in pts if degree[n] == 1]
    wires = [
        {"name": "W%d" % i, "from": a, "to": b, "od": rnd.choice([1.4, 1.9, 2.4, 3.0]), "size": "x"}
        for i, (a, b) in enumerate(itertools.combinations(leaves, 2))
    ]
    return {"nodes": nodes, "segments": segs, "wires": wires}


def closed_cut(points, radius):
    pts = [V(*p) for p in points]
    total, lengths, thetas = 0.0, [], []
    for i in range(len(pts) - 1):
        lengths.append((pts[i + 1] - pts[i]).Length)
    for i in range(len(pts) - 2):
        u, w = pts[i + 1] - pts[i], pts[i + 2] - pts[i + 1]
        u.normalize()
        w.normalize()
        thetas.append(math.atan2(u.cross(w).Length, u.dot(w)))
    return sum(lengths) - sum(2 * radius * math.tan(t / 2) for t in thetas) + sum(radius * t for t in thetas)


class TestBundle(unittest.TestCase):
    def test_rule(self):
        self.assertEqual(bundle_od([]), 0.0)
        self.assertEqual(bundle_od([2.0]), 2.0)
        self.assertEqual(bundle_od([2.0, 3.0]), 5.0)
        rnd = random.Random(1)
        for _ in range(200):
            ods = [rnd.uniform(0.5, 10) for _ in range(rnd.randint(3, 40))]
            for k in (1.0, 1.1547, 1.25, 2.0):
                self.assertAlmostEqual(bundle_od(ods, k), k * math.sqrt(sum(d * d for d in ods)), delta=1e-12 * bundle_od(ods, k))

    def test_k_is_used_and_two_wires_ignore_it(self):
        self.assertNotEqual(bundle_od([1, 1, 1], 1.0), bundle_od([1, 1, 1], 2.0))
        self.assertEqual(bundle_od([1, 1], 2.0), 2.0)

    def test_covers_equal_wire_packing(self):
        optimal = {3: 2.1547, 4: 2.4142, 7: 3.0, 19: 4.8637}
        for n, ratio in optimal.items():
            d = bundle_od([1.0] * n)
            self.assertGreaterEqual(d, ratio - 1e-4)
            self.assertLessEqual(d, 1.1203 * ratio)

    def test_refusals(self):
        for bad in ([0], [-1], [float("nan")], [float("inf")], [True], ["1"]):
            with self.assertRaises(RoutingError):
                bundle_od(bad)
        for k in (0.99, 2.01, float("nan"), True):
            with self.assertRaises(RoutingError):
                bundle_od([1, 1, 1], k)


class TestTables(unittest.TestCase):
    def test_wire_od(self):
        self.assertEqual(WIRE_OD_THIN, {0.35: 1.4, 0.5: 1.6, 0.75: 1.9, 1: 2.1, 1.5: 2.4, 2.5: 3.0, 4: 3.7, 6: 4.3})
        for area, od in WIRE_OD_THIN.items():
            self.assertEqual(wire_od("%g mm2" % area), od)
        for bad in ("7 mm2", "1.0 mm2", "0.5", 0.5, None):
            with self.assertRaises(RoutingError):
                wire_od(bad)

    def test_awg(self):
        for n in range(-3, 41):
            self.assertAlmostEqual(awg_diameter(n), 0.127 * 92 ** ((36 - n) / 39), delta=1e-12 * awg_diameter(n))
        self.assertAlmostEqual(awg_diameter(36), 0.127, places=12)
        for bad in (41, -4, 2.5, True, "10"):
            with self.assertRaises(RoutingError):
                awg_diameter(bad)


class TestChecks(unittest.TestCase):
    def _refused(self, mutate, *words):
        m = y8()
        mutate(m)
        before = copy.deepcopy(m)
        with self.assertRaises(RoutingError) as cm:
            check_harness(m)
        self.assertEqual(m, before)
        for w in words:
            self.assertIn(w, str(cm.exception))
        return str(cm.exception)

    def test_valid_models_normalise(self):
        m = y8()
        before = copy.deepcopy(m)
        norm = check_harness(m)
        self.assertEqual(m, before)
        self.assertEqual((norm["k"], norm["bend_multiple"], norm["allowance"], norm["min_straight"]), (1.25, 10.0, 0.0, 1e-3))
        self.assertIsNot(norm, m)
        self.assertEqual(check_harness(norm), norm)

    def test_structure_and_names(self):
        for bad in (None, [], "x", {"nodes": 1, "segments": [], "wires": []}, {"nodes": [], "segments": []}):
            with self.assertRaises(RoutingError):
                check_harness(bad)
        self._refused(lambda m: m["nodes"][1].update(name="J1"), "duplicate node name 'J1'")
        self._refused(lambda m: m["segments"][1].update(name="s1"), "duplicate segment name 's1'")
        self._refused(lambda m: m["wires"][1].update(name="W1"), "duplicate wire name 'W1'")
        self._refused(lambda m: m["wires"][0].update(name=""), "wire 1")

    def test_node_kind_and_points(self):
        self._refused(lambda m: m["nodes"][0].update(kind="hub"), "'J1'", "kind")
        self._refused(lambda m: m["nodes"][0].update(point=[0, 0]), "'J1'", "three finite numbers")
        self._refused(lambda m: m["nodes"][0].update(point=[0, True, 0]), "'J1'")
        self._refused(lambda m: m["nodes"][0].update(point=[0, float("nan"), 0]), "'J1'")
        self._refused(lambda m: m["segments"][0].update(via=[[1, 2, float("inf")]]), "'s1'")

    def test_ends_nodes_and_tree(self):
        self._refused(lambda m: m["segments"][0].update(b="ZZ"), "'s1'", "unknown")
        self._refused(lambda m: m["segments"][0].update(b="J1"), "'s1'", "same node")
        self._refused(lambda m: m["nodes"].append({"name": "X", "kind": "connector", "point": [1, 1, 1]}), "'X'", "no segment")
        text = self._refused(lambda m: (m["nodes"].append({"name": "X", "kind": "connector", "point": [9, 9, 9]}),
                                        m["segments"].append({"name": "s4", "a": "J2", "b": "X"}),
                                        m["segments"].append({"name": "s5", "a": "J3", "b": "X"})), "'s5'", "cycle")
        self.assertNotIn("separate parts", text)
        text = self._refused(lambda m: (m["nodes"].extend([{"name": "X", "kind": "connector", "point": [9, 9, 9]},
                                                           {"name": "Y", "kind": "connector", "point": [9, 9, 19]}]),
                                        m["segments"].append({"name": "s4", "a": "X", "b": "Y"})), "one tree")
        self.assertIn("6 nodes, 4 segments, 2 separate parts", text)

    def test_degrees_wires_and_od(self):
        self._refused(lambda m: m["nodes"][0].update(kind="breakout"), "'J1'", "breakout")
        self._refused(lambda m: m["nodes"][1].update(kind="connector"), "'B'", "connector")
        self._refused(lambda m: m["wires"][0].update({"from": "B"}), "'W1'", "connector")
        self._refused(lambda m: m["wires"][0].update(to="nope"), "'W1'", "unknown")
        self._refused(lambda m: m["wires"][0].update(to="J1"), "'W1'", "itself")
        for od in (0, -1, 50.0001, float("nan"), float("inf"), True, "2"):
            self._refused(lambda m: m["wires"][2].update(od=od), "'W3'")

    def test_unused_segment_and_parameters(self):
        self._refused(lambda m: m.update(wires=[w for w in m["wires"] if w["to"] != "J3" and w["from"] != "J3"]), "segment 's3' carries no wire")
        for key, bad in (("k", 0.9), ("k", 2.1), ("bend_multiple", 0.5), ("bend_multiple", 51), ("allowance", -1),
                         ("min_straight", -1e-9), ("k", float("nan")), ("allowance", float("inf")), ("k", True)):
            self._refused(lambda m: m.update({key: bad}), key)

    def test_missing_key_names_the_entry(self):
        self._refused(lambda m: m["nodes"][1].pop("kind"), "node 'B' has no 'kind'")
        self._refused(lambda m: m["segments"][2].pop("b"), "segment 's3' has no 'b'")
        self._refused(lambda m: m["wires"][3].pop("od"), "wire 'W4' has no 'od'")
        self._refused(lambda m: m["nodes"][2].pop("name"), "node entry 3 has no 'name'")
        self._refused(lambda m: (m["wires"][0].update(name=""), m["wires"][0].pop("to")), "wire entry 1 has no 'to'")

    def test_explicit_none_parameter_is_refused(self):
        for key in ("k", "bend_multiple", "allowance", "min_straight"):
            self._refused(lambda m: m.update({key: None}), "%s must be a finite number" % key)
        m = y8()
        for key in ("k", "bend_multiple", "allowance", "min_straight"):
            m.pop(key, None)
        self.assertEqual(check_harness(m)["k"], 1.25)

    def test_route_refusals_are_prefixed_and_ordered(self):
        text = self._refused(lambda m: m["segments"][1].update(via=[[330, 40, 30], [331, 40, 30]]), "segment 's2': ")
        self.assertIn("s2", text)
        text = self._refused(lambda m: (m.update(k=0.5), m["segments"][1].update(via=[[220, 0, 0]])), "k must")

    def test_two_failures_give_the_earlier_message(self):
        m = y8()
        m["nodes"][0]["kind"] = "hub"
        m["wires"][0]["od"] = -1
        with self.assertRaises(RoutingError) as cm:
            check_harness(m)
        self.assertIn("'J1'", str(cm.exception))


class TestPlan(unittest.TestCase):
    def _tree_paths(self, model):
        adj = {}
        for s in model["segments"]:
            adj.setdefault(s["a"], []).append((s["b"], s["name"]))
            adj.setdefault(s["b"], []).append((s["a"], s["name"]))
        out = {}
        for w in model["wires"]:
            stack = [(w["from"], [], None)]
            while stack:
                n, path, prev = stack.pop()
                if n == w["to"]:
                    out[w["name"]] = path
                    break
                for m, seg in adj[n]:
                    if m != prev:
                        stack.append((m, path + [seg], n))
        return out

    def _check_plan(self, model, k=1.25, bm=10.0, allowance=0.0):
        plan = plan_harness(model)
        paths = self._tree_paths(model)
        nodes = {n["name"]: n["point"] for n in model["nodes"]}
        cut = {}
        for s, ps in zip(model["segments"], plan["segments"]):
            on = [w["name"] for w in model["wires"] if s["name"] in paths[w["name"]]]
            self.assertEqual(ps["wires"], on)
            d = bundle_od([w["od"] for w in model["wires"] if w["name"] in on], k)
            self.assertAlmostEqual(ps["bundle_od"], d, delta=1e-12 * d)
            self.assertAlmostEqual(ps["radius"], bm * d, delta=1e-12 * d * bm)
            cut[s["name"]] = closed_cut([nodes[s["a"]]] + s.get("via", []) + [nodes[s["b"]]], bm * d)
            self.assertAlmostEqual(ps["cut_length"], cut[s["name"]], delta=1e-9 * cut[s["name"]])
            self.assertEqual(ps["bend_count"], len(s.get("via", [])))
        for w, pw in zip(model["wires"], plan["wires"]):
            self.assertEqual(pw["path"], paths[w["name"]])
            want = sum(cut[n] for n in paths[w["name"]]) + 2 * allowance
            self.assertAlmostEqual(pw["length"], want, delta=1e-9 * want)
        return plan

    def test_y8_and_t6(self):
        for mk in (y8, t6):
            for allowance in (0, 25):
                m = mk()
                m["allowance"] = allowance
                self._check_plan(m, allowance=allowance)

    def test_k_and_bend_multiple(self):
        m = y8()
        m["k"], m["bend_multiple"] = 1.5, 4
        self._check_plan(m, k=1.5, bm=4.0)

    def test_random_trees(self):
        done = 0
        for seed in range(60):
            m = random_tree(seed)
            m["bend_multiple"] = 2
            try:
                check_harness(m)
            except RoutingError:
                continue
            self._check_plan(m, bm=2.0)
            done += 1
        self.assertGreaterEqual(done, 10)

    def test_wire_order_and_path_direction(self):
        m = y8()
        m["wires"].append({"name": "Wrev", "from": "J3", "to": "J1", "od": 1.4})
        plan = plan_harness(m)
        self.assertEqual(plan["wires"][-1]["path"], ["s3", "s1"])
        self.assertEqual(plan["segments"][0]["wires"][-1], "Wrev")


class TestBuild(unittest.TestCase):
    def test_solids(self):
        for mk in (y8, t6):
            m = mk()
            t0 = time.time()
            comp = build_harness(m)
            self.assertLess(time.time() - t0, 0.5)
            plan = plan_harness(m)
            self.assertEqual(len(comp.Solids), len(m["segments"]))
            for solid, s, spec in zip(comp.Solids, m["segments"], plan["segments"]):
                self.assertTrue(solid.isValid())
                want = math.pi * (spec["bundle_od"] / 2) ** 2 * spec["cut_length"]
                self.assertAlmostEqual(solid.Volume, want, delta=1e-9 * want)
                first = V(*[n["point"] for n in m["nodes"] if n["name"] == s["a"]][0])
                found = False
                for f in solid.Faces:
                    if f.Surface.__class__.__name__ == "Plane" and abs(f.Area - math.pi * (spec["bundle_od"] / 2) ** 2) < 1e-6 \
                            and (f.CenterOfMass - first).Length < 1e-6:
                        found = True
                self.assertTrue(found, s["name"])

    def test_random_trees_build(self):
        n = 0
        for seed in range(40):
            m = random_tree(seed)
            m["bend_multiple"] = 2
            try:
                comp = build_harness(m)
            except RoutingError:
                continue
            self.assertEqual(len(comp.Solids), len(m["segments"]))
            self.assertTrue(all(s.isValid() for s in comp.Solids))
            n += 1
        self.assertGreaterEqual(n, 10)

    def test_build_refusal_wraps(self):
        m = y8()
        m["segments"][0]["via"] = [[110, 35, 0], [110, 35, 0.0000001]]
        with self.assertRaises(RoutingError):
            build_harness(m)


class TestFeature(unittest.TestCase):
    def setUp(self):
        self.doc = FreeCAD.newDocument("Harn")
        self.addCleanup(lambda: [FreeCAD.closeDocument(n) for n in ("Harn", "h") if n in FreeCAD.listDocuments()])

    def test_root_and_part(self):
        root = makeHarness(y8(), self.doc)
        self.assertTrue(is_harness(root))
        part = self.doc.addObject("App::Part", "Asm")
        part.Placement = FreeCAD.Placement(V(100, 0, 0), FreeCAD.Rotation(V(0, 0, 1), 90))
        inner = makeHarness(y8(), self.doc, "Inner", container=part)
        self.assertIn(inner, part.Group)
        self.doc.recompute()
        glob = inner.getGlobalPlacement().multVec(V(220, 0, 0))
        self.assertLess((glob - V(100, 220, 0)).Length, 1e-9)
        self.assertEqual(json.loads(inner.Report), plan_harness(y8()))
        self.assertAlmostEqual(inner.Shape.Volume, build_harness(y8()).Volume, delta=1e-9 * inner.Shape.Volume)

    def test_body_and_bad_models_add_nothing(self):
        body = self.doc.addObject("PartDesign::Body", "B")
        n = len(self.doc.Objects)
        with self.assertRaises(RoutingError):
            makeHarness(y8(), self.doc, container=body)
        bad = y8()
        bad["wires"][0]["od"] = -1
        with self.assertRaises(RoutingError):
            makeHarness(bad, self.doc)
        self.assertEqual(len(self.doc.Objects), n)
        with self.assertRaises(RoutingError):
            makeHarness(y8(), self.doc, name="")

    def test_edit_valid_and_invalid(self):
        h = makeHarness(y8(), self.doc)
        v0 = h.Shape.Volume
        m = json.loads(h.Model)
        m["wires"][0]["od"] = 2.5
        h.Model = json.dumps(m)
        self.doc.recompute()
        self.assertNotIn("Invalid", h.State)
        self.assertNotEqual(h.Shape.Volume, v0)
        v1 = h.Shape.Volume
        m["wires"][0]["od"] = -3
        h.Model = json.dumps(m)
        self.doc.recompute()
        self.assertIn("Invalid", h.State)
        self.assertEqual(h.Shape.Volume, v1)
        h.Model = "{not json"
        self.doc.recompute()
        self.assertIn("Invalid", h.State)

    def test_save_and_reopen(self):
        h = makeHarness(t6(), self.doc)
        name = h.Name
        vol, report, wl = h.Shape.Volume, h.Report, wire_list(h)
        path = os.path.join(tempfile.mkdtemp(), "h.FCStd")
        self.doc.saveAs(path)
        FreeCAD.closeDocument(self.doc.Name)
        self.doc = FreeCAD.openDocument(path)
        h2 = self.doc.getObject(name)
        self.assertTrue(is_harness(h2))
        self.doc.recompute()
        self.assertNotIn("Invalid", h2.State)
        self.assertAlmostEqual(h2.Shape.Volume, vol, delta=1e-12 * vol)
        self.assertEqual(h2.Report, report)
        self.assertEqual(wire_list(h2), wl)

    def test_wire_list(self):
        h = makeHarness(y8(), self.doc)
        rows = wire_list(h)
        plan = plan_harness(y8())["wires"]
        self.assertEqual(len(rows), len(plan))
        for r, p in zip(rows, plan):
            self.assertEqual(r["segments"], ", ".join(p["path"]))
            self.assertEqual(r["length"], p["length"])
        with self.assertRaises(RoutingError):
            wire_list(self.doc.addObject("Part::Feature", "P"))


class TestRows(unittest.TestCase):
    def setUp(self):
        self.doc = FreeCAD.newDocument("HRows")
        self.addCleanup(FreeCAD.closeDocument, self.doc.Name)

    def test_grouping_and_bom_untouched(self):
        makeRoute([V(0, 0, 0), V(300, 0, 0), V(300, 200, 0)], "DN50 Sch 40", "LR", doc=self.doc)
        before = bom_rows(self.doc)
        m = y8()
        for w in m["wires"]:
            w["size"] = "0.5 mm2"
            w["od"] = 1.6
        m["wires"][7]["size"] = ""
        m["wires"][7]["od"] = 1.9
        makeHarness(m, self.doc, "H1")
        makeHarness(m, self.doc, "H2")
        self.assertEqual(bom_rows(self.doc), before)
        rows = harness_rows(self.doc)
        self.assertEqual(rows, harness_rows(self.doc))
        from Routing import KEYS

        plan = plan_harness(m)["wires"]
        groups = []
        for w in plan * 2:
            for g in groups:
                if g[0] == w["size"] and g[1] == w["od"] and abs(g[2] - w["length"]) <= 1e-6:
                    g[3] += 1
                    break
            else:
                groups.append([w["size"], w["od"], w["length"], 1])
        self.assertEqual(len(rows), len(groups))
        for n, (r, g) in enumerate(zip(rows, groups), 1):
            self.assertEqual(list(r), KEYS)
            self.assertEqual((r["item"], r["quantity"], r["kind"], r["family"]), (n, g[3], "wire", "Wire"))
            self.assertAlmostEqual(r["total_length_mm"], g[2] * g[3], delta=1e-9)
            self.assertEqual(r["size"], g[0] or "%.6g mm OD" % g[1])
            self.assertEqual(r["description"], "Wire %s, cut %.3f mm" % (r["size"], r["length_mm"]))
            self.assertTrue(r["mass_kg"] is None and r["material"] is None and r["start_angle_deg"] is None)
        self.assertEqual(sum(r["quantity"] for r in rows), 16)

    def test_refusals(self):
        with self.assertRaises(RoutingError) as cm:
            harness_rows(None)
        self.assertEqual(str(cm.exception), "no document")
        h = makeHarness(y8(), self.doc)
        m = json.loads(h.Model)
        m["wires"][0]["od"] = 3.0
        h.Model = json.dumps(m)
        self.assertIn("stale", self._refusal())
        self.doc.recompute()
        self.assertEqual(len(harness_rows(self.doc)) > 0, True)
        h.Model = "{"
        self.doc.recompute()
        self.assertIn("failed harness", self._refusal())

    def _refusal(self):
        with self.assertRaises(RoutingError) as cm:
            harness_rows(self.doc)
        return str(cm.exception)


class TestHarnessHygiene(unittest.TestCase):
    def test_no_pyside_and_clean_messages(self):
        import ast

        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "Harness.py")) as fh:
            src = fh.read()
        self.assertNotIn("PySide", src)
        self.assertNotIn("/Users/", src)
        self.assertTrue(src.startswith("# SPDX-License-Identifier: LGPL-2.1-or-later"))
        ast.parse(src)
