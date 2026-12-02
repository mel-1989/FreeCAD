# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nailboard from the GUI: view providers, page exports, the Nailboard drawing and Export nailboard panels, the commands
(cad-fork G17 slice 6c-1; needs FreeCADGui; Qt's offscreen platform is enough)."""

import json
import os
import tempfile
import time
import unittest

import FreeCAD
import FreeCADGui as Gui
from PySide import QtCore, QtWidgets

import Nailboard
import Routing
import RoutingPanels as P
import RoutingSelection as Sel
import RoutingViewProviders as VP
from RoutingGuiTests import fixture as F
from RoutingGuiTests.test_panels import Base
from RoutingTests.testHarness import t6, y8

V = FreeCAD.Vector


def named(panel, name):
    return panel.form.findChild(QtCore.QObject, name)


def page_views(doc):
    return [v for v in Gui.getDocument(doc.Name).mdiViewsOfType("Gui::MDIView") if type(v).__name__ == "MDIViewPagePy"]


def numbers(made):
    return [d.getRawValue() for d in made["dimensions"]]


def connectors(model):
    return [n["name"] for n in model["nodes"] if n["kind"] == "connector"]


def pumped(n=5):
    for _ in range(n):
        Gui.updateGui()
        time.sleep(0.01)


class TestGuiMake(Base):
    def test_t6_and_y8_make_in_the_gui_with_the_headless_numbers(self):
        for model in (t6(), y8()):
            h = Routing.makeHarness(model, self.doc, name="H")
            t0 = time.time()
            made = Routing.makeNailboard(h, self.doc, name="N")
            self.assertLess(time.time() - t0, 10.0)
            layout = Routing.flatten(model)
            self.assertEqual(len(made["dimensions"]), len(layout["segments"]))
            for dim, seg in zip(made["dimensions"], layout["segments"]):
                self.assertAlmostEqual(dim.getRawValue(), seg["length"], delta=1e-6)
            self.assertEqual([o.Name for o in self.doc.Objects if "Invalid" in o.State or "Error" in o.State], [])
            for obj in [o for o in self.doc.Objects if o.Name != "H"][::-1]:
                self.doc.removeObject(obj.Name)
            self.doc.removeObject("H")

    def test_view_providers_icons_and_the_hidden_flat(self):
        h = Routing.makeHarness(t6(), self.doc)
        made = Routing.makeNailboard(h, self.doc)
        self.assertIsInstance(h.ViewObject.Proxy, VP.VPHarness)
        self.assertIsInstance(made["flat"].ViewObject.Proxy, VP.VPNailboard)
        self.assertFalse(made["flat"].ViewObject.Visibility)
        self.assertTrue(h.ViewObject.Visibility)
        for cls, name in ((VP.VPHarness, "Routing_Harness"), (VP.VPNailboard, "Routing_Nailboard")):
            self.assertEqual(cls.icon, name)
            self.assertTrue(os.path.isfile(VP.icon_path(name)))
            self.assertFalse(Gui.getIcon(VP.icon_path(name)).isNull())
        self.assertEqual(VP.BY_TYPE["Harness"], VP.VPHarness)
        self.assertEqual(VP.BY_TYPE["Nailboard"], VP.VPNailboard)

    def test_the_wait_gives_up_after_its_timeout(self):
        calls = []

        def never():
            calls.append(1)
            raise Routing.RoutingError("empty")

        old = Nailboard.VIEW_WAIT_S
        Nailboard.VIEW_WAIT_S = 0.2
        try:
            t0 = time.time()
            with self.assertRaises(Routing.RoutingError):
                Nailboard._waiting(never)
            self.assertLess(time.time() - t0, 5.0)
            self.assertGreater(len(calls), 3)
        finally:
            Nailboard.VIEW_WAIT_S = old


class TestExports(Base):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp()
        self.h = Routing.makeHarness(t6(), self.doc)
        self.made = Routing.makeNailboard(self.h, self.doc)

    def test_svg_and_pdf_of_both_pages_with_no_view_open(self):
        model = t6()
        self.assertEqual(page_views(self.doc), [])
        for key in ("page", "table_page"):
            for kind in ("svg", "pdf"):
                path = os.path.join(self.tmp, "%s.%s" % (key, kind))
                t0 = time.time()
                getattr(Routing, "export_nailboard_" + kind)(self.made[key], path)
                self.assertLess(time.time() - t0, 10.0)
                self.assertGreater(os.path.getsize(path), 0)
                self.assertEqual(page_views(self.doc), [], "a view the export opened is closed again")
        with open(os.path.join(self.tmp, "page.svg"), encoding="utf-8") as fh:
            text = fh.read()
        for node in (n["name"] for n in model["nodes"]):
            self.assertIn(">%s<" % node, text)
        for dim in self.made["dimensions"]:
            self.assertIn("%.2f" % dim.getRawValue(), text)

    def test_a_view_the_user_had_open_stays_open(self):
        self.made["page"].ViewObject.doubleClicked()
        pumped()
        self.assertEqual(len(page_views(self.doc)), 1)
        path = os.path.join(self.tmp, "x.pdf")
        Routing.export_nailboard_pdf(self.made["page"], path)
        self.assertGreater(os.path.getsize(path), 0)
        self.assertEqual(len(page_views(self.doc)), 1)

    def test_refusals_leave_no_file(self):
        folder = os.path.join(self.tmp, "dir")
        os.mkdir(folder)
        for export in (Routing.export_nailboard_svg, Routing.export_nailboard_pdf):
            for page in (self.h, self.made["flat"], None):
                with self.assertRaises(Routing.RoutingError):
                    export(page, os.path.join(self.tmp, "x"))
            for bad in (None, "", folder, os.path.join(self.tmp, "missing", "x")):
                with self.assertRaises(Routing.RoutingError):
                    export(self.made["page"], bad)
        locked = os.path.join(self.tmp, "locked")
        os.mkdir(locked)
        os.chmod(locked, 0o500)
        try:
            if not os.access(locked, os.W_OK):
                for export in (Routing.export_nailboard_svg, Routing.export_nailboard_pdf):
                    with self.assertRaises(Routing.RoutingError):
                        export(self.made["page"], os.path.join(locked, "x"))
        finally:
            os.chmod(locked, 0o700)
        self.assertEqual(sorted(os.listdir(self.tmp)), ["dir", "locked"])
        self.assertEqual(os.listdir(locked), [])
        self.assertEqual(page_views(self.doc), [])

    def test_a_write_that_produces_nothing_is_refused(self):
        import TechDrawGui

        real = TechDrawGui.exportPageAsSvg
        path = os.path.join(self.tmp, "none.svg")
        try:
            TechDrawGui.exportPageAsSvg = lambda page, p: None
            with self.assertRaises(Routing.RoutingError):
                Routing.export_nailboard_svg(self.made["page"], path)
        finally:
            TechDrawGui.exportPageAsSvg = real
        self.assertFalse(os.path.exists(path))
        self.assertEqual(page_views(self.doc), [])

    def test_an_export_changes_nothing_in_the_document(self):
        before = F.snapshot(self.doc)
        Routing.export_nailboard_svg(self.made["page"], os.path.join(self.tmp, "a.svg"))
        Routing.export_nailboard_pdf(self.made["table_page"], os.path.join(self.tmp, "a.pdf"))
        self.assertEqual(F.snapshot(self.doc), before)


class TestNailboardPanel(Base):
    def open_on(self, harness):
        return self.open(P.NailboardPanel, harness)

    def test_names_title_and_status_format(self):
        model = t6()
        h = Routing.makeHarness(model, self.doc)
        panel = self.open_on(h)
        self.assertEqual(panel.form.windowTitle(), "Nailboard drawing")
        for name in ("Routing_NailboardPanel", "Routing_NailboardStatus", "Routing_NailboardHarness", "Routing_NailboardRoot"):
            self.assertIsNotNone(named(panel, name) or (panel.form if name.endswith("Panel") else None), name)
        self.assertIsNotNone(named(panel, "Routing_NailboardRoot_Label"))
        self.assertEqual(panel.harness_label.text(), "Harness: " + h.Label)
        self.assertEqual([panel.root_box.itemText(i) for i in range(panel.root_box.count())], connectors(model))
        self.assertEqual([panel.root_box.itemData(i) for i in range(panel.root_box.count())], connectors(model))
        for root in connectors(model):
            panel.root_box.setCurrentIndex(panel.root_box.findData(root))
            lay = Routing.flatten(model, root)
            x0, y0, x1, y1 = lay["extent"]
            self.assertEqual(
                panel.status.text(),
                "Board %.1f x %.1f mm, %d segments, %d nodes" % (x1 - x0 + 6.0, y1 - y0 + 6.0, len(lay["segments"]), len(lay["nodes"])),
            )

    def test_ok_equals_make_nailboard_in_one_undo_step(self):
        model = t6()
        h = Routing.makeHarness(model, self.doc)
        root = connectors(model)[3]
        panel = self.open_on(h)
        panel.root_box.setCurrentIndex(panel.root_box.findData(root))
        n0, u0 = len(self.doc.Objects), self.doc.UndoCount
        self.assertTrue(panel.accept(), panel.status.text())
        added = len(self.doc.Objects) - n0
        self.assertEqual(added, 27)
        self.assertEqual((self.doc.UndoCount, self.doc.UndoNames[0]), (u0 + 1, "Nailboard drawing"))
        made = panel.made
        self.assertEqual(made["flat"].Root, root)
        self.assertEqual(len(page_views(self.doc)), 1, "the drawing page's view is open")
        direct = Routing.makeNailboard(h, self.doc, root=root, name="Direct")
        self.assertEqual(json.loads(made["flat"].Layout), json.loads(direct["flat"].Layout))
        self.assertEqual(made["template"].Template, direct["template"].Template)
        self.assertEqual(made["view"].Scale, direct["view"].Scale)
        for a, b in zip(numbers(made), numbers(direct)):
            self.assertAlmostEqual(a, b, delta=1e-6)
        for obj in [o for o in self.doc.Objects if o.Name.startswith("Direct")][::-1]:
            self.doc.removeObject(obj.Name)
        n1 = len(self.doc.Objects)
        self.doc.undo()
        self.assertEqual(len(self.doc.Objects), n1 - added)
        self.assertEqual([o.Name for o in self.doc.Objects], [h.Name])
        self.doc.redo()
        self.assertEqual(len(self.doc.Objects), n1)
        self.doc.recompute()
        self.assertEqual([o.Name for o in self.doc.Objects if "Invalid" in o.State or "Error" in o.State], [])
        for dim in [o for o in self.doc.Objects if o.TypeId == "TechDraw::DrawViewDimension"]:
            self.assertGreater(dim.getRawValue(), 0)

    def test_y8_and_a_harness_in_a_turned_part(self):
        part = self.doc.addObject("App::Part", "Part")
        part.Placement = FreeCAD.Placement(V(100, 0, 0), FreeCAD.Rotation(V(0, 0, 1), 90))
        h = Routing.makeHarness(y8(), self.doc, container=part)
        panel = self.open_on(h)
        self.assertEqual(panel.harness().Name, h.Name)
        self.assertTrue(panel.accept(), panel.status.text())
        lay = Routing.flatten(y8())
        for dim, seg in zip(panel.made["dimensions"], lay["segments"]):
            self.assertAlmostEqual(dim.getRawValue(), seg["length"], delta=1e-6)

    def test_selection_gives_the_harness_and_a_sub_element_too(self):
        h = Routing.makeHarness(y8(), self.doc)
        for sub in ("", "Edge1"):
            F.select((h, sub))
            panel = P.NailboardPanel()
            self.assertEqual(panel.harness().Name, h.Name)

    def test_a_harness_in_error_is_refused_with_nothing_changed(self):
        model = t6()
        h = Routing.makeHarness(model, self.doc)
        bad = json.loads(h.Model)
        bad["segments"][0]["b"] = "NOPE"
        h.Model = json.dumps(bad)
        self.doc.recompute()
        with self.assertRaises(Routing.RoutingError) as cm:
            Routing.flatten(bad)
        panel = self.open_on(h)
        self.assertEqual(panel.status.text(), str(cm.exception))
        before = F.snapshot(self.doc)
        self.assertFalse(panel.accept())
        self.assertEqual(F.snapshot(self.doc), before)
        self.assertEqual(panel.status.text(), str(cm.exception))

    def test_a_refusal_inside_ok_aborts_the_transaction(self):
        h = Routing.makeHarness(y8(), self.doc)
        panel = self.open_on(h)
        before = F.snapshot(self.doc)
        real = Nailboard.makeNailboard

        def boom(*args, **kw):
            real(*args, **kw)
            raise Routing.RoutingError("planted refusal")

        Nailboard.makeNailboard = boom
        try:
            self.assertFalse(panel.accept())
        finally:
            Nailboard.makeNailboard = real
        self.assertEqual(panel.status.text(), "planted refusal")
        self.assertEqual(F.snapshot(self.doc), before)

    def test_cancel_adds_nothing(self):
        h = Routing.makeHarness(y8(), self.doc)
        panel = self.open_on(h)
        before = F.snapshot(self.doc)
        Gui.Control.showDialog(panel)
        panel.reject()
        Gui.Control.closeDialog()
        self.assertEqual(F.snapshot(self.doc), before)

    def test_the_command_opens_the_panel_on_the_selected_harness(self):
        h = Routing.makeHarness(y8(), self.doc)
        F.select(h)
        Gui.runCommand("Routing_Nailboard")
        self.assertTrue(Gui.Control.activeDialog())
        Gui.Control.closeDialog()


class TestExportPanel(Base):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp()
        self.h = Routing.makeHarness(t6(), self.doc)
        self.made = Routing.makeNailboard(self.h, self.doc)

    def test_names_title_defaults_and_items(self):
        panel = self.open(P.ExportPanel)
        self.assertEqual(panel.form.windowTitle(), "Export nailboard")
        for name in ("Status", "Source", "Sheet", "Format", "File", "Browse"):
            self.assertIsNotNone(named(panel, "Routing_Export" + name), name)
        self.assertIsNotNone(named(panel, "Routing_ExportSource_Label"))
        self.assertIsInstance(named(panel, "Routing_ExportFile"), QtWidgets.QLineEdit)
        self.assertEqual([panel.source_box.itemData(i) for i in range(panel.source_box.count())], [self.made["flat"].Name])
        self.assertEqual([panel.sheet_box.itemData(i) for i in range(2)], ["drawing", "wirelist"])
        self.assertEqual([panel.format_box.itemData(i) for i in range(3)], ["svg", "pdf", "dxf"])
        self.assertEqual(panel.status.text(), "choose a file")

    def test_status_follows_the_inputs(self):
        panel = self.open(P.ExportPanel)
        panel.file_edit.setText(os.path.join(self.tmp, "a.svg"))
        self.assertEqual(panel.status.text(), "Ready to write a.svg")
        panel.file_edit.setText(os.path.join(self.tmp, "no", "a.svg"))
        self.assertEqual(panel.status.text(), "the folder %s does not exist" % os.path.join(self.tmp, "no"))
        panel.file_edit.setText(self.tmp)
        self.assertEqual(panel.status.text(), "the path %s is a folder" % self.tmp)

    def test_every_sheet_and_format_equals_the_direct_export(self):
        panel = self.open(P.ExportPanel)
        before = F.snapshot(self.doc)
        direct = {"svg": Routing.export_nailboard_svg, "pdf": Routing.export_nailboard_pdf, "dxf": Routing.export_nailboard_dxf}
        for sheet, page in (("drawing", self.made["page"]), ("wirelist", self.made["table_page"])):
            for fmt in ("svg", "pdf", "dxf"):
                with self.subTest(sheet=sheet, fmt=fmt):
                    panel.sheet_box.setCurrentIndex(panel.sheet_box.findData(sheet))
                    panel.format_box.setCurrentIndex(panel.format_box.findData(fmt))
                    path = os.path.join(self.tmp, "panel_%s.%s" % (sheet, fmt))
                    other = os.path.join(self.tmp, "direct_%s.%s" % (sheet, fmt))
                    self.assertTrue(panel.export(path), panel.status.text())
                    direct[fmt](page, other)
                    self.assertEqual(panel.status.text(), "Saved " + os.path.basename(path))
                    self.assertGreater(os.path.getsize(path), 0)
                    if fmt == "dxf":
                        with open(path, "rb") as a, open(other, "rb") as b:
                            self.assertEqual(a.read().count(b"LINE"), b.read().count(b"LINE"))
                    self.assertEqual(F.snapshot(self.doc), before)
        self.assertEqual(page_views(self.doc), [])

    def test_accept_writes_the_typed_file(self):
        panel = self.open(P.ExportPanel)
        path = os.path.join(self.tmp, "typed.svg")
        panel.file_edit.setText(path)
        self.assertTrue(panel.accept())
        self.assertGreater(os.path.getsize(path), 0)

    def test_default_source_follows_the_selection_of_the_second_of_two(self):
        h2 = Routing.makeHarness(y8(), self.doc, name="Harness2")
        second = Routing.makeNailboard(h2, self.doc, name="Second")
        for pick, want in (
            (second["dimensions"][0], "Second"),
            (second["labels"][0], "Second"),
            (second["table"], "Second"),
            (second["page"], "Second"),
            (second["flat"], "Second"),
            (self.made["dimensions"][0], "Nailboard"),
            (None, "Nailboard"),
        ):
            panel = self.open(P.ExportPanel, *([pick] if pick is not None else []))
            self.assertEqual(panel.source().Name, want)

    def test_two_nailboards_with_the_default_name_export_their_own_wire_lists(self):
        second = Routing.makeNailboard(self.h, self.doc)
        self.assertNotEqual(second["flat"].Name, self.made["flat"].Name)
        for key in ("page", "template", "view", "sheet", "table_page", "table"):
            self.assertTrue(second[key].Name.startswith(second["flat"].Name), key)
        self.assertEqual(second["sheet"].Name, second["flat"].Name + "WireList")
        self.assertEqual(Sel.nailboard_pages(self.doc, second["flat"]), (second["page"], second["table_page"]))
        self.assertEqual(Sel.nailboard_pages(self.doc, self.made["flat"]), (self.made["page"], self.made["table_page"]))
        panel = self.open(P.ExportPanel, second["table"])
        self.assertEqual(panel.source().Name, second["flat"].Name)
        panel.sheet_box.setCurrentIndex(panel.sheet_box.findData("wirelist"))
        for fmt in ("svg", "pdf"):
            panel.format_box.setCurrentIndex(panel.format_box.findData(fmt))
            path = os.path.join(self.tmp, "second." + fmt)
            self.assertTrue(panel.export(path), panel.status.text())
            self.assertGreater(os.path.getsize(path), 0)
        panel.source_box.setCurrentIndex(panel.source_box.findData(self.made["flat"].Name))
        self.assertTrue(panel.export(os.path.join(self.tmp, "first.svg")), panel.status.text())

    def test_a_deleted_wire_list_page_and_the_refusals(self):
        panel = self.open(P.ExportPanel)
        path = os.path.join(self.tmp, "a.svg")
        panel.file_edit.setText(path)
        self.assertFalse(panel.export(""))
        self.assertEqual(panel.status.text(), "choose a file")
        self.assertFalse(panel.export(os.path.join(self.tmp, "no", "a.svg")))
        self.assertFalse(os.path.exists(path))
        for name in [self.made["table"].Name, self.made["table_page"].Name]:
            self.doc.removeObject(name)
        panel.sheet_box.setCurrentIndex(panel.sheet_box.findData("wirelist"))
        self.assertEqual(panel.status.text(), "the wire-list page of %s was deleted" % self.made["flat"].Label)
        before = F.snapshot(self.doc)
        self.assertFalse(panel.export(path))
        self.assertFalse(os.path.exists(path))
        self.assertEqual(F.snapshot(self.doc), before)

    def test_the_command_opens_the_panel(self):
        Gui.runCommand("Routing_ExportNailboard")
        self.assertTrue(Gui.Control.activeDialog())
        Gui.Control.closeDialog()


class TestNailboardCommandsActive(Base):
    def active(self, name):
        Gui.updateGui()
        return Gui.Command.get(name).isActive()

    def test_active_matrix(self):
        F.close_everything()
        self.assertFalse(self.active("Routing_Nailboard"))
        self.assertFalse(self.active("Routing_ExportNailboard"))
        doc = F.new_doc()
        self.assertFalse(self.active("Routing_Nailboard"), "empty document")
        self.assertFalse(self.active("Routing_ExportNailboard"), "empty document")
        h = Routing.makeHarness(y8(), doc, name="H1")
        h2 = Routing.makeHarness(t6(), doc, name="H2")
        route = Routing.makeRoute([V(0, 0, 0), V(300, 0, 0), V(300, 300, 0)], "DN50 Sch 40", "LR", doc=doc)
        F.select(h)
        self.assertTrue(self.active("Routing_Nailboard"), "one harness")
        F.select((h, "Edge1"))
        self.assertTrue(self.active("Routing_Nailboard"), "a harness sub-element")
        F.select(route)
        self.assertFalse(self.active("Routing_Nailboard"), "a route")
        F.select(h, h2)
        self.assertFalse(self.active("Routing_Nailboard"), "two harnesses")
        F.select()
        self.assertFalse(self.active("Routing_Nailboard"), "nothing")
        self.assertFalse(self.active("Routing_ExportNailboard"), "no nailboard yet")
        Routing.makeNailboard(h, doc)
        self.assertTrue(self.active("Routing_ExportNailboard"), "a document with a nailboard and nothing selected")
        F.select(h)
        Gui.runCommand("Routing_Nailboard")
        self.assertTrue(Gui.Control.activeDialog())
        F.select(h)
        for name in ("Routing_Nailboard", "Routing_ExportNailboard"):
            self.assertFalse(self.active(name), "a task dialog is open")
        Gui.Control.closeDialog()


class TestHeadlessIsolation(unittest.TestCase):
    def test_sources_hold_no_machine_path_and_the_icons_have_spdx(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for name in ("Routing_Harness", "Routing_Nailboard", "Routing_ExportNailboard"):
            with open(os.path.join(root, "icons", name + ".svg"), encoding="utf-8") as fh:
                text = fh.read()
            self.assertIn("SPDX-License-Identifier: LGPL-2.1-or-later", text)
            self.assertIn('width="64" height="64"', text)
            self.assertNotIn("/Users/", text)
