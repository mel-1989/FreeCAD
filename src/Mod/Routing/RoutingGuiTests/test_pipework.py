# SPDX-License-Identifier: LGPL-2.1-or-later
"""Pipe fitting, Clash check and Pipe list panels (cad-fork G17 slice 5c-2b; needs FreeCADGui)."""

import csv
import os
import tempfile
import unittest

import FreeCAD
import FreeCADGui as Gui
from PySide import QtCore, QtWidgets

import Routing
import RoutingPanels as P
from RoutingGuiTests import fixture as F
from RoutingGuiTests.test_panels import Base

V = FreeCAD.Vector


def named(panel, name):
    return panel.form.findChild(QtCore.QObject, name)


def run_pieces(doc, points=None):
    return Routing.fit_route(points or F.CORNER, "DN50 Sch 40", doc=doc)["pieces"]


def ports_of(obj):
    return {p["name"]: p for p in Routing.object_ports(obj)}


class TestFittingPanel(Base):
    def test_free_defaults_and_frozen_names(self):
        panel = self.open(P.FittingPanel)
        self.assertEqual(panel.form.windowTitle(), "Pipe fitting")
        for name in ("Panel", "Status", "Kind", "Size", "Size2", "TargetPort", "OwnPort", "Roll", "X", "Y", "Z", "RotZ", "Target"):
            self.assertIsNotNone(named(panel, "Routing_Fitting" + name) or (panel.form if name == "Panel" else None), name)
        self.assertEqual(panel.target_label.text(), "Target: none, free placement")
        self.assertEqual([panel.kind_box.itemText(i) for i in range(5)],
                         ["90\u00b0 elbow", "45\u00b0 elbow", "Tee", "Reducer", "Weld-neck flange"])
        self.assertEqual(panel.kind(), "elbow90")
        self.assertEqual(panel.size(), "DN50 Sch 40")
        self.assertFalse(panel.size2_box.isEnabled())
        self.assertTrue(panel.target_port_box.isHidden() and panel.roll_spin.isHidden())
        self.assertFalse(panel.x_spin.isHidden())
        self.assertEqual(panel.status.text(), Routing.fitting_spec("elbow90", "DN50 Sch 40")["description"])

    def test_free_ok_equals_make_fitting_for_every_kind_in_one_undo_step(self):
        cases = (("elbow90", "DN15 Sch 80", None), ("elbow45", "DN50 Sch 40", None), ("tee", "DN15 Sch 80", None),
                 ("reducer", "DN50 Sch 40", "DN25 Sch 40"), ("flange", "DN50 Sch 40", None))
        for kind, size, size2 in cases:
            with self.subTest(kind=kind, size=size):
                panel = self.open(P.FittingPanel)
                panel.kind_box.setCurrentIndex(panel.kind_box.findData(kind))
                panel.size_box.setCurrentIndex(panel.size_box.findData(size))
                if size2:
                    panel.size2_box.setCurrentIndex(panel.size2_box.findData(size2))
                panel.x_spin.setProperty("rawValue", 10.0)
                panel.y_spin.setProperty("rawValue", 20.0)
                panel.z_spin.setProperty("rawValue", 30.0)
                panel.rot_spin.setProperty("rawValue", 30.0)
                u0, n0 = self.doc.UndoCount, len(self.doc.Objects)
                self.assertTrue(panel.accept(), panel.status.text())
                self.assertEqual((self.doc.UndoCount, len(self.doc.Objects)), (u0 + 1, n0 + 1))
                self.assertEqual(self.doc.UndoNames[0], "Pipe fitting")
                made = panel.feature
                direct = Routing.makeFitting(kind, size, size2, FreeCAD.Placement(V(10, 20, 30), FreeCAD.Rotation(V(0, 0, 1), 30)),
                                             doc=self.doc, name="Direct")
                self.assertSame(made, direct)
                self.assertTrue(made.Placement.Base.isEqual(V(10, 20, 30), 1e-9))
                self.doc.removeObject(direct.Name)

    def test_reducer_second_sizes_and_the_refusal_without_one(self):
        panel = self.open(P.FittingPanel)
        panel.kind_box.setCurrentIndex(panel.kind_box.findData("reducer"))
        self.assertTrue(panel.size2_box.isEnabled())
        self.assertEqual([panel.size2_box.itemData(i) for i in range(panel.size2_box.count())],
                         ["DN40 Sch 40", "DN32 Sch 40", "DN25 Sch 40", "DN20 Sch 40"])
        panel.size_box.setCurrentIndex(panel.size_box.findData("DN15 Sch 80"))
        self.assertEqual(panel.size2_box.count(), 0)
        self.assertTrue(panel.refused)
        with self.assertRaises(Routing.RoutingError) as cm:
            Routing.fitting_spec("reducer", "DN15 Sch 80", None)
        self.assertEqual(panel.status.text(), str(cm.exception))
        before = F.snapshot(self.doc)
        self.assertFalse(panel.accept())
        self.assertEqual(F.snapshot(self.doc), before)
        panel.kind_box.setCurrentIndex(panel.kind_box.findData("tee"))
        self.assertIsNone(panel.size2())
        self.assertFalse(panel.refused, panel.status.text())

    def test_docked_at_each_tee_port_and_roll(self):
        tee = Routing.makeFitting("tee", "DN50 Sch 40", doc=self.doc, name="Tee")
        for port in ("branch", "run+"):
            for own_name in ("run-", "branch"):
                for roll in (0.0, 90.0):
                    with self.subTest(port=port, own=own_name, roll=roll):
                        panel = self.open(P.FittingPanel, tee)
                        self.assertEqual(panel.target_label.text(), "Target: Tee")
                        panel.kind_box.setCurrentIndex(panel.kind_box.findData("tee"))
                        panel.target_port_box.setCurrentIndex(panel.target_port_box.findData(port))
                        panel.own_port_box.setCurrentIndex(panel.own_port_box.findData(own_name))
                        panel.roll_spin.setProperty("rawValue", roll)
                        tp = ports_of(tee)[port]
                        want = Routing.mate_placement("tee", "DN50 Sch 40", None, own_name, tp["position"], tp["axis"], roll)
                        u0 = self.doc.UndoCount
                        self.assertTrue(panel.accept(), panel.status.text())
                        self.assertEqual(self.doc.UndoCount, u0 + 1)
                        made = panel.feature
                        direct = Routing.makeFitting("tee", "DN50 Sch 40", None, want, doc=self.doc, name="Direct")
                        self.assertSame(made, direct)
                        got = ports_of(made)[own_name]
                        self.assertLess((got["position"] - tp["position"]).Length, 1e-9)
                        self.assertLess((got["axis"] + tp["axis"]).Length, 1e-9)
                        self.doc.removeObject(direct.Name)
                        self.doc.commitTransaction()

    def test_the_undo_step_of_a_docked_fitting_is_named_pipe_fitting(self):
        tee = Routing.makeFitting("tee", "DN50 Sch 40", doc=self.doc, name="Tee")
        panel = self.open(P.FittingPanel, tee)
        self.assertTrue(panel.accept(), panel.status.text())
        self.assertEqual(self.doc.UndoNames[0], "Pipe fitting")
        self.assertEqual(self.doc.UndoCount, 1)

    def test_the_status_names_the_mating_port_and_the_size_follows_the_target(self):
        route = Routing.makeRoute([V(0, 0, 0), V(400, 0, 0), V(400, 400, 0)], "DN100 Sch 40", "LR", doc=self.doc)
        panel = self.open(P.FittingPanel, (route, "Face1"))
        self.assertEqual(panel.size(), "DN100 Sch 40")
        self.assertEqual([panel.target_port_box.itemData(i) for i in range(2)], ["start", "end"])
        tp = ports_of(route)["start"]
        want = Routing.mate_placement("elbow90", "DN100 Sch 40", None, "in", tp["position"], tp["axis"], 0.0)
        at = want.multVec(V(*Routing.fitting_spec("elbow90", "DN100 Sch 40")["ports"][0]["position"]))
        desc = Routing.fitting_spec("elbow90", "DN100 Sch 40")["description"]
        self.assertEqual(panel.status.text(), "%s; port in at %.3f, %.3f, %.3f" % (desc, at.x, at.y, at.z))
        panel.target_port_box.setCurrentIndex(panel.target_port_box.findData("end"))
        self.assertEqual(panel.size(), "DN100 Sch 40")

    def test_a_tube_target_defaults_to_dn50_and_builds_at_the_chosen_size(self):
        tube = Routing.makeRoute([V(0, 0, 0), V(300, 0, 0)], "25 x 2 mm", 40.0, doc=self.doc, name="Tube")
        panel = self.open(P.FittingPanel, tube)
        self.assertEqual(panel.size(), "DN50 Sch 40")
        panel.size_box.setCurrentIndex(panel.size_box.findData("DN25 Sch 40"))
        self.assertTrue(panel.accept(), panel.status.text())
        self.assertEqual(panel.feature.Spec, "DN25 Sch 40")

    def test_docked_in_a_part_goes_into_the_part(self):
        part = self.doc.addObject("App::Part", "Part")
        part.Placement = FreeCAD.Placement(V(100, 0, 0), FreeCAD.Rotation(V(0, 0, 1), 90))
        route = Routing.makeRoute([V(0, 0, 0), V(300, 0, 0)], "DN50 Sch 40", "LR", doc=self.doc, container=part)
        flange = Routing.makeFitting("flange", "DN50 Sch 40", placement=FreeCAD.Placement(), doc=self.doc, container=part)
        for target, port in ((route, "end"), (flange, "weld")):
            panel = self.open(P.FittingPanel, target)
            panel.target_port_box.setCurrentIndex(panel.target_port_box.findData(port))
            self.assertTrue(panel.accept(), panel.status.text())
            made = panel.feature
            self.assertIs(made.getParentGeoFeatureGroup(), part)
            tp = ports_of(target)[port]
            own = [p for p in Routing.fitting_ports(made)][0]
            self.assertLess((own["position"] - tp["position"]).Length, 1e-9)
            self.assertLess((own["axis"] + tp["axis"]).Length, 1e-9)

    def test_a_failing_ok_aborts_and_cancel_changes_nothing(self):
        panel = self.open(P.FittingPanel)
        Gui.Control.showDialog(panel)
        before = F.snapshot(self.doc)
        original = P.makeFitting

        def refuse(*args, **kwargs):
            self.doc.addObject("Part::Feature", "Stray")
            raise Routing.RoutingError("planted refusal")

        P.makeFitting = refuse
        try:
            self.assertFalse(panel.accept())
        finally:
            P.makeFitting = original
        self.assertEqual(F.snapshot(self.doc), before)
        self.assertEqual(panel.status.text(), "planted refusal")
        self.assertTrue(Gui.Control.activeDialog())
        self.assertTrue(panel.reject())
        self.assertEqual(F.snapshot(self.doc), before)


def crossing_scene(doc):
    run = run_pieces(doc)
    cross = Routing.makeRoute([V(250, -200, 0), V(250, 200, 0)], "DN50 Sch 40", "LR", doc=doc, name="Cross")
    return run, cross


class TestClashPanel(Base):
    def expected(self, feats, clearance=0.0):
        result = Routing.clash_check(feats, clearance)
        return result, Routing.size_mismatches(feats)

    def rows(self, panel):
        t = panel.table
        return [[t.item(r, c).text() for c in range(t.columnCount())] for r in range(t.rowCount())]

    def test_rows_equal_clash_check_then_size_mismatches(self):
        run, cross = crossing_scene(self.doc)
        tee = Routing.makeFitting("tee", "DN50 Sch 40", placement=FreeCAD.Placement(V(0, -400, 0), FreeCAD.Rotation()), doc=self.doc, name="Tee")
        tp = ports_of(tee)["branch"]
        big = Routing.makeRoute([tp["position"], tp["position"] + tp["axis"] * 300], "DN100 Sch 40", "LR", doc=self.doc, name="Big")
        self.doc.recompute()
        feats = [o for o in F.features(self.doc)]
        panel = self.open(P.ClashPanel)
        self.assertEqual(panel.scope_box.currentData(), "document")
        panel.check()
        result, mism = self.expected(feats)
        rows = self.rows(panel)
        self.assertEqual(len(rows), len(result["pairs"]) + len(mism))
        self.assertTrue(result["pairs"] and mism)
        for row, pair in zip(rows, result["pairs"]):
            self.assertEqual(row[0], pair["kind"])
            self.assertEqual((row[1], row[2]), (self.doc.getObject(pair["a"]).Label, self.doc.getObject(pair["b"]).Label))
            self.assertEqual(row[3], "not reported" if pair["volume_mm3"] is None else "%.3f" % pair["volume_mm3"])
            self.assertEqual(row[4], "%.6f" % pair["distance_mm"])
        for row, m in zip(rows[len(result["pairs"]):], mism):
            self.assertEqual(row[0], "mismatch")
            self.assertEqual(row[5], "outside diameters %.3f and %.3f mm" % (m["od_a"], m["od_b"]))
        count = lambda k: sum(1 for p in result["pairs"] if p["kind"] == k)  # noqa: E731
        self.assertEqual(
            panel.status.text(),
            "Clashes: %d, touching: %d, closer than 0.000 mm: %d, size mismatches: %d, errors: %d, pairs checked: %d of %d"
            % (count("clash"), count("touch"), count("close"), len(mism), count("error"), result["checked"], result["total"]),
        )
        key = panel.table.item(0, 0).data(QtCore.Qt.UserRole)
        self.assertEqual(tuple(key), (result["pairs"][0]["a"], result["pairs"][0]["b"]))
        self.assertIsInstance(key, tuple)

    def test_a_clean_run_has_no_rows_and_the_status_counts(self):
        run_pieces(self.doc)
        panel = self.open(P.ClashPanel)
        panel.check()
        self.assertEqual(self.rows(panel), [])
        self.assertIn("Clashes: 0, touching: 0, closer than 0.000 mm: 0, size mismatches: 0, errors: 0, pairs checked:", panel.status.text())

    def test_clearance_and_the_serpentine(self):
        pts = [(0, 0, 0), (500, 0, 0), (500, 200, 0), (0, 200, 0), (0, 400, 0), (500, 400, 0)]
        Routing.fit_route([V(*p) for p in pts], "DN50 Sch 40", doc=self.doc)
        panel = self.open(P.ClashPanel)
        panel.clearance_spin.setProperty("rawValue", 50.0)
        panel.check()
        result, mism = self.expected(F.features(self.doc), 50.0)
        self.assertEqual(len(self.rows(panel)), len(result["pairs"]) + len(mism))
        self.assertIn("closer than 50.000 mm: %d" % sum(1 for p in result["pairs"] if p["kind"] == "close"), panel.status.text())

    def test_scope_selected_uses_the_opening_selection_and_whole_document_all(self):
        run, cross = crossing_scene(self.doc)
        panel = self.open(P.ClashPanel, run[0], run[1], cross)
        self.assertEqual(panel.scope_box.currentData(), "selected")
        panel.check()
        sub, _m = self.expected([run[0], run[1], cross])
        self.assertEqual(len(self.rows(panel)), len(sub["pairs"]))
        F.select(run[2])
        panel.check()
        self.assertEqual(len(self.rows(panel)), len(sub["pairs"]))
        panel.scope_box.setCurrentIndex(panel.scope_box.findData("document"))
        panel.check()
        full, _m = self.expected(F.features(self.doc))
        self.assertEqual(len(self.rows(panel)), len(full["pairs"]))

    def test_fewer_than_two_selected_shows_the_refusal_and_an_empty_table(self):
        run, cross = crossing_scene(self.doc)
        panel = self.open(P.ClashPanel, cross)
        self.assertEqual(panel.scope_box.currentData(), "document")
        panel.scope_box.setCurrentIndex(panel.scope_box.findData("selected"))
        panel.check()
        with self.assertRaises(Routing.RoutingError) as cm:
            Routing.clash_check([cross])
        self.assertEqual(panel.status.text(), str(cm.exception))
        self.assertEqual(panel.table.rowCount(), 0)

    def test_a_row_click_selects_its_two_objects_and_close_restores_the_selection(self):
        run, cross = crossing_scene(self.doc)
        panel = self.open(P.ClashPanel, run[1])
        Gui.Control.showDialog(panel)
        panel.check()
        self.assertTrue(panel.table.rowCount())
        panel.table.selectRow(0)
        panel._row_clicked()
        pair = tuple(panel.table.item(0, 0).data(QtCore.Qt.UserRole))
        picked = sorted(s.ObjectName for s in Gui.Selection.getSelectionEx())
        self.assertEqual(picked, sorted(pair))
        self.assertTrue(panel.reject())
        self.assertTrue(panel.reject())
        self.assertEqual([s.ObjectName for s in Gui.Selection.getSelectionEx()], [run[1].Name])

    def test_checks_change_nothing_and_repeat_twenty_times(self):
        run, cross = crossing_scene(self.doc)
        props = lambda: [(o.Name, {p: str(getattr(o.ViewObject, p)) for p in o.ViewObject.PropertiesList}) for o in F.features(self.doc)]  # noqa: E731
        before, view = F.snapshot(self.doc), props()
        panel = self.open(P.ClashPanel)
        Gui.Control.showDialog(panel)
        for _ in range(20):
            panel.check()
        self.assertEqual(F.snapshot(self.doc), before)
        self.assertEqual(props(), view)
        panel.reject()
        self.assertEqual(F.snapshot(self.doc), before)
        self.assertEqual(props(), view)


class TestBomPanel(Base):
    def scene(self):
        route = Routing.makeRoute([V(0, 0, 0), V(300, 0, 0), V(300, 300, 0)], "DN50 Sch 40", "LR", doc=self.doc, name="Bent")
        run_pieces(self.doc, [V(0, 0, 100), V(500, 0, 100), V(500, 500, 100)])
        Routing.makeFitting("tee", "DN50 Sch 40", doc=self.doc, name="Tee1")
        Routing.makeFitting("tee", "DN50 Sch 40", placement=FreeCAD.Placement(V(0, 500, 0), FreeCAD.Rotation()), doc=self.doc, name="Tee2")
        return route

    def test_rows_equal_bom_rows_in_the_frozen_formats(self):
        self.scene()
        panel = self.open(P.BomPanel)
        self.assertEqual(panel.form.windowTitle(), "Pipe list")
        rows = Routing.bom_rows(self.doc)
        table = panel.table
        self.assertEqual([table.horizontalHeaderItem(c).text() for c in range(table.columnCount())],
                         ["Item", "Kind", "Description", "Size", "Length (mm)", "Total length (mm)", "Quantity", "Mass each (kg)", "Mass (kg)"])
        self.assertEqual(table.rowCount(), len(rows))
        for r, row in enumerate(rows):
            fmt = lambda v: "" if v is None else "%.3f" % v  # noqa: E731
            self.assertEqual(
                [table.item(r, c).text() for c in range(9)],
                ["%d" % row["item"], row["kind"], row["description"], row["size"], fmt(row["length_mm"]), fmt(row["total_length_mm"]),
                 "%d" % row["quantity"], fmt(row["mass_each_kg"]), fmt(row["mass_kg"])],
            )
        self.assertEqual(panel.status.text(), "%d rows, total mass %.3f kg" % (len(rows), sum(r["mass_kg"] for r in rows)))
        self.assertEqual(named(panel, "Routing_BomStatus"), panel.status)

    def test_a_stale_document_shows_the_error_and_no_rows(self):
        import Part

        route = self.scene()
        route.Shape = Part.makeBox(5, 5, 5)
        panel = self.open(P.BomPanel)
        with self.assertRaises(Routing.RoutingError) as cm:
            Routing.bom_rows(self.doc)
        self.assertEqual(panel.status.text(), str(cm.exception))
        self.assertEqual(panel.table.rowCount(), 0)
        self.doc.recompute()
        route.touch()
        self.doc.recompute()
        panel.refresh()
        self.assertEqual(panel.table.rowCount(), len(Routing.bom_rows(self.doc)))

    def test_save_csv_writes_bom_csv_byte_for_byte_and_changes_nothing(self):
        self.scene()
        panel = self.open(P.BomPanel)
        before = F.snapshot(self.doc)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "list.csv")
            self.assertTrue(panel.save_csv(path))
            with open(path, "rb") as fh:
                self.assertEqual(fh.read(), Routing.bom_csv(self.doc).encode("utf-8"))
            self.assertEqual(panel.status.text(), "Saved list.csv")
            with open(path, newline="", encoding="utf-8") as fh:
                self.assertEqual(next(csv.reader(fh)), Routing.KEYS)
            self.assertFalse(panel.save_csv(os.path.join(tmp, "missing", "x.csv")))
            self.assertFalse(panel.status.text().startswith("Saved"))
        self.assertEqual(F.snapshot(self.doc), before)


class TestCommandsOpenThePanels(Base):
    def test_each_command_opens_its_panel(self):
        run_pieces(self.doc)
        for name, cls in (("Routing_Fitting", P.FittingPanel), ("Routing_Clash", P.ClashPanel), ("Routing_Bom", P.BomPanel)):
            F.select()
            count = lambda: len([w for w in QtWidgets.QApplication.allWidgets() if w.objectName() == cls.PREFIX + "Panel"])  # noqa: E731
            n0 = count()
            Gui.runCommand(name)
            self.assertTrue(Gui.Control.activeDialog(), name)
            self.assertEqual(count(), n0 + 1, name)
            Gui.Control.closeDialog()

    def test_the_close_only_panels_take_a_standard_close_button_and_no_own_buttons(self):
        run_pieces(self.doc)
        for cls in (P.ClashPanel, P.BomPanel):
            panel = cls()
            self.assertEqual(panel.getStandardButtons(), QtWidgets.QDialogButtonBox.Close)
            texts = [b.text().replace("&", "").lower() for b in panel.form.findChildren(QtWidgets.QPushButton)]
            self.assertFalse({"ok", "cancel", "apply", "close"} & set(texts), texts)
