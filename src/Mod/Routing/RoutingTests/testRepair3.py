# SPDX-License-Identifier: LGPL-2.1-or-later
"""Repair R156 tests (cad-fork G17): a Body container is refused before anything is added."""

import unittest

import FreeCAD

from Routing import RoutingError, fit_route, makeFitting, makeRoute

V = FreeCAD.Vector
CORNER = [V(0, 0, 0), V(500, 0, 0), V(500, 500, 0), V(500, 500, 500)]


class TestR156(unittest.TestCase):
    def setUp(self):
        self.doc = FreeCAD.newDocument("R156")
        self.addCleanup(FreeCAD.closeDocument, self.doc.Name)
        self.body = self.doc.addObject("PartDesign::Body", "BodyName")
        self.body.Label = "Housing body"
        self.doc.recompute()
        self.count = len(self.doc.Objects)

    def _refused(self, call):
        with self.assertRaises(RoutingError) as cm:
            call()
        self.assertIn("Housing body", str(cm.exception))
        self.assertIn("Body", str(cm.exception))
        self.assertEqual(len(self.doc.Objects), self.count)
        self.assertEqual(len(self.body.Group), 0)

    def test_make_route_refuses_a_body(self):
        self._refused(lambda: makeRoute(CORNER[:2], "DN50 Sch 40", "LR", doc=self.doc, container=self.body))

    def test_make_fitting_refuses_a_body(self):
        self._refused(lambda: makeFitting("tee", "DN50 Sch 40", doc=self.doc, container=self.body))

    def test_fit_route_refuses_a_body(self):
        self._refused(lambda: fit_route(CORNER, "DN50 Sch 40", doc=self.doc, container=self.body))

    def test_refused_without_doc_argument(self):
        self._refused(lambda: makeRoute(CORNER[:2], "DN50 Sch 40", "LR", container=self.body))

    def test_part_and_root_still_accepted(self):
        part = self.doc.addObject("App::Part", "Asm")
        r = makeRoute(CORNER[:2], "DN50 Sch 40", "LR", doc=self.doc, container=part)
        f = makeFitting("tee", "DN50 Sch 40", doc=self.doc)
        self.assertIn(r, part.Group)
        self.assertNotIn(f, part.Group)
