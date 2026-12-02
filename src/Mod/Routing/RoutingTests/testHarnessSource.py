# SPDX-License-Identifier: LGPL-2.1-or-later
"""Harness skeleton from selected paths (cad-fork G17 slice 6c-2, App side): nodes, names, containers, gaps and refusals.
Headless: no GUI, no PySide."""

import copy
import json
import sys
import unittest

import FreeCAD
import Part

from Routing import (
    RoutingError,
    check_harness,
    harness_container,
    harness_from_paths,
    plan_harness,
)
from RoutingTests.testHarness import t6

V = FreeCAD.Vector


def _six_paths(model):
    """The (label, points) of the segments of ``model``, in order."""
    pos = {n["name"]: n["point"] for n in model["nodes"]}
    return [("Seg%d" % (i + 1), [pos[s["a"]]] + list(s["via"]) + [pos[s["b"]]]) for i, s in enumerate(model["segments"])]


def _planar_y8():
    return {
        "nodes": [
            {"name": "J1", "kind": "connector", "point": [0, 0, 0]},
            {"name": "B", "kind": "breakout", "point": [220, 0, 0]},
            {"name": "J2", "kind": "connector", "point": [420, 110, 0]},
            {"name": "J3", "kind": "connector", "point": [380, -130, 0]},
        ],
        "segments": [
            {"name": "s1", "a": "J1", "b": "B", "via": [[110, 35, 0]]},
            {"name": "s2", "a": "B", "b": "J2", "via": [[330, 40, 0]]},
            {"name": "s3", "a": "B", "b": "J3", "via": [[300, -70, 0]]},
        ],
        "wires": [
            {"name": "W1", "from": "J1", "to": "J2", "od": 1.4, "size": ""},
            {"name": "W2", "from": "J1", "to": "J3", "od": 1.6, "size": ""},
            {"name": "W3", "from": "J2", "to": "J3", "od": 1.9, "size": ""},
        ],
    }


class _Case(unittest.TestCase):
    def setUp(self):
        self.doc = FreeCAD.newDocument("HSrc")

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)

    def draft(self, label, points, parent=None):
        import Draft

        w = Draft.make_wire([V(*p) for p in points], closed=False)
        if parent is not None:
            parent.addObject(w)
        w.Label = label
        self.doc.recompute()
        return w

    def sketch(self, label, points, parent=None):
        import Sketcher  # noqa: F401

        sk = self.doc.addObject("Sketcher::SketchObject", "Sk")
        if parent is not None:
            parent.addObject(sk)
        for a, b in zip(points, points[1:]):
            sk.addGeometry(Part.LineSegment(V(*a), V(*b)))
        sk.Label = label
        self.doc.recompute()
        return sk

    def part(self, name="Part"):
        p = self.doc.addObject("App::Part", name)
        p.Placement = FreeCAD.Placement(V(10, 20, 5), FreeCAD.Rotation(V(0, 0, 1), 90))
        return p

    def t6_objects(self, gap=None):
        objs = []
        for i, (lab, pts) in enumerate(_six_paths(t6())):
            pts = [list(p) for p in pts]
            if gap and i == 1:
                pts[0][0] += gap
            objs.append(self.draft(lab, pts))
        return objs

    def complete(self, skeleton, base):
        """``skeleton`` with the wires of ``base`` (a model over the original node names) mapped by node position."""
        pos = {n["name"]: n["point"] for n in base["nodes"]}

        def name(p):
            for n in skeleton["nodes"]:
                if max(abs(a - b) for a, b in zip(n["point"], p)) < 1e-6:
                    return n["name"]
            raise AssertionError("no node at %r" % (p,))

        m = copy.deepcopy(skeleton)
        m["wires"] = [dict(w, **{"from": name(pos[w["from"]]), "to": name(pos[w["to"]])}) for w in base["wires"]]
        return m

    def refusal(self, text, *a, **kw):
        with self.assertRaises(RoutingError) as cm:
            harness_from_paths(*a, **kw)
        self.assertEqual(str(cm.exception), text)


class TestSkeleton(_Case):
    def test_t6_draft_wires_names_and_plan(self):
        objs = self.t6_objects()
        before = len(self.doc.Objects)
        sk = harness_from_paths(objs)
        self.assertEqual(len(self.doc.Objects), before)
        self.assertEqual(sk["wires"], [])
        self.assertEqual([(n["name"], n["kind"]) for n in sk["nodes"]],
                         [("C1", "connector"), ("B1", "breakout"), ("B2", "breakout"), ("B3", "breakout"), ("C2", "connector"),
                          ("C3", "connector"), ("C4", "connector"), ("C5", "connector"), ("C6", "connector"), ("C7", "connector")])
        self.assertEqual([(s["name"], s["a"], s["b"]) for s in sk["segments"]],
                         [("Seg1", "C1", "B1"), ("Seg2", "B1", "B2"), ("Seg3", "B2", "B3"), ("Seg4", "B1", "C2"), ("Seg5", "B1", "C3"),
                          ("Seg6", "B2", "C4"), ("Seg7", "B2", "C5"), ("Seg8", "B3", "C6"), ("Seg9", "B3", "C7")])
        base = t6()
        model = self.complete(sk, base)
        got, ref = plan_harness(model), plan_harness(base)
        for a, b in zip(got["wires"], ref["wires"]):
            self.assertAlmostEqual(a["length"], b["length"], delta=1e-9)
            self.assertEqual(len(a["path"]), len(b["path"]))
        for a, b in zip(got["segments"], ref["segments"]):
            self.assertAlmostEqual(a["cut_length"], b["cut_length"], delta=1e-9)
            self.assertAlmostEqual(a["bundle_od"], b["bundle_od"], delta=1e-12)
        json.dumps(sk)

    def test_via_points_kept(self):
        objs = self.t6_objects()
        sk = harness_from_paths(objs)
        for s, (_, pts) in zip(sk["segments"], _six_paths(t6())):
            self.assertEqual(len(s["via"]), 1)
            for c, e in zip(s["via"][0], pts[1]):
                self.assertAlmostEqual(c, e, delta=1e-9)

    def test_selection_order_changes_names_not_geometry(self):
        objs = self.t6_objects()
        fwd = harness_from_paths(objs)
        rev = harness_from_paths(list(reversed(objs)))
        self.assertEqual([s["name"] for s in rev["segments"]], ["Seg%d" % i for i in range(9, 0, -1)])
        # first appearance: Seg9 starts at the breakout where Seg8 starts, then each end is a connector
        self.assertEqual([(n["name"], n["kind"]) for n in rev["nodes"]][:3], [("B1", "breakout"), ("C1", "connector"), ("C2", "connector")])
        self.assertEqual(sorted(n["kind"] for n in fwd["nodes"]), sorted(n["kind"] for n in rev["nodes"]))
        pts = lambda m: sorted(tuple(round(c, 6) for c in n["point"]) for n in m["nodes"])  # noqa: E731
        self.assertEqual(pts(fwd), pts(rev))
        mid = harness_from_paths([objs[3], objs[0], objs[4]])
        self.assertEqual([n["name"] for n in mid["nodes"]], ["B1", "C1", "C2", "C3"])
        self.assertEqual([(s["name"], s["a"], s["b"]) for s in mid["segments"]],
                         [("Seg4", "B1", "C1"), ("Seg1", "C2", "B1"), ("Seg5", "B1", "C3")])

    def test_degree_two_breakout_accepted(self):
        a = self.draft("a", [(0, 0, 0), (100, 0, 0)])
        b = self.draft("b", [(100, 0, 0), (200, 50, 0)])
        sk = harness_from_paths([a, b])
        self.assertEqual([(n["name"], n["kind"]) for n in sk["nodes"]], [("C1", "connector"), ("B1", "breakout"), ("C2", "connector")])
        sk["wires"] = [{"name": "W1", "from": "C1", "to": "C2", "od": 1.4}]
        check_harness(sk)

    def test_gaps_merge_and_split(self):
        objs = self.t6_objects(gap=0.01)
        sk = harness_from_paths(objs, tol=0.05)
        self.assertEqual(len(sk["nodes"]), 10)
        b1 = [n for n in sk["nodes"] if n["name"] == "B1"][0]["point"]
        self.assertAlmostEqual(b1[0], 150 + 0.01 / 4.0, delta=1e-9)  # the mean of four ends, one 0.01 mm off
        check_harness(self.complete(sk, t6()))
        split = harness_from_paths(objs, tol=0.001)
        self.assertEqual(len(split["nodes"]), 11)
        model = copy.deepcopy(t6())
        split["wires"] = []
        for w in model["wires"][:1]:
            split["wires"].append({"name": "W1", "from": "C1", "to": split["nodes"][-1]["name"], "od": 1.4})
        with self.assertRaises(RoutingError) as cm:
            check_harness(split)
        self.assertIn("2 separate parts", str(cm.exception))

    def test_chain_is_single_linkage(self):
        a = self.draft("a", [(0, 0, 0), (50, 0, 0)])
        b = self.draft("b", [(50.03, 0, 0), (100, 10, 0)])
        c = self.draft("c", [(50.06, 0, 0), (100, -10, 0)])
        sk = harness_from_paths([a, b, c], tol=0.05)
        self.assertEqual([n["name"] for n in sk["nodes"]], ["C1", "B1", "C2", "C3"])
        self.assertAlmostEqual(sk["nodes"][1]["point"][0], (50 + 50.03 + 50.06) / 3.0, delta=1e-9)

    def test_tolerance_bounds_inclusive_upper(self):
        a = self.draft("a", [(0, 0, 0), (50, 0, 0)])
        b = self.draft("b", [(50, 1.0, 0), (100, 10, 0)])
        self.assertEqual(len(harness_from_paths([a, b], tol=1)["nodes"]), 3)
        self.assertEqual(len(harness_from_paths([a, b], tol=0.999)["nodes"]), 4)


class TestContainers(_Case):
    def test_sketches_in_turned_part(self):
        part = self.part()
        m = _planar_y8()
        pos = {n["name"]: n["point"] for n in m["nodes"]}
        objs = [self.sketch(s["name"], [pos[s["a"]]] + s["via"] + [pos[s["b"]]], parent=part) for s in m["segments"]]
        self.assertEqual(harness_container(objs).Name, part.Name)
        sk = harness_from_paths(objs)
        self.assertEqual([(n["name"], n["kind"]) for n in sk["nodes"]],
                         [("C1", "connector"), ("B1", "breakout"), ("C2", "connector"), ("C3", "connector")])
        for n, name in zip(sk["nodes"], ("J1", "B", "J2", "J3")):
            for c, e in zip(n["point"], pos[name]):
                self.assertAlmostEqual(c, e, delta=1e-6)
        for s, ref in zip(sk["segments"], m["segments"]):
            for c, e in zip(s["via"][0], ref["via"][0]):
                self.assertAlmostEqual(c, e, delta=1e-6)
        full = self.complete(sk, m)
        a, b = plan_harness(full), plan_harness(m)
        for x, y in zip(a["wires"], b["wires"]):
            self.assertAlmostEqual(x["length"], y["length"], delta=1e-9)
        # the global frame (container None) holds the turned and offset points
        glob = harness_from_paths(objs, container=None)
        inv = part.Placement.multVec(V(*pos["J2"]))
        for c, e in zip(glob["nodes"][2]["point"], (inv.x, inv.y, inv.z)):
            self.assertAlmostEqual(c, e, delta=1e-6)

    def test_paths_in_two_containers_use_the_root(self):
        p1, p2 = self.part("P1"), self.part("P2")
        p2.Placement = FreeCAD.Placement(V(-30, 0, 0), FreeCAD.Rotation(V(0, 1, 0), 30))
        a = self.draft("a", [(0, 0, 0), (50, 0, 0)])
        b = self.draft("b", [(50, 0, 0), (100, 10, 0)])
        p1.addObject(a)
        p2.addObject(b)
        self.doc.recompute()
        self.assertIsNone(harness_container([a, b]))
        sk = harness_from_paths([a, b])
        self.assertEqual(len(sk["nodes"]), 4)  # the local points do not meet globally
        c = self.draft("c", [(0, 0, 0), (0, 40, 0)])
        self.assertIsNone(harness_container([a, c]))
        self.assertIsNone(harness_container([]))

    def test_explicit_container(self):
        part = self.part()
        a = self.draft("a", [(0, 0, 0), (50, 0, 0)])
        b = self.draft("b", [(50, 0, 0), (100, 10, 0)])
        sk = harness_from_paths([a, b], container=part)
        inv = part.Placement.inverse().multVec(V(50, 0, 0))
        for c, e in zip(sk["nodes"][1]["point"], (inv.x, inv.y, inv.z)):
            self.assertAlmostEqual(c, e, delta=1e-9)


class TestRefusals(_Case):
    def test_no_objects_and_tolerance(self):
        a = self.draft("a", [(0, 0, 0), (50, 0, 0)])
        self.refusal("select at least one sketch or Draft wire", [])
        for bad in (0, 0.0, 1.5, -1, float("nan"), float("inf")):
            with self.assertRaises(RoutingError) as cm:
                harness_from_paths([a], tol=bad)
            self.assertIn("merge tolerance must be above 0 and at most 1 mm", str(cm.exception))
        self.refusal("select at least one sketch or Draft wire", [], tol=0)  # no objects is reported first

    def test_t_on_a_via_point(self):
        a = self.draft("Main", [(0, 0, 0), (100, 0, 0), (200, 0, 0)])
        b = self.draft("Branch", [(100, 0, 0), (100, 80, 0)])
        self.refusal("Branch ends on the middle of Main; split that path where they meet", [a, b])
        self.refusal("Branch ends on the middle of Main; split that path where they meet", [b, a])

    def test_t_on_an_edge(self):
        a = self.draft("Main", [(0, 0, 0), (200, 0, 0)])
        b = self.draft("Branch", [(80, 0.02, 0), (80, 90, 0)])
        self.refusal("Branch ends on the middle of Main; split that path where they meet", [a, b])
        far = self.draft("Far", [(80, 0.5, 0), (80, 90, 0)])
        self.assertEqual(len(harness_from_paths([a, far])["nodes"]), 4)
        near_end = self.draft("NearEnd", [(0.04, 0.02, 0), (0, 90, 0)])
        self.assertEqual(len(harness_from_paths([a, near_end])["nodes"]), 4 - 1)  # an end near an end merges

    def test_closed_and_arc_and_non_paths(self):
        closed = self.draft("Loop", [(0, 0, 0), (50, 0, 0), (50, 50, 0), (0, 0, 0)])
        self.refusal("Loop: the path is closed", [closed])
        sk = self.doc.addObject("Sketcher::SketchObject", "Arc")
        sk.addGeometry(Part.ArcOfCircle(Part.Circle(V(0, 0, 0), V(0, 0, 1), 10), 0, 1.5))
        self.doc.recompute()
        self.refusal("%s: arcs are not supported" % sk.Label, [sk])
        box = self.doc.addObject("Part::Box", "Box")
        self.refusal("%s: not a sketch or Draft wire" % box.Label, [box])

    def test_path_ending_where_it_starts(self):
        loop = self.draft("Ring", [(0, 0, 0), (50, 0, 0), (50, 50, 0), (0, 0.03, 0)])
        self.refusal("Ring starts and ends at the same node", [loop])
        self.refusal("Ring starts and ends at the same node", [loop], tol=0.05)
        tiny = self.draft("Tiny", [(0, 0, 0), (0.01, 0, 0)])
        self.refusal("Tiny starts and ends at the same node", [tiny])

    def test_nothing_added_on_refusal(self):
        a = self.draft("Main", [(0, 0, 0), (100, 0, 0), (200, 0, 0)])
        b = self.draft("Branch", [(100, 0, 0), (100, 80, 0)])
        before = [(o.Name, o.Label) for o in self.doc.Objects]
        with self.assertRaises(RoutingError):
            harness_from_paths([a, b])
        self.assertEqual([(o.Name, o.Label) for o in self.doc.Objects], before)

    def test_duplicate_labels_are_left_to_check_harness(self):
        a = self.draft("Same", [(0, 0, 0), (50, 0, 0)])
        other = FreeCAD.newDocument("HSrcOther")
        self.addCleanup(FreeCAD.closeDocument, other.Name)
        import Draft

        b = Draft.make_wire([V(50, 0, 0), V(100, 10, 0)], closed=False)  # made in the active (other) document
        other.recompute()
        b.Label = "Same"
        self.assertEqual(b.Document.Name, other.Name)
        sk = harness_from_paths([a, b])
        sk["wires"] = [{"name": "W1", "from": "C1", "to": "C2", "od": 1.4}]
        with self.assertRaises(RoutingError) as cm:
            check_harness(sk)
        self.assertEqual(str(cm.exception), "duplicate segment name 'Same'")


class TestSourceHeadless(_Case):
    def test_no_gui_modules(self):
        objs = self.t6_objects()
        before = set(sys.modules)
        harness_from_paths(objs)
        harness_container(objs)
        new = set(sys.modules) - before
        self.assertFalse([m for m in new if m.startswith(("PySide", "FreeCADGui", "Routing"))], new)
