# SPDX-License-Identifier: LGPL-2.1-or-later
"""Task panels of the Routing workbench: ``Pipe route`` and ``Fitted run`` (cad-fork G17 slice 5c-2a). Imported only from the
GUI side (``RoutingCommands``); the App modules never import it.

Both panels take their path from the selection (``resolve_source``): one sketch or Draft wire, or two or more picked
vertices in pick order. The points are global; before any ``make`` call they are turned into the frame of the container that
will hold the features (``RouteSource.target_container``, never a Body). The status line is recomputed on every input change
from the same planning calls the builders make, so it shows a refusal before OK does. OK is one undo transaction; a refusal
inside OK aborts it, adds nothing, keeps the panel open and shows the message. Cancel changes nothing.

Clean room: written from FreeCAD's Python task dialog protocol and the Qt public API; layout rules from the mould panels
(quantity boxes through the UI loader, wrappers released when the form dies). No module-level name holds a widget.
"""

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtWidgets

import Fitting
import RouteGeom
import RouteSource
import RouteSpec
from Route import makeRoute
from RouteSpec import RoutingError

ROUTE_TITLE = "Pipe route"
RUN_TITLE = "Fitted run"
NO_SOURCE = "Select a sketch, a Draft wire or at least two vertices first."
DEFAULT_SIZE = "DN50 Sch 40"


def _tr(text):
    return QtCore.QCoreApplication.translate("Routing", text)


# ------------------------------------------------------------------ selection


class Source:
    """The path a panel builds along: ``points`` (global, None when the path was refused with ``error``), the container
    that will hold the features (None for the document root), the document and a ``label`` for the Source line."""

    def __init__(self, label, points, container, doc, error=""):
        self.label = label
        self.points = points
        self.container = container
        self.doc = doc
        self.error = error


def _key(obj):
    return (obj.Document.Name, obj.Name)


def _picks():
    """One ``(top, subname, leaf, element)`` per pick of the whole selection, in global pick order."""
    out = []
    try:
        selection = Gui.Selection.getCompleteSelection(0)
    except Exception:
        return out
    for sel in selection:
        top = sel.Object
        for name in list(sel.SubElementNames) or [""]:
            cut = name.rfind(".") + 1
            prefix, element = name[:cut], name[cut:]
            leaf = top.getSubObject(prefix, 1) if prefix else top
            if leaf is not None and hasattr(leaf, "Document"):
                out.append((top, name, leaf, element))
    return out


def _is_vertex(element):
    return element.startswith("Vertex") and element[6:].isdigit()


def _vertex_point(top, name):
    import Part

    try:
        return App.Vector(Part.getShape(top, name, needSubElement=True, transform=True).Point)
    except Exception:
        return None


def resolve_source():
    """The ``Source`` of the current selection, or None when nothing usable is selected.

    Exactly one sketch or Draft wire (the whole object or any of its sub-elements): that object. Otherwise two or more
    vertex picks: the picks, global points in pick order, in the shared container of the picked objects or the root."""
    picks = _picks()
    leaves = {}
    for _top, _name, leaf, _el in picks:
        leaves.setdefault(_key(leaf), leaf)
    if len(leaves) == 1:
        obj = next(iter(leaves.values()))
        if RouteSource.is_path_object(obj):
            try:
                return Source(obj.Label, RouteSource.path_from_object(obj), RouteSource.target_container(obj), obj.Document)
            except RoutingError as e:
                return Source(obj.Label, None, RouteSource.target_container(obj), obj.Document, str(e))
    points, objects = [], []
    for top, name, leaf, element in picks:
        if _is_vertex(element):
            p = _vertex_point(top, name)
            if p is not None:
                points.append(p)
                objects.append(leaf)
    if len(points) < 2:
        return None
    containers = {}
    for obj in objects:
        c = RouteSource.target_container(obj)
        containers[None if c is None else _key(c)] = c
    container = next(iter(containers.values())) if len(containers) == 1 else None
    return Source("%d picked points" % len(points), points, container, objects[0].Document)


def source_is_active():
    """True when the selection holds a sketch or Draft wire, or two or more vertex picks."""
    try:
        return resolve_source() is not None
    except Exception:
        return False


# ------------------------------------------------------------------ widgets


class _Relay(QtCore.QObject):
    """Receiver of every widget signal of a panel. A real ``QObject`` slot keeps PySide from creating dynamic slots on the
    sender (a flaky crash in ``addMetaMethod`` on a spin box)."""

    def __init__(self, callback, parent):
        super().__init__(parent)
        self._callback = callback

    @QtCore.Slot()
    def changed(self):
        self._callback()

    @QtCore.Slot(bool)
    def toggled(self, on):
        self._callback(on)

    @QtCore.Slot()
    def finished(self):
        self._callback()


def _quantity_spin_box():
    """A ``Gui::QuantitySpinBox`` made by the UI loader (a widget class the Python bindings do not wrap)."""
    return Gui.UiLoader().createWidget("Gui::QuantitySpinBox")


class _PanelBase:
    """Source block, status line and the widget helpers both panels share."""

    TITLE = ""
    PREFIX = "Routing_"

    def _build_common(self, source):
        self.source = resolve_source() if source is None else source
        self.feature = None
        self.pieces = []
        self._spins = []
        self._rows = {}
        self._busy = True
        form = QtWidgets.QWidget()
        form.setObjectName(self.PREFIX + "Panel")
        form.setWindowTitle(_tr(self.TITLE))
        self.form = form
        layout = QtWidgets.QVBoxLayout(form)
        self.source_label = self._text(self.PREFIX + "Source", layout)
        self.start_label = self._text(self.PREFIX + "Start", layout)
        self.start_label.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        self.reverse_box = self._check(self.PREFIX + "Reverse", "Reverse direction", False)
        layout.addWidget(self.reverse_box)
        self.inputs = QtWidgets.QFormLayout()
        self.inputs.setFieldGrowthPolicy(QtWidgets.QFormLayout.AllNonFixedFieldsGrow)
        layout.addLayout(self.inputs)
        self.layout_ = layout
        self._relay = _Relay(self._changed, form)
        self._relay_toggled = _Relay(self._changed, form)
        self._wire_destroyed()
        self.reverse_box.toggled.connect(self._relay_toggled.toggled)

    def _finish_common(self):
        self.status = self._text(self.PREFIX + "Status", self.layout_)
        self.layout_.addStretch()
        self._busy = False
        self.refresh()

    def _text(self, name, layout):
        label = QtWidgets.QLabel(self.form)
        label.setObjectName(name)
        label.setWordWrap(True)
        layout.addWidget(label)
        return label

    def _combo(self, name, items, minimum_contents=0):
        box = QtWidgets.QComboBox(self.form)
        box.setObjectName(name)
        for label, data in items:
            box.addItem(label, data)
        if minimum_contents:
            box.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToContents)
            box.setMinimumContentsLength(minimum_contents)
        box.currentIndexChanged.connect(self._relay.changed)
        return box

    def _row(self, text, widget):
        label = QtWidgets.QLabel(_tr(text), self.form)
        label.setObjectName(widget.objectName() + "_Label")
        label.setBuddy(widget)
        self.inputs.addRow(label, widget)
        self._rows[widget] = label

    def _show_row(self, widget, visible):
        widget.setVisible(visible)
        self._rows[widget].setVisible(visible)

    def _check(self, name, text, on):
        box = QtWidgets.QCheckBox(_tr(text), self.form)
        box.setObjectName(name)
        box.setChecked(on)
        return box

    def _quantity(self, name, unit, value, minimum, maximum, decimals=6):
        spin = _quantity_spin_box()
        spin.setParent(self.form)
        spin.setObjectName(name)
        spin.setProperty("unit", unit)
        spin.setProperty("minimum", minimum)
        spin.setProperty("maximum", maximum)
        spin.setProperty("decimals", decimals)
        spin.setProperty("rawValue", value)
        QtCore.QObject.connect(spin, QtCore.SIGNAL("valueChanged(double)"), self._relay, QtCore.SLOT("changed()"))
        self._spins.append(spin)
        return spin

    @staticmethod
    def _value(spin):
        return float(spin.property("rawValue"))

    def _release_wrappers(self):
        # the spin boxes are made by the UI loader, so Shiboken does not see them die with the form; drop the wrappers at
        # once, or a later widget made at the same address comes back as a stale wrapper
        import shiboken6

        for spin in getattr(self, "_spins", ()):
            try:
                shiboken6.invalidate(spin)
            except Exception:
                pass

    def _wire_destroyed(self):
        self._relay_done = _Relay(self._release_wrappers, self.form)
        QtCore.QObject.connect(self.form, QtCore.SIGNAL("destroyed()"), self._relay_done, QtCore.SLOT("finished()"))

    # ---- source
    def points_global(self):
        """The path in global coordinates after Reverse, or None when there is none."""
        if self.source is None or self.source.points is None:
            return None
        pts = [App.Vector(p) for p in self.source.points]
        if self.reverse_box.isChecked():
            pts.reverse()
        return pts

    def points_in_container(self):
        pts = self.points_global()
        return None if pts is None else RouteSource.to_container_frame(pts, self.source.container)

    def _refresh_source(self):
        if self.source is None:
            self.source_label.setText(_tr("Source: none"))
            self.start_label.setText("")
            return
        self.source_label.setText(_tr("Source: ") + self.source.label)
        pts = self.points_global()
        self.start_label.setText("" if not pts else _tr("Start: ") + "%.3f, %.3f, %.3f" % (pts[0].x, pts[0].y, pts[0].z))

    # ---- status
    def say(self, text):
        self.status.setText(text)

    def _changed(self, *_args):
        if not self._busy:
            self.refresh()

    def evaluate(self):
        """The status text of the current inputs and whether it is a refusal: ``(text, refused)``."""
        if self.source is None:
            return _tr(NO_SOURCE), True
        if self.source.points is None:
            return self.source.error, True
        try:
            return self._status_text(self.points_in_container()), False
        except RoutingError as e:
            return str(e), True

    def refresh(self):
        self._refresh_source()
        self.refused = True
        text, self.refused = self.evaluate()
        self.say(text)

    # ---- task dialog protocol
    def getStandardButtons(self):
        return QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel

    def isAllowedAlterDocument(self):
        return True

    def accept(self):
        try:
            return self._accept()
        except ReferenceError:
            self.say(_tr("The source was deleted."))
            return False

    def _accept(self):
        text, refused = self.evaluate()
        if refused:
            self.say(text)
            return False
        doc = self.source.doc
        points = self.points_in_container()
        doc.openTransaction(self.TITLE)
        try:
            made = self._make(doc, points, self.source.container)
            doc.recompute()
            for obj in made:
                if not obj.isValid():
                    raise RoutingError(obj.getStatusString() or _tr("The feature did not recompute"))
        except Exception as e:
            doc.abortTransaction()
            self.say(str(e) or e.__class__.__name__)
            return False
        doc.commitTransaction()
        self.pieces = made
        self.feature = made[0] if len(made) == 1 else None
        return True

    def reject(self):
        return True


def _size_items():
    return [(key, key) for key in RouteSpec.pipe_keys()]


# ------------------------------------------------------------------ panels


class RoutePanel(_PanelBase):
    """Task panel of the ``Pipe route`` command: a bent pipe or tube along the source path."""

    TITLE = ROUTE_TITLE
    PREFIX = "Routing_Route"

    def __init__(self, source=None):
        self._build_common(source)
        self.kind_box = self._combo(self.PREFIX + "Kind", [(_tr("Pipe"), "pipe"), (_tr("Tube"), "tube")])
        self._row("Pipe or tube", self.kind_box)
        self.size_box = self._combo(self.PREFIX + "Size", _size_items(), 14)
        self.size_box.setCurrentIndex(self.size_box.findData(DEFAULT_SIZE))
        self._row("Size", self.size_box)
        self.od_spin = self._quantity(self.PREFIX + "Od", "mm", 25.0, 0.0, 1e6)
        self._row("Outside diameter", self.od_spin)
        self.wall_spin = self._quantity(self.PREFIX + "Wall", "mm", 2.0, 0.0, 1e6)
        self._row("Wall", self.wall_spin)
        self.bend_box = self._combo(self.PREFIX + "Bend", [], 14)
        self._row("Bend radius", self.bend_box)
        self.multiple_spin = QtWidgets.QDoubleSpinBox(self.form)
        self.multiple_spin.setObjectName(self.PREFIX + "Multiple")
        self.multiple_spin.setDecimals(3)
        self.multiple_spin.setRange(0.0, 1000.0)
        self.multiple_spin.setValue(2.5)
        QtCore.QObject.connect(self.multiple_spin, QtCore.SIGNAL("valueChanged(double)"), self._relay, QtCore.SLOT("changed()"))
        self._row("Diameter multiple", self.multiple_spin)
        self.custom_spin = self._quantity(self.PREFIX + "Custom", "mm", 100.0, 0.0, 1e6)
        self._row("Custom radius", self.custom_spin)
        self._fill_bends()
        self.kind_box.currentIndexChanged.connect(self._kind_changed)
        self.bend_box.currentIndexChanged.connect(self._layout_rows)
        self._layout_rows()
        self._finish_common()

    # ---- inputs
    def kind(self):
        return self.kind_box.currentData()

    def bend_mode(self):
        return self.bend_box.currentData()

    def _fill_bends(self):
        items = (
            [("LR", "LR"), ("3R", "3R"), (_tr("Custom"), "custom")]
            if self.kind() == "pipe"
            else [(_tr("Multiple of diameter"), "multiple"), (_tr("Custom"), "custom")]
        )
        was = self._busy
        self._busy = True
        self.bend_box.clear()
        for label, data in items:
            self.bend_box.addItem(label, data)
        self._busy = was

    def _kind_changed(self, *_args):
        self._fill_bends()
        self._layout_rows()
        self._changed()

    def _layout_rows(self, *_args):
        pipe = self.kind() == "pipe"
        self._show_row(self.size_box, pipe)
        self._show_row(self.od_spin, not pipe)
        self._show_row(self.wall_spin, not pipe)
        self._show_row(self.multiple_spin, not pipe and self.bend_mode() == "multiple")
        self._show_row(self.custom_spin, self.bend_mode() == "custom")
        self._changed()

    def spec_and_radius(self):
        """The spec dict and the centreline radius in mm of the current inputs (``RoutingError`` when one refuses)."""
        if self.kind() == "pipe":
            spec = RouteSpec.spec_from_size(self.size_box.currentData())
        else:
            spec = RouteSpec.tube_spec(self._value(self.od_spin), self._value(self.wall_spin))
        mode = self.bend_mode()
        if mode == "custom":
            return spec, self._value(self.custom_spin)
        if mode == "multiple":
            return spec, RouteSpec.bend_radius(spec, "%gD" % self.multiple_spin.value())
        return spec, RouteSpec.bend_radius(spec, mode)

    def _status_text(self, points):
        spec, radius = self.spec_and_radius()
        plan = RouteGeom.plan_route(points, radius)
        RouteGeom.build_route(points, spec, radius)
        return _tr("Cut length: %.3f mm, %d bends") % (plan["cut_length"], len(plan["points"]) - 2)

    def _make(self, doc, points, container):
        spec, radius = self.spec_and_radius()
        return [makeRoute(points, spec, radius, doc=doc, container=container)]


class RunPanel(_PanelBase):
    """Task panel of the ``Fitted run`` command: straight pipes and welded elbows along the source path."""

    TITLE = RUN_TITLE
    PREFIX = "Routing_Run"

    def __init__(self, source=None):
        self._build_common(source)
        self.size_box = self._combo(self.PREFIX + "Size", _size_items(), 14)
        self.size_box.setCurrentIndex(self.size_box.findData(DEFAULT_SIZE))
        self._row("Size", self.size_box)
        self.tolerance_spin = self._quantity(self.PREFIX + "Tolerance", "deg", 0.01, 0.0, 90.0)
        self._row("Turn tolerance", self.tolerance_spin)
        self.straight_spin = self._quantity(self.PREFIX + "MinStraight", "mm", 0.001, 0.0, 1e6)
        self._row("Minimum straight", self.straight_spin)
        self._finish_common()

    def options(self):
        return {
            "turn_tol_deg": self._value(self.tolerance_spin),
            "min_straight": self._value(self.straight_spin),
        }

    def _status_text(self, points):
        plan = Fitting.plan_run(points, self.size_box.currentData(), **self.options())
        return _tr("Cuts: %s mm; turns: %s degrees; end offset: %.3f mm") % (
            ", ".join("%.3f" % c for c in plan["cuts_mm"]),
            ", ".join("%d" % t for t in plan["turns_deg"]),
            plan["end_offset_mm"],
        )

    def _make(self, doc, points, container):
        run = Fitting.fit_route(points, self.size_box.currentData(), doc=doc, container=container, **self.options())
        return list(run["pieces"])


def show(panel):
    Gui.Control.showDialog(panel)
    return panel
