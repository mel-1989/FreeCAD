# SPDX-License-Identifier: LGPL-2.1-or-later
"""Configurations command and panel for PartDesign (cad-fork G15 slice 7b).

One command, ``PartDesign_Configurations`` (registered when this module is imported, placed after
``PartDesign_InsertLibrary`` by a workbench manipulator, no C++), opens ``ConfigurationsPanel``. The panel is live:
every action is one undo step made through the headless calls of ``PartDesignConfigurations`` (``createTable``,
``addDimensions``, ``addSuppression``, ``addConfiguration``, ``removeConfiguration``, ``setCell``, ``activate``,
``importTableStep`` and ``exportTable``), the only dialog button is Close, and opening or closing it changes nothing.
The panel keeps no document object between refreshes (it asks for the manager each time), so undo and redo, which
refresh it through a document observer, can remove and bring back the table under it. The observer is added in
``show`` and removed on every way out (Close, ``reject``, ``abandon``, a closed document).

Test seams: ``active_panel`` is the open panel (None otherwise) with ``.form`` and ``.reject()`` and its widgets
findable by object name; ``choose_open_path()``, ``choose_save_path()`` and ``confirm_overwrite(path)`` are the
dialogs the panel calls through this module, so tests replace them.

Public sources (no software read): generic design-table practice from public CAD documentation; FreeCAD's own
Python task panel, document observer and workbench manipulator code (``Gui.Control.showDialog``,
``FreeCAD.addDocumentObserver``, ``Gui.addWorkbenchManipulator``) and the Qt documentation.
"""

import os
import re

import FreeCAD
import FreeCADGui as Gui
from PySide import QtCore, QtWidgets

import PartDesignConfigurations as PC
import PartDesignFeaturesGui as FG
import PartDesignMultibodyGui as MG

active_panel = None

TITLE = "Configurations"
Qt = QtCore.Qt


def _tr(text):
    return QtCore.QCoreApplication.translate("PartDesign_Configurations", text)


# ----------------------------------------------------------------------------------------------
# Dialogs (replaced by the tests)
# ----------------------------------------------------------------------------------------------


def choose_open_path():
    """Ask for a CSV file to import; "" when the dialog is cancelled."""
    path, _filter = QtWidgets.QFileDialog.getOpenFileName(
        Gui.getMainWindow(), _tr("Import configuration table"), "", _tr("Table files (*.csv *.txt);;All files (*)")
    )
    return path or ""


def choose_save_path():
    """Ask for the CSV file to export to; "" when the dialog is cancelled."""
    path, _filter = QtWidgets.QFileDialog.getSaveFileName(
        Gui.getMainWindow(),
        _tr("Export configuration table"),
        "",
        _tr("Table files (*.csv)"),
        "",
        QtWidgets.QFileDialog.DontConfirmOverwrite,  # confirm_overwrite asks, once, for the final path
    )
    return path or ""


def confirm_overwrite(path):
    """Ask whether the file ``path`` may be replaced; True for yes."""
    answer = QtWidgets.QMessageBox.question(
        Gui.getMainWindow(), _tr(TITLE), _tr("%s already exists. Replace it?") % os.path.basename(path)
    )
    return answer == QtWidgets.QMessageBox.Yes


# ----------------------------------------------------------------------------------------------
# Relays (real QObject slots, as in the other PartDesign panels)
# ----------------------------------------------------------------------------------------------


class _Relay(QtCore.QObject):
    def __init__(self, callback, parent):
        super().__init__(parent)
        self._callback = callback

    @QtCore.Slot()
    def on_none(self):
        self._callback()

    @QtCore.Slot(int)
    def on_int(self, value):
        self._callback(value)

    @QtCore.Slot(QtWidgets.QTableWidgetItem)
    def on_cell(self, item):
        self._callback(item)

    @QtCore.Slot(QtWidgets.QTreeWidgetItem, int)
    def on_tree(self, item, column):
        self._callback(item, column)

    @QtCore.Slot(QtWidgets.QListWidgetItem)
    def on_list(self, item):
        self._callback(item)

    @QtCore.Slot(str)
    def on_text(self, text):
        self._callback()

    @QtCore.Slot(bool)
    def on_bool(self, checked):
        self._callback()


class _Observer:
    """Refreshes the panel after undo and redo; closes it when its document goes."""

    def __init__(self, panel):
        self.panel = panel

    def slotUndoDocument(self, doc):
        self.panel.document_changed(doc)

    def slotRedoDocument(self, doc):
        self.panel.document_changed(doc)

    def slotDeletedDocument(self, doc):
        QtCore.QTimer.singleShot(0, self.panel.check_document)


def _proposal(path):
    base = re.sub(r"\W", "_", path.split(".")[-1]) or "value"
    return base if re.match(r"[A-Za-z_]", base) else "_" + base


def _text_of(contents):
    t = contents.strip()
    return t[1:].strip() if t.startswith("=") else t


# ----------------------------------------------------------------------------------------------
# Panel
# ----------------------------------------------------------------------------------------------


class ConfigurationsPanel:
    def __init__(self, doc, body=None):
        global active_panel
        self.docname = doc.Name
        self.gdoc = Gui.getDocument(doc.Name)
        self.body0 = body.Name if body is not None else None
        self.done = False
        self._busy = True
        self._message = ""
        self._observer = None
        self._relays = []
        self._rows = []  # configuration names, by table row
        self._cols = []  # column names, by table column
        self._dims = {}  # (object name, path) -> (checked, column name)
        self._shown = set()
        self._ticks = {}  # feature name -> checked
        self._build_form()
        active_panel = self
        self._busy = False
        self.refresh()

    # ---- form
    def _relay(self, callback):
        relay = _Relay(callback, self.form)
        self._relays.append(relay)
        return relay

    def _button(self, name, text, tip, callback):
        button = QtWidgets.QPushButton(_tr(text), self.form)
        button.setObjectName(name)
        button.setAccessibleName(_tr(text))
        button.setToolTip(_tr(tip))
        button.clicked.connect(self._relay(callback).on_bool)
        return button

    def _build_form(self):
        form = QtWidgets.QWidget()
        form.setObjectName("PartDesign_ConfigurationsPanel")
        form.setWindowTitle(_tr(TITLE))
        self.form = form
        box = QtWidgets.QVBoxLayout(form)

        box.addWidget(QtWidgets.QLabel(_tr("Dimensions of the body (tick the ones the table should drive)"), form))
        self.w_dims = QtWidgets.QTreeWidget(form)
        self.w_dims.setObjectName("dimensions")
        self.w_dims.setAccessibleName(_tr("Dimensions"))
        self.w_dims.setToolTip(_tr("Each ticked dimension becomes a column of the table, named in the last column"))
        self.w_dims.setHeaderLabels([_tr("Dimension"), _tr("Value"), _tr("Column")])
        self.w_dims.setRootIsDecorated(False)
        self.w_dims.setMaximumHeight(150)
        self.w_dims.itemChanged.connect(self._relay(self._dim_changed).on_tree)
        box.addWidget(self.w_dims)
        self.w_add_dims = self._button(
            "addDimensions", "Add dimensions", "Start the table from the ticked dimensions, or add them as columns", self._add_dimensions
        )
        box.addWidget(self.w_add_dims)

        box.addWidget(QtWidgets.QLabel(_tr("Features the table can suppress"), form))
        self.w_features = QtWidgets.QListWidget(form)
        self.w_features.setObjectName("features")
        self.w_features.setAccessibleName(_tr("Features"))
        self.w_features.setToolTip(_tr("The solid features after the first that no column suppresses yet"))
        self.w_features.setMaximumHeight(90)
        self.w_features.itemChanged.connect(self._relay(self._feature_changed).on_list)
        box.addWidget(self.w_features)
        self.w_add_sup = self._button(
            "addSuppression", "Add suppression", "Add a suppression column for the ticked features", self._add_suppression
        )
        box.addWidget(self.w_add_sup)

        box.addWidget(QtWidgets.QLabel(_tr("Configurations"), form))
        self.w_table = QtWidgets.QTableWidget(form)
        self.w_table.setObjectName("table")
        self.w_table.setAccessibleName(_tr("Configuration table"))
        self.w_table.setToolTip(_tr("One row per configuration; edit a cell to change it, double-click a row name to activate it"))
        self.w_table.itemChanged.connect(self._relay(self._cell_changed).on_cell)
        self.w_table.verticalHeader().sectionDoubleClicked.connect(self._relay(self._header_double_clicked).on_int)
        box.addWidget(self.w_table)

        self.w_activate = self._button("activate", "Activate", "Make the current row the active configuration", self._activate)
        box.addWidget(self.w_activate)

        row = QtWidgets.QHBoxLayout()
        self.w_name = QtWidgets.QLineEdit(form)
        self.w_name.setObjectName("newName")
        self.w_name.setAccessibleName(_tr("New configuration name"))
        self.w_name.setToolTip(_tr("The name of the configuration to add"))
        self.w_name.setPlaceholderText(_tr("New configuration name"))
        row.addWidget(self.w_name)
        self.w_add_cfg = self._button(
            "addConfiguration", "Add configuration", "Add a copy of the current row under this name", self._add_configuration
        )
        self.w_remove = self._button(
            "removeConfiguration", "Remove configuration", "Remove the current row", self._remove_configuration
        )
        row.addWidget(self.w_add_cfg)
        row.addWidget(self.w_remove)
        box.addLayout(row)

        row = QtWidgets.QHBoxLayout()
        self.w_import = self._button("importTable", "Import...", "Replace the table by a CSV file", self._import)
        self.w_export = self._button("exportTable", "Export...", "Write the table as a CSV file", self._export)
        row.addWidget(self.w_import)
        row.addWidget(self.w_export)
        box.addLayout(row)

        self.status = QtWidgets.QLabel(form)
        self.status.setObjectName("status")
        self.status.setAccessibleName(_tr("Status"))
        self.status.setWordWrap(True)
        box.addWidget(self.status)

    # ---- task panel protocol
    def getStandardButtons(self):
        return QtWidgets.QDialogButtonBox.Close

    def isAllowedAlterDocument(self):
        return True

    def show(self):
        try:
            Gui.Control.showDialog(self)
            if self._observer is None:
                self._observer = _Observer(self)
                FreeCAD.addDocumentObserver(self._observer)
        except Exception:
            self.reject()
            raise

    def accept(self):
        return self.reject()

    def reject(self):
        self._finish()
        return True

    def abandon(self):
        self._finish()

    def _finish(self):
        global active_panel
        self.done = True
        if self._observer is not None:
            try:
                FreeCAD.removeDocumentObserver(self._observer)
            except Exception:
                pass
            self._observer = None
        if active_panel is self:
            active_panel = None
        QtCore.QTimer.singleShot(0, self._close_dialog)

    def _close_dialog(self):
        # a direct call of reject() leaves the dialog on screen; the framework removes it first
        if active_panel is None and Gui.Control.activeDialog():
            try:
                Gui.Control.closeDialog()
            except Exception:
                pass

    def check_document(self):
        if self.done:
            return
        try:
            gone = self.docname not in FreeCAD.listDocuments()
        except Exception:
            gone = True
        if gone:
            self.abandon()

    def document_changed(self, doc):
        """Undo or redo happened somewhere: refresh when it was this document."""
        if self.done:
            return
        try:
            if doc.Name != self.docname:
                return
        except Exception:
            return
        self._message = ""
        try:
            self.refresh()
        except Exception as e:
            FreeCAD.Console.PrintError("%s: %s\n" % (TITLE, e))

    # ---- what the panel looks at
    def _doc(self):
        return FreeCAD.listDocuments().get(self.docname)

    def _target(self, doc, cfg):
        """The body of the first selected object, else the active body, else the first bound body."""
        body = FG._selected_body()
        if body is None or body.Document != doc:
            body = FG._active_body()
        if body is None or body.Document != doc:
            body = None
            if cfg is not None:
                try:
                    bodies = list(PC._bound_bodies(cfg).values())
                except Exception:
                    bodies = []
                body = bodies[0] if bodies else None
            if body is None and self.body0 is not None:
                body = doc.getObject(self.body0)
        return body

    # ---- refresh
    def refresh(self):
        if self.done:
            return
        doc = self._doc()
        if doc is None:
            self.abandon()
            return
        self._busy = True
        try:
            cfg = PC.managerOf(doc)
            body = self._target(doc, cfg)
            self._show_dimensions(doc, cfg, body)
            self._show_features(cfg, body)
            self._show_table(doc, cfg)
            self._show_buttons(cfg, body)
            self.status.setText(self._message or self._warnings(cfg))
        finally:
            self._busy = False

    def _distinct(self, doc, name, taken):
        n, i = name, 1
        while n in taken or PC._name_problem(doc, n):
            i += 1
            n = "%s_%d" % (name, i)
        return n

    def _show_dimensions(self, doc, cfg, body):
        dims = PC.dimensions(body) if body is not None else []
        taken = set(cfg.Columns) if cfg is not None else set()
        tree = self.w_dims
        tree.blockSignals(True)
        try:
            tree.clear()
            keep = {}
            for obj, path, kind, value in dims:
                key = (obj.Name, path)
                checked, column = self._dims.get(key, (False, ""))
                if not column or column in taken:
                    column = self._distinct(doc, _proposal(path), taken)
                taken.add(column)
                unit = " mm" if kind == "length" else " deg"
                item = QtWidgets.QTreeWidgetItem(["%s: %s" % (obj.Label, path.replace("Constraints.", "")), "%s%s" % (PC._fmt(value), unit), column])
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsEditable)
                item.setCheckState(0, Qt.Checked if checked else Qt.Unchecked)
                item.setData(0, Qt.UserRole, "%s\n%s" % key)
                tree.addTopLevelItem(item)
                keep[key] = (checked, column)
            self._dims = keep
            for i in range(3):
                tree.resizeColumnToContents(i)
        finally:
            tree.blockSignals(False)

    def _show_features(self, cfg, body):
        names = []
        if body is not None:
            bound = {f.Name for f in PC._suppression_bindings(cfg)} if cfg is not None else set()
            first = PC._first_solid(body)
            for o in body.Group:
                if o.isDerivedFrom("PartDesign::Feature") and "Suppressed" in o.PropertiesList and o != first and o.Name not in bound:
                    names.append(o)
        w = self.w_features
        w.blockSignals(True)
        try:
            w.clear()
            ticks = {}
            for o in names:
                item = QtWidgets.QListWidgetItem(o.Label)
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                on = self._ticks.get(o.Name, False)
                item.setCheckState(Qt.Checked if on else Qt.Unchecked)
                item.setData(Qt.UserRole, o.Name)
                w.addItem(item)
                ticks[o.Name] = on
            self._ticks = ticks
        finally:
            w.blockSignals(False)

    def _show_table(self, doc, cfg):
        t = self.w_table
        row0, col0 = t.currentRow(), max(t.currentColumn(), 0)
        was = self._rows[row0] if 0 <= row0 < len(self._rows) else None
        t.blockSignals(True)
        try:
            t.clear()
            if cfg is None or cfg.Table is None:
                self._rows, self._cols = [], []
                t.setRowCount(0)
                t.setColumnCount(0)
                return
            grid = PC._read_grid(cfg.Table)
            self._rows = list(cfg.Names)
            self._cols = list(cfg.Columns)
            t.setRowCount(len(self._rows))
            t.setColumnCount(len(self._cols))
            t.setHorizontalHeaderLabels(self._cols)
            bold = t.font()
            bold.setBold(True)
            for r, name in enumerate(self._rows):
                active = name == cfg.Active
                head = QtWidgets.QTableWidgetItem("%s (active)" % name if active else name)
                if active:
                    head.setFont(bold)
                t.setVerticalHeaderItem(r, head)
                for c, column in enumerate(self._cols):
                    text = _text_of(grid.get(PC._address(c + 2, r + 2), ""))
                    item = QtWidgets.QTableWidgetItem()
                    if column.startswith("Suppress"):
                        item.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                        item.setCheckState(Qt.Checked if text not in ("", "0") else Qt.Unchecked)
                    else:
                        item.setText(text)
                    if active:
                        item.setFont(bold)
                    t.setItem(r, c, item)
            if self._rows:
                r = self._rows.index(was) if was in self._rows else 0
                t.setCurrentCell(r, min(col0, max(len(self._cols) - 1, 0)) if self._cols else 0)
            t.resizeColumnsToContents()
        finally:
            t.blockSignals(False)

    def _show_buttons(self, cfg, body):
        has = cfg is not None
        self.w_add_dims.setEnabled(self._checked_dims() != [] and (has or body is not None))
        self.w_add_sup.setEnabled(has and self._checked_features() != [])
        for w in (self.w_activate, self.w_add_cfg, self.w_remove, self.w_import, self.w_export):
            w.setEnabled(has)
        self.w_activate.setEnabled(has and self._current_row() is not None)
        self.w_remove.setEnabled(has and self._current_row() is not None)

    def _warnings(self, cfg):
        if cfg is None:
            return ""
        lines = []
        try:
            for body in PC._bound_bodies(cfg).values():
                count = len(body.Shape.Solids)
                if count != 1:
                    lines.append("%s has %d solids" % (body.Label, count))
            for name, problems in PC.checkConfigurations(cfg)["rows"].items():
                for problem in problems:
                    lines.append("%s: %s" % (name, problem))
        except Exception as e:
            lines.append(str(e))
        return "\n".join(lines)

    # ---- reading the widgets
    def _checked_dims(self):
        out = []
        doc = self._doc()
        for i in range(self.w_dims.topLevelItemCount()):
            item = self.w_dims.topLevelItem(i)
            if item.checkState(0) == Qt.Checked and doc is not None:
                name, path = item.data(0, Qt.UserRole).split("\n", 1)
                obj = doc.getObject(name)
                if obj is not None:
                    out.append((obj, path, item.text(2).strip()))
        return out

    def _checked_features(self):
        doc = self._doc()
        out = []
        for i in range(self.w_features.count()):
            item = self.w_features.item(i)
            if item.checkState() == Qt.Checked and doc is not None:
                obj = doc.getObject(item.data(Qt.UserRole))
                if obj is not None:
                    out.append(obj)
        return out

    def _current_row(self):
        r = self.w_table.currentRow()
        return self._rows[r] if 0 <= r < len(self._rows) else None

    # ---- actions
    def _act(self, work):
        """Run ``work``; a refusal or any other exception becomes the status text and nothing escapes."""
        if self.done or self._busy:
            return False
        self._message = ""
        ok = True
        try:
            work()
        except Exception as e:
            self._message = str(e) or type(e).__name__
            ok = False
        if not self.done:
            self.refresh()
        return ok

    def _dim_changed(self, item, column):
        if self._busy or self.done:
            return
        key = tuple(item.data(0, Qt.UserRole).split("\n", 1))
        self._dims[key] = (item.checkState(0) == Qt.Checked, item.text(2).strip())
        self._update_buttons()

    def _feature_changed(self, item):
        if self._busy or self.done:
            return
        self._ticks[item.data(Qt.UserRole)] = item.checkState() == Qt.Checked
        self._update_buttons()

    def _update_buttons(self):
        doc = self._doc()
        if doc is not None:
            cfg = PC.managerOf(doc)
            self._show_buttons(cfg, self._target(doc, cfg))

    def _add_dimensions(self, *_args):
        def work():
            doc = self._doc()
            cfg = PC.managerOf(doc)
            items = self._checked_dims()
            if cfg is None:
                body = self._target(doc, cfg)
                if body is None:
                    raise ValueError(_tr("there is no body to take dimensions from"))
                PC.createTable(body, items)
            else:
                PC.addDimensions(cfg, items)
            self._dims = {}

        self._act(work)

    def _add_suppression(self, *_args):
        def work():
            doc = self._doc()
            cfg = PC.managerOf(doc)
            features = self._checked_features()
            if cfg is None or not features:
                return
            PC.addSuppression(cfg, features, "Suppress" + features[0].Name)
            self._ticks = {}

        self._act(work)

    def _cell_changed(self, item):
        if self._busy or self.done:
            return

        def work():
            r, c = item.row(), item.column()
            if not (0 <= r < len(self._rows) and 0 <= c < len(self._cols)):
                return
            column = self._cols[c]
            if column.startswith("Suppress"):
                text = "1" if item.checkState() == Qt.Checked else "0"
            else:
                text = item.text()
            PC.setCell(PC.managerOf(self._doc()), self._rows[r], column, text)

        self._act(work)

    def _activate_row(self, name):
        def work():
            PC.activate(PC.managerOf(self._doc()), name)

        self._act(work)

    def _activate(self, *_args):
        name = self._current_row()
        if name is not None:
            self._activate_row(name)

    def _header_double_clicked(self, row):
        if self._busy or self.done:
            return
        if 0 <= row < len(self._rows):
            self._activate_row(self._rows[row])

    def _add_configuration(self, *_args):
        def work():
            cfg = PC.managerOf(self._doc())
            name = self.w_name.text().strip()
            PC.addConfiguration(cfg, name, self._current_row())
            self.w_name.clear()

        self._act(work)

    def _remove_configuration(self, *_args):
        name = self._current_row()
        if name is None:
            return

        def work():
            PC.removeConfiguration(PC.managerOf(self._doc()), name)

        self._act(work)

    def _import(self, *_args):
        def work():
            path = choose_open_path()
            if not path:
                return
            PC.importTableStep(PC.managerOf(self._doc()), path)

        self._act(work)

    def _export(self, *_args):
        def work():
            path = choose_save_path()
            if not path:
                return
            if not path.lower().endswith(".csv"):
                path += ".csv"
            if os.path.exists(path) and not confirm_overwrite(path):
                return
            PC.exportTable(PC.managerOf(self._doc()), path)

        self._act(work)


# ----------------------------------------------------------------------------------------------
# Command
# ----------------------------------------------------------------------------------------------


def _target_body():
    return FG._selected_body() or FG._active_body()


class _ConfigurationsCommand(MG._Command):
    pixmap = "PartDesign_Configurations"
    menu = "Configurations..."
    tip = "Drive the dimensions and suppressed features of a body from a table of named configurations, and switch, edit, import and export them"
    status = "Open the configurations panel for the body"

    def _rule(self):
        doc = Gui.ActiveDocument.Document
        return PC.managerOf(doc) is not None or _target_body() is not None

    def Activated(self):
        doc = Gui.ActiveDocument.Document
        panel = ConfigurationsPanel(doc, _target_body())
        panel.show()


COMMANDS = (("PartDesign_Configurations", _ConfigurationsCommand),)


class _Manipulator:
    """Appends the command after PartDesign_InsertLibrary in the Modeling Features toolbar and the Part Design menu."""

    toolbar = "Part Design Modeling Features"

    def modifyToolBars(self):
        return [{"append": name, "toolBar": self.toolbar} for name, _cls in COMMANDS]

    def modifyMenuBar(self):
        out, anchor = [], "PartDesign_InsertLibrary"
        for name, _cls in COMMANDS:
            out.append({"insert": name, "menuItem": anchor, "after": ""})
            anchor = name
        return out


_manipulator = None


def register():
    global _manipulator
    for name, cls in COMMANDS:
        Gui.addCommand(name, cls())
    if _manipulator is None:
        _manipulator = _Manipulator()
        Gui.addWorkbenchManipulator(_manipulator)


register()
