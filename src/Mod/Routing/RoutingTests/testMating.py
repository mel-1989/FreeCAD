# SPDX-License-Identifier: LGPL-2.1-or-later
"""Docking, port sizes, size mismatches and the CSV list (cad-fork G17 slice 5c-2b, App side). Headless: no GUI, no PySide."""

import csv
import io
import itertools
import sys
import unittest

import FreeCAD
import Part

import Routing
from Routing import (
    KEYS,
    RoutingError,
    bom_csv,
    bom_rows,
    clash_check,
    fitting_ports,
    fitting_spec,
    makeFitting,
    makeRoute,
    mate_placement,
    object_ports,
    port_od,
    port_size,
    size_mismatches,
)

V = FreeCAD.Vector

CASES = (
    ("elbow90", "DN15 Sch 80", None), ("elbow45", "DN15 Sch 80", None), ("tee", "DN15 Sch 80", None),
    ("reducer", "DN50 Sch 40", "DN25 Sch 40"), ("flange", "DN15 Sch 80", None),
    ("elbow90", "DN50 Sch 40", None), ("elbow45", "DN50 Sch 40", None), ("tee", "DN50 Sch 40", None),
    ("flange", "DN50 Sch 40", None),
)
SKEW = V(1, 2, -3)
AXES = (V(1, 0, 0), V(-1, 0, 0), V(0, 1, 0), V(0, -1, 0), V(0, 0, 1), V(0, 0, -1), SKEW)


class _Doc(unittest.TestCase):
    def setUp(self):
        self.doc = FreeCAD.newDocument("Mating")

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)

    def route(self, pts, spec="DN50 Sch 40", name="Route"):
        return makeRoute([V(*p) for p in pts], spec, "LR" if spec.startswith("DN") else 40.0, doc=self.doc, name=name)

    def tee_at_origin(self, size="DN50 Sch 40"):
        return makeFitting("tee", size, doc=self.doc, name="Tee")


class TestMatePlacement(_Doc):
    def test_every_kind_port_axis_and_roll(self):
        target = V(11.0, -7.5, 3.25)
        for (kind, size, size2), axis, roll in itertools.product(CASES, AXES, (0.0, 30.0, 180.0)):
            t = V(axis)
            t.normalize()
            for p in fitting_spec(kind, size, size2)["ports"]:
                with self.subTest(kind=kind, size=size, port=p["name"], axis=tuple(axis), roll=roll):
                    pl = mate_placement(kind, size, size2, p["name"], target, axis, roll)
                    expect = FreeCAD.Rotation(t, roll) * FreeCAD.Rotation(V(*p["axis"]), -t)
                    self.assertAlmostEqual(pl.Rotation.inverted().multiply(expect).Angle, 0.0, delta=1e-12)
                    obj = makeFitting(kind, size, size2, pl, doc=self.doc)
                    got = {q["name"]: q for q in fitting_ports(obj)}[p["name"]]
                    self.assertLess((got["position"] - target).Length, 1e-9)
                    self.assertLess((got["axis"] + t).Length, 1e-9)
                    self.doc.removeObject(obj.Name)

    def test_refusals(self):
        ok = ("tee", "DN50 Sch 40", None, "branch", V(0, 0, 0), V(0, 0, 1))
        bad = [
            (("tee", "DN50 Sch 40", None, "nope", V(0, 0, 0), V(0, 0, 1)), "unknown port"),
            (("tee", "DN50 Sch 40", None, "branch", V(0, 0, 0), V(0, 0, 0)), "zero"),
            (("tee", "DN50 Sch 40", None, "branch", V(0, 0, 0), V(float("nan"), 0, 1)), "finite"),
            (("tee", "DN50 Sch 40", None, "branch", V(float("inf"), 0, 0), V(0, 0, 1)), "finite"),
            (("tee", "DN50 Sch 40", None, "branch", V(0, 0, 0), V(0, 0, 1), True), "number"),
            (("tee", "DN50 Sch 40", None, "branch", V(0, 0, 0), V(0, 0, 1), float("inf")), "finite"),
            (("tee", "DN50 Sch 40", None, "branch", (0, 0, True), V(0, 0, 1)), "number"),
            (("tee", "DN50 Sch 40", None, "branch", (0, 0), V(0, 0, 1)), "3D vector"),
            (("elbow60", "DN50 Sch 40", None, "in", V(0, 0, 0), V(0, 0, 1)), "unknown fitting kind"),
            (("reducer", "DN15 Sch 80", "DN15 Sch 80", "small", V(0, 0, 0), V(0, 0, 1)), "smaller"),
        ]
        self.assertIsNotNone(mate_placement(*ok))
        for args, text in bad:
            with self.subTest(args=args):
                with self.assertRaises(RoutingError) as cm:
                    mate_placement(*args)
                self.assertIn(text, str(cm.exception))
        self.assertEqual(len(self.doc.Objects), 0)

    def test_tuples_are_accepted(self):
        a = mate_placement("tee", "DN50 Sch 40", None, "run-", (1, 2, 3), (0, 0, 2))
        b = mate_placement("tee", "DN50 Sch 40", None, "run-", V(1, 2, 3), V(0, 0, 1))
        self.assertTrue(a.Base.isEqual(b.Base, 1e-12))


class TestPortsAndSizes(_Doc):
    def test_object_ports_and_refusal(self):
        r = self.route([(0, 0, 0), (300, 0, 0), (300, 300, 0)])
        self.assertEqual([p["name"] for p in object_ports(r)], ["start", "end"])
        tee = self.tee_at_origin()
        self.assertEqual([p["name"] for p in object_ports(tee)], ["run-", "run+", "branch"])
        box = self.doc.addObject("Part::Box", "Box")
        with self.assertRaises(RoutingError) as cm:
            object_ports(box)
        self.assertEqual(str(cm.exception), "%s: not a pipe route or fitting" % box.Label)

    def test_port_od_and_size(self):
        r = self.route([(0, 0, 0), (300, 0, 0)], "DN100 Sch 40")
        t = self.route([(0, 0, 0), (300, 0, 0)], "25 x 2 mm", "Tube")
        self.assertAlmostEqual(port_od(r, "start"), Routing.pipe_spec("DN100 Sch 40")["od"])
        self.assertEqual(port_size(r, "end"), "DN100 Sch 40")
        self.assertAlmostEqual(port_od(t, "end"), 25.0)
        self.assertIsNone(port_size(t, "end"))
        red = makeFitting("reducer", "DN50 Sch 40", "DN25 Sch 40", doc=self.doc, name="Red")
        self.assertAlmostEqual(port_od(red, "large"), Routing.pipe_spec("DN50 Sch 40")["od"])
        self.assertAlmostEqual(port_od(red, "small"), Routing.pipe_spec("DN25 Sch 40")["od"])
        self.assertEqual(port_size(red, "large"), "DN50 Sch 40")
        self.assertEqual(port_size(red, "small"), "DN25 Sch 40")
        flange = makeFitting("flange", "DN50 Sch 40", doc=self.doc, name="Fl")
        self.assertEqual(port_size(flange, "weld"), "DN50 Sch 40")
        for obj, port in ((r, "middle"), (t, "nope"), (red, "")):
            with self.assertRaises(RoutingError):
                port_od(obj, port)
            with self.assertRaises(RoutingError):
                port_size(obj, port)
        with self.assertRaises(RoutingError):
            port_od(self.doc.addObject("Part::Box", "B2"), "start")

    def dock(self, tee, port, size):
        ports = {p["name"]: p for p in fitting_ports(tee)}
        spec = Routing.pipe_spec(size)
        a = ports[port]
        far = a["position"] + a["axis"] * 400
        pts = [a["position"], far] if port != "branch" else [a["position"], far]
        return makeRoute(pts, size, "LR", doc=self.doc, name="Dock" + size[:5].replace(" ", ""))

    def test_mismatch_pairs(self):
        tee = self.tee_at_origin()
        big = self.dock(tee, "branch", "DN100 Sch 40")
        run = self.dock(tee, "run+", "DN50 Sch 40")
        self.doc.recompute()
        got = size_mismatches([tee, big, run])
        self.assertEqual([(m["a"], m["b"], m["port_a"], m["port_b"]) for m in got], [("Tee", big.Name, "branch", "start")])
        self.assertAlmostEqual(got[0]["od_a"], 60.3, delta=0.1)
        self.assertAlmostEqual(got[0]["od_b"], Routing.pipe_spec("DN100 Sch 40")["od"])
        self.assertEqual(size_mismatches([tee, run]), [])
        self.assertEqual(size_mismatches([run, tee]), [])

    def test_reducer_small_port(self):
        red = makeFitting("reducer", "DN50 Sch 40", "DN25 Sch 40", doc=self.doc, name="Red")
        small = {p["name"]: p for p in fitting_ports(red)}["small"]
        for size, expect in (("DN25 Sch 40", 0), ("DN50 Sch 40", 1)):
            r = makeRoute([small["position"], small["position"] + small["axis"] * 300], size, "LR", doc=self.doc, name="R" + size[2:4])
            got = size_mismatches([red, r])
            self.assertEqual(len(got), expect, size)
            if expect:
                self.assertEqual((got[0]["port_a"], got[0]["port_b"]), ("small", "start"))
            self.doc.removeObject(r.Name)

    def test_refusals_match_clash_check(self):
        tee = self.tee_at_origin()
        box = self.doc.addObject("Part::Box", "Box")
        for features in ([tee], [tee, tee], [tee, box], 5):
            with self.assertRaises(RoutingError) as c1:
                size_mismatches(features)
            with self.assertRaises(RoutingError) as c2:
                clash_check(features)
            self.assertEqual(str(c1.exception), str(c2.exception))
        r = self.route([(0, 0, 0), (300, 0, 0)])
        for tol in (0.0, True, float("nan"), "x"):
            with self.assertRaises(RoutingError):
                size_mismatches([tee, r], tol)
        self.assertEqual(len(self.doc.Objects), 3)


class TestBomCsv(_Doc):
    def parse(self, text):
        self.assertTrue(text.endswith("\n"))
        self.assertNotIn("\r", text)
        return list(csv.reader(io.StringIO(text)))

    def test_csv_equals_the_rows(self):
        self.route([(0, 0, 0), (300, 0, 0), (300, 300, 0)])
        Routing.fit_route([V(0, 0, 100), V(500, 0, 100), V(500, 500, 100)], "DN50 Sch 40", doc=self.doc)
        self.tee_at_origin()
        rows = bom_rows(self.doc)
        table = self.parse(bom_csv(self.doc))
        self.assertEqual(table[0], KEYS)
        self.assertEqual(len(table) - 1, len(rows))
        for line, row in zip(table[1:], rows):
            self.assertEqual(line, ["" if row[k] is None else str(row[k]) for k in KEYS])
        self.assertNotIn("None", bom_csv(self.doc))

    def test_a_stale_document_is_refused_like_bom_rows(self):
        r = self.route([(0, 0, 0), (300, 0, 0), (300, 300, 0)])
        r.Shape = Part.makeBox(10, 10, 10)
        with self.assertRaises(RoutingError) as c1:
            bom_rows(self.doc)
        with self.assertRaises(RoutingError) as c2:
            bom_csv(self.doc)
        self.assertEqual(str(c1.exception), str(c2.exception))
        self.assertIn("stale", str(c2.exception))

    def test_an_empty_document_has_only_the_header(self):
        self.assertEqual(self.parse(bom_csv(self.doc)), [KEYS])


class TestMatingHeadless(unittest.TestCase):
    def test_no_gui_module_after_the_calls(self):
        mate_placement("tee", "DN50 Sch 40", None, "branch", V(0, 0, 0), V(0, 0, 1))
        for name in ("RoutingViewProviders", "RoutingPanels", "RoutingCommands"):
            self.assertNotIn(name, sys.modules, name)
