# SPDX-License-Identifier: LGPL-2.1-or-later
"""Route source and planned run tests (cad-fork G17 slice 5c-2a, App side): sketch and Draft wire paths, containers,
the frame change and ``plan_run`` against ``fit_route``. Headless: no GUI, no PySide."""

import math
import sys
import unittest

import FreeCAD
import Part

from Routing import (
    RoutingError,
    fit_route,
    makeFitting,
    makeRoute,
    path_from_object,
    plan_run,
    target_container,
    to_container_frame,
)

V = FreeCAD.Vector

CORNER = [V(0, 0, 0), V(500, 0, 0), V(500, 500, 0), V(500, 500, 500)]
COS45 = math.cos(math.radians(45))
RUN_45_90 = [V(0, 0, 0), V(600, 0, 0), V(600 + 500 * COS45, 500 * COS45, 0), V(600 + 500 * COS45, 500 * COS45, 500)]


def _six_turns():
    pts = [V(0, 0, 0)]
    dirs = [V(1, 0, 0), V(0, 1, 0), V(0, 0, 1), V(-1, 0, 0), V(0, -1, 0), V(0, 0, 1), V(1, 0, 0)]
    for d in dirs:
        pts.append(pts[-1] + d * 500)
    return pts


def _close(a, b, tol):
    return all((p - q).Length <= tol for p, q in zip(a, b)) and len(a) == len(b)


class _DocCase(unittest.TestCase):
    def setUp(self):
        self.doc = FreeCAD.newDocument("Src")

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)

    def sketch(self, segments, name="Sk", parent=None, placement=None):
        import Sketcher  # noqa: F401  (registers the sketch type)

        sk = self.doc.addObject("Sketcher::SketchObject", name) if parent is None else parent.newObject("Sketcher::SketchObject", name)
        if placement is not None:
            sk.Placement = placement
        for a, b in segments:
            sk.addGeometry(Part.LineSegment(V(*a), V(*b)))
        self.doc.recompute()
        return sk

    def wire(self, points, placement=None, closed=False):
        import Draft

        w = Draft.make_wire([V(p) for p in points], closed=closed)
        if placement is not None:
            w.Placement = placement
        self.doc.recompute()
        return w

    def refusal(self, obj, text):
        with self.assertRaises(RoutingError) as cm:
            path_from_object(obj)
        self.assertEqual(str(cm.exception), "%s: %s" % (obj.Label, text))


class TestPlanRun(_DocCase):
    def check_same(self, points, size, **kw):
        plan = plan_run(points, size, **kw)
        count = len(self.doc.Objects)
        run = fit_route(points, size, doc=self.doc, **kw)
        self.assertEqual(len(plan["cuts_mm"]), len(run["cuts_mm"]))
        for a, b in zip(plan["cuts_mm"], run["cuts_mm"]):
            self.assertAlmostEqual(a, b, delta=1e-9)
        self.assertAlmostEqual(plan["end_offset_mm"], run["end_offset_mm"], delta=1e-9)
        self.assertEqual(len(plan["turns_deg"]), (len(run["pieces"]) - 1) // 2)
        self.assertGreater(len(self.doc.Objects), count)
        return plan

    def test_runs_match_fit_route(self):
        for size in ("DN50 Sch 40", "DN15 Sch 80"):
            plan = self.check_same(CORNER, size)
            self.assertEqual(plan["turns_deg"], [90, 90])
        self.assertEqual(self.check_same(RUN_45_90, "DN50 Sch 40", turn_tol_deg=0.5)["turns_deg"], [45, 90])
        self.assertEqual(self.check_same(_six_turns(), "DN50 Sch 40")["turns_deg"], [90] * 6)

    def test_known_numbers(self):
        plan = plan_run(CORNER, "DN50 Sch 40")
        self.assertEqual([round(c, 3) for c in plan["cuts_mm"]], [423.8, 347.6, 423.8])
        self.assertAlmostEqual(plan["end_offset_mm"], 0.0, delta=1e-9)
        self.assertEqual(set(plan), {"cuts_mm", "turns_deg", "end_offset_mm"})

    def test_refusals_match_fit_route_and_add_nothing(self):
        cases = [
            ([V(0, 0, 0), V(500, 0, 0), V(500, 20, 0)], "DN50 Sch 40", {}),
            ([V(0, 0, 0), V(500, 0, 0), V(500 + 400 * math.cos(math.radians(30)), 400 * math.sin(math.radians(30)), 0)], "DN50 Sch 40", {}),
            ([V(0, 0, 0), V(100, 0, 0), V(100, 100, 0), V(100, 100, 500)], "DN50 Sch 40", {}),
            (CORNER, "DN50 Sch 40", {"turn_tol_deg": 0}),
            (CORNER, "DN50 Sch 40", {"turn_tol_deg": 1.5}),
            (CORNER, "25 x 2 mm", {}),
            (CORNER, "DN50 Sch 40", {"min_straight": -1}),
            ([V(0, 0, 0)], "DN50 Sch 40", {}),
        ]
        for points, size, kw in cases:
            with self.subTest(points=len(points), size=size, kw=kw):
                count = len(self.doc.Objects)
                with self.assertRaises(RoutingError) as direct:
                    plan_run(points, size, **kw)
                with self.assertRaises(RoutingError) as built:
                    fit_route(points, size, doc=self.doc, **kw)
                self.assertEqual(str(direct.exception), str(built.exception))
                self.assertEqual(len(self.doc.Objects), count)

    def test_plan_run_adds_nothing(self):
        plan_run(CORNER, "DN50 Sch 40")
        self.assertEqual(len(self.doc.Objects), 0)

    def test_accepts_tuples(self):
        plan = plan_run([(0, 0, 0), (500, 0, 0), (500, 500, 0)], "DN50 Sch 40")
        self.assertEqual(plan["turns_deg"], [90])


class TestPathFromObject(_DocCase):
    def test_straight_sketch(self):
        sk = self.sketch([((0, 0, 0), (120, 0, 0))])
        self.assertTrue(_close(path_from_object(sk), [V(0, 0, 0), V(120, 0, 0)], 1e-6))

    def test_polyline_both_directions(self):
        near = self.sketch([((0, 0, 0), (100, 0, 0)), ((100, 0, 0), (100, 100, 0)), ((100, 100, 0), (200, 100, 0))], "Near")
        far = self.sketch([((200, 100, 0), (100, 100, 0)), ((100, 100, 0), (100, 0, 0)), ((100, 0, 0), (0, 0, 0))], "Far")
        a, b = path_from_object(near), path_from_object(far)
        self.assertEqual(len(a), 4)
        self.assertEqual(len(b), 4)
        # the order of a wire is its own: both runs are the same four points, each path walked end to end
        key = lambda pts: sorted((round(p.x, 6), round(p.y, 6)) for p in pts)  # noqa: E731
        self.assertEqual(key(a), key(b))
        for pts in (a, b):
            self.assertTrue(pts[0].isEqual(V(0, 0, 0), 1e-6) or pts[0].isEqual(V(200, 100, 0), 1e-6))
            for p, q in zip(pts, pts[1:]):
                self.assertAlmostEqual(abs(p.x - q.x) + abs(p.y - q.y), 100.0, delta=1e-6)

    def test_first_drawn_line_is_the_middle_one(self):
        sk = self.sketch([((100, 0, 0), (100, 100, 0)), ((0, 0, 0), (100, 0, 0)), ((100, 100, 0), (200, 100, 0))])
        pts = path_from_object(sk)
        self.assertEqual(len(pts), 4)
        for p, q in zip(pts, pts[1:]):
            self.assertAlmostEqual(abs(p.x - q.x) + abs(p.y - q.y), 100.0, delta=1e-6)

    def test_construction_geometry_is_ignored(self):
        sk = self.sketch([((0, 0, 0), (100, 0, 0)), ((0, 50, 0), (100, 50, 0))])
        sk.toggleConstruction(1)
        self.doc.recompute()
        self.assertEqual(len(path_from_object(sk)), 2)

    def test_sketch_in_body_in_part(self):
        part = self.doc.addObject("App::Part", "Part")
        part.Placement = FreeCAD.Placement(V(100, 0, 0), FreeCAD.Rotation(V(0, 0, 1), 90))
        body = self.doc.addObject("PartDesign::Body", "Body")
        part.addObject(body)
        body.Placement = FreeCAD.Placement(V(10, 20, 30), FreeCAD.Rotation(V(0, 0, 1), 30))
        sk = self.sketch([((0, 0, 0), (50, 0, 0)), ((50, 0, 0), (50, 40, 0))], parent=body)
        sk.Placement = FreeCAD.Placement(V(0, 0, 5), FreeCAD.Rotation())
        self.doc.recompute()
        gp = sk.getGlobalPlacement()
        want = [gp.multVec(V(0, 0, 0)), gp.multVec(V(50, 0, 0)), gp.multVec(V(50, 40, 0))]
        got = path_from_object(sk)
        self.assertTrue(_close(got, want, 1e-6) or _close(got, want[::-1], 1e-6), got)
        self.assertTrue(any(p.isEqual(V(80, 10, 35), 1e-6) for p in got))
        self.assertIs(target_container(sk), part)
        local = to_container_frame(got, part)
        for g, l in zip(got, local):
            self.assertTrue(part.Placement.multVec(l).isEqual(g, 1e-9))

    def test_draft_wire(self):
        pl = FreeCAD.Placement(V(10, 20, 30), FreeCAD.Rotation(V(0, 0, 1), 90))
        w = self.wire([(0, 0, 0), (100, 0, 0), (100, 100, 0)], placement=pl)
        got = path_from_object(w)
        self.assertTrue(_close(got, [pl.multVec(V(0, 0, 0)), pl.multVec(V(100, 0, 0)), pl.multVec(V(100, 100, 0))], 1e-6))

    def test_draft_wire_with_repeated_last_point(self):
        w = self.wire([(0, 0, 0), (100, 0, 0), (100, 100, 0), (100, 100, 0)])
        self.assertEqual(len(path_from_object(w)), 3)

    def test_refusals(self):
        arc = self.sketch([((0, 0, 0), (100, 0, 0))], "Arc")
        arc.addGeometry(Part.ArcOfCircle(Part.Circle(V(100, 100, 0), V(0, 0, 1), 100), 1.5 * math.pi, 2 * math.pi))
        self.doc.recompute()
        self.refusal(arc, "arcs are not supported")
        tee = self.sketch([((0, 0, 0), (100, 0, 0)), ((100, 0, 0), (200, 0, 0)), ((100, 0, 0), (100, 100, 0))], "Tee")
        self.refusal(tee, "the sketch branches")
        box = self.sketch([((0, 0, 0), (100, 0, 0)), ((100, 0, 0), (100, 50, 0)), ((100, 50, 0), (0, 50, 0)), ((0, 50, 0), (0, 0, 0))], "Rect")
        self.refusal(box, "the path is closed")
        two = self.sketch([((0, 0, 0), (100, 0, 0)), ((0, 50, 0), (100, 50, 0))], "Two")
        self.refusal(two, "the sketch has several separate paths")
        empty = self.sketch([], "Empty")
        self.refusal(empty, "the path has no edges")
        cons = self.sketch([((0, 0, 0), (100, 0, 0))], "Cons")
        cons.toggleConstruction(0)
        self.doc.recompute()
        self.refusal(cons, "the path has no edges")
        solid = self.doc.addObject("Part::Box", "Box")
        self.refusal(solid, "not a sketch or Draft wire")
        closed = self.wire([(0, 0, 0), (100, 0, 0), (100, 100, 0)], closed=True)
        self.refusal(closed, "the path is closed")

    def test_refusal_text_starts_with_the_label(self):
        solid = self.doc.addObject("Part::Box", "Box")
        solid.Label = "My box"
        with self.assertRaises(RoutingError) as cm:
            path_from_object(solid)
        self.assertTrue(str(cm.exception).startswith("My box: "))


class TestContainers(_DocCase):
    def test_root(self):
        sk = self.sketch([((0, 0, 0), (100, 0, 0))])
        self.assertIsNone(target_container(sk))
        pts = [V(1, 2, 3), V(4, 5, 6)]
        out = to_container_frame(pts, None)
        self.assertTrue(_close(out, pts, 0))
        self.assertIsNot(out[0], pts[0])

    def test_part_and_body(self):
        part = self.doc.addObject("App::Part", "Part")
        part.Placement = FreeCAD.Placement(V(5, 6, 7), FreeCAD.Rotation(V(1, 0, 0), 40))
        direct = self.doc.addObject("Sketcher::SketchObject", "Direct")
        part.addObject(direct)
        self.assertIs(target_container(direct), part)
        body = self.doc.addObject("PartDesign::Body", "Body")
        root_sketch = body.newObject("Sketcher::SketchObject", "RootSketch")
        self.assertIsNone(target_container(root_sketch))
        inverse = to_container_frame([part.Placement.multVec(V(1, 1, 1))], part)
        self.assertTrue(inverse[0].isEqual(V(1, 1, 1), 1e-9))


class TestHeadless(_DocCase):
    def test_gui_modules_are_not_imported(self):
        doc = self.doc
        makeRoute([V(0, 0, 0), V(100, 0, 0), V(100, 100, 0)], "DN50 Sch 40", "LR", doc=doc)
        makeFitting("tee", "DN50 Sch 40", doc=doc)
        fit_route(CORNER, "DN50 Sch 40", doc=doc)
        for name in ("RoutingViewProviders", "RoutingPanels", "RoutingCommands"):
            self.assertNotIn(name, sys.modules)
