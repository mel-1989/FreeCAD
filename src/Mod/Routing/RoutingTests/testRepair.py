# SPDX-License-Identifier: LGPL-2.1-or-later
"""Repair R148 tests (cad-fork G17): the BOM reads the plan of the current inputs, caches are display only, booleans are refused."""

import json
import math
import unittest

import FreeCAD

import RouteSpec
from Routing import RoutingError, bend_radius, bend_table, bom_rows, makeRoute, pipe_spec, plan_route, tube_spec

V = FreeCAD.Vector

CORNER2 = [V(0, 0, 0), V(500, 0, 0), V(500, 500, 0)]


def _route_doc():
    doc = FreeCAD.newDocument("R148")
    f = makeRoute(CORNER2, "DN50 Sch 40", "LR", doc=doc, name="R1")
    return doc, f


class TestR148(unittest.TestCase):
    def test_stale_route_is_refused_then_right_after_recompute(self):
        doc, f = _route_doc()
        try:
            good = bom_rows(doc)[0]
            f.Points = [V(0, 0, 0), V(800, 0, 0), V(800, 500, 0)]
            with self.assertRaises(RoutingError) as cm:
                bom_rows(doc)
            self.assertIn(f.Label, str(cm.exception))
            self.assertIn("stale", str(cm.exception))
            self.assertEqual(len(doc.Objects), 1)
            doc.recompute()
            row = bom_rows(doc)[0]
            cut = plan_route(f.Points, 76.2)["cut_length"]
            self.assertAlmostEqual(row["length_mm"], cut, places=9)
            self.assertGreater(row["length_mm"], good["length_mm"] + 200.0)
            sp = pipe_spec("DN50 Sch 40")
            ro = sp["od"] / 2.0
            self.assertLess(abs(row["mass_each_kg"] - math.pi * (ro * ro - (ro - sp["wall"]) ** 2) * cut * 7.85e-6) / row["mass_each_kg"], 1e-9)
        finally:
            FreeCAD.closeDocument(doc.Name)

    def test_junk_report_changes_nothing(self):
        doc, f = _route_doc()
        try:
            ref, table = bom_rows(doc), bend_table(f)
            for junk in ("not json", "", "{}", "[1,2]", json.dumps({"thetas_deg": [90.0] * 7, "cut_length": 5.0})):
                f.Report = junk
                self.assertEqual(bom_rows(doc), ref, junk)
                self.assertEqual(bend_table(f), table, junk)
        finally:
            FreeCAD.closeDocument(doc.Name)

    def test_junk_length_changes_nothing(self):
        doc, f = _route_doc()
        try:
            ref = bom_rows(doc)
            f.Length = 123.0
            self.assertEqual(bom_rows(doc), ref)
            f.Length = 0.0
            self.assertEqual(bom_rows(doc), ref)
        finally:
            FreeCAD.closeDocument(doc.Name)

    def test_booleans_are_refused_as_numbers(self):
        sp = pipe_spec("DN50 Sch 40")
        for flag in (True, False):
            for call in (
                lambda: bend_radius(sp, flag),
                lambda: plan_route(CORNER2, flag),
                lambda: plan_route(CORNER2, 10, min_straight=flag),
                lambda: plan_route([V(0, 0, 0), (flag, 0, 0), (100, 100, 0)], 10),
                lambda: plan_route([(0, 0, 0), (100, 0, flag), (100, 100, 0)], 10),
                lambda: tube_spec(flag, 0.5),
                lambda: tube_spec(25, flag),
                lambda: RouteSpec._finite(flag, "x"),
            ):
                with self.assertRaises(RoutingError) as cm:
                    call()
                self.assertIn("not a boolean", str(cm.exception))

    def test_make_route_refuses_boolean_radius_and_adds_nothing(self):
        doc = FreeCAD.newDocument("R148Bool")
        try:
            with self.assertRaises(RoutingError):
                makeRoute(CORNER2, "DN50 Sch 40", True, doc=doc)
            with self.assertRaises(RoutingError):
                makeRoute(CORNER2, tube_spec(25, 2), False, doc=doc)
            self.assertEqual(len(doc.Objects), 0)
        finally:
            FreeCAD.closeDocument(doc.Name)
