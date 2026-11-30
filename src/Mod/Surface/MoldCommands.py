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

Sources (clean room): generic mould-design practice; FreeCAD's own Python task panels and commands
(``Gui.Control.showDialog``, the ``GetResources`` / ``IsActive`` / ``Activated`` protocol); the Qt
documentation.
"""

import FreeCAD as App
import FreeCADGui as Gui
import Part
from PySide import QtCore, QtWidgets

import MoldAnalysis as MA
import MoldGui
import MoldTooling as MT
import SurfaceAnalysisGui as SG
from SurfaceAnalysisCommands import _PULLS, _Relay, _quantity_spin_box, _sub_type

__all__ = ["MoldAnalysisPanel", "MoldToolingPanel", "selected_solid_objects", "selected_tooling_sources"]

DEFAULT_MIN_DRAFT = 1.0
DEFAULT_MARGIN = 10.0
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


COMMANDS = (
    ("Surface_MoldAnalysis", _AnalysisCommand),
    ("Surface_PartingSurface", _PartingSurfaceCommand),
    ("Surface_Shutoffs", _ShutoffsCommand),
    ("Surface_CoreCavity", _CoreCavityCommand),
)


def register():
    for name, cls in COMMANDS:
        Gui.addCommand(name, cls())


register()
