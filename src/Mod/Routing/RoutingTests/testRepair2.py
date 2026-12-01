# SPDX-License-Identifier: LGPL-2.1-or-later
"""Repair R149 tests (cad-fork G17): argument validation before anything is added, a null shape in the BOM, guards and rollback."""

import unittest

import FreeCAD
import Part

import FitGeom
import Fitting
from Routing import RoutingError, bom_rows, build_fitting, fit_route, fitting_spec, makeFitting, makeRoute

V = FreeCAD.Vector
CORNER = [V(0, 0, 0), V(500, 0, 0), V(500, 500, 0), V(500, 500, 500)]
BAD_ARGS = (
    dict(container="not a container"),
    dict(container=5),
    dict(name=5),
    dict(name=""),
    dict(doc="not a document"),
    dict(doc=5),
)


class TestR149(unittest.TestCase):
    def setUp(self):
        self.doc = FreeCAD.newDocument("R149")
        self.addCleanup(FreeCAD.closeDocument, self.doc.Name)

    def _refused(self, call, **kw):
        kw.setdefault("doc", self.doc)
        with self.assertRaises(RoutingError):
            call(**kw)
        self.assertEqual(len(self.doc.Objects), 0)

    def test_make_fitting_validates_doc_name_container(self):
        for bad in BAD_ARGS:
            self._refused(lambda **kw: makeFitting("tee", "DN50 Sch 40", **kw), **bad)

    def test_make_route_validates_doc_name_container(self):
        for bad in BAD_ARGS:
            self._refused(lambda **kw: makeRoute(CORNER[:3], "DN50 Sch 40", "LR", **kw), **bad)

    def test_fit_route_validates_doc_name_container(self):
        for bad in BAD_ARGS:
            self._refused(lambda **kw: fit_route(CORNER, "DN50 Sch 40", **kw), **bad)

    def test_bom_refuses_a_null_shape(self):
        f = makeFitting("tee", "DN50 Sch 40", doc=self.doc)
        r = makeRoute(CORNER[:3], "DN50 Sch 40", "LR", doc=self.doc)
        for obj, what in ((f, "fitting"), (r, "route")):
            good = obj.Shape
            obj.Shape = Part.Shape()
            with self.assertRaises(RoutingError) as cm:
                bom_rows(self.doc)
            self.assertIn("%s %s has no valid shape: recompute the document" % (what, obj.Label), str(cm.exception))
            obj.Shape = good
        self.assertEqual(len(bom_rows(self.doc)), 2)

    def test_build_fitting_refuses_a_solid_off_its_closed_form(self):
        original = FitGeom._tee
        FitGeom._tee = lambda spec: Part.makeCylinder(10.0, 50.0)
        try:
            with self.assertRaises(RoutingError) as cm:
                build_fitting(fitting_spec("tee", "DN50 Sch 40"))
            self.assertIn("differs from the expected", str(cm.exception))
            with self.assertRaises(RoutingError):
                makeFitting("tee", "DN50 Sch 40", doc=self.doc)
        finally:
            FitGeom._tee = original
        self.assertEqual(len(self.doc.Objects), 0)
        build_fitting(fitting_spec("tee", "DN50 Sch 40"))

    def test_fit_route_rolls_back_a_mid_chain_failure(self):
        original = Fitting.makeFitting
        calls = []

        def failing(*a, **kw):
            calls.append(1)
            if len(calls) == 2:
                raise RoutingError("injected failure")
            return original(*a, **kw)

        Fitting.makeFitting = failing
        undo_before = self.doc.UndoCount
        try:
            with self.assertRaises(RoutingError):
                fit_route(CORNER, "DN50 Sch 40", doc=self.doc)
        finally:
            Fitting.makeFitting = original
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(self.doc.Objects), 0)
        self.assertEqual(self.doc.UndoCount, undo_before)
        self.assertEqual(len(fit_route(CORNER, "DN50 Sch 40", doc=self.doc)["pieces"]), 5)
