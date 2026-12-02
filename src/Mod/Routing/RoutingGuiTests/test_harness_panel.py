# SPDX-License-Identifier: LGPL-2.1-or-later
"""The Wire harness command and panel, new and edit mode (cad-fork G17 slice 6c-2; needs FreeCADGui)."""

import copy
import json

import FreeCAD
import FreeCADGui as Gui
from PySide import QtCore, QtWidgets

import Harness
import Routing
import RoutingPanels as P
from RoutingGuiTests import fixture as F
from RoutingGuiTests.test_panels import Base
from RoutingTests.testHarness import t6, y8

V = FreeCAD.Vector

PATH_REFUSAL = "Branch ends on the middle of Main; split that path where they meet"


def named(panel, name):
    return panel.form.findChildren(QtCore.QObject, name)[0] if panel.form.findChildren(QtCore.QObject, name) else None


def six_paths(model):
    pos = {n["name"]: n["point"] for n in model["nodes"]}
    return [("Seg%d" % (i + 1), [pos[s["a"]]] + list(s["via"]) + [pos[s["b"]]]) for i, s in enumerate(model["segments"])]


def draft_t6(doc):
    objs = []
    for label, pts in six_paths(t6()):
        w = F.draft_wire(doc, pts)
        w.Label = label
        objs.append(w)
    return objs


def planar_y8():
    m = y8()
    for n in m["nodes"]:
        n["point"][2] = 0
    for s in m["segments"]:
        for v in s["via"]:
            v[2] = 0
    return m


def expected_names(skeleton, base):
    """``base`` (with its own node names) with the node names of ``skeleton`` (found by position)."""
    pos = {n["name"]: n["point"] for n in base["nodes"]}

    def name(p):
        for n in skeleton["nodes"]:
            if max(abs(a - b) for a, b in zip(n["point"], p)) < 1e-6:
                return n["name"]

    return {k: name(v) for k, v in pos.items()}


def fill_wires(panel, base, mapping, size_for=None):
    """Type the wires of ``base`` into the table: sizes from the table where the model names one, else Custom."""
    for w in base["wires"]:
        panel.add_wire()
        r = panel.table.rowCount() - 1
        panel.table.item(r, 0).setText(w["name"])
        panel.table.cellWidget(r, 1).setCurrentIndex(panel.table.cellWidget(r, 1).findData(mapping[w["from"]]))
        panel.table.cellWidget(r, 2).setCurrentIndex(panel.table.cellWidget(r, 2).findData(mapping[w["to"]]))
        box = panel.table.cellWidget(r, 3)
        key = "%g mm2" % [a for a, od in Routing.WIRE_OD_THIN.items() if abs(od - w["od"]) < 1e-12][0] if size_for is None else size_for(w)
        if key:
            box.setCurrentIndex(box.findData(key))
        else:
            box.setCurrentIndex(box.findData("custom"))
            panel.table.item(r, 4).setText(repr(w["od"]))


def model_of(obj):
    return json.loads(obj.Model)


class TestNewPanel(Base):
    def new(self, *objs):
        F.select(*objs)
        return P.HarnessPanel()

    def test_names_title_defaults_and_widgets(self):
        objs = draft_t6(self.doc)
        panel = self.new(*objs)
        self.assertEqual(panel.form.windowTitle(), "Wire harness")
        for name in ("Status", "Source", "Nodes", "Tol", "K", "Bend", "Allowance", "Wires", "AddWire", "RemoveWire"):
            self.assertIsNotNone(named(panel, "Routing_Harness" + name), name)
        self.assertEqual(panel.form.objectName(), "Routing_HarnessPanel")
        self.assertIsInstance(named(panel, "Routing_HarnessWires"), QtWidgets.QTableWidget)
        self.assertEqual(panel.source_label.text(), "Paths: 9 selected")
        self.assertEqual(panel.nodes_label.text(), "C1, C2, C3, C4, C5, C6, C7 ; B1, B2, B3")
        self.assertEqual(panel._value(panel.tol_spin), 0.05)
        self.assertEqual((panel.k_spin.value(), panel.bend_spin.value(), panel._value(panel.allowance_spin)), (1.25, 10.0, 0.0))
        self.assertEqual(panel.status.text(), "Add at least one wire")
        headers = [panel.table.horizontalHeaderItem(i).text() for i in range(5)]
        self.assertEqual(headers, ["Wire", "From", "To", "Size", "OD (mm)"])
        panel.add_wire()
        self.assertEqual(panel.table.item(0, 0).text(), "W1")
        self.assertEqual([panel.table.cellWidget(0, c).currentData() for c in (1, 2)], ["C1", "C2"])
        size = panel.table.cellWidget(0, 3)
        self.assertEqual([size.itemData(i) for i in range(size.count())], Harness.wire_sizes() + ["custom"])
        self.assertEqual(size.currentData(), "0.5 mm2")
        self.assertEqual(float(panel.table.item(0, 4).text()), 1.6)
        self.assertFalse(panel.table.item(0, 4).flags() & QtCore.Qt.ItemIsEditable)

    def test_t6_from_nine_draft_wires_with_thirty_typed_wires(self):
        objs = draft_t6(self.doc)
        base = t6()
        panel = self.new(*objs)
        sk = Routing.harness_from_paths(objs)
        mapping = expected_names(sk, base)
        # sizes from the table where the wire's od is a table value, else Custom
        thin = {v: k for k, v in ((("%g mm2" % a), od) for a, od in Routing.WIRE_OD_THIN.items())}
        panel_wires = base["wires"]
        fill_wires(panel, base, mapping, size_for=lambda w: (thin.get(w["od"]) if w["od"] in (1.4, 1.6, 1.9, 2.1) else ""))
        self.assertEqual(panel.table.rowCount(), 30)
        oracle = copy.deepcopy(sk)
        oracle["wires"] = [
            {"name": w["name"], "from": mapping[w["from"]], "to": mapping[w["to"]], "od": w["od"],
             "size": thin.get(w["od"], "") if w["od"] in (1.4, 1.6, 1.9, 2.1) else ""}
            for w in panel_wires
        ]
        plan = Routing.plan_harness(oracle)
        want = "%d segments, %d connectors, %d breakouts, %d wires; longest wire %.1f mm; largest bundle %.2f mm" % (
            9, 7, 3, 30, max(w["length"] for w in plan["wires"]), max(s["bundle_od"] for s in plan["segments"]))
        self.assertEqual(panel.status.text(), want)
        n0, u0 = len(self.doc.Objects), self.doc.UndoCount
        self.assertTrue(panel.accept(), panel.status.text())
        self.assertEqual(len(self.doc.Objects), n0 + 1)
        self.assertEqual((self.doc.UndoCount, self.doc.UndoNames[0]), (u0 + 1, "Wire harness"))
        h = panel.made
        got, ref = model_of(h), Routing.check_harness(oracle)
        ref = json.loads(json.dumps(ref))
        for key in ("nodes", "segments"):
            for a, b in zip(got[key], ref[key]):
                self.assertEqual({k: v for k, v in a.items() if k not in ("point", "via")}, {k: v for k, v in b.items() if k not in ("point", "via")})
        for a, b in zip(got["wires"], ref["wires"]):
            self.assertEqual((a["name"], a["from"], a["to"], a["size"]), (b["name"], b["from"], b["to"], b["size"]))
            self.assertAlmostEqual(a["od"], b["od"], delta=1e-12)
            self.assertEqual(sorted(a), ["from", "name", "od", "size", "to"])
        for k in ("k", "bend_multiple", "allowance", "min_straight"):
            self.assertEqual(got[k], ref[k])
        self.assertEqual(json.loads(h.Report), json.loads(json.dumps(plan)))
        self.assertTrue(h.isValid())
        self.doc.undo()
        self.assertEqual(len(self.doc.Objects), n0)

    def test_y8_from_sketches_in_a_turned_part(self):
        part = self.doc.addObject("App::Part", "Part")
        part.Placement = FreeCAD.Placement(V(100, 20, 0), FreeCAD.Rotation(V(0, 0, 1), 90))
        base = planar_y8()
        pos = {n["name"]: n["point"] for n in base["nodes"]}
        objs = []
        for s in base["segments"]:
            sk = F.sketch(self.doc, [pos[s["a"]]] + s["via"] + [pos[s["b"]]], s["name"], parent=part)
            objs.append(sk)
        panel = self.new(*objs)
        self.assertEqual(panel.source_label.text(), "Paths: 3 selected")
        mapping = expected_names(Routing.harness_from_paths(objs), base)
        fill_wires(panel, base, mapping, size_for=lambda w: "0.5 mm2")
        self.assertTrue(panel.accept(), panel.status.text())
        h = panel.made
        self.assertEqual(h.getParentGeoFeatureGroup().Name, part.Name)
        got = model_of(h)
        for n, ref in zip(got["nodes"], ("J1", "B", "J2", "J3")):
            for c, e in zip(n["point"], pos[ref]):
                self.assertAlmostEqual(c, e, delta=1e-6)

    def test_two_harnesses_with_default_names_in_one_document(self):
        objs = draft_t6(self.doc)
        base = t6()
        sk = Routing.harness_from_paths(objs)
        mapping = expected_names(sk, base)
        made = []
        for size in ("0.5 mm2", "1 mm2"):
            panel = self.new(*objs)
            fill_wires(panel, base, mapping, size_for=lambda w, size=size: size)
            self.assertTrue(panel.accept(), panel.status.text())
            made.append((panel.made, size))
        (a, sa), (b, sb) = made
        self.assertNotEqual(a.Name, b.Name)
        self.assertEqual({w["size"] for w in model_of(a)["wires"]}, {sa})
        self.assertEqual({w["size"] for w in model_of(b)["wires"]}, {sb})
        self.assertEqual(self.doc.UndoNames[0], "Wire harness")
        a_name, b_name = a.Name, b.Name
        self.doc.undo()
        self.assertIsNone(self.doc.getObject(b_name))
        self.assertEqual({w["size"] for w in model_of(self.doc.getObject(a_name))["wires"]}, {sa})

    def test_every_refusal_changes_nothing_and_keeps_the_panel_open(self):
        main = F.draft_wire(self.doc, [(0, 0, 0), (100, 0, 0), (200, 0, 0)])
        main.Label = "Main"
        branch = F.draft_wire(self.doc, [(100, 0, 0), (100, 80, 0)])
        branch.Label = "Branch"
        other = F.draft_wire(self.doc, [(200, 0, 0), (300, 40, 0)])
        other.Label = "Other"
        closed = F.draft_wire(self.doc, [(0, 0, 0), (50, 0, 0), (50, 50, 0), (0, 0, 0)])
        closed.Label = "Loop"
        ring = F.draft_wire(self.doc, [(0, 0, 0), (50, 0, 0), (50, 50, 0), (0, 0.03, 0)])
        ring.Label = "Ring"
        arcs = F.sketch(self.doc, F.CORNER[:2], "Arcs", arc=True)
        box = F.box(self.doc, "Box", (0, 0, 0))
        pair = F.draft_wire(self.doc, [(500, 0, 0), (600, 0, 0)])
        before = F.snapshot(self.doc)
        cases = [
            ((main, branch), PATH_REFUSAL, None),
            ((closed,), "Loop: the path is closed", None),
            ((ring,), "Ring starts and ends at the same node", None),
            ((arcs,), "Arcs: arcs are not supported", None),
        ]
        for objs, text, _ in cases:
            panel = self.new(*objs)
            self.assertEqual(panel.status.text(), text)
            panel.add_wire()
            self.assertEqual(panel.status.text(), text, "a path refusal wins over the table")
            Gui.Control.showDialog(panel)
            self.assertFalse(panel.accept())
            self.assertEqual(panel.status.text(), text)
            self.assertTrue(Gui.Control.activeDialog())
            self.assertEqual(F.snapshot(self.doc), before)
            Gui.Control.closeDialog()
        # tolerance out of range
        panel = self.new(pair)
        panel.tol_spin.setProperty("rawValue", 0.0)
        with self.assertRaises(Routing.RoutingError) as cm:
            Routing.harness_from_paths([pair], 0.0)
        self.assertEqual(panel.status.text(), str(cm.exception))
        panel.tol_spin.setProperty("rawValue", 1.5)
        with self.assertRaises(Routing.RoutingError) as cm:
            Routing.harness_from_paths([pair], 1.5)
        self.assertEqual(panel.status.text(), str(cm.exception))
        self.assertEqual(F.snapshot(self.doc), before)
        # the table's refusals, on a valid pair of paths
        a = F.draft_wire(self.doc, [(0, 300, 0), (50, 300, 0)])
        b = F.draft_wire(self.doc, [(50, 300, 0), (100, 340, 0)])
        c = F.draft_wire(self.doc, [(50, 300, 0), (100, 260, 0)])
        for o, label in ((a, "Pa"), (b, "Pb"), (c, "Pc")):
            o.Label = label
        before = F.snapshot(self.doc)
        panel = self.new(a, b, c)
        self.assertEqual(panel.status.text(), "Add at least one wire")
        self.assertEqual(panel.nodes_label.text(), "C1, C2, C3 ; B1")
        Gui.Control.showDialog(panel)
        self.assertFalse(panel.accept())
        self.assertEqual(panel.status.text(), "Add at least one wire")
        panel.add_wire()
        panel.table.item(0, 0).setText("")
        self.assertEqual(panel.status.text(), "wire 1 needs a non-empty string name, got ''")
        panel.add_wire()
        panel.table.item(0, 0).setText("W2")
        self.assertEqual(panel.status.text(), "duplicate wire name 'W2'")
        panel.table.item(0, 0).setText("W1")
        panel.table.cellWidget(0, 2).setCurrentIndex(panel.table.cellWidget(0, 2).findData("C1"))
        self.assertEqual(panel.status.text(), "wire 'W1' runs from connector 'C1' to itself")
        panel.table.cellWidget(0, 2).setCurrentIndex(panel.table.cellWidget(0, 2).findData("C2"))
        size = panel.table.cellWidget(0, 3)
        size.setCurrentIndex(size.findData("custom"))
        for text, want in (("0", "wire 'W1' od must be above 0 and at most 50 mm, got 0"),
                           ("51", "wire 'W1' od must be above 0 and at most 50 mm, got 51"),
                           ("abc", "wire 'W1' od must be a number, got 'abc'")):
            panel.table.item(0, 4).setText(text)
            self.assertEqual(panel.status.text(), want)
            self.assertFalse(panel.accept())
            self.assertEqual(panel.status.text(), want)
        panel.table.item(0, 4).setText("1.4")
        panel.table.cellWidget(1, 1).setCurrentIndex(panel.table.cellWidget(1, 1).findData("C1"))
        panel.table.cellWidget(1, 2).setCurrentIndex(panel.table.cellWidget(1, 2).findData("C3"))
        self.assertEqual(panel.status.text()[:2], "3 ")
        # check_harness's own refusal: no wire runs through Pc
        panel.table.cellWidget(1, 2).setCurrentIndex(panel.table.cellWidget(1, 2).findData("C2"))
        self.assertEqual(panel.status.text(), "segment 'Pc' carries no wire")
        self.assertTrue(panel.refused)
        self.assertFalse(panel.accept())
        self.assertEqual(F.snapshot(self.doc), before)
        self.assertTrue(Gui.Control.activeDialog())
        Gui.Control.closeDialog()

    def test_add_remove_and_cancel(self):
        objs = draft_t6(self.doc)
        before = F.snapshot(self.doc)
        panel = self.new(*objs)
        for _ in range(4):
            panel.add_wire()
        self.assertEqual([panel.table.item(r, 0).text() for r in range(4)], ["W1", "W2", "W3", "W4"])
        panel.table.selectRow(1)
        panel.remove_wire()
        self.assertEqual([panel.table.item(r, 0).text() for r in range(3)], ["W1", "W3", "W4"])
        panel.add_wire()
        self.assertEqual(panel.table.item(3, 0).text(), "W5")
        sel = panel.table.selectionModel()
        panel.table.clearSelection()
        for r in (0, 2):
            sel.select(panel.table.model().index(r, 0), QtCore.QItemSelectionModel.Select | QtCore.QItemSelectionModel.Rows)
        panel.remove_wire()
        self.assertEqual([panel.table.item(r, 0).text() for r in range(2)], ["W3", "W5"])
        panel.table.clearSelection()
        panel.remove_wire()
        self.assertEqual(panel.table.rowCount(), 2)
        Gui.Control.showDialog(panel)
        panel.reject()
        Gui.Control.closeDialog()
        self.assertEqual(F.snapshot(self.doc), before)

    def test_size_and_custom_od(self):
        objs = draft_t6(self.doc)
        panel = self.new(*objs)
        panel.add_wire()
        box, od = panel.table.cellWidget(0, 3), panel.table.item(0, 4)
        box.setCurrentIndex(box.findData("2.5 mm2"))
        self.assertEqual(float(od.text()), 3.0)
        self.assertFalse(od.flags() & QtCore.Qt.ItemIsEditable)
        box.setCurrentIndex(box.findData("custom"))
        self.assertEqual(float(od.text()), 3.0)
        self.assertTrue(od.flags() & QtCore.Qt.ItemIsEditable)
        self.assertEqual(panel.wire_rows()[0]["label"], "")
        od.setText("2.75")
        self.assertEqual(panel.wire_rows()[0]["od"], "2.75")
        box.setCurrentIndex(box.findData("1 mm2"))
        self.assertEqual(float(od.text()), 2.1)

    def test_the_command_opens_the_panel_on_the_selection(self):
        objs = draft_t6(self.doc)
        F.select(*objs)
        Gui.runCommand("Routing_Harness")
        self.assertTrue(Gui.Control.activeDialog())
        Gui.Control.closeDialog()


class TestEditPanel(Base):
    def made(self, model=None, **kw):
        return Routing.makeHarness(model or t6(), self.doc, **kw)

    def open(self, h):
        F.select(h)
        return P.HarnessPanel()

    def test_the_table_loads_the_model_exactly(self):
        base = t6()
        base["wires"][0]["size"] = "mine"  # a size label that is not a table key: Custom, label kept
        base["wires"][1]["od"] = 1.5  # a table key with a different od
        base["wires"][1]["size"] = "0.5 mm2"
        base["wires"][2]["size"] = ""
        base["wires"][2]["od"] = 2.123456789
        h = self.made(base)
        panel = self.open(h)
        self.assertEqual(panel.form.windowTitle(), "Edit wire harness")
        self.assertEqual(panel.source_label.text(), "Harness: " + h.Label)
        self.assertIsNone(panel.tol_spin)
        self.assertIsNone(named(panel, "Routing_HarnessTol"))
        model = model_of(h)
        rows = panel.wire_rows()
        self.assertEqual(len(rows), 30)
        for row, w in zip(rows, model["wires"]):
            self.assertEqual((row["name"], row["from"], row["to"]), (w["name"], w["from"], w["to"]))
            self.assertAlmostEqual(float(row["od"]), w["od"], delta=1e-12)
        self.assertEqual((rows[0]["size"], rows[0]["label"]), ("custom", "mine"))
        self.assertEqual((rows[1]["size"], rows[1]["label"]), ("custom", "0.5 mm2"))
        self.assertEqual((rows[2]["size"], rows[2]["label"]), ("custom", ""))
        self.assertEqual(rows[3]["size"], "0.5 mm2" if abs(model["wires"][3]["od"] - 1.6) < 1e-12 else rows[3]["size"])
        # nothing edited: OK writes the same wires
        self.assertTrue(panel.accept(), panel.status.text())
        after = model_of(h)
        self.assertEqual(after["wires"], model["wires"])
        self.assertEqual(after["nodes"], model["nodes"])
        self.assertEqual(self.doc.UndoNames[0], "Edit wire harness")

    def test_ok_writes_the_edited_model_in_one_undo_step(self):
        base = t6()
        h = self.made(base)
        panel = self.open(h)
        old = model_of(h)
        n0, u0 = len(self.doc.Objects), self.doc.UndoCount
        # change one wire's size, add a wire, remove a wire, change k
        box = panel.table.cellWidget(2, 3)
        box.setCurrentIndex(box.findData("4 mm2"))
        panel.add_wire()
        panel.table.item(30, 0).setText("Wnew")
        panel.table.selectRow(5)
        panel.remove_wire()
        panel.k_spin.setValue(1.5)
        self.assertEqual(panel.table.rowCount(), 30)
        self.assertEqual(panel.status.text()[:2], "9 ")
        self.assertTrue(panel.accept(), panel.status.text())
        self.assertEqual((len(self.doc.Objects), self.doc.UndoCount, self.doc.UndoNames[0]), (n0, u0 + 1, "Edit wire harness"))
        want = copy.deepcopy(old)
        want["k"] = 1.5
        want["wires"][2]["size"] = "4 mm2"
        want["wires"][2]["od"] = 3.7
        del want["wires"][5]
        conns = [n["name"] for n in old["nodes"] if n["kind"] == "connector"]
        want["wires"].append({"name": "Wnew", "from": conns[0], "to": conns[1], "od": 1.6, "size": "0.5 mm2"})
        got = model_of(h)
        self.assertEqual(got["nodes"], old["nodes"])
        self.assertEqual(got["segments"], old["segments"])
        self.assertEqual(got["k"], 1.5)
        self.assertEqual(got["min_straight"], old["min_straight"])
        self.assertEqual(got["wires"], want["wires"])
        self.assertEqual(json.loads(h.Report), json.loads(json.dumps(Routing.plan_harness(want))))
        self.assertTrue(h.isValid())
        self.assertAlmostEqual(h.Shape.Volume, Routing.build_harness(want).Volume, delta=1e-9 * h.Shape.Volume)
        self.doc.undo()
        self.assertEqual(model_of(h), old)

    def test_a_custom_wire_keeps_its_label_until_the_size_changes(self):
        base = t6()
        base["wires"][0].update({"size": "mine", "od": 2.2})
        h = self.made(base)
        panel = self.open(h)
        panel.table.item(0, 4).setText("2.3")
        self.assertTrue(panel.accept(), panel.status.text())
        self.assertEqual((model_of(h)["wires"][0]["size"], model_of(h)["wires"][0]["od"]), ("mine", 2.3))
        panel = self.open(h)
        box = panel.table.cellWidget(0, 3)
        box.setCurrentIndex(box.findData("1.5 mm2"))
        box.setCurrentIndex(box.findData("custom"))
        self.assertEqual(float(panel.table.item(0, 4).text()), 2.4)
        self.assertTrue(panel.accept(), panel.status.text())
        self.assertEqual((model_of(h)["wires"][0]["size"], model_of(h)["wires"][0]["od"]), ("", 2.4))

    def test_a_refused_edit_changes_nothing(self):
        h = self.made(y8())
        panel = self.open(h)
        before = F.snapshot(self.doc)
        old = h.Model
        panel.table.cellWidget(0, 2).setCurrentIndex(panel.table.cellWidget(0, 2).findData(panel.table.cellWidget(0, 1).currentData()))
        text = "wire 'W1' runs from connector 'J1' to itself"
        self.assertEqual(panel.status.text(), text)
        Gui.Control.showDialog(panel)
        self.assertFalse(panel.accept())
        self.assertEqual(panel.status.text(), text)
        self.assertEqual(F.snapshot(self.doc), before)
        self.assertEqual(h.Model, old)
        self.assertTrue(Gui.Control.activeDialog())
        Gui.Control.closeDialog()

    def test_a_refusal_inside_ok_aborts_the_transaction(self):
        h = self.made(y8())
        panel = self.open(h)
        before = F.snapshot(self.doc)
        old = h.Model
        real = Harness.check_harness
        calls = []

        def boom(model):
            calls.append(1)
            if len(calls) > 2:
                raise Routing.RoutingError("planted refusal")
            return real(model)

        Harness.check_harness = boom
        try:
            self.assertFalse(panel.accept())
        finally:
            Harness.check_harness = real
        self.assertEqual(panel.status.text(), "planted refusal")
        self.assertEqual(F.snapshot(self.doc), before)
        self.assertEqual(h.Model, old)

    def test_the_command_opens_the_edit_panel(self):
        h = self.made(y8())
        F.select(h)
        Gui.runCommand("Routing_Harness")
        self.assertTrue(Gui.Control.activeDialog())
        forms = [w for w in QtWidgets.QApplication.allWidgets() if w.objectName() == "Routing_HarnessPanel"]
        self.assertEqual([f.windowTitle() for f in forms][-1:], ["Edit wire harness"])
        Gui.Control.closeDialog()


class TestHarnessCommandActive(Base):
    def active(self):
        Gui.updateGui()
        return Gui.Command.get("Routing_Harness").isActive()

    def test_active_matrix(self):
        F.close_everything()
        self.assertFalse(self.active(), "no document")
        doc = F.new_doc()
        self.assertFalse(self.active(), "nothing selected")
        sk = F.sketch(doc, F.PLANAR, "S1")
        wires = [F.draft_wire(doc, [(i * 10, 0, 0), (i * 10 + 5, 5, 0)]) for i in range(3)]
        bad = F.sketch(doc, F.CORNER[:2], "Bad", arc=True)
        box = F.box(doc, "Box", (0, 0, 0))
        h1 = Routing.makeHarness(y8(), doc, name="H1")
        h2 = Routing.makeHarness(y8(), doc, name="H2")
        F.select(sk)
        self.assertTrue(self.active(), "one sketch")
        F.select(*wires)
        self.assertTrue(self.active(), "three Draft wires")
        F.select(sk, bad)
        self.assertTrue(self.active(), "a valid and an invalid sketch")
        F.select(sk, box)
        self.assertFalse(self.active(), "a sketch with a box")
        F.select(box)
        self.assertFalse(self.active(), "a box")
        F.select(h1)
        self.assertTrue(self.active(), "one harness")
        F.select((h1, "Edge1"))
        self.assertTrue(self.active(), "a harness sub-element")
        F.select(h1, h2)
        self.assertFalse(self.active(), "two harnesses")
        F.select(h1, sk)
        self.assertFalse(self.active(), "a harness with a sketch")
        F.select(sk)
        Gui.runCommand("Routing_Harness")
        self.assertTrue(Gui.Control.activeDialog())
        F.select(sk)
        self.assertFalse(self.active(), "a task dialog is open")
        Gui.Control.closeDialog()

    def test_toolbar_and_menu_order(self):
        import RoutingCommands as C

        names = list(C.COMMANDS)
        self.assertEqual(names.index("Routing_Harness"), names.index("Routing_Bom") + 1)
        self.assertEqual(names.index("Routing_Nailboard"), names.index("Routing_Harness") + 1)
        self.assertEqual(C.TOOLBAR, names)
        self.assertEqual(C.MENU, names)
