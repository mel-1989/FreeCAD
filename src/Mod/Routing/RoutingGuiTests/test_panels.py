# SPDX-License-Identifier: LGPL-2.1-or-later
"""Pipe route and Fitted run panels: status lines, OK and Cancel, refusals, containers (needs FreeCADGui)."""

import unittest

import FreeCAD
import FreeCADGui as Gui
from PySide import QtWidgets

import Routing
import RoutingPanels as P
from RoutingGuiTests import fixture as F

V = FreeCAD.Vector


def bbox(obj):
    b = obj.Shape.BoundBox
    return (b.XMin, b.YMin, b.ZMin, b.XMax, b.YMax, b.ZMax)


class Base(unittest.TestCase):
    def setUp(self):
        F.close_everything()
        Gui.activateWorkbench("RoutingWorkbench")
        self.doc = F.new_doc()

    def tearDown(self):
        F.close_everything()

    def open(self, cls, *picks):
        F.select(*picks)
        return cls()

    def assertSame(self, a, b):
        self.assertAlmostEqual(a.Shape.Volume / b.Shape.Volume, 1.0, delta=1e-9)
        for x, y in zip(bbox(a), bbox(b)):
            self.assertAlmostEqual(x, y, delta=1e-6)


class TestRoutePanel(Base):
    def test_defaults_and_status(self):
        sk = F.sketch(self.doc, F.PLANAR)
        panel = self.open(P.RoutePanel, sk)
        self.assertEqual(panel.form.windowTitle(), "Pipe route")
        self.assertEqual(panel.size_box.currentData(), "DN50 Sch 40")
        self.assertEqual(panel.bend_mode(), "LR")
        self.assertEqual(panel.source_label.text(), "Source: Path")
        self.assertEqual(panel.start_label.text(), "Start: 0.000, 0.000, 0.000")
        plan = Routing.plan_route(panel.points_in_container(), Routing.bend_radius(Routing.pipe_spec("DN50 Sch 40"), "LR"))
        self.assertEqual(panel.status.text(), "Cut length: %.3f mm, 2 bends" % plan["cut_length"])

    def test_ok_equals_make_route_in_one_undo_step(self):
        sk = F.sketch(self.doc, F.PLANAR)
        panel = self.open(P.RoutePanel, sk)
        panel.bend_box.setCurrentIndex(panel.bend_box.findData("3R"))
        pts = panel.points_in_container()
        n0, u0 = len(self.doc.Objects), self.doc.UndoCount
        self.assertTrue(panel.accept(), panel.status.text())
        self.assertEqual(len(self.doc.Objects), n0 + 1)
        self.assertEqual(self.doc.UndoCount, u0 + 1)
        made = F.features(self.doc)[0]
        direct = Routing.makeRoute(pts, "DN50 Sch 40", "3R", doc=self.doc, name="Direct")
        self.assertSame(made, direct)
        self.doc.removeObject(direct.Name)
        self.doc.undo()
        self.assertEqual(len(self.doc.Objects), n0)

    def test_the_undo_step_is_named_pipe_route(self):
        sk = F.sketch(self.doc, F.PLANAR)
        panel = self.open(P.RoutePanel, sk)
        self.assertTrue(panel.accept())
        self.assertEqual(self.doc.UndoNames[0], "Pipe route")

    def test_reverse_flips_the_start_and_the_points(self):
        sk = F.sketch(self.doc, F.PLANAR)
        panel = self.open(P.RoutePanel, sk)
        first = panel.points_global()
        panel.reverse_box.setChecked(True)
        self.assertEqual(panel.points_global(), list(reversed(first)))
        last = first[-1]
        self.assertEqual(panel.start_label.text(), "Start: %.3f, %.3f, %.3f" % (last.x, last.y, last.z))

    def test_tube_inputs_and_custom_radius(self):
        sk = F.sketch(self.doc, F.PLANAR)
        panel = self.open(P.RoutePanel, sk)
        panel.kind_box.setCurrentIndex(panel.kind_box.findData("tube"))
        self.assertEqual(panel.bend_mode(), "multiple")
        self.assertEqual(panel.multiple_spin.value(), 2.5)
        spec = Routing.tube_spec(25.0, 2.0)
        plan = Routing.plan_route(panel.points_in_container(), Routing.bend_radius(spec, "2.5D"))
        self.assertEqual(panel.status.text(), "Cut length: %.3f mm, 2 bends" % plan["cut_length"])
        panel.bend_box.setCurrentIndex(panel.bend_box.findData("custom"))
        panel.custom_spin.setProperty("rawValue", 80.0)
        plan = Routing.plan_route(panel.points_in_container(), 80.0)
        self.assertEqual(panel.status.text(), "Cut length: %.3f mm, 2 bends" % plan["cut_length"])
        self.assertTrue(panel.accept(), panel.status.text())
        made = F.features(self.doc)[0]
        direct = Routing.makeRoute(panel.points_in_container(), spec, 80.0, doc=self.doc, name="Direct")
        self.assertSame(made, direct)

    def test_a_refused_path_shows_the_text_and_ok_changes_nothing(self):
        bad = F.sketch(self.doc, F.CORNER[:2], "Arcs", arc=True)
        panel = self.open(P.RoutePanel, bad)
        self.assertEqual(panel.status.text(), "Arcs: arcs are not supported")
        before = F.snapshot(self.doc)
        Gui.Control.showDialog(panel)
        self.assertFalse(panel.accept())
        self.assertEqual(F.snapshot(self.doc), before)
        self.assertTrue(Gui.Control.activeDialog())
        self.assertEqual(panel.status.text(), "Arcs: arcs are not supported")

    def test_a_refusal_inside_ok_aborts_and_keeps_the_panel_open(self):
        sk = F.sketch(self.doc, F.PLANAR)
        panel = self.open(P.RoutePanel, sk)
        Gui.Control.showDialog(panel)
        before = F.snapshot(self.doc)
        original = P.makeRoute

        def refuse(*args, **kwargs):
            self.doc.addObject("Part::Feature", "Stray")
            raise Routing.RoutingError("planted refusal")

        P.makeRoute = refuse
        try:
            self.assertFalse(panel.accept())
        finally:
            P.makeRoute = original
        self.assertEqual(F.snapshot(self.doc), before)
        self.assertEqual(panel.status.text(), "planted refusal")
        self.assertTrue(Gui.Control.activeDialog())

    def test_a_hairpin_and_a_short_straight_are_refused_in_the_status(self):
        hairpin = F.sketch(self.doc, [(0, 0, 0), (500, 0, 0), (0, 1, 0)], "Hairpin")
        short = F.sketch(self.doc, [(0, 0, 0), (300, 0, 0), (300, 50, 0), (600, 50, 0)], "Short")
        for obj in (hairpin, short):
            panel = self.open(P.RoutePanel, obj)
            self.assertTrue(panel.refused, obj.Label)
            self.assertTrue(panel.status.text(), obj.Label)
            self.assertFalse(panel.status.text().startswith("Cut length"), panel.status.text())

    def test_cancel_adds_nothing(self):
        sk = F.sketch(self.doc, F.PLANAR)
        panel = self.open(P.RoutePanel, sk)
        before = F.snapshot(self.doc)
        self.assertTrue(panel.reject())
        self.assertEqual(F.snapshot(self.doc), before)

    def test_picked_vertices_in_pick_order_across_objects(self):
        a, b = F.box(self.doc, "A", (0, 0, 0)), F.box(self.doc, "B", (200, 0, 0))
        panel = self.open(P.RoutePanel, (a, "Vertex1"), (b, "Vertex1"), (a, "Vertex8"))
        self.assertEqual(panel.source_label.text(), "Source: 3 picked points")
        pts = panel.points_global()
        self.assertEqual([p.isEqual(q, 1e-9) for p, q in zip(pts, [a.Shape.Vertexes[0].Point, b.Shape.Vertexes[0].Point, a.Shape.Vertexes[7].Point])], [True] * 3)

    def test_a_sketch_in_a_body_in_a_part_lands_in_the_part(self):
        part, body, sk = F.part_with_body_sketch(self.doc, F.PLANAR)
        panel = self.open(P.RoutePanel, sk)
        self.assertTrue(panel.accept(), panel.status.text())
        made = F.features(self.doc)[0]
        self.assertIs(made.getParentGeoFeatureGroup(), part)
        glob = panel.points_global()
        for local, g in zip(made.Points, glob):
            self.assertTrue(part.Placement.multVec(local).isEqual(g, 1e-6))


class TestRunPanel(Base):
    def test_status_and_ok_equal_fit_route(self):
        sk = F.sketch(self.doc, F.PLANAR)
        panel = self.open(P.RunPanel, sk)
        self.assertEqual(panel.form.windowTitle(), "Fitted run")
        plan = Routing.plan_run(panel.points_in_container(), "DN50 Sch 40")
        self.assertEqual(
            panel.status.text(),
            "Cuts: %s mm; turns: 90, 90 degrees; end offset: %.3f mm" % (", ".join("%.3f" % c for c in plan["cuts_mm"]), plan["end_offset_mm"]),
        )
        n0, u0 = len(self.doc.Objects), self.doc.UndoCount
        self.assertTrue(panel.accept(), panel.status.text())
        self.assertEqual(self.doc.UndoCount, u0 + 1)
        self.assertEqual(self.doc.UndoNames[0], "Fitted run")
        made = F.features(self.doc)
        self.assertEqual(len(made), 5)
        self.assertEqual(len(self.doc.Objects), n0 + 5)
        direct = Routing.fit_route(panel.points_in_container(), "DN50 Sch 40", doc=self.doc, name="Direct")["pieces"]
        self.assertEqual([type(o.Proxy).__name__ for o in made], [type(o.Proxy).__name__ for o in direct])
        for a, b in zip(made, direct):
            self.assertSame(a, b)

    def test_a_30_degree_turn_is_refused_with_fit_routes_text(self):
        sk = F.sketch(self.doc, F.RUN_30)
        panel = self.open(P.RunPanel, sk)
        with self.assertRaises(Routing.RoutingError) as cm:
            Routing.fit_route(panel.points_in_container(), "DN50 Sch 40", doc=self.doc)
        self.assertEqual(panel.status.text(), str(cm.exception))
        before = F.snapshot(self.doc)
        self.assertFalse(panel.accept())
        self.assertEqual(F.snapshot(self.doc), before)

    def test_the_tolerance_box_stops_at_one_degree(self):
        sk = F.sketch(self.doc, F.PLANAR)
        panel = self.open(P.RunPanel, sk)
        self.assertEqual(panel.tolerance_spin.property("maximum"), 1.0)
        panel.tolerance_spin.setProperty("rawValue", 1.5)
        self.assertEqual(self._value(panel), 1.0)
        self.assertFalse(panel.refused, panel.status.text())

    @staticmethod
    def _value(panel):
        return float(panel.tolerance_spin.property("rawValue"))

    def test_run_in_a_part_and_cancel(self):
        part, body, sk = F.part_with_body_sketch(self.doc, F.PLANAR)
        panel = self.open(P.RunPanel, sk)
        before = F.snapshot(self.doc)
        self.assertTrue(panel.reject())
        self.assertEqual(F.snapshot(self.doc), before)
        self.assertTrue(panel.accept(), panel.status.text())
        for obj in F.features(self.doc):
            self.assertIs(obj.getParentGeoFeatureGroup(), part)


class TestCommandsAndViews(Base):
    def test_the_commands_open_their_panels(self):
        sk = F.sketch(self.doc, F.PLANAR)
        for name, cls in (("Routing_Route", P.RoutePanel), ("Routing_Run", P.RunPanel)):
            F.select(sk)
            Gui.runCommand(name)
            self.assertTrue(Gui.Control.activeDialog(), name)
            titles = [w.windowTitle() for w in QtWidgets.QApplication.allWidgets() if w.objectName() == cls.PREFIX + "Panel"]
            self.assertEqual(titles, [cls.TITLE], name)
            Gui.Control.closeDialog()

    def test_fresh_features_have_a_view_provider_proxy(self):
        route = Routing.makeRoute([V(0, 0, 0), V(300, 0, 0), V(300, 300, 0)], "DN50 Sch 40", "LR", doc=self.doc)
        tee = Routing.makeFitting("tee", "DN50 Sch 40", doc=self.doc)
        run = Routing.fit_route(F.CORNER, "DN50 Sch 40", doc=self.doc)["pieces"]
        for obj in [route, tee] + run:
            self.assertIn(type(obj.ViewObject.Proxy).__name__, ("VPRoute", "VPFitting"))
            self.assertTrue(obj.ViewObject.Proxy.getIcon().endswith(".svg"))

    def test_the_commands_module_does_not_load_the_panels_by_itself(self):
        import RoutingCommands

        with open(RoutingCommands.__file__) as fh:
            text = fh.read()
        self.assertNotIn("import RoutingPanels as", text)
        self.assertNotIn("\nimport RoutingPanels", text)

    def test_no_module_level_name_holds_a_qt_object(self):
        from PySide import QtCore

        import RoutingCommands
        import RoutingSelection
        import RoutingViewProviders

        for mod in (P, RoutingCommands, RoutingSelection, RoutingViewProviders):
            for name, value in vars(mod).items():
                self.assertFalse(isinstance(value, QtCore.QObject), "%s.%s" % (mod.__name__, name))


U_RUN = [(0, 0, 0), (500, 0, 0), (500, 152.401, 0), (0, 152.401, 0)]
CROSSING = [(0, 0, 0), (500, 0, 0), (500, 500, 0), (250, 500, 0), (250, -100, 0)]
WARNING = "Warning: two legs of the path come closer than the outside diameter"


class TestLows(Base):
    def test_a_self_crossing_path_warns_and_ok_still_builds(self):
        sk = F.sketch(self.doc, CROSSING)
        panel = self.open(P.RoutePanel, sk)
        self.assertEqual(panel.warning.text(), WARNING)
        self.assertEqual(panel.warning.objectName(), "Routing_RouteWarning")
        self.assertTrue(panel.accept(), panel.status.text())
        self.assertEqual(len(F.features(self.doc)), 1)

    def test_a_u_run_with_a_thin_middle_straight_does_not_warn(self):
        sk = F.sketch(self.doc, U_RUN)
        panel = self.open(P.RunPanel, sk)
        self.assertEqual(panel.warning.objectName(), "Routing_RunWarning")
        self.assertEqual(panel.warning.text(), "")
        self.assertFalse(panel.refused, panel.status.text())

    def test_adjacent_legs_never_warn(self):
        sk = F.sketch(self.doc, F.PLANAR)
        self.assertEqual(self.open(P.RoutePanel, sk).warning.text(), "")

    def test_a_tight_u_warns(self):
        sk = F.sketch(self.doc, [(0, 0, 0), (500, 0, 0), (500, 40, 0), (0, 40, 0)])
        self.assertEqual(self.open(P.RoutePanel, sk).warning.text(), WARNING)

    def test_a_very_short_sketch_line_is_refused_with_the_frozen_text(self):
        sk = F.sketch(self.doc, [(0, 0, 0), (500, 0, 0), (500, 1e-7, 0)])
        panel = self.open(P.RoutePanel, sk)
        self.assertEqual(panel.status.text(), "Path: the path has an edge shorter than 0.000001 mm")
        self.assertTrue(panel.refused)

    def test_deleting_the_source_refuses_ok_and_adds_nothing(self):
        sk = F.sketch(self.doc, F.PLANAR)
        panel = self.open(P.RunPanel, sk)
        Gui.Control.showDialog(panel)
        self.doc.removeObject(sk.Name)
        before = F.snapshot(self.doc)
        self.assertFalse(panel.accept())
        self.assertEqual(panel.status.text(), "the source was deleted")
        self.assertEqual(F.snapshot(self.doc), before)

    def test_deleting_picked_objects_is_also_noticed(self):
        a, b = F.box(self.doc, "A", (0, 0, 0)), F.box(self.doc, "B", (200, 0, 0))
        panel = self.open(P.RoutePanel, (a, "Vertex1"), (b, "Vertex1"))
        self.doc.removeObject(b.Name)
        self.assertFalse(panel.accept())
        self.assertEqual(panel.status.text(), "the source was deleted")

    def test_editing_the_source_moves_the_status(self):
        sk = F.sketch(self.doc, F.PLANAR)
        panel = self.open(P.RoutePanel, sk)
        first = panel.status.text()
        sk.delGeometry(2)
        self.doc.recompute()
        panel.refresh()
        self.assertNotEqual(panel.status.text(), first)
        self.assertEqual(panel.start_label.text(), "Start: 0.000, 0.000, 0.000")
