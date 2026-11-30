# SPDX-License-Identifier: LGPL-2.1-or-later

"""Surface workbench commands for mould design: analysis and the three tooling features (G17 slice 3b).

Four commands, registered with ``FreeCADGui.addCommand`` when this module is imported (the workbench
imports it when it initialises):

``Surface_MoldAnalysis``
    opens the mould analysis panel on the selected solids: pull direction, minimum draft, and three check
    boxes (colour the faces by mould class, check undercuts, show the parting line). Every change replaces
    the panel's overlays (:mod:`MoldGui`). OK keeps them, Cancel removes them. The panel never opens a
    transaction, never touches the document and never changes a view provider property.
``Surface_PartingSurface``, ``Surface_Shutoffs``, ``Surface_CoreCavity``
    open one tooling panel on the one selected solid: pull direction, margin and (core and cavity only)
    allow undercuts. A pick inside a ``PartDesign::Body`` (a feature, a face or edge of one, or the Body with
    a sub-element name) is resolved to the Body: its ``Shape`` is the source and the feature goes to the Body's
    own container, never into the Body. OK makes the feature of :mod:`MoldTooling` in one undo transaction. A part inside an
    ``App::Part`` is handled in its own frame: the global pull is turned into the part's local frame and
    the feature is added to the same ``App::Part``, so it is shown where its source is shown. A failing
    OK aborts its transaction, leaves nothing behind, keeps the panel open and shows the guard's message.

``Surface_SideActions``, ``Surface_MouldBase`` (G17 slice 4c)
    open the side actions panel (:func:`MoldSideAction.makeSideActions`) on one solid and the mould base panel
    (:func:`MoldBase.makeMouldBase`) on one core and cavity feature. Both resolve the source as the tooling
    commands do, turn the pull into the source's container frame, add the feature to that container in one
    undo transaction, and on a failing recompute abort, keep the panel open and show the guard's message.

Sources (clean room): generic mould-design practice; FreeCAD's own Python task panels and commands
(``Gui.Control.showDialog``, the ``GetResources`` / ``IsActive`` / ``Activated`` protocol); the Qt
documentation.
"""

import FreeCAD as App
import FreeCADGui as Gui
import Part
from PySide import QtCore, QtWidgets

import MoldAnalysis as MA
import MoldBase as MB
import MoldGui
import MoldSideAction as MS
import MoldTooling as MT
import SurfaceAnalysisGui as SG
from SurfaceAnalysisCommands import _PULLS, _Relay, _quantity_spin_box, _sub_type

__all__ = [
    "MoldAnalysisPanel",
    "MoldToolingPanel",
    "SideActionsPanel",
    "MouldBasePanel",
    "selected_solid_objects",
    "selected_tooling_sources",
]

DEFAULT_MIN_DRAFT = 1.0
DEFAULT_MARGIN = 10.0
DEFAULT_CLEARANCE = 1.0
DEFAULT_STROKE = 30.0
TRANSACTIONS = {
    "partingsurface": "Parting surface",
    "shutoffs": "Shut-off surfaces",
    "corecavity": "Core and cavity",
}


def _tr(text):
    return QtCore.QCoreApplication.translate("Surface_Mold", text)


# ------------------------------------------------------------------ selection


def _holds_solid(obj):
    shape = getattr(obj, "Shape", None)
    return isinstance(shape, Part.Shape) and not shape.isNull() and bool(shape.Solids)


def _leaf_object(top, subname):
    """The document object a selection entry names: the top object, or the last object on the dotted path
    of a nested selection (an element name such as ``Face3`` at the end of the path is dropped)."""
    if not subname:
        return top
    path = subname if subname.endswith(".") else subname.rsplit(".", 1)[0] + "." if "." in subname else ""
    if not path:
        return top
    try:
        leaf = top.getSubObject(path, 1)
    except Exception:
        return None
    return leaf if leaf is not None else None


def selected_solid_objects():
    """The distinct document objects holding a solid that the selection names (a whole object, or a face
    of it), nested ones included: a part inside an ``App::Part`` is recovered from the sub-name path."""
    out, seen = [], set()
    try:
        selection = Gui.Selection.getSelectionEx("", 0)
    except Exception:
        return out
    for sel in selection:
        names = [n for n in sel.SubElementNames if n] or [""]
        for name in names:
            if name and _sub_type(name) not in ("Face", "object"):
                continue
            obj = _leaf_object(sel.Object, name)
            if obj is None or not _holds_solid(obj):
                continue
            key = (obj.Document.Name, obj.Name)
            if key not in seen:
                seen.add(key)
                out.append(obj)
    return out


def _owning_body(obj):
    """The ``PartDesign::Body`` that is ``obj`` or holds it (a feature, sketch or origin object of the Body,
    walking up the geometry feature groups), else None."""
    cur = obj
    for _ in range(64):  # the bound only guards a corrupt document
        if cur is None:
            return None
        if cur.isDerivedFrom("PartDesign::Body"):
            return cur
        try:
            cur = cur.getParentGeoFeatureGroup()
        except Exception:
            return None
    return None


def selected_tooling_sources():
    """The distinct objects the tooling commands work on, one per pick target. A pick whose object is a
    ``PartDesign::Body`` or lies inside one (a feature of the Body, Tip or not; a face or edge of such a
    feature; the Body with a sub-element name such as ``Pad.Face1``) resolves to that Body, and two picks
    in one Body count once. The Body is listed even when it holds no solid, so the commands can refuse it
    (check ``_holds_solid``). Picks outside a Body are exactly those of :func:`selected_solid_objects`."""
    out, seen = [], set()
    try:
        selection = Gui.Selection.getSelectionEx("", 0)
    except Exception:
        return out
    for sel in selection:
        names = [n for n in sel.SubElementNames if n] or [""]
        for name in names:
            kind = _sub_type(name) if name else "object"
            leaf = _leaf_object(sel.Object, name) if kind in ("Face", "Edge", "object") else None
            if leaf is None:
                continue
            body = _owning_body(leaf)
            if body is not None:
                obj = body
            elif kind == "Edge" or not _holds_solid(leaf):
                continue
            else:
                obj = leaf
            key = (obj.Document.Name, obj.Name)
            if key not in seen:
                seen.add(key)
                out.append(obj)
    return out


# ----------------------------------------------------------------------- panels


class _PanelBase:
    """Widgets and signal plumbing shared by both panels."""

    def _combo(self, name, items):
        box = QtWidgets.QComboBox(self.form)
        box.setObjectName(name)
        for label, data in items:
            box.addItem(label, data)
        return box

    def _row(self, layout, text, widget):
        label = QtWidgets.QLabel(_tr(text), self.form)
        label.setObjectName(widget.objectName() + "_Label")
        label.setBuddy(widget)
        layout.addRow(label, widget)

    def _check(self, name, text, on):
        box = QtWidgets.QCheckBox(_tr(text), self.form)
        box.setObjectName(name)
        box.setChecked(on)
        return box

    def _quantity(self, name, unit, value, minimum, maximum):
        spin = _quantity_spin_box()
        spin.setParent(self.form)
        spin.setObjectName(name)
        spin.setProperty("unit", unit)
        spin.setProperty("minimum", minimum)
        spin.setProperty("maximum", maximum)
        spin.setProperty("rawValue", value)
        return spin

    def _release_wrappers(self):
        # the spin boxes are made by the UI loader, so Shiboken does not see them die with the form; drop
        # the wrappers at once, or a later widget made at the same address comes back as a stale wrapper
        import shiboken6

        for spin in self._spins:
            try:
                shiboken6.invalidate(spin)
            except Exception:
                pass

    def _wire_destroyed(self):
        self._relay_done = _Relay(self._release_wrappers, self.form)
        QtCore.QObject.connect(self.form, QtCore.SIGNAL("destroyed()"), self._relay_done, QtCore.SLOT("finished()"))

    def _connect_spin(self, spin):
        # by signature, not through the Python attribute (a flaky crash in addMetaMethod otherwise)
        QtCore.QObject.connect(spin, QtCore.SIGNAL("valueChanged(double)"), self._relay, QtCore.SLOT("changed()"))

    def getStandardButtons(self):
        return QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel

    def isAllowedAlterDocument(self):
        return True


class MoldAnalysisPanel(_PanelBase):
    """Task panel with live mould overlays on the selected solids.

    ``targets`` defaults to the selected solid objects at the time the panel is made. ``self.handles`` are
    the overlays on show: at most one mould overlay and one parting-line overlay per target.
    """

    def __init__(self, targets=None, view=None):
        self.targets = list(selected_solid_objects() if targets is None else targets)
        self.view = view
        self.handles = []
        self._busy = True
        self._spins = []

        form = QtWidgets.QWidget()
        form.setObjectName("G17_MoldAnalysisPanel")
        form.setWindowTitle(_tr("Mould analysis"))
        self.form = form
        layout = QtWidgets.QVBoxLayout(form)
        top = QtWidgets.QFormLayout()
        layout.addLayout(top)
        self.pull_box = self._combo("G17_MoldPull", list(_PULLS))
        self.pull_box.setCurrentIndex(4)  # +Z
        self._row(top, "Pull direction", self.pull_box)
        self.draft_spin = self._quantity("G17_MoldMinDraft", "deg", DEFAULT_MIN_DRAFT, 0.0, 89.0)
        self.draft_spin.setToolTip(_tr("Faces with less draft than this are not positive"))
        self._spins.append(self.draft_spin)
        self._row(top, "Minimum draft angle", self.draft_spin)
        self.colour_box = self._check("G17_MoldColourFaces", "Colour faces", True)
        self.undercut_box = self._check("G17_MoldUndercuts", "Undercuts", True)
        self.line_box = self._check("G17_MoldPartingLine", "Show parting line", True)
        for box in (self.colour_box, self.undercut_box, self.line_box):
            layout.addWidget(box)
        self.undercut_status = self._status("G17_MoldUndercutStatus", layout)
        self.line_status = self._status("G17_MoldLineStatus", layout)
        self.message = self._status("G17_MoldMessage", layout)
        layout.addStretch()

        self._relay = _Relay(self._changed, form)
        self._relay_toggled = _Relay(self._changed, form)
        self._wire_destroyed()
        self.pull_box.currentIndexChanged.connect(self._relay.changed)
        for box in (self.colour_box, self.undercut_box, self.line_box):
            box.toggled.connect(self._relay_toggled.toggled)
        self._connect_spin(self.draft_spin)

        self._busy = False
        self.refresh()

    def _status(self, name, layout):
        label = QtWidgets.QLabel(self.form)
        label.setObjectName(name)
        label.setWordWrap(True)
        layout.addWidget(label)
        return label

    # ---- parameters
    def parameters(self):
        return {
            "pull": App.Vector(*self.pull_box.currentData()),
            "min_draft": float(self.draft_spin.property("rawValue")),
            "colour": self.colour_box.isChecked(),
            "undercuts": self.undercut_box.isChecked(),
            "line": self.line_box.isChecked(),
        }

    def _changed(self, *_a):
        if not self._busy:
            self.refresh()

    def _drop(self):
        for h in self.handles:
            SG.remove(h)
        self.handles = []

    # ---- preview
    def refresh(self):
        """Replace the panel's overlays with ones built from the current widgets."""
        self._drop()
        prm = self.parameters()
        self.message.setText("")
        if not self.targets:
            self.undercut_status.setText("")
            self.line_status.setText("")
            self.message.setText(_tr("Select a solid first."))
            return
        try:
            view = self.view if self.view is not None else SG._active_view(None)
            undercut_count, wires, length = 0, 0, 0.0
            for i, obj in enumerate(self.targets):
                if prm["colour"]:
                    h = MoldGui.show_mold(
                        obj, prm["pull"], prm["min_draft"], undercuts=prm["undercuts"], view=view, legend=(i == 0)
                    )
                    self.handles.append(h)
                    undercut_count += sum(1 for c in h.classes.values() if c == "undercut")
                elif prm["undercuts"]:
                    shape = SG.placed_shape(obj)
                    undercut_count += len(MA.undercut_faces(shape, prm["pull"])["undercut"])
                if prm["line"]:
                    try:
                        h = MoldGui.show_parting_line(obj, prm["pull"], prm["min_draft"], view=view)
                    except ValueError as e:
                        if not str(e).startswith("no parting line"):
                            raise
                    else:
                        self.handles.append(h)
                        wires += h.wires
                        length += h.length
        except (ValueError, RuntimeError, ReferenceError) as e:
            self._drop()
            self.undercut_status.setText("")
            self.line_status.setText("")
            self.message.setText(str(e) or e.__class__.__name__)
            return
        if prm["undercuts"]:
            self.undercut_status.setText(_tr("Undercut faces: %d") % undercut_count)
        else:
            self.undercut_status.setText(_tr("Undercut faces: not checked"))
        if wires:
            self.line_status.setText(_tr("Parting line: %d wires, length %.3f mm") % (wires, length))
        else:
            self.line_status.setText(_tr("Parting line: none"))

    # ---- task dialog protocol
    def accept(self):
        self.handles = []  # the overlays and the legend stay in the view
        return True

    def reject(self):
        self._drop()
        return True


class MoldToolingPanel(_PanelBase):
    """Task panel of one tooling feature: ``kind`` is ``partingsurface``, ``shutoffs`` or ``corecavity``."""

    def __init__(self, kind, source=None):
        if kind not in TRANSACTIONS:
            raise ValueError("unknown tooling kind %r" % (kind,))
        self.kind = kind
        if source is None:
            found = selected_tooling_sources()
            source = found[0] if len(found) == 1 and _holds_solid(found[0]) else None
        self.source = source
        self.feature = None
        self._spins = []
        self._busy = True

        form = QtWidgets.QWidget()
        form.setObjectName("G17_ToolingPanel")
        form.setWindowTitle(_tr(TRANSACTIONS[kind]))
        self.form = form
        layout = QtWidgets.QVBoxLayout(form)
        top = QtWidgets.QFormLayout()
        layout.addLayout(top)
        self.source_label = QtWidgets.QLabel(source.Label if source is not None else "", form)
        self.source_label.setObjectName("G17_ToolSource")
        self._row(top, "Source", self.source_label)
        self.pull_box = self._combo("G17_ToolPull", list(_PULLS))
        self.pull_box.setCurrentIndex(4)  # +Z
        self._row(top, "Pull direction", self.pull_box)
        self.margin_spin = self._quantity("G17_ToolMargin", "mm", DEFAULT_MARGIN, 0.0, 1e6)
        self.margin_spin.setToolTip(_tr("Margin of the default block around the part; above 0"))
        self._spins.append(self.margin_spin)
        self._row(top, "Margin", self.margin_spin)
        self.allow_box = None
        if kind == "corecavity":
            self.allow_box = self._check("G17_ToolAllowUndercuts", "Allow undercuts", False)
            layout.addWidget(self.allow_box)
        self.status = QtWidgets.QLabel(form)
        self.status.setObjectName("G17_ToolStatus")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        layout.addStretch()
        self._relay = _Relay(lambda: None, form)  # the spin box signal needs a receiver; nothing to preview
        self._wire_destroyed()
        self._busy = False
        if source is None:
            self.say(_tr("Select exactly one solid first."))

    def say(self, text):
        self.status.setText(text)

    # ---- inputs
    def global_pull(self):
        return App.Vector(*self.pull_box.currentData())

    def margin(self):
        return float(self.margin_spin.property("rawValue"))

    def local_pull(self):
        """The pull in the source's own frame: the global pull turned by the inverse of the rotation of the
        containers that hold the source (the source's own placement is already in its shape)."""
        chain = SG.parent_placement(self.source)
        pull = self.global_pull()
        return pull if chain is None else chain.Rotation.inverted().multVec(pull)

    def _make(self, doc, pull, margin):
        if self.kind == "partingsurface":
            return MT.makePartingSurface(doc, self.source, pull, margin)
        if self.kind == "shutoffs":
            return MT.makeShutoffs(doc, self.source, pull, margin)
        return MT.makeCoreCavity(doc, self.source, pull, margin, allow_undercuts=self.allow_box.isChecked())

    def _direct(self, pull, margin):
        """The feature's own computation, called directly: the exception that a failed recompute hides."""
        shape = self.source.Shape.copy()
        if self.kind == "partingsurface":
            MT.parting_surface(shape, pull, margin=margin)
        elif self.kind == "shutoffs":
            MT.shutoff_faces(shape, pull)
        else:
            MT.split_block(shape, pull, margin=margin, allow_undercuts=self.allow_box.isChecked())

    # ---- task dialog protocol
    def accept(self):
        try:
            return self._accept()
        except ReferenceError:
            self.say(_tr("The source was deleted."))
            return False

    def _accept(self):
        src = self.source
        if src is None:
            self.say(_tr("Select exactly one solid first."))
            return False
        doc = src.Document
        margin = self.margin()
        if not margin > 0.0:
            self.say(_tr("Margin must be above 0"))
            return False
        pull = self.local_pull()
        doc.openTransaction(TRANSACTIONS[self.kind])
        feature = None
        try:
            feature = self._make(doc, pull, margin)
            container = src.getParentGeoFeatureGroup()
            if container is not None:
                container.addObject(feature)
            doc.recompute()
            ok = feature.isValid()
            message = ""
            if not ok:
                message = feature.getStatusString()
        except Exception as e:
            ok, message = False, str(e) or e.__class__.__name__
        if not ok:
            doc.abortTransaction()
            try:
                self._direct(pull, margin)
            except Exception as e:  # the guard's own message
                message = str(e) or message
            self.say(message or _tr("The feature did not recompute"))
            return False
        doc.commitTransaction()
        self.feature = feature
        return True

    def reject(self):
        return True


def _container_chain(source):
    """The placement of the containers that hold ``source`` (identity when there is none)."""
    chain = SG.parent_placement(source)
    return App.Placement() if chain is None else chain


def _global_axis_pull(box):
    return App.Vector(*box.currentData())


class SideActionsPanel(_PanelBase):
    """Task panel of the side actions feature on one solid (pull, clearance, status line)."""

    TRANSACTION = "Side actions"

    def __init__(self, source=None):
        if source is None:
            found = selected_tooling_sources()
            source = found[0] if len(found) == 1 and _holds_solid(found[0]) else None
        self.source = source
        self.feature = None
        self._spins = []

        form = QtWidgets.QWidget()
        form.setObjectName("G17_SideActionsPanel")
        form.setWindowTitle(_tr(self.TRANSACTION))
        self.form = form
        layout = QtWidgets.QVBoxLayout(form)
        top = QtWidgets.QFormLayout()
        layout.addLayout(top)
        self.source_label = QtWidgets.QLabel(source.Label if source is not None else "", form)
        self.source_label.setObjectName("G17_SideSource")
        self._row(top, "Source", self.source_label)
        self.pull_box = self._combo("G17_SidePull", list(_PULLS))
        self.pull_box.setCurrentIndex(4)  # +Z
        self._row(top, "Pull direction", self.pull_box)
        self.clearance_spin = self._quantity("G17_SideClearance", "mm", DEFAULT_CLEARANCE, 0.0, 1e6)
        self.clearance_spin.setToolTip(_tr("Extra travel added to each slide"))
        self._spins.append(self.clearance_spin)
        self._row(top, "Clearance", self.clearance_spin)
        self.status = QtWidgets.QLabel(form)
        self.status.setObjectName("G17_SideStatus")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        layout.addStretch()
        self._relay = _Relay(lambda: None, form)  # the spin box signal needs a receiver; nothing to preview
        self._wire_destroyed()
        if source is None:
            self.say(_tr("Select exactly one solid first."))

    def say(self, text):
        self.status.setText(text)

    def global_pull(self):
        return _global_axis_pull(self.pull_box)

    def clearance(self):
        return float(self.clearance_spin.property("rawValue"))

    def local_pull(self):
        """The global pull turned into the source's container frame (the rotation of the containers, inverted)."""
        return _container_chain(self.source).Rotation.inverted().multVec(self.global_pull())

    def accept(self):
        try:
            return self._accept()
        except ReferenceError:
            self.say(_tr("The source was deleted."))
            return False

    def _accept(self):
        src = self.source
        if src is None:
            self.say(_tr("Select exactly one solid first."))
            return False
        clearance = self.clearance()
        if not clearance >= 0.0:
            self.say(_tr("Clearance must not be negative"))
            return False
        doc = src.Document
        pull = self.local_pull()
        doc.openTransaction(self.TRANSACTION)
        feature = None
        try:
            feature = MS.makeSideActions(src, pull, clearance, doc=doc)
            doc.recompute()
            ok = feature.isValid()
            message = "" if ok else feature.getStatusString()
        except Exception as e:
            ok, message = False, str(e) or e.__class__.__name__
        if not ok:
            doc.abortTransaction()
            try:
                MS.side_actions(src.Shape.copy(), pull, clearance=clearance)
            except Exception as e:  # the analysis's own message
                message = str(e) or message
            self.say(message or _tr("The feature did not recompute"))
            return False
        doc.commitTransaction()
        self.feature = feature
        return True

    def reject(self):
        return True


class MouldBasePanel(_PanelBase):
    """Task panel of the mould base feature on one core and cavity feature."""

    TRANSACTION = "Mould base"

    def __init__(self, source=None):
        if source is None:
            found = selected_tooling_sources()
            source = found[0] if len(found) == 1 and len(getattr(found[0], "Shape", Part.Shape()).Solids) == 2 else None
        self.source = source
        self.feature = None
        self.points = []  # global coordinates, parallel to the rows of the list
        self._spins = []
        self._busy = True

        form = QtWidgets.QWidget()
        form.setObjectName("G17_MouldBasePanel")
        form.setWindowTitle(_tr(self.TRANSACTION))
        self.form = form
        layout = QtWidgets.QVBoxLayout(form)
        top = QtWidgets.QFormLayout()
        layout.addLayout(top)
        self.source_label = QtWidgets.QLabel(source.Label if source is not None else "", form)
        self.source_label.setObjectName("G17_BaseSource")
        self._row(top, "Source", self.source_label)
        self.has_pull = source is not None and hasattr(source, "Pull")
        self.pull_box = None
        self.pull_label = None
        if self.has_pull:
            g = _container_chain(source).Rotation.multVec(App.Vector(source.Pull))
            self.pull_label = QtWidgets.QLabel("%.3f, %.3f, %.3f" % (g.x, g.y, g.z), form)
            self.pull_label.setObjectName("G17_BasePullValue")
            self._row(top, "Pull direction", self.pull_label)
        else:
            self.pull_box = self._combo("G17_BasePull", list(_PULLS))
            self.pull_box.setCurrentIndex(4)  # +Z
            self._row(top, "Pull direction", self.pull_box)
        plates = [(_tr("Automatic"), None)] + [("%d" % n, float(n)) for n in MB.PLATE_SIZES]
        self.plate_box = self._combo("G17_BasePlate", plates)
        self._row(top, "Plate size", self.plate_box)
        self.auto_stroke = self._check("G17_BaseAutoStroke", "Automatic stroke", True)
        top.addRow(self.auto_stroke)
        self.stroke_spin = self._quantity("G17_BaseStroke", "mm", DEFAULT_STROKE, 0.1, 1e6)
        self.stroke_spin.setEnabled(False)
        self._spins.append(self.stroke_spin)
        self._row(top, "Stroke", self.stroke_spin)
        pins = [("%g" % d, float(d)) for d in sorted(MB.EJECTOR_PIN)]
        self.return_box = self._combo("G17_BaseReturnD", pins)
        self.return_box.setCurrentIndex(self.return_box.findData(10.0))
        self._row(top, "Return pin diameter", self.return_box)
        self.ejector_box = self._combo("G17_BaseEjectorD", pins)
        self.ejector_box.setCurrentIndex(self.ejector_box.findData(4.0))
        self._row(top, "Ejector pin diameter", self.ejector_box)
        self.pillar_box = self._combo("G17_BasePillar", [])
        self._row(top, "Guide pillar diameter", self.pillar_box)

        self.point_list = QtWidgets.QListWidget(form)
        self.point_list.setObjectName("G17_BasePoints")
        self.point_list.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self._row(top, "Ejector points", self.point_list)
        buttons = QtWidgets.QHBoxLayout()
        self.add_button = QtWidgets.QPushButton(_tr("Add picked points"), form)
        self.add_button.setObjectName("G17_BaseAddPicked")
        self.remove_button = QtWidgets.QPushButton(_tr("Remove"), form)
        self.remove_button.setObjectName("G17_BaseRemove")
        self.clear_button = QtWidgets.QPushButton(_tr("Clear"), form)
        self.clear_button.setObjectName("G17_BaseClear")
        for b in (self.add_button, self.remove_button, self.clear_button):
            buttons.addWidget(b)
        layout.addLayout(buttons)
        self.status = QtWidgets.QLabel(form)
        self.status.setObjectName("G17_BaseStatus")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        layout.addStretch()

        self._relay_pillars = _Relay(self._inputs_changed, form)
        self._relay_status = _Relay(self._pillar_changed, form)
        self._relay_stroke = _Relay(self._stroke_toggled, form)
        self._wire_destroyed()
        for box in (self.plate_box, self.return_box, self.ejector_box):
            box.currentIndexChanged.connect(self._relay_pillars.changed)
        if self.pull_box is not None:
            self.pull_box.currentIndexChanged.connect(self._relay_pillars.changed)
        self.auto_stroke.toggled.connect(self._relay_stroke.toggled)
        self._connect_spin_to(self.stroke_spin, self._relay_pillars)
        self.pillar_box.currentIndexChanged.connect(self._relay_status.changed)
        self.add_button.clicked.connect(self._add_picked)
        self.remove_button.clicked.connect(self._remove_selected)
        self.clear_button.clicked.connect(self._clear_points)

        self._busy = False
        if source is None:
            self.say(_tr("Select exactly one core and cavity feature first."))
        else:
            self._refresh_pillars()

    def _connect_spin_to(self, spin, relay):
        QtCore.QObject.connect(spin, QtCore.SIGNAL("valueChanged(double)"), relay, QtCore.SLOT("changed()"))

    def say(self, text):
        self.status.setText(text)

    # ---- inputs
    def _chain(self):
        return _container_chain(self.source)

    def local_pull(self):
        """The pull in the source's container frame: the source's own ``Pull``, or the selected global axis
        turned by the inverse of the rotation of the containers."""
        if self.has_pull:
            return App.Vector(self.source.Pull)
        return self._chain().Rotation.inverted().multVec(_global_axis_pull(self.pull_box))

    def parameters(self):
        """The keyword parameters of ``mould_base`` set by the panel, without the pillar and the points."""
        plate = self.plate_box.currentData()
        return {
            "plate_size": plate,
            "stroke": None if self.auto_stroke.isChecked() else float(self.stroke_spin.property("rawValue")),
            "ejector_d": float(self.ejector_box.currentData()),
            "return_d": float(self.return_box.currentData()),
        }

    def local_points(self):
        inv = self._chain().inverse()
        return [inv.multVec(p) for p in self.points]

    def _solids(self):
        solids = self.source.Shape.Solids
        return solids[0], solids[1]

    def pillar_d(self):
        data = self.pillar_box.currentData()
        return None if data is None else float(data)

    # ---- change handling
    def _stroke_toggled(self, on=None):
        self.stroke_spin.setEnabled(not self.auto_stroke.isChecked())
        self._inputs_changed()

    def _inputs_changed(self, *_a):
        if not self._busy and self.source is not None:
            self._refresh_pillars()

    def _pillar_changed(self, *_a):
        if not self._busy and self.source is not None:
            self._refresh_status()

    def _refresh_pillars(self):
        """Offer exactly the pillar sizes that fit the current plate, stroke and pin diameters (no ejector points)."""
        core, cavity = self._solids()
        prm = self.parameters()
        try:
            sizes = MB.fitting_pillar_sizes(core, cavity, self.local_pull(), **prm)
            failure = None
        except (MB.MoldBaseError, ValueError, RuntimeError, ReferenceError) as e:
            sizes, failure = [], str(e) or e.__class__.__name__
        previous = self.pillar_d()
        if previous in sizes:
            choice = previous
        elif 20.0 in sizes:
            choice = 20.0
        else:
            below = [d for d in sizes if d < 20]
            choice = max(below) if below else (min(sizes) if sizes else None)
        self._busy = True
        try:
            self.pillar_box.clear()
            for d in sizes:
                self.pillar_box.addItem("%g" % d, float(d))
            if choice is not None:
                self.pillar_box.setCurrentIndex(self.pillar_box.findData(float(choice)))
        finally:
            self._busy = False
        if not sizes:
            if failure is None:
                try:
                    MB.mould_base(core, cavity, self.local_pull(), pillar_d=20, **prm)
                    failure = ""
                except (MB.MoldBaseError, ValueError, RuntimeError) as e:
                    failure = str(e) or e.__class__.__name__
            self.say(_tr("No guide pillar size fits: ") + failure)
            return
        self._refresh_status()

    def _build(self):
        core, cavity = self._solids()
        return MB.mould_base(
            core,
            cavity,
            self.local_pull(),
            pillar_d=self.pillar_d(),
            ejector_points=self.local_points(),
            **self.parameters(),
        )

    def _refresh_status(self):
        if self.pillar_d() is None:
            return
        try:
            res = self._build()
        except (MB.MoldBaseError, ValueError, RuntimeError) as e:
            self.say(str(e) or e.__class__.__name__)
            return
        n = len(self.points)
        self.say(
            _tr("Builds: plate %g mm, stroke %g mm, %d ejector %s")
            % (res["plate_size"], res["stroke"], n, "pin" if n == 1 else "pins")
        )

    # ---- ejector points
    def _list_points(self):
        self.point_list.clear()
        for p in self.points:
            self.point_list.addItem("%.3f, %.3f, %.3f" % (p.x, p.y, p.z))

    def _core_global(self):
        core, _ = self._solids()
        return core.transformed(self._chain().toMatrix())

    def _global_pull(self):
        return self._chain().Rotation.multVec(self.local_pull())

    def _picked(self):
        out = []
        try:
            selection = Gui.Selection.getSelectionEx("", 0)
        except Exception:
            return out
        for sel in selection:
            for p in sel.PickedPoints:
                out.append(App.Vector(p))
        return out

    def _add_picked(self, *_a):
        if self.source is None:
            return
        try:
            core, pull = self._core_global(), self._global_pull()
        except ReferenceError:
            self.say(_tr("The source was deleted."))
            return
        missed = False
        for p in self._picked():
            try:
                self.points.append(MB.project_to_core(core, pull, p))
            except MB.MoldBaseError:
                missed = True
        self._list_points()
        if self.pillar_d() is not None:
            self._refresh_status()
        if missed:
            self.say(_tr("A picked point misses the core"))

    def _remove_selected(self, *_a):
        rows = sorted({self.point_list.row(i) for i in self.point_list.selectedItems()}, reverse=True)
        for r in rows:
            del self.points[r]
        self._list_points()
        self._refresh_after_points()

    def _clear_points(self, *_a):
        self.points = []
        self._list_points()
        self._refresh_after_points()

    def _refresh_after_points(self):
        if self.source is not None and self.pillar_d() is not None:
            self._refresh_status()

    # ---- task dialog protocol
    def accept(self):
        try:
            return self._accept()
        except ReferenceError:
            self.say(_tr("The source was deleted."))
            return False

    def _accept(self):
        src = self.source
        if src is None:
            self.say(_tr("Select exactly one core and cavity feature first."))
            return False
        if self.pillar_d() is None:
            return False  # the status line already says why no guide pillar fits
        doc = src.Document
        params = dict(self.parameters())
        params["pillar_d"] = self.pillar_d()
        params["ejector_points"] = self.local_points()
        pull = None if self.has_pull else self.local_pull()
        doc.openTransaction(self.TRANSACTION)
        feature = None
        try:
            feature = MB.makeMouldBase(src, pull, doc=doc, **params)
            doc.recompute()
            ok = feature.isValid()
            message = "" if ok else feature.getStatusString()
        except Exception as e:
            ok, message = False, str(e) or e.__class__.__name__
        if not ok:
            doc.abortTransaction()
            try:
                self._build()
            except Exception as e:  # the guard's own message
                message = str(e) or message
            self.say(message or _tr("The feature did not recompute"))
            return False
        doc.commitTransaction()
        self.feature = feature
        return True

    def reject(self):
        return True


# -------------------------------------------------------------------- commands


class _MoldCommand:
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

    def _selection_ok(self):
        return len(selected_solid_objects()) >= 1

    def IsActive(self):
        return Gui.ActiveDocument is not None and not Gui.Control.activeDialog() and self._selection_ok()

    def _panel(self):
        raise NotImplementedError

    def Activated(self):
        panel = self._panel()
        try:
            Gui.Control.showDialog(panel)
        except Exception:
            panel.reject()  # no overlay outlives a dialog that never opened
            raise


class _AnalysisCommand(_MoldCommand):
    pixmap = "Surface_MoldAnalysis"
    menu = "Mould analysis"
    tip = "Colour the selected solids by mould class (draft and undercuts) about a pull direction and draw the parting line"
    status = "Show a mould analysis of the selection in the 3D view"

    def _panel(self):
        return MoldAnalysisPanel()


class _ToolingCommand(_MoldCommand):
    kind = ""

    def _selection_ok(self):
        found = selected_tooling_sources()
        return len(found) == 1 and _holds_solid(found[0])

    def _panel(self):
        return MoldToolingPanel(self.kind)


class _PartingSurfaceCommand(_ToolingCommand):
    kind = "partingsurface"
    pixmap = "Surface_PartingSurface"
    menu = "Parting surface"
    tip = "Make the parting surface of the selected solid for a pull direction: its inner edge is the parting line, it reaches past the mould block"
    status = "Create a parting surface feature from the selected solid"


class _ShutoffsCommand(_ToolingCommand):
    kind = "shutoffs"
    pixmap = "Surface_Shutoffs"
    menu = "Shut-off surfaces"
    tip = "Make the shut-off faces that close the through-openings (holes, windows, bores) of the selected solid"
    status = "Create a shut-off surfaces feature from the selected solid"


class _CoreCavityCommand(_ToolingCommand):
    kind = "corecavity"
    pixmap = "Surface_CoreCavity"
    menu = "Core and cavity"
    tip = "Split a mould block around the selected solid into a core and a cavity along its parting surface"
    status = "Create a core and cavity feature from the selected solid"


class _SideActionsCommand(_MoldCommand):
    pixmap = "Surface_SideActions"
    menu = "Side actions"
    tip = "Find the undercut faces of the selected solid and sweep each one along the direction its slide moves out"
    status = "Create a side actions feature from the selected solid"

    def _selection_ok(self):
        found = selected_tooling_sources()
        return len(found) == 1 and _holds_solid(found[0])

    def _panel(self):
        return SideActionsPanel()


class _MouldBaseCommand(_MoldCommand):
    pixmap = "Surface_MouldBase"
    menu = "Mould base"
    tip = "Build a mould base around the selected core and cavity: plates, guide pillars and bushes, return pins and ejector pins"
    status = "Create a mould base feature from the selected core and cavity"

    def _selection_ok(self):
        found = selected_tooling_sources()
        return len(found) == 1 and len(getattr(found[0], "Shape", Part.Shape()).Solids) == 2

    def _panel(self):
        return MouldBasePanel()


COMMANDS = (
    ("Surface_MoldAnalysis", _AnalysisCommand),
    ("Surface_PartingSurface", _PartingSurfaceCommand),
    ("Surface_Shutoffs", _ShutoffsCommand),
    ("Surface_CoreCavity", _CoreCavityCommand),
    ("Surface_SideActions", _SideActionsCommand),
    ("Surface_MouldBase", _MouldBaseCommand),
)


def register():
    for name, cls in COMMANDS:
        Gui.addCommand(name, cls())


register()
