# SPDX-License-Identifier: LGPL-2.1-or-later
"""Multibody GUI for PartDesign (cad-fork G15 slice 2): view providers, commands and the Split panel.

View providers: ``ViewProviderSplit`` and ``ViewProviderSplitPiece`` (and ``ViewProviderLinkedSolid``) are
Python proxies that ``PartDesignMultibody`` attaches to the view objects of the features it makes, because a
Python feature is not drawn at all while its view object has no proxy. Double-clicking a Split opens the
Split panel in edit mode.

Commands (registered when this module is imported, placed after ``PartDesign_Boolean`` by a workbench
manipulator, no C++): ``PartDesign_MultibodySplit`` (Split body, opens the Split panel),
``PartDesign_PieceToBody`` (one body per selected piece), ``PartDesign_BodiesFolder`` (an
``App::DocumentObjectGroup`` named Bodies for the selected bodies) and ``PartDesign_InsertIntoNewPart`` (a
body into a new part file through ``PartDesignMultibody.insertIntoNewPart``).

Split panel: one undo transaction (``Split body``, or ``Edit split`` on an existing Split) holds the Split
the panel adds or edits and the piece bodies OK makes; Cancel aborts it and restores the modified flag and
the visibilities the panel changed. While it is open a selection gate admits only the body's origin planes,
its datum planes and faces of its shape binders. The panel recomputes the split on every change on the GUI
thread. Test seams: ``active_panel`` is the open panel (None otherwise), ``ask_new_part_path(default)`` is
the file dialog of Insert into new part.

Public sources (no software read): generic multibody practice from public CAD documentation; FreeCAD's own
Python task panel, selection gate and workbench manipulator code (``Gui.Control.showDialog``,
``Gui.Selection.addSelectionGate``, ``Gui.addWorkbenchManipulator``) and the Qt documentation.
"""

import os

import FreeCAD
import FreeCADGui as Gui
from PySide import QtCore, QtWidgets

import PartDesignMultibody as MB

active_panel = None

ICON_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "MultibodyIcons")
Gui.addIconPath(ICON_DIR)

PLANE_ROLES = ("XY_Plane", "XZ_Plane", "YZ_Plane")


def _tr(text):
    return QtCore.QCoreApplication.translate("PartDesign_Multibody", text)


def icon_path(name):
    return os.path.join(ICON_DIR, name + ".svg")


# ----------------------------------------------------------------------------------------------
# View providers
# ----------------------------------------------------------------------------------------------


class _ViewProviderBase:
    icon = ""

    def __init__(self, vobj=None):
        if vobj is not None:
            vobj.Proxy = self

    def attach(self, vobj):
        self.Object = vobj.Object

    def getIcon(self):
        return icon_path(self.icon)

    def claimChildren(self):
        return []

    def updateData(self, obj, prop):
        pass

    def onChanged(self, vobj, prop):
        pass

    def dumps(self):
        return None

    def loads(self, state):
        return None

    def __getstate__(self):
        return None

    def __setstate__(self, state):
        return None


class ViewProviderSplit(_ViewProviderBase):
    """View provider proxy of a ``Split`` feature."""

    icon = "PartDesign_MultibodySplit"

    def doubleClicked(self, vobj):
        try:
            vobj.Document.setEdit(vobj.Object.Name, 0)
        except Exception as e:
            FreeCAD.Console.PrintError("Split: could not open the panel: %s\n" % e)
        return True

    def setEdit(self, vobj, mode=0):
        if mode != 0 or Gui.Control.activeDialog():
            return False
        split = vobj.Object
        body = MB._body_of(split)
        if body is None:
            return False
        panel = SplitPanel(body, split)
        try:
            Gui.Control.showDialog(panel)
        except Exception:
            panel.reject()
            raise
        return True

    def unsetEdit(self, vobj, mode=0):
        return True


class ViewProviderSplitPiece(_ViewProviderBase):
    """View provider proxy of a ``SplitPiece``."""

    icon = "PartDesign_PieceToBody"


class ViewProviderLinkedSolid(_ViewProviderBase):
    """View provider proxy of a ``LinkedSolid``."""

    icon = "PartDesign_InsertIntoNewPart"


# ----------------------------------------------------------------------------------------------
# Selection helpers
# ----------------------------------------------------------------------------------------------


def _selection():
    try:
        return Gui.Selection.getSelectionEx()
    except Exception:
        return []


def _containing_body(obj):
    """The body that holds ``obj`` or is ``obj``, else None."""
    if obj is None:
        return None
    if obj.isDerivedFrom("PartDesign::Body"):
        return obj
    try:
        return MB._body_of(obj)
    except Exception:
        return None


def _has_solid(shape):
    return shape is not None and not shape.isNull() and bool(shape.Solids)


def _tip_has_solid(body):
    tip = body.Tip
    if tip is None:
        return False
    return _has_solid(getattr(tip, "Shape", None))


def _target_body():
    """The body the Split command acts on: the selection's body (one body or one feature in one body), else the active body."""
    if Gui.ActiveDocument is None:
        return None
    bodies = []
    for s in _selection():
        body = _containing_body(s.Object)
        if body is not None and body not in bodies:
            bodies.append(body)
    if len(bodies) == 1:
        return bodies[0]
    try:
        return Gui.ActiveDocument.ActiveView.getActiveObject("pdbody")
    except Exception:
        return None


def _selected_split_pieces():
    """(split, [full-result indices]) of the pieces that own a selected face, edge or vertex of exactly one Split, else (None, [])."""
    split = None
    owners = []
    for s in _selection():
        obj = s.Object
        if obj is None or not isinstance(getattr(obj, "Proxy", None), MB.Split):
            continue
        subs = [n for n in s.SubElementNames if n.split(".")[-1].startswith(("Face", "Edge", "Vertex"))]
        if not subs:
            continue
        if split is not None and obj != split:
            return None, []
        split = obj
        shape = obj.Shape
        for sub in subs:
            try:
                elem = shape.getElement(sub.split(".")[-1])
            except Exception:
                continue
            owners.append(elem)
    if split is None or not owners or split.Shape.isNull():
        return None, []
    solids = split.Shape.Solids
    keep = sorted(set(split.Keep)) or list(range(1, int(split.PieceCount) + 1))
    found = set()
    for elem in owners:
        kind = elem.ShapeType
        for i, solid in enumerate(solids):
            subs_of = {"Face": solid.Faces, "Edge": solid.Edges, "Vertex": solid.Vertexes}.get(kind, [])
            if any(elem.isSame(x) for x in subs_of):
                if i < len(keep):
                    found.add(keep[i])
                break
    return (split, sorted(found)) if found else (None, [])


def _selected_bodies():
    """The distinct bodies the selection names (a body picked in the tree, nested ones included), or None if something else is selected."""
    out = []
    for s in _selection():
        names = [n for n in s.SubElementNames if n] or [""]
        if len(names) != 1 or names[0]:
            # a sub name on a body (a face of its shape) is not a body pick
            if s.Object is None or not s.Object.isDerivedFrom("PartDesign::Body") or any(not n.endswith(".") and n for n in names):
                return None
        obj = s.Object
        if obj is None or not obj.isDerivedFrom("PartDesign::Body"):
            return None
        if obj not in out:
            out.append(obj)
    return out


# ----------------------------------------------------------------------------------------------
# Split panel
# ----------------------------------------------------------------------------------------------


class _RowRelay(QtCore.QObject):
    """Receiver of one row's check box signal (a real QObject slot, as in the Surface panels)."""

    def __init__(self, callback, parent):
        super().__init__(parent)
        self._callback = callback

    @QtCore.Slot(bool)
    def toggled(self, on):
        self._callback(on)

    @QtCore.Slot()
    def clicked(self):
        self._callback()


class _Gate:
    """Selection gate of the Split panel: origin planes and datum planes of the body, faces of its binders."""

    def __init__(self, panel):
        self.panel = panel
        self.notAllowedReason = _tr("Pick an origin plane, a datum plane or a face of a shape binder of this body")

    def allow(self, doc, obj, sub):
        try:
            return self.panel.admits(obj, sub)
        except Exception:
            return False


class _Observer:
    def __init__(self, panel):
        self.panel = panel

    def addSelection(self, doc, obj, sub, pnt):
        self.panel.picked()

    def setSelection(self, doc):
        self.panel.picked()


class SplitPanel:
    """Task panel of a Split: tools, the pieces to keep and the pieces to send to new bodies."""

    def __init__(self, body, split=None):
        global active_panel
        self.body = body
        self.doc = body.Document
        self.docname = self.doc.Name
        self.gdoc = Gui.getDocument(self.doc.Name)
        self.edit = split is not None
        self.done = False
        self.split = split
        self.tools = []  # [(object, sub)]
        self.unchecked = set()
        self.newbody = set()
        self.n = 0
        self._busy = True
        self._relays = []
        self._rows = []
        self._pending_clear = False
        self.valid = False
        self.message = ""
        self._gate = None
        self._observer = None

        self.modified0 = self.gdoc.Modified
        self.visibility0 = self._snapshot_visibility()
        self.container = body.getParentGeoFeatureGroup()

        self._build_form()
        self.doc.openTransaction("Edit split" if self.edit else "Split body")
        try:
            if self.split is None:
                self.split = MB.makeSplit(self.body, [])
            else:
                for obj, subs in self.split.Tools:
                    for sub in subs or [""]:
                        self.tools.append((obj, sub))
            self._show_origin()
            for s in _selection():
                self._take(s.Object, list(s.SubElementNames) or [""])
            self._init_keep()
            active_panel = self
            self._register()
        except Exception:
            self._abort()
            raise
        self._busy = False
        self.refresh(initial=True)

    # ---- form
    def _build_form(self):
        form = QtWidgets.QWidget()
        form.setObjectName("PartDesign_SplitPanel")
        form.setWindowTitle(_tr("Edit split") if self.edit else _tr("Split body"))
        self.form = form
        layout = QtWidgets.QVBoxLayout(form)

        tools_box = QtWidgets.QGroupBox(_tr("Tools"), form)
        tl = QtWidgets.QVBoxLayout(tools_box)
        self.tool_list = QtWidgets.QListWidget(tools_box)
        self.tool_list.setObjectName("toolList")
        self.tool_list.setAccessibleName(_tr("Tools"))
        self.tool_list.setToolTip(_tr("Origin planes, datum planes and shape binder faces that cut the solid; pick them in the 3D view or the tree"))
        tl.addWidget(self.tool_list)
        self.remove_button = QtWidgets.QPushButton(_tr("Remove"), tools_box)
        self.remove_button.setObjectName("removeTool")
        self.remove_button.setToolTip(_tr("Remove the chosen tool"))
        tl.addWidget(self.remove_button)
        layout.addWidget(tools_box)

        pieces_box = QtWidgets.QGroupBox(_tr("Pieces"), form)
        self.pieces_layout = QtWidgets.QGridLayout(pieces_box)
        layout.addWidget(pieces_box)

        self.status = QtWidgets.QLabel(form)
        self.status.setObjectName("status")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        layout.addStretch()

        self._remove_relay = _RowRelay(self._remove_tool, form)
        self.remove_button.clicked.connect(self._remove_relay.clicked)

    def _snapshot_visibility(self):
        out = {}
        for o in self.doc.Objects:
            vo = getattr(o, "ViewObject", None)
            if vo is not None and hasattr(vo, "Visibility"):
                out[o.Name] = vo.Visibility
        return out

    def _show_origin(self):
        origin = self.body.Origin
        for o in [origin] + list(origin.OriginFeatures):
            vo = getattr(o, "ViewObject", None)
            if vo is not None:
                vo.Visibility = True

    def _restore_visibility(self):
        for name, vis in self.visibility0.items():
            o = self.doc.getObject(name)
            vo = getattr(o, "ViewObject", None) if o is not None else None
            if vo is not None and vo.Visibility != vis:
                vo.Visibility = vis

    def _init_keep(self):
        if not self.edit:
            return
        try:
            pieces, _ = MB.compute_pieces(self.split)
        except ValueError:
            return
        self.n = len(pieces)
        keep = set(self.split.Keep)
        if keep:
            self.unchecked = set(range(1, self.n + 1)) - keep

    # ---- selection gate and picks
    def _register(self):
        self._gate = _Gate(self)
        self._observer = _Observer(self)
        Gui.Selection.addSelectionGate(self._gate, 1)
        Gui.Selection.addObserver(self._observer, 1)

    def _unregister(self):
        try:
            Gui.Selection.removeSelectionGate()
        except Exception:
            pass
        if self._observer is not None:
            try:
                Gui.Selection.removeObserver(self._observer)
            except Exception:
                pass
        self._gate = self._observer = None

    def admits(self, obj, sub):
        """True for an origin plane or datum plane of the body, or a face of a shape binder of the body."""
        if obj is None or isinstance(obj, str):
            return False
        sub = sub or ""
        last = sub.split(".")[-1] if sub else ""
        if obj.isDerivedFrom("App::Plane"):
            return not last and obj in list(self.body.Origin.OriginFeatures)
        if obj.isDerivedFrom("PartDesign::Plane"):
            return not last and MB._body_of(obj) == self.body
        if obj.isDerivedFrom("PartDesign::ShapeBinder") or obj.isDerivedFrom("PartDesign::SubShapeBinder"):
            return last.startswith("Face") and MB._body_of(obj) == self.body
        return False

    def _take(self, obj, subs):
        added = False
        for sub in subs:
            if self.admits(obj, sub) and (obj, sub) not in self.tools:
                self.tools.append((obj, sub))
                added = True
        return added

    def picked(self):
        if self.done or self._busy:
            return
        added = False
        for s in _selection():
            added = self._take(s.Object, list(s.SubElementNames) or [""]) or added
        if added:
            self._tools_changed()
            if not self._pending_clear:
                self._pending_clear = True
                QtCore.QTimer.singleShot(0, self._clear_selection)

    def _clear_selection(self):
        self._pending_clear = False
        if not self.done:
            Gui.Selection.clearSelection()

    def _remove_tool(self):
        row = self.tool_list.currentRow()
        if 0 <= row < len(self.tools):
            del self.tools[row]
            self._tools_changed()

    def _tools_changed(self):
        self.refresh(rebuild=True)

    # ---- state
    def _keep_list(self):
        if not self.unchecked:
            return []
        return sorted(set(range(1, self.n + 1)) - self.unchecked)

    def refresh(self, initial=False, rebuild=True):
        """Write the tools and Keep to the Split, recompute and show the pieces and the status."""
        if self.done:
            return
        s = self.split
        self._busy = True
        try:
            s.Tools = [(o, [sub] if sub else [""]) for o, sub in self.tools]
            pieces, message = [], ""
            try:
                pieces, _ = MB.compute_pieces(s)
            except ValueError as e:
                message = str(e)
            if pieces:
                # the choices stay while the pieces renumber, as far as they still exist
                self.n = len(pieces)
                self.unchecked = {i for i in self.unchecked if i <= self.n}
                self.newbody = {i for i in self.newbody if i <= self.n}
                if len(self.unchecked) >= self.n:
                    self.unchecked = set()
            if not (initial and self.edit):
                s.Keep = self._keep_list() if pieces else []
            self.doc.recompute()
            if not message and "Invalid" in s.State:
                message = s.getStatusString() or _tr("The split did not recompute")
            if rebuild:
                self._fill_tools()
                self._fill_pieces(pieces)
            self.valid = not message
            self.message = message
            self.say(message)
        finally:
            self._busy = False

    def say(self, text):
        self.status.setText(text or "")

    def _fill_tools(self):
        self.tool_list.clear()
        for obj, sub in self.tools:
            self.tool_list.addItem("%s:%s" % (obj.Label, sub) if sub else obj.Label)

    def _fill_pieces(self, pieces):
        for w in self._rows:
            w.setParent(None)
            w.deleteLater()
        self._rows = []
        for i, piece in enumerate(pieces, 1):
            label = QtWidgets.QLabel("Piece %d: %.3f mm³" % (i, piece.Volume), self.form)
            label.setObjectName("pieceLabel_%d" % i)
            keep = QtWidgets.QCheckBox(_tr("Keep"), self.form)
            keep.setObjectName("keep_%d" % i)
            keep.setChecked(i not in self.unchecked)
            keep.setToolTip(_tr("Keep this piece in the body"))
            newbody = QtWidgets.QCheckBox(_tr("New body"), self.form)
            newbody.setObjectName("newBody_%d" % i)
            newbody.setChecked(i in self.newbody)
            newbody.setToolTip(_tr("Send this piece to a new body when OK is pressed"))
            self.pieces_layout.addWidget(label, i - 1, 0)
            self.pieces_layout.addWidget(keep, i - 1, 1)
            self.pieces_layout.addWidget(newbody, i - 1, 2)
            kr = _RowRelay(lambda on, i=i, box=keep: self._keep_toggled(i, box, on), keep)
            nr = _RowRelay(lambda on, i=i: self._newbody_toggled(i, on), newbody)
            keep.toggled.connect(kr.toggled)
            newbody.toggled.connect(nr.toggled)
            self._rows.extend([label, keep, newbody])

    def _keep_toggled(self, i, box, on):
        if self._busy or self.done:
            return
        if on:
            self.unchecked.discard(i)
        else:
            if len(self.unchecked | {i}) >= self.n:
                box.blockSignals(True)
                box.setChecked(True)
                box.blockSignals(False)
                self.say(_tr("At least one piece must stay in the body"))
                return
            self.unchecked.add(i)
        self.refresh(rebuild=False)

    def _newbody_toggled(self, i, on):
        if self._busy or self.done:
            return
        if on:
            self.newbody.add(i)
        else:
            self.newbody.discard(i)

    # ---- task panel protocol
    def getStandardButtons(self):
        return QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel

    def isAllowedAlterDocument(self):
        return True

    def accept(self):
        if self.done:
            return True
        if not self.valid or "Invalid" in self.split.State:
            self.say(self.message or self.split.getStatusString() or _tr("The split did not recompute"))
            return False
        try:
            for i in sorted(self.newbody):
                MB.pieceToBody(self.split, i, container=self.container)
        except Exception as e:
            # nothing stays half-committed: abort, then reopen the panel's transaction so the panel can go on
            self._abort()
            FreeCAD.Console.PrintError("Split: %s\n" % e)
            self._restart()
            self.say(str(e))
            return False
        self.doc.commitTransaction()
        self._finish()
        return True

    def _restart(self):
        """After an aborted accept: a fresh transaction and, when the Split was new, a fresh empty Split."""
        self._busy = True
        try:
            self.doc.openTransaction("Edit split" if self.edit else "Split body")
            if not self.edit:
                self.split = MB.makeSplit(self.body, [])
            self._show_origin()
        finally:
            self._busy = False
        self.refresh()

    def reject(self):
        if self.done:
            return True
        self._abort()
        self._finish()
        return True

    def _abort(self):
        try:
            self.doc.abortTransaction()
        except Exception:
            pass
        try:
            self.doc.recompute()
        except Exception:
            pass
        self._restore_visibility()
        try:
            self.gdoc.Modified = self.modified0
        except Exception:
            pass

    def _finish(self):
        global active_panel
        self.done = True
        self._unregister()
        self._restore_visibility_origin_only()
        if active_panel is self:
            active_panel = None
        try:
            self.gdoc.resetEdit()
        except Exception:
            pass
        QtCore.QTimer.singleShot(0, self._close_dialog)

    def _restore_visibility_origin_only(self):
        origin = self.body.Origin
        for o in [origin] + list(origin.OriginFeatures):
            vis = self.visibility0.get(o.Name)
            vo = getattr(o, "ViewObject", None)
            if vis is not None and vo is not None and vo.Visibility != vis:
                vo.Visibility = vis

    def abandon(self):
        """The document is gone: nothing to abort or restore, only the gate, the observer and the dialog."""
        global active_panel
        if self.done:
            return
        self.done = True
        self._unregister()
        if active_panel is self:
            active_panel = None
        QtCore.QTimer.singleShot(0, self._close_dialog)

    def _close_dialog(self):
        # a direct call of accept() or reject() leaves the dialog on screen; the framework removes it first
        if active_panel is None and Gui.Control.activeDialog():
            try:
                Gui.Control.closeDialog()
            except Exception:
                pass


# ----------------------------------------------------------------------------------------------
# Commands
# ----------------------------------------------------------------------------------------------


def ask_new_part_path(default):
    """The file dialog of Insert into new part: a path, or None when cancelled."""
    path, _ = QtWidgets.QFileDialog.getSaveFileName(
        Gui.getMainWindow(), _tr("Insert into new part"), default, _tr("FreeCAD document (*.FCStd)")
    )
    return path or None


def _ready():
    return Gui.ActiveDocument is not None and not Gui.Control.activeDialog()


class _Command:
    pixmap = ""
    menu = ""
    tip = ""
    status = ""

    def GetResources(self):
        return {
            "Pixmap": self.pixmap,
            "MenuText": QtCore.QT_TRANSLATE_NOOP(self.pixmap, self.menu),
            "ToolTip": QtCore.QT_TRANSLATE_NOOP(self.pixmap, self.tip),
            "StatusTip": QtCore.QT_TRANSLATE_NOOP(self.pixmap, self.status),
        }

    def _rule(self):
        return True

    def IsActive(self):
        try:
            return bool(_ready() and self._rule())
        except Exception:
            return False


class _SplitCommand(_Command):
    pixmap = "PartDesign_MultibodySplit"
    menu = "Split body"
    tip = "Cut the solid of a body into pieces with origin planes, datum planes or shape binder faces; keep some pieces and send others to new bodies"
    status = "Split the solid of the active or selected body into pieces"

    def _rule(self):
        body = _target_body()
        return body is not None and _tip_has_solid(body)

    def Activated(self):
        body = _target_body()
        panel = SplitPanel(body)
        try:
            Gui.Control.showDialog(panel)
        except Exception:
            panel.reject()
            raise


class _PieceToBodyCommand(_Command):
    pixmap = "PartDesign_PieceToBody"
    menu = "Piece to body"
    tip = "Make a new body from each piece of a Split that owns a selected face, edge or vertex"
    status = "Send the selected pieces of a Split to new bodies"

    def _rule(self):
        split, indices = _selected_split_pieces()
        return split is not None

    def Activated(self):
        split, indices = _selected_split_pieces()
        if split is None:
            return
        doc = split.Document
        body = MB._body_of(split)
        container = body.getParentGeoFeatureGroup() if body is not None else None
        doc.openTransaction("Piece to body")
        try:
            for i in indices:
                MB.pieceToBody(split, i, container=container)
        except Exception as e:
            doc.abortTransaction()
            FreeCAD.Console.PrintError("Piece to body: %s\n" % e)
            return
        doc.commitTransaction()


class _BodiesFolderCommand(_Command):
    pixmap = "PartDesign_BodiesFolder"
    menu = "Bodies folder"
    tip = "Group the selected bodies in a folder named Bodies; their positions do not change"
    status = "Put the selected bodies in a Bodies folder"

    def _rule(self):
        bodies = _selected_bodies()
        if not bodies:
            return False
        containers = {id(b.getParentGeoFeatureGroup()) for b in bodies}
        return len(containers) == 1

    def Activated(self):
        bodies = _selected_bodies()
        if not bodies:
            return
        doc = bodies[0].Document
        container = bodies[0].getParentGeoFeatureGroup()
        doc.openTransaction("Bodies folder")
        try:
            folder = doc.addObject("App::DocumentObjectGroup", "Bodies")
            folder.Label = "Bodies"
            if container is not None:
                container.addObject(folder)
            for b in bodies:
                parent = b.getParentGroup()
                if parent is not None:
                    parent.removeObject(b)
                folder.addObject(b)
            doc.recompute()
        except Exception as e:
            doc.abortTransaction()
            FreeCAD.Console.PrintError("Bodies folder: %s\n" % e)
            return
        doc.commitTransaction()


class _InsertIntoNewPartCommand(_Command):
    pixmap = "PartDesign_InsertIntoNewPart"
    menu = "Insert into new part"
    tip = "Save a new part file whose body is based on the solid of the selected body, kept in step with it"
    status = "Insert the selected body into a new part file"

    def _rule(self):
        bodies = _selected_bodies()
        if not bodies or len(bodies) != 1:
            return False
        body = bodies[0]
        return bool(body.Document.FileName) and _has_solid(body.Shape)

    def Activated(self):
        bodies = _selected_bodies()
        if not bodies or len(bodies) != 1:
            return
        body = bodies[0]
        folder = os.path.dirname(body.Document.FileName)
        source = os.path.splitext(os.path.basename(body.Document.FileName))[0]
        default = os.path.join(folder, "%s-%s.FCStd" % (source, body.Label))
        path = ask_new_part_path(default)
        if not path:
            return
        try:
            MB.insertIntoNewPart(body, path)
        except Exception as e:
            FreeCAD.Console.PrintError("Insert into new part: %s\n" % e)


COMMANDS = (
    ("PartDesign_MultibodySplit", _SplitCommand),
    ("PartDesign_PieceToBody", _PieceToBodyCommand),
    ("PartDesign_BodiesFolder", _BodiesFolderCommand),
    ("PartDesign_InsertIntoNewPart", _InsertIntoNewPartCommand),
)


class _Manipulator:
    """The one workbench manipulator of every fork PartDesign command module. FreeCAD keeps manipulators in a set
    ordered by address, so several of them ran in a random order and a command whose anchor another module adds
    was sometimes placed before the anchor existed. The modules add their commands to one ordered list, in import
    order (InitGui.py), and this manipulator appends them to the Modeling Features toolbar and chains them in the
    Part Design menu after PartDesign_Boolean."""

    toolbar = "Part Design Modeling Features"
    names = []

    def modifyToolBars(self):
        # an insert goes before its anchor and Boolean closes the toolbar, so the commands are appended
        return [{"append": name, "toolBar": self.toolbar} for name in self.names]

    def modifyMenuBar(self):
        out, anchor = [], "PartDesign_Boolean"
        for name in self.names:
            out.append({"insert": name, "menuItem": anchor, "after": ""})
            anchor = name
        return out


_manipulator = None


def place(names):
    """Add ``names`` after the commands placed so far; the first call registers the one manipulator."""
    global _manipulator
    for name in names:
        if name not in _Manipulator.names:
            _Manipulator.names.append(name)
    if _manipulator is None:
        _manipulator = _Manipulator()
        Gui.addWorkbenchManipulator(_manipulator)
class _DocumentWatcher:
    """Closes the Split panel when its document is closed under it (the document is still listed while the
    signal runs, so the check is deferred one turn of the event loop)."""

    def slotDeletedDocument(self, doc):
        if active_panel is not None:
            QtCore.QTimer.singleShot(0, self._check)

    @staticmethod
    def _check():
        panel = active_panel
        if panel is None:
            return
        try:
            gone = panel.docname not in FreeCAD.listDocuments() or panel.doc.Name != panel.docname
        except Exception:  # the document object is already deleted
            gone = True
        if gone:
            panel.abandon()


_document_watcher = None


def register():
    for name, cls in COMMANDS:
        Gui.addCommand(name, cls())
    global _document_watcher
    if _document_watcher is None:
        _document_watcher = _DocumentWatcher()
        FreeCAD.addDocumentObserver(_document_watcher)
    place([name for name, _cls in COMMANDS])


register()
