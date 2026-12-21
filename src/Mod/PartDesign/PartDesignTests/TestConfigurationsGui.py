# SPDX-License-Identifier: LGPL-2.1-or-later
"""GUI tests of the configurations command and panel (cad-fork G15 slice 7b).

Run from TestPartDesignGui. Truth is the closed form of slice 7a (the plate less the hole, plus the boss) and the
sheet itself: every widget is compared with the cells after each action. Widgets are driven by their API (item
check states, ``setText``, ``click``); no synthetic mouse input is needed, so a locked screen does not matter.
"""

import os
import shutil
import tempfile
import unittest

import FreeCAD
import FreeCADGui
from PySide import QtCore, QtWidgets

import PartDesignConfigurations as PC
import PartDesignConfigurationsGui as CG
from PartDesignTests.TestConfigurations import HEADER, ROWS, VOLUME, build, closed, two_solid_model

NAME = "PartDesign_Configurations"
Qt = QtCore.Qt


def pump(n=3):
    for _ in range(n):
        QtWidgets.QApplication.processEvents()


class TestConfigurationsGui(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="cfggui-")
        self.doc = FreeCAD.newDocument("CfgGui")
        self.gdoc = FreeCADGui.getDocument(self.doc.Name)
        FreeCADGui.ActiveDocument = self.gdoc
        self.saved = (CG.choose_open_path, CG.choose_save_path, CG.confirm_overwrite)
        pump()

    def tearDown(self):
        CG.choose_open_path, CG.choose_save_path, CG.confirm_overwrite = self.saved
        if CG.active_panel is not None:
            CG.active_panel.reject()
        if FreeCADGui.Control.activeDialog():
            FreeCADGui.Control.closeDialog()
        pump()
        FreeCADGui.Selection.clearSelection()
        for name in list(FreeCAD.listDocuments()):
            FreeCAD.closeDocument(name)
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ---- helpers
    def model(self):
        self.body, self.f = build(self.doc, "Body", ROWS["S"])
        self.doc.recompute()
        self.gdoc.ActiveView.setActiveObject("pdbody", self.body)
        pump()
        return self.body

    def open(self):
        FreeCADGui.runCommand(NAME)
        pump()
        return self.panel()

    def panel(self):
        self.assertIsNotNone(CG.active_panel, "no panel is open")
        return CG.active_panel

    def w(self, cls, name):
        w = self.panel().form.findChild(cls, name)
        self.assertIsNotNone(w, name)
        return w

    def status(self):
        return self.w(QtWidgets.QLabel, "status").text()

    def click(self, name):
        self.w(QtWidgets.QPushButton, name).click()
        pump()

    def tree(self):
        return self.w(QtWidgets.QTreeWidget, "dimensions")

    def tick(self, label, column=None, on=True):
        """Check the dimension row ``label`` ("Sk1: c_w" or "Pad1: Length") and optionally name its column."""
        tree = self.tree()
        for i in range(tree.topLevelItemCount()):
            item = tree.topLevelItem(i)
            if item.text(0) == label:
                if column is not None:
                    item.setText(2, column)
                item.setCheckState(0, Qt.Checked if on else Qt.Unchecked)
                pump()
                return item
        self.fail("no dimension %s in %s" % (label, [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())]))

    def tick_feature(self, label, on=True):
        w = self.w(QtWidgets.QListWidget, "features")
        for i in range(w.count()):
            if w.item(i).text() == label:
                w.item(i).setCheckState(Qt.Checked if on else Qt.Unchecked)
                pump()
                return
        self.fail("no feature %s" % label)

    def table(self):
        return self.w(QtWidgets.QTableWidget, "table")

    def cell(self, row_name, column):
        t = self.table()
        rows = [t.verticalHeaderItem(r).text().replace(" (active)", "") for r in range(t.rowCount())]
        cols = [t.horizontalHeaderItem(c).text() for c in range(t.columnCount())]
        return t.item(rows.index(row_name), cols.index(column))

    def edit(self, row_name, column, text):
        self.cell(row_name, column).setText(text)
        pump()

    def manager(self):
        return PC.managerOf(self.doc)

    def volume(self):
        return self.body.Shape.Volume

    def build_through_the_panel(self):
        """The S, M, B, N table made with the panel's widgets only, apart from the one binding no dimension row offers."""
        self.model()
        panel = self.open()
        for label, column in (("Sk1: c_w", "len"), ("Sk1: c_h", "wid"), ("Pad1: Length", "thk"), ("Sk2: c_dia", "dia"),
                              ("Sk2: c_cx", "cx"), ("Sk2: c_cy", "cy"), ("Fillet: Radius", "fil"), ("Sk3: c_w", "sqr"),
                              ("Sk3: c_h", "sqr"), ("Pad2: Length", "hgt")):
            self.tick(label, column)
        self.click("addDimensions")
        self.assertEqual(self.status(), "")
        cfg = self.manager()
        self.assertIsNotNone(cfg)
        PC.bind(cfg, self.f["Sk3"], "AttachmentOffset.Base.z", "thk")
        self.doc.recompute()
        panel.refresh()
        self.tick_feature("Pocket")
        self.tick_feature("Fillet")
        self.click("addSuppression")
        self.tick_feature("Pad2")
        self.click("addSuppression")
        self.assertEqual(list(cfg.Columns)[-2:], ["SuppressPocket", "SuppressPad2"])
        first = list(cfg.Names)[0]
        extra = {"M": (30, 20), "B": (40, 25), "N": (25, 17.5)}
        for n in ("M", "B", "N"):
            self.w(QtWidgets.QLineEdit, "newName").setText(n)
            self.click("addConfiguration")
            self.assertEqual(self.status(), "")
            for column, v in zip(HEADER[:7], ROWS[n][:7]):
                self.edit(n, column, str(v))
            self.edit(n, "cx", str(extra[n][0]))
            self.edit(n, "cy", str(extra[n][1]))
            for column, v in zip(HEADER[7:], ROWS[n][7:]):
                self.cell(n, "SuppressPocket" if column == "SuppressHole" else "SuppressPad2").setCheckState(Qt.Checked if v else Qt.Unchecked)
                pump()
            self.assertEqual(self.status(), "", n)
        return cfg, first

    def select_row(self, name):
        t = self.table()
        for r in range(t.rowCount()):
            if t.verticalHeaderItem(r).text().replace(" (active)", "") == name:
                t.setCurrentCell(r, 0)
                pump()
                return
        self.fail(name)

    def widgets_agree(self):
        """The table widget shows the sheet, the active row is bold and named, the features list holds no bound feature."""
        cfg = self.manager()
        t = self.table()
        if cfg is None:
            self.assertEqual((t.rowCount(), t.columnCount()), (0, 0))
            return
        grid = PC._read_grid(cfg.Table)
        self.assertEqual(t.rowCount(), len(cfg.Names))
        self.assertEqual([t.horizontalHeaderItem(c).text() for c in range(t.columnCount())], list(cfg.Columns))
        for r, name in enumerate(cfg.Names):
            head = t.verticalHeaderItem(r)
            self.assertEqual(head.text(), name + " (active)" if name == cfg.Active else name)
            self.assertEqual(head.font().bold(), name == cfg.Active)
            for c, column in enumerate(cfg.Columns):
                text = grid.get(PC._address(c + 2, r + 2), "").lstrip("=").strip()
                item = t.item(r, c)
                if column.startswith("Suppress"):
                    self.assertEqual(item.checkState() == Qt.Checked, text not in ("", "0"))
                else:
                    self.assertEqual(item.text(), text)
        bound = {f.Label for f in PC._suppression_bindings(cfg)}
        features = self.w(QtWidgets.QListWidget, "features")
        self.assertFalse(bound & {features.item(i).text() for i in range(features.count())})

    # ---- command
    def test_command_texts_icon_and_no_shortcut(self):
        info = FreeCADGui.Command.get(NAME).getInfo()
        self.assertEqual(info["menuText"], "Configurations...")
        self.assertTrue(info["toolTip"] and info["statusTip"])
        self.assertFalse(info.get("shortcut"))
        self.assertFalse(FreeCADGui.getIcon(info["pixmap"]).isNull())
        self.assertTrue(os.path.exists(os.path.join(FreeCAD.getHomePath(), "Mod", "PartDesign", "MultibodyIcons", NAME + ".svg")))

    def test_command_sits_after_insert_library(self):
        FreeCADGui.activateWorkbench("PartDesignWorkbench")
        pump()
        mw = FreeCADGui.getMainWindow()
        names = ["Insert library feature...", "Configurations..."]
        bars = [t for t in mw.findChildren(QtWidgets.QToolBar) if all(any(a.text() == n for a in t.actions()) for n in names)]
        self.assertEqual([t.windowTitle() for t in bars], ["Part Design Modeling Features"])
        self.assertEqual([a.text() for a in bars[0].actions() if a.text() in names], names)
        found = []
        for top in mw.menuBar().actions():
            menu = top.menu()
            if menu is not None and all(any(a.text() == n for a in menu.actions()) for n in names):
                found.append((top.text().replace("&", ""), [a.text() for a in menu.actions() if a.text() in names]))
        self.assertEqual(found, [("Part Design", names)])

    def test_command_activity_rules(self):
        cmd = FreeCADGui.Command.get(NAME)
        self.assertFalse(cmd.isActive())  # an empty document
        self.model()
        self.assertTrue(cmd.isActive())  # an active body
        FreeCADGui.Selection.clearSelection()
        self.gdoc.ActiveView.setActiveObject("pdbody", None)
        pump()
        self.assertFalse(cmd.isActive())  # no body to start from
        FreeCADGui.Selection.addSelection(self.doc.Name, self.f["Pad1"].Name)
        pump()
        self.assertTrue(cmd.isActive())  # a feature selected: its body
        FreeCADGui.Selection.clearSelection()
        cfg = PC.createTable(self.body, [(self.f["Pad1"], "Length", "thk")])
        self.assertIsNotNone(cfg)
        pump()
        self.assertTrue(cmd.isActive())  # the document has a table
        FreeCADGui.runCommand(NAME)
        pump()
        self.assertFalse(cmd.isActive())  # a task dialog is open

    def test_opening_and_closing_changes_nothing(self):
        self.model()

        def state():
            return (sorted(o.Name for o in self.doc.Objects), list(self.doc.UndoNames), self.gdoc.Modified,
                    [(o.Name, o.ExpressionEngine) for o in self.doc.Objects])

        for with_table in (False, True):
            if with_table:
                PC.createTable(self.body, [(self.f["Pad1"], "Length", "thk"), (self.f["Fillet"], "Radius", "fil")])
                self.doc.recompute()
            self.gdoc.Modified = False
            self.doc.clearUndos()
            before = state()
            panel = self.open()
            pump()
            self.assertEqual(state(), before)
            self.assertTrue(panel.reject())
            pump(5)
            self.assertIsNone(CG.active_panel)
            self.assertFalse(FreeCADGui.Control.activeDialog())
            self.assertEqual(state(), before)

    # ---- building
    def test_empty_panel_lists_dimensions_and_offers_nothing_else(self):
        self.model()
        self.open()
        labels = [self.tree().topLevelItem(i).text(0) for i in range(self.tree().topLevelItemCount())]
        self.assertEqual(labels[:2], ["Sk1: c_w", "Sk1: c_h"])
        self.assertIn("Pad2: Length", labels)
        columns = [self.tree().topLevelItem(i).text(2) for i in range(self.tree().topLevelItemCount())]
        self.assertEqual(len(columns), len(set(columns)))  # c_w of two sketches: the second gets a suffix
        self.assertFalse(self.w(QtWidgets.QPushButton, "addDimensions").isEnabled())
        for name in ("addSuppression", "activate", "addConfiguration", "removeConfiguration", "importTable", "exportTable"):
            self.assertFalse(self.w(QtWidgets.QPushButton, name).isEnabled(), name)
        self.tick("Pad1: Length", "thk")
        self.assertTrue(self.w(QtWidgets.QPushButton, "addDimensions").isEnabled())
        self.tick("Pad1: Length", on=False)
        self.assertFalse(self.w(QtWidgets.QPushButton, "addDimensions").isEnabled())
        self.assertEqual(self.status(), "")

    def test_full_table_through_the_panel(self):
        cfg, first = self.build_through_the_panel()
        self.assertEqual(first, "Default")
        self.assertEqual(list(cfg.Names), ["Default", "M", "B", "N"])
        self.widgets_agree()
        for name, key in (("M", "M"), ("B", "B"), ("N", "N"), ("Default", "S")):
            self.select_row(name)
            self.click("activate")
            self.assertEqual(self.status(), "")
            self.assertEqual(cfg.Active, name)
            self.assertAlmostEqual(self.volume(), VOLUME[key], delta=1e-6)
            self.assertAlmostEqual(self.volume(), closed(ROWS[key]), delta=1e-6)
            self.widgets_agree()
        # a double click on a row name does the same
        self.table().verticalHeader().sectionDoubleClicked.emit(2)
        pump()
        self.assertEqual(cfg.Active, "B")
        self.assertAlmostEqual(self.volume(), VOLUME["B"], delta=1e-6)
        self.widgets_agree()

    def test_every_action_is_one_undo_step(self):
        cfg, _first = self.build_through_the_panel()
        self.doc.clearUndos()
        n = self.doc.UndoCount
        self.select_row("N")
        self.click("activate")
        self.assertEqual(self.doc.UndoCount, n + 1)
        self.edit("M", "len", "61")
        self.assertEqual(self.doc.UndoCount, n + 2)
        self.w(QtWidgets.QLineEdit, "newName").setText("Q")
        self.click("addConfiguration")
        self.assertEqual(self.doc.UndoCount, n + 3)
        self.select_row("Q")
        self.click("removeConfiguration")
        self.assertEqual(self.doc.UndoCount, n + 4)

    # ---- refusals and edits
    def test_a_refused_edit_puts_the_old_text_back(self):
        cfg, _first = self.build_through_the_panel()
        self.select_row("Default")
        self.click("activate")
        before = (self.cell("Default", "fil").text(), self.doc.UndoCount, self.volume())
        for column, text in (("fil", "30"), ("len", "0"), ("len", "abc")):
            old = self.cell("Default", column).text()
            self.edit("Default", column, text)
            self.assertIn("the configuration Default failed", self.status())
            self.assertEqual(self.cell("Default", column).text(), old)
        self.assertEqual((self.cell("Default", "fil").text(), self.doc.UndoCount, self.volume()), before)
        self.edit("Default", "fil", "2")
        self.assertEqual(self.status(), "")
        self.assertEqual(self.cell("Default", "fil").text(), "2 mm")
        self.widgets_agree()
        self.edit("B", "len", "abc")  # another row: only its kind is checked
        self.assertIn("the cell", self.status())
        self.assertEqual(self.cell("B", "len").text(), "80 mm")

    def test_suppression_box_and_row_removal(self):
        cfg, _first = self.build_through_the_panel()
        self.select_row("Default")
        self.click("activate")
        box = self.cell("Default", "SuppressPad2")
        box.setCheckState(Qt.Checked)
        pump()
        self.assertEqual(self.status(), "")
        self.assertAlmostEqual(self.volume(), closed(ROWS["S"][:8] + (1,)), delta=1e-6)
        self.widgets_agree()
        box = self.cell("Default", "SuppressPad2")
        box.setCheckState(Qt.Unchecked)
        pump()
        self.assertAlmostEqual(self.volume(), VOLUME["S"], delta=1e-6)
        self.select_row("Default")
        self.click("removeConfiguration")
        self.assertIn("the active configuration cannot be removed", self.status())
        self.assertEqual(list(cfg.Names), ["Default", "M", "B", "N"])
        self.select_row("M")
        self.click("removeConfiguration")
        self.assertEqual(self.status(), "")
        self.assertEqual(list(cfg.Names), ["Default", "B", "N"])
        self.widgets_agree()
        self.w(QtWidgets.QLineEdit, "newName").setText("B")
        self.click("addConfiguration")
        self.assertIn("appears twice", self.status())
        self.w(QtWidgets.QLineEdit, "newName").setText("")
        self.click("addConfiguration")
        self.assertIn("a configuration needs a name", self.status())

    def test_a_batch_that_is_refused_changes_nothing(self):
        self.model()
        self.open()
        self.tick("Pad1: Length", "thk")
        self.click("addDimensions")
        cfg = self.manager()
        self.doc.clearUndos()
        before = (list(cfg.Columns), self.doc.UndoCount, sorted(cfg.PropertiesList))
        self.tick("Sk1: c_w", "len")
        self.tick("Sk1: c_h", "len")
        self.click("addDimensions")
        self.assertIn("appears twice", self.status())
        self.assertEqual((list(cfg.Columns), self.doc.UndoCount, sorted(cfg.PropertiesList)), before)
        self.tick("Sk1: c_h", "wid")
        self.click("addDimensions")
        self.assertEqual(self.status(), "")
        self.assertEqual(list(cfg.Columns), ["thk", "len", "wid"])
        self.assertEqual(self.doc.UndoCount, 1)

    def test_status_shows_row_problems_and_solid_counts(self):
        cfg, _first = self.build_through_the_panel()
        self.assertEqual(self.status(), "")
        cfg.Table.set("C3", "abc")
        self.doc.recompute()
        self.panel().refresh()
        self.assertTrue(any(line.startswith("M: the cell C3") for line in self.status().splitlines()), self.status())
        cfg.Table.set("C3", "30 mm")
        self.doc.recompute()
        real = PC._bound_bodies

        class Two:
            Solids = [1, 2]

        class Fake:
            Label = "Body"
            Shape = Two()

        PC._bound_bodies = lambda c: {"Body": Fake()}
        try:
            self.panel().refresh()
            self.assertIn("Body has 2 solids", self.status())
        finally:
            PC._bound_bodies = real
        self.panel().refresh()
        self.assertEqual(self.status(), "")

    def test_t0_status_lines_for_a_real_several_solid_body_and_a_bad_row(self):
        cfg, body = two_solid_model(self.doc)
        self.body = body
        self.gdoc.ActiveView.setActiveObject("pdbody", body)
        pump()
        self.open()
        self.assertIn("%s has 2 solids" % body.Label, self.status().splitlines())
        self.doc.getObject("TwoTable").set("B3", "abc")
        self.doc.recompute()
        self.panel().refresh()
        lines = self.status().splitlines()
        self.assertIn("%s has 2 solids" % body.Label, lines)
        self.assertTrue(any(line.startswith("B: the cell B3") for line in lines), self.status())
        self.doc.getObject("TwoTable").set("B3", "14")
        self.doc.recompute()
        self.panel().refresh()
        self.assertEqual(self.status().splitlines(), ["%s has 2 solids" % body.Label])

    # ---- undo, redo, close
    def test_undo_and_redo_refresh_the_panel(self):
        cfg, _first = self.build_through_the_panel()
        self.doc.clearUndos()
        self.select_row("N")
        self.click("activate")
        self.assertIn("N (active)", self.table().verticalHeaderItem(3).text())
        self.doc.undo()
        self.doc.recompute()
        pump()
        self.assertEqual(self.manager().Active, "Default")
        self.widgets_agree()
        self.doc.redo()
        self.doc.recompute()
        pump()
        self.assertEqual(self.manager().Active, "N")
        self.widgets_agree()
        self.w(QtWidgets.QLineEdit, "newName").setText("Q")
        self.click("addConfiguration")
        self.assertEqual(self.table().rowCount(), 5)
        self.doc.undo()
        pump()
        self.assertEqual(self.table().rowCount(), 4)
        self.widgets_agree()
        self.doc.redo()
        pump()
        self.assertEqual(self.table().rowCount(), 5)
        self.widgets_agree()

    def test_undoing_the_table_under_the_panel(self):
        self.model()
        self.open()
        self.tick("Pad1: Length", "thk")
        self.click("addDimensions")
        self.assertIsNotNone(self.manager())
        self.assertEqual(self.table().columnCount(), 1)
        self.doc.undo()
        self.doc.recompute()
        pump()
        self.assertIsNone(self.manager())
        self.widgets_agree()
        self.assertFalse(self.w(QtWidgets.QPushButton, "activate").isEnabled())
        self.doc.redo()
        self.doc.recompute()
        pump()
        self.assertEqual(self.table().columnCount(), 1)
        self.widgets_agree()

    def test_closing_the_panel_removes_the_observer(self):
        self.model()
        panel = self.open()
        self.assertIsNotNone(panel._observer)
        calls = []
        panel.refresh = lambda: calls.append(1)
        observer = panel._observer
        self.assertTrue(panel.reject())
        pump(5)
        self.assertIsNone(panel._observer)
        observer.slotUndoDocument(self.doc)
        self.assertEqual(calls, [])
        self.doc.openTransaction("x")
        self.doc.commitTransaction()
        self.doc.undo()
        self.assertEqual(calls, [])

    def test_closing_the_document_with_the_panel_open(self):
        self.model()
        self.open()
        FreeCAD.closeDocument(self.doc.Name)
        pump(5)
        self.assertIsNone(CG.active_panel)
        self.assertFalse(FreeCADGui.Control.activeDialog())
        self.doc = FreeCAD.newDocument("CfgGui")
        self.gdoc = FreeCADGui.getDocument(self.doc.Name)

    # ---- files
    def test_export_and_import(self):
        cfg, _first = self.build_through_the_panel()
        base = os.path.join(self.tmp, "table")
        CG.choose_save_path = lambda: base
        CG.confirm_overwrite = lambda path: self.fail("nothing to overwrite")
        self.click("exportTable")
        self.assertEqual(self.status(), "")
        path = base + ".csv"
        self.assertTrue(os.path.exists(path))
        text = open(path, newline="").read()
        self.assertEqual(text, PC.exportTable(cfg, os.path.join(self.tmp, "direct.csv")) and open(os.path.join(self.tmp, "direct.csv"), newline="").read())
        # overwrite asks; refused leaves the file
        asked = []
        CG.confirm_overwrite = lambda p: asked.append(p) or False
        open(path, "w").write("keep")
        self.click("exportTable")
        self.assertEqual((asked, open(path).read()), ([path], "keep"))
        CG.confirm_overwrite = lambda p: True
        self.click("exportTable")
        self.assertEqual(open(path, newline="").read(), text)
        # cancel
        CG.choose_save_path = lambda: ""
        CG.choose_open_path = lambda: ""
        self.doc.clearUndos()
        self.click("exportTable")
        self.click("importTable")
        self.assertEqual((self.status(), self.doc.UndoCount), ("", 0))
        # import of the export: one undo step, same table, same volumes
        grid, props = PC._read_grid(cfg.Table), [getattr(cfg, c) for c in cfg.Columns]
        CG.choose_open_path = lambda: path
        self.click("importTable")
        self.assertEqual(self.status(), "")
        self.assertEqual(self.doc.UndoCount, 1)
        self.assertEqual(PC._read_grid(cfg.Table), grid)
        self.assertEqual([getattr(cfg, c) for c in cfg.Columns], props)
        self.widgets_agree()
        self.select_row("B")
        self.click("activate")
        self.assertAlmostEqual(self.volume(), VOLUME["B"], delta=1e-6)
        # an unreadable file
        bad = os.path.join(self.tmp, "bad.csv")
        open(bad, "w").write("name,len\nS,abc\n")
        CG.choose_open_path = lambda: bad
        self.doc.clearUndos()
        self.click("importTable")
        self.assertNotEqual(self.status(), "")
        self.assertEqual(self.doc.UndoCount, 0)
        self.assertEqual(PC._read_grid(cfg.Table), grid)
        CG.choose_open_path = lambda: os.path.join(self.tmp, "missing.csv")
        self.click("importTable")
        self.assertIn(PC.MSG_UNREADABLE, self.status())
        self.widgets_agree()
        # undo of the import
        CG.choose_open_path = lambda: path
        self.click("importTable")
        self.doc.undo()
        self.doc.recompute()
        pump()
        self.assertEqual(PC._read_grid(cfg.Table), grid)
        self.widgets_agree()

    def test_saved_document_reopens_with_the_table(self):
        cfg, _first = self.build_through_the_panel()
        self.select_row("M")
        self.click("activate")
        path = os.path.join(self.tmp, "cfg.FCStd")
        CG.active_panel.reject()
        pump(5)
        self.doc.saveAs(path)
        FreeCAD.closeDocument(self.doc.Name)
        doc = FreeCAD.openDocument(path)
        self.doc = doc
        doc.recompute()
        cfg = PC.managerOf(doc)
        self.assertEqual(cfg.Active, "M")
        self.assertAlmostEqual(doc.getObject("Body").Shape.Volume, VOLUME["M"], delta=1e-6)
        self.assertAlmostEqual(PC.activate(cfg, "B")["bodies"]["Body"], VOLUME["B"], delta=1e-6)

    # ---- one manipulator, one order (repair R2)
    def test_all_fork_commands_have_one_manipulator_and_one_order(self):
        import PartDesignFeaturesGui as FG
        import PartDesignLibraryGui as LG
        import PartDesignMultibodyGui as MG
        import PartDesignWrapGui as WG

        for module in (FG, WG, LG, CG):
            self.assertFalse(hasattr(module, "_manipulator"), module.__name__)
        self.assertIsNotNone(MG._manipulator)
        order = [n for m in (MG, FG, WG, LG, CG) for n, _c in m.COMMANDS]
        self.assertEqual(MG._Manipulator.names, order)
        FreeCADGui.activateWorkbench("PartDesignWorkbench")
        pump()
        texts = [FreeCADGui.Command.get(n).getInfo()["menuText"] for n in order]
        mw = FreeCADGui.getMainWindow()
        bars = [t for t in mw.findChildren(QtWidgets.QToolBar) if all(any(a.text() == x for a in t.actions()) for x in texts)]
        self.assertEqual([t.windowTitle() for t in bars], ["Part Design Modeling Features"])
        self.assertEqual([a.text() for a in bars[0].actions() if a.text() in texts], texts)
        found = []
        for top in mw.menuBar().actions():
            menu = top.menu()
            if menu is not None and all(any(a.text() == x for a in menu.actions()) for x in texts):
                found.append([a.text() for a in menu.actions() if a.text() in texts])
        self.assertEqual(found, [texts])
