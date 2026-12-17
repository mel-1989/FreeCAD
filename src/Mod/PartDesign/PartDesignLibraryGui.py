# SPDX-License-Identifier: LGPL-2.1-or-later
"""Library feature commands and insert panel for PartDesign (cad-fork G15 slice 6b).

Two commands (registered when this module is imported, placed after ``PartDesign_SubtractiveBoundary`` by a
workbench manipulator, no C++): ``PartDesign_SaveLibrary`` writes the selected features to a library file
(``PartDesignLibrary.exportLibrary``) and ``PartDesign_InsertLibrary`` opens ``LibraryPanel`` on a body to insert
the group of a library file (``PartDesignLibrary.insertLibraryHeld``).

The panel is one undo transaction, ``Insert library feature``. While the preview is on and every face role has a
pick, the group is really inserted in the document inside that transaction; every change aborts the transaction,
opens it again and inserts the group once more, so the result never depends on how many changes came before. OK
commits what is in (inserting it first when the preview is off), Cancel aborts and restores the modified flag
and every visibility. While the panel is open a selection gate admits a planar face of
a feature that was in the target body before the panel opened (at ``Face``) or a vertex of such a feature (at
``Position``). Test seams: ``active_panel`` is the open panel (None otherwise) with ``.form``, ``.inserted``,
``.accept()`` and ``.reject()``; ``choose_open_path()``, ``choose_save_path()`` and ``report(text)`` are the
dialogs the commands call through this module, so tests replace them.

Public sources (no software read): generic library-feature practice from public CAD documentation; FreeCAD's own
Python task panel, selection gate and workbench manipulator code (``Gui.Control.showDialog``,
``Gui.Selection.addSelectionGate``, ``Gui.addWorkbenchManipulator``) and the Qt documentation.
"""

import os

import FreeCAD
import FreeCADGui as Gui
from PySide import QtCore, QtWidgets

import PartDesignFeaturesGui as FG
import PartDesignLibrary as PL
import PartDesignMultibody as MB
import PartDesignMultibodyGui as MG

LIBRARY_PICK_FOR = ("Face", "Position")
RANGE = 1.0e6
MSG_PICK = "pick a planar face for %s"
TITLE = "Library feature"


def _tr(text):
    return QtCore.QCoreApplication.translate("PartDesign_Library", text)


def __getattr__(name):
    """``active_panel`` is the open library panel, read from the shared panel slot so it cannot drift."""
    if name == "active_panel":
        panel = FG.active_panel
        return panel if isinstance(panel, LibraryPanel) else None
    raise AttributeError("module %r has no attribute %r" % (__name__, name))


# ----------------------------------------------------------------------------------------------
# Dialogs (replaced by the tests)
# ----------------------------------------------------------------------------------------------


def choose_open_path():
    """Ask for a library file to insert; "" when the dialog is cancelled."""
    path, _filter = QtWidgets.QFileDialog.getOpenFileName(
        Gui.getMainWindow(), _tr("Insert library feature"), "", _tr("Library files (*.FCStd)")
    )
    return path or ""


def choose_save_path():
    """Ask for the file to write a library to; "" when the dialog is cancelled."""
    path, _filter = QtWidgets.QFileDialog.getSaveFileName(
        Gui.getMainWindow(), _tr("Save as library feature"), "", _tr("Library files (*.FCStd)")
    )
    return path or ""


def confirm_overwrite(path):
    """Ask whether the file ``path`` may be replaced; True for yes."""
    answer = QtWidgets.QMessageBox.question(
        Gui.getMainWindow(), _tr(TITLE), _tr("%s already exists. Replace it?") % os.path.basename(path)
    )
    return answer == QtWidgets.QMessageBox.Yes


def report(text):
    """Show a refusal or an error to the user."""
    FreeCAD.Console.PrintError("%s: %s\n" % (TITLE, text))
    try:
        QtWidgets.QMessageBox.warning(Gui.getMainWindow(), _tr(TITLE), text)
    except Exception:
        pass


# ----------------------------------------------------------------------------------------------
# Panel
# ----------------------------------------------------------------------------------------------


class _TextRelay(QtCore.QObject):
    def __init__(self, callback, parent):
        super().__init__(parent)
        self._callback = callback

    @QtCore.Slot(str)
    def on_text(self, text):
        self._callback()


def _parameter_widget_kind(typeid, value):
    """The editor a parameter gets: ``(kind, suffix)`` with kind one of bool, int, float, text."""
    if isinstance(value, bool):
        return "bool", ""
    if isinstance(value, str):
        return "text", ""
    if "Angle" in typeid:
        return "float", " \u00b0"
    if "Length" in typeid or "Distance" in typeid:
        return "float", " mm"
    if isinstance(value, int) and "Float" not in typeid and "Quantity" not in typeid:
        return "int", ""
    return "float", ""


class LibraryPanel(FG._Panel):
    title = "Insert library feature"
    ask = "pick a planar face"
    gate_reason = "Pick a planar face (or, at Position, a vertex) of a feature of this body, as named in Pick for"

    def __init__(self, body, path, selected=None):
        # reading the library opens and closes a hidden document, which clears the selection: take it first
        self.selected = list(selected) if selected is not None else _selected_picks()
        self.path = str(path)
        info = PL.readLibrary(self.path)
        self.face_roles = [name for name, kind in info["roles"] if kind == "planar-face"]
        self.parameters = PL.libraryParameters(self.path)
        self.picks = {}  # role -> (object, "FaceN")
        self.pos = None  # (object, "VertexN") or None
        self.inserted = []
        self.message = ""
        self.row = 0
        self._key = None  # what the group in the document was built from
        self._used = False  # the transaction holds something an abort must remove
        self._editors = {}
        self._initial = {}
        self.before = {o.Name for o in body.Group}
        super().__init__(body, None)

    def _transaction_name(self):
        return self.title

    # ---- form
    def _build_form(self):
        self._begin_form()
        self.w_roles = QtWidgets.QListWidget(self.form)
        self.w_roles.setObjectName("roles")
        self.w_roles.setAccessibleName(_tr("Faces"))
        self.w_roles.setToolTip(_tr("One row per face the library needs; the current row is the one the next pick fills"))
        self.w_roles.setMaximumHeight(90)
        relay = FG._Relay(self._role_row_changed, self.w_roles)
        self.w_roles.currentRowChanged.connect(relay.on_int)
        self._relays.append(relay)
        self.w_roles.itemClicked.connect(lambda _item: self._role_row_changed())
        self._add_row("Faces", self.w_roles)
        self.w_pick = self._combo("pickFor", "Pick for", "Where the next pick in the 3D view or the tree goes", list(LIBRARY_PICK_FOR))
        self.w_position = self._reference_field("position", "Position", "The vertex the group is placed at, empty for the library's own origin")
        self.w_clear = QtWidgets.QPushButton(_tr("Clear position"), self.form)
        self.w_clear.setObjectName("positionClear")
        self.w_clear.setAccessibleName(_tr("Clear position"))
        self.w_clear.setToolTip(_tr("Forget the position vertex"))
        self.w_clear.clicked.connect(self._clear_position)
        self.layout.addRow(self.w_clear)
        self.w_x = self._spin("offsetX", "Offset X", "Move the group along the face's x axis", 0.0, lo=-RANGE, hi=RANGE)
        self.w_y = self._spin("offsetY", "Offset Y", "Move the group along the face's y axis", 0.0, lo=-RANGE, hi=RANGE)
        for name, typeid, value in self.parameters:
            self._parameter(name, typeid, value)
        self.w_preview = self._check("preview", "Preview", "Show the group inserted in the document while the panel is open", True, self._changed)
        self._end_form()

    def _parameter(self, name, typeid, value):
        kind, suffix = _parameter_widget_kind(typeid, value)
        object_name = "param_" + name.replace(".", "_")
        label = name if sum(1 for n, _t, _v in self.parameters if n.split(".")[-1] == name.split(".")[-1]) > 1 else name.split(".")[-1]
        tip = "The library's parameter " + name
        if kind == "float":
            widget = self._spin(object_name, label, tip, float(value), suffix=suffix, lo=-RANGE, hi=RANGE)
            self._initial[name] = widget.value()
        elif kind == "int":
            widget = QtWidgets.QSpinBox(self.form)
            widget.setObjectName(object_name)
            widget.setRange(-2147483647, 2147483647)
            widget.setValue(int(value))
            widget.setAccessibleName(_tr(label))
            widget.setToolTip(_tr(tip))
            widget.setKeyboardTracking(False)
            relay = FG._Relay(self._changed, widget)
            widget.valueChanged.connect(relay.on_int)
            self._relays.append(relay)
            self._add_row(label, widget)
            self._initial[name] = widget.value()
        elif kind == "bool":
            widget = self._check(object_name, label, tip, bool(value), self._changed)
            self._initial[name] = widget.isChecked()
        else:
            widget = QtWidgets.QLineEdit(self.form)
            widget.setObjectName(object_name)
            widget.setText(str(value))
            widget.setAccessibleName(_tr(label))
            widget.setToolTip(_tr(tip))
            relay = _TextRelay(self._changed, widget)
            widget.textChanged.connect(relay.on_text)
            self._relays.append(relay)
            self._add_row(label, widget)
            self._initial[name] = widget.text()
        self._editors[name] = (kind, widget)

    def _changed_params(self):
        """Only the parameters whose editor differs from the library's value."""
        out = {}
        for name, (kind, widget) in self._editors.items():
            value = widget.isChecked() if kind == "bool" else widget.text() if kind == "text" else widget.value()
            if value != self._initial[name]:
                out[name] = value
        return out

    # ---- roles, position
    def _pick_for(self):
        return LIBRARY_PICK_FOR[max(0, self.w_pick.currentIndex())]

    def _unfilled(self):
        return [r for r in self.face_roles if r not in self.picks]

    def _role_row_changed(self):
        if self._busy or self.done:
            return
        self.row = self.w_roles.currentRow()
        self._quiet(self.w_pick, self.w_pick.setCurrentIndex, 0)  # the next pick is meant for this row
        if self.inserted:
            self._quiet(self.w_preview, self.w_preview.setChecked, False)
            self.refresh()

    def _clear_position(self):
        if self._busy or self.done:
            return
        self.pos = None
        self.refresh()

    # ---- gate and picks
    def _usable(self, obj):
        return obj is not None and obj.Name in self.before and obj in list(self.body.Group) and getattr(obj, "Shape", None) is not None

    def admits(self, obj, sub):
        target, elem = FG._resolve(obj, sub)
        if not self._usable(target) or not elem or target.Shape.isNull():
            return False
        if self._pick_for() == "Face":
            if not self.face_roles or not elem.startswith("Face"):
                return False
            return PL._is_planar_face(PL._element(target.Shape, elem))
        if not elem.startswith("Vertex") or not self.face_roles:
            return False
        vertex = PL._element(target.Shape, elem)
        return vertex is not None and vertex.ShapeType == "Vertex"

    def take(self, obj, sub):
        target, elem = FG._resolve(obj, sub)
        if self._pick_for() == "Face":
            unfilled = self._unfilled()
            row = self.w_roles.currentRow()
            if 0 <= row < len(self.face_roles):
                role = self.face_roles[row]
            elif unfilled:
                role = unfilled[0]
            else:
                role = self.face_roles[0]
            if self.inserted:
                self._quiet(self.w_preview, self.w_preview.setChecked, False)
            self.picks[role] = (target, elem)
            later = [i for i, r in enumerate(self.face_roles) if r not in self.picks]
            after = [i for i in later if i > self.face_roles.index(role)]
            self.row = (after or later or [self.face_roles.index(role)])[0]
            if not later:
                self._quiet(self.w_pick, self.w_pick.setCurrentIndex, 1)
            return True
        self.pos = (target, elem)
        return True

    def _take_selection(self):
        """The faces selected before the command fill the roles in order (then a vertex the position)."""
        taken = False
        for obj, sub in self.selected:
            try:
                if self.admits(obj, sub):
                    taken = self.take(obj, sub) or taken
            except Exception:
                pass
        if taken:
            QtCore.QTimer.singleShot(0, self._clear_selection)

    # ---- the insert
    def _snapshot_restore(self):
        for name, vis in self.visibility0.items():
            FG._set_visible(self.doc.getObject(name), vis)

    def _reset_transaction(self):
        """Take everything the panel inserted out again: abort the transaction and open it afresh."""
        self.inserted = []
        if not self._used:
            return
        if self.doc.HasPendingTransaction:
            self.doc.abortTransaction()
        self.doc.openTransaction(self._transaction_name())
        self._used = False
        try:
            self.doc.recompute()
        except Exception:
            pass
        self._snapshot_restore()

    def _insert_now(self):
        """Insert the group; the message of a refusal, else ''."""
        picks = {role: self.picks[role] for role in self.face_roles}
        self._used = True
        try:
            out = PL.insertLibraryHeld(
                self.body, self.path, picks=picks, params=self._changed_params(), at=self.pos, offset=(self.w_x.value(), self.w_y.value())
            )
        except Exception as e:
            self._reset_transaction()
            return str(e) or type(e).__name__
        self.inserted = list(out)
        self._show_result()
        return ""

    def _show_result(self):
        solids = [o for o in self.inserted if PL._is_solid(o)]
        last = solids[-1] if solids else None
        base = solids[0].BaseFeature if solids else None
        for o in self.inserted:
            if o.TypeId == "App::VarSet" or o.Name == PL.MARKER:
                continue
            FG._set_visible(o, o == last)
        if base is not None:
            FG._set_visible(base, False)

    def _state_key(self):
        picks = tuple((r, self.picks[r][0].Name, self.picks[r][1]) for r in self.face_roles if r in self.picks)
        pos = (self.pos[0].Name, self.pos[1]) if self.pos else None
        return (picks, pos, self.w_x.value(), self.w_y.value(), self.w_preview.isChecked(), repr(sorted(self._changed_params().items())))

    def _shown_status(self, message):
        if not message and self.inserted and self.w_preview.isChecked():
            return _tr("Preview is on: turn it off to pick on the body")
        return message

    def _register(self):
        super()._register()
        self._update_gate_reason()

    def _update_gate_reason(self):
        if self._gate is not None:
            hidden = " (the body's own faces and vertices are hidden behind the preview: turn Preview off to pick them)"
            self._gate.notAllowedReason = self.gate_reason + (hidden if self.inserted else "")

    def refresh(self, override=None):
        if self.done:
            return
        key = self._state_key()
        if key == self._key:  # only the pick routing changed: leave the group alone
            self._busy = True
            try:
                self._show_fields()
                self.say(override if override is not None else self._shown_status(self.message))
                self._update_gate_reason()
            finally:
                self._busy = False
            return
        self._key = key
        self._busy = True
        try:
            self._reset_transaction()
            missing = self._unfilled()
            message = ""
            if missing:
                message = _tr(MSG_PICK) % missing[0]
            elif self.w_preview.isChecked():
                message = self._insert_now()
            self.valid = not missing and not message
            self.message = message
            self._show_fields()
            self.say(override if override is not None else self._shown_status(message))
            self._update_gate_reason()
        finally:
            self._busy = False

    def _show_fields(self):
        texts = []
        for role in self.face_roles:
            pick = self.picks.get(role)
            texts.append("%s: %s.%s" % (role, pick[0].Label, pick[1]) if pick else "%s: %s" % (role, _tr("pick a face")))
        FG.BoundaryPanel._fill(self.w_roles, texts, self.row)
        self.w_position.setText("%s.%s" % (self.pos[0].Label, self.pos[1]) if self.pos else "")
        has_faces = bool(self.face_roles)
        for widget in (self.w_pick, self.w_position, self.w_clear):
            widget.setEnabled(has_faces)
        self.w_clear.setEnabled(has_faces and self.pos is not None)

    # ---- OK and Cancel
    def _gone(self):
        try:
            if self.doc.getObject(self.body.Name) != self.body:
                return _tr("the body no longer exists")
            for obj, _sub in list(self.picks.values()) + ([self.pos] if self.pos else []):
                if self.doc.getObject(obj.Name) != obj:
                    return _tr("a picked feature no longer exists")
        except Exception:
            return _tr("the body no longer exists")
        return ""

    def accept(self):
        if self.done:
            return True
        gone = self._gone()
        if gone:
            self.valid = False
            self.say(gone)
            return False
        missing = self._unfilled()
        if missing:
            self.say(_tr(MSG_PICK) % missing[0])
            return False
        if self.inserted and not self._still_in():
            # Undo took the group out (and closed the panel's transaction): open a fresh one and insert again
            self._used = False
            self.inserted = []
            if self.doc.HasPendingTransaction:
                self.doc.abortTransaction()
            self.doc.openTransaction(self._transaction_name())
        if not self.inserted:
            message = self._insert_now()
            if message:
                self.valid = False
                self.message = message
                self.say(message)
                return False
        try:
            self._settle_visibility()
        except Exception as e:
            FreeCAD.Console.PrintError("%s: %s\n" % (self.title, e))
        self.doc.commitTransaction()
        self._used = False
        self._finish()
        return True

    def _still_in(self):
        try:
            return all(self.doc.getObject(o.Name) == o for o in self.inserted) and any(o.Name.startswith(PL.MARKER) for o in self.doc.Objects)
        except Exception:
            return False

    def _settle_visibility(self):
        solids = [o for o in self.inserted if PL._is_solid(o)]
        last = solids[-1] if solids else None
        for o in self.inserted:
            if o.TypeId == "App::VarSet" or o.Name == PL.MARKER:
                continue
            FG._set_visible(o, o == last)
        if solids and solids[0].BaseFeature is not None:
            FG._set_visible(solids[0].BaseFeature, False)


# ----------------------------------------------------------------------------------------------
# Commands
# ----------------------------------------------------------------------------------------------


def _selected_picks():
    """The (object, sub-name) pairs of the selection."""
    return [(s.Object, sub) for s in MG._selection() for sub in (list(s.SubElementNames) or [""])]


def _restore_selection(picks):
    """Put the selection back as ``picks`` when opening and closing the hidden library document cleared it."""
    try:
        if _selected_picks() == picks:
            return
        Gui.Selection.clearSelection()
        for obj, sub in picks:
            Gui.Selection.addSelection(obj.Document.Name, obj.Name, sub)
    except Exception:
        pass


def _selected_objects():
    """The objects of the selection, sub-paths resolved to the object they lead to."""
    out = []
    for s in MG._selection():
        for sub in list(s.SubElementNames) or [""]:
            try:
                target, _elem = FG._resolve(s.Object, sub)
            except Exception:
                target = None
            if target is not None and target not in out:
                out.append(target)
    return out


class _SaveLibraryCommand(MG._Command):
    pixmap = "PartDesign_SaveLibrary"
    menu = "Save as library feature..."
    tip = "Write the selected features, with the sketches and datum objects they need, to a library file that can be inserted into another body"
    status = "Save the selected features as a library feature file"

    def _rule(self):
        return any(
            o.isDerivedFrom("PartDesign::Feature") and MB._body_of(o) is not None for o in _selected_objects()
        )

    def Activated(self):
        objects = [o for o in _selected_objects() if not o.isDerivedFrom("PartDesign::Body")]
        path = choose_save_path()
        if not path:
            return
        if not path.endswith(".FCStd"):
            path += ".FCStd"
            if os.path.exists(path) and not confirm_overwrite(path):
                return
        picks = _selected_picks()
        try:
            PL.exportLibrary(PL.libraryMembers(objects), path)
        except Exception as e:
            _restore_selection(picks)
            report(str(e) or type(e).__name__)
            return
        _restore_selection(picks)
        FreeCAD.Console.PrintMessage("%s: saved %s\n" % (TITLE, os.path.basename(path)))


class _InsertLibraryCommand(MG._Command):
    pixmap = "PartDesign_InsertLibrary"
    menu = "Insert library feature..."
    tip = "Insert the features of a library file into the body, choosing the faces they attach to and their sizes"
    status = "Insert a library feature file into the body"

    def _target(self):
        return FG._selected_body() or FG._active_body()

    def _rule(self):
        return self._target() is not None

    def Activated(self):
        body = self._target()
        if body is None:
            return
        path = choose_open_path()
        if not path:
            return
        selected = _selected_picks()
        try:
            PL.readLibrary(path)
        except Exception as e:
            report(str(e) or type(e).__name__)
            return
        LibraryPanel(body, path, selected).show()


COMMANDS = (
    ("PartDesign_SaveLibrary", _SaveLibraryCommand),
    ("PartDesign_InsertLibrary", _InsertLibraryCommand),
)


class _Manipulator:
    """Appends the commands after PartDesign_SubtractiveBoundary in the Modeling Features toolbar and the Part Design menu."""

    toolbar = "Part Design Modeling Features"

    def modifyToolBars(self):
        return [{"append": name, "toolBar": self.toolbar} for name, _cls in COMMANDS]

    def modifyMenuBar(self):
        out, anchor = [], "PartDesign_SubtractiveBoundary"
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
