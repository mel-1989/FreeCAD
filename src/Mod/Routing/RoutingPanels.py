# SPDX-License-Identifier: LGPL-2.1-or-later
"""Task panels of the Routing workbench: ``Pipe route``, ``Fitted run``, ``Nailboard drawing``, ``Export nailboard`` and ``Wire harness``
(cad-fork G17 slices 5c-2a, 5c-2b, 6c-1 and 6c-2). Imported only from the
GUI side (``RoutingCommands``); the App modules never import it.

Both panels take their path from the selection (``resolve_source``): one sketch or Draft wire, or two or more picked
vertices in pick order. The points are global; before any ``make`` call they are turned into the frame of the container that
will hold the features (``RouteSource.target_container``, never a Body). The status line is recomputed on every input change
from the same planning calls the builders make, so it shows a refusal before OK does. OK is one undo transaction; a refusal
inside OK aborts it, adds nothing, keeps the panel open and shows the message. Cancel changes nothing.

Clean room: written from FreeCAD's Python task dialog protocol and the Qt public API; layout rules from the mould panels
(quantity boxes through the UI loader, wrappers released when the form dies). No module-level name holds a widget.
"""

import json
import math
import os

import FreeCAD as App
import FreeCADGui as Gui
import Part
from PySide import QtCore, QtWidgets

import FitSpec
import Fitting
import Harness
import HarnessSource
import Mating
import Nailboard
import RouteGeom
import RouteSource
import RouteSpec
import Clash
import Route
from Fitting import makeFitting
from Route import makeRoute
from RouteSpec import RoutingError
import RoutingSelection as Sel
from RoutingSelection import Source, SourceDeleted, reread, resolve_source, source_is_active  # noqa: F401

ROUTE_TITLE = "Pipe route"
RUN_TITLE = "Fitted run"
FITTING_TITLE = "Pipe fitting"
CLASH_TITLE = "Clash check"
BOM_TITLE = "Pipe list"
NAILBOARD_TITLE = "Nailboard drawing"
EXPORT_TITLE = "Export nailboard"
HARNESS_TITLE = "Wire harness"
EDIT_HARNESS_TITLE = "Edit wire harness"
DEFAULT_WIRE_SIZE = "0.5 mm2"
NO_SOURCE = "Select a sketch, a Draft wire or at least two vertices first."
DEFAULT_SIZE = "DN50 Sch 40"
CLOSE_LEGS = "Warning: two legs of the path come closer than the outside diameter"


def _tr(text):
    return QtCore.QCoreApplication.translate("Routing", text)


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
        # the form can outlive its panel (a task dialog frees it later); the relay's Python object is then gone and the slot
        # reaches a bare wrapper with no callback
        callback = getattr(self, "_callback", None)
        if callback is not None:
            callback()

    @QtCore.Slot(int, int)
    def cell(self, row, column):
        self._callback()


def _quantity_spin_box():
    """A ``Gui::QuantitySpinBox`` made by the UI loader (a widget class the Python bindings do not wrap)."""
    return Gui.UiLoader().createWidget("Gui::QuantitySpinBox")


class _Form:
    """Widget helpers shared by every panel of the workbench: the form, labelled rows, relays and the task dialog protocol."""

    TITLE = ""
    PREFIX = "Routing_"

    def _init_form(self):
        self._spins = []
        self._rows = {}
        self._busy = True
        form = QtWidgets.QWidget()
        form.setObjectName(self.PREFIX + "Panel")
        form.setWindowTitle(_tr(self.TITLE))
        self.form = form
        self.layout_ = QtWidgets.QVBoxLayout(form)
        self._relay = _Relay(self._changed, form)
        self._relay_toggled = _Relay(self._changed, form)
        self._wire_destroyed()

    def _add_inputs(self):
        self.inputs = QtWidgets.QFormLayout()
        self.inputs.setFieldGrowthPolicy(QtWidgets.QFormLayout.AllNonFixedFieldsGrow)
        self.layout_.addLayout(self.inputs)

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

    def say(self, text):
        self.status.setText(text)

    def _changed(self, *_args):
        if not self._busy:
            self.refresh()

    def getStandardButtons(self):
        return QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel

    def isAllowedAlterDocument(self):
        return True

    def reject(self):
        return True


class _PanelBase(_Form):
    """Source block, status line and the source handling both route panels share."""

    def _build_common(self, source):
        self.source = resolve_source() if source is None else source
        self.feature = None
        self.pieces = []
        self._init_form()
        layout = self.layout_
        self.source_label = self._text(self.PREFIX + "Source", layout)
        self.start_label = self._text(self.PREFIX + "Start", layout)
        self.start_label.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        self.reverse_box = self._check(self.PREFIX + "Reverse", "Reverse direction", False)
        layout.addWidget(self.reverse_box)
        self._add_inputs()
        self.reverse_box.toggled.connect(self._relay_toggled.toggled)

    def _finish_common(self):
        self.status = self._text(self.PREFIX + "Status", self.layout_)
        self.warning = self._text(self.PREFIX + "Warning", self.layout_)
        self.layout_.addStretch()
        self._busy = False
        self.refresh()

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
    def evaluate(self):
        """The status text of the current inputs and whether it is a refusal: ``(text, refused)``."""
        try:
            self.source = reread(self.source)
        except SourceDeleted as e:
            return _tr(str(e)), True
        if self.source is None:
            return _tr(NO_SOURCE), True
        if self.source.points is None:
            return self.source.error, True
        try:
            return self._status_text(self.points_in_container()), False
        except RoutingError as e:
            return str(e), True

    def refresh(self):
        self.refused = True
        text, self.refused = self.evaluate()
        self._refresh_source()
        self.say(text)
        self.warning.setText(self._warning_text())

    def _outside_diameter(self):
        raise NotImplementedError

    def _warning_text(self):
        """``CLOSE_LEGS`` when two legs that are not neighbours come closer than the outside diameter, else empty."""
        pts = self.points_global()
        if not pts or len(pts) < 4:
            return ""
        try:
            od = self._outside_diameter()
            segments = [Part.makeLine(a, b) for a, b in zip(pts, pts[1:])]
            for i in range(len(segments)):
                for j in range(i + 2, len(segments)):
                    if segments[i].distToShape(segments[j])[0] < od:
                        return _tr(CLOSE_LEGS)
        except Exception:
            return ""
        return ""

    # ---- task dialog protocol
    def accept(self):
        try:
            return self._accept()
        except ReferenceError:
            self.say(_tr("the source was deleted"))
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
        self.multiple_spin.setSuffix(_tr(" D"))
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

    def _spec(self):
        if self.kind() == "pipe":
            return RouteSpec.spec_from_size(self.size_box.currentData())
        return RouteSpec.tube_spec(self._value(self.od_spin), self._value(self.wall_spin))

    def _outside_diameter(self):
        return self._spec()["od"]

    def spec_and_radius(self):
        """The spec dict and the centreline radius in mm of the current inputs (``RoutingError`` when one refuses)."""
        spec = self._spec()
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
        self.tolerance_spin = self._quantity(self.PREFIX + "Tolerance", "deg", 0.01, 0.0, 1.0)
        self._row("Turn tolerance", self.tolerance_spin)
        self.straight_spin = self._quantity(self.PREFIX + "MinStraight", "mm", 0.001, 0.0, 1e6)
        self._row("Minimum straight", self.straight_spin)
        self._finish_common()

    def _outside_diameter(self):
        return RouteSpec.pipe_spec(self.size_box.currentData())["od"]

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


class FittingPanel(_Form):
    """Task panel of the ``Pipe fitting`` command: one fitting, docked at a port of the selected pipe or fitting, or free."""

    TITLE = FITTING_TITLE
    PREFIX = "Routing_Fitting"
    KINDS = (
        ("90\u00b0 elbow", "elbow90"),
        ("45\u00b0 elbow", "elbow45"),
        ("Tee", "tee"),
        ("Reducer", "reducer"),
        ("Weld-neck flange", "flange"),
    )

    def __init__(self, target=None):
        self.feature = None
        self.pieces = []
        self.refused = True
        target = Sel.resolve_target() if target is None else target
        self._target_ref = None if target is None else (target.Document.Name, target.Name)
        self._doc_name = App.ActiveDocument.Name if target is None else target.Document.Name
        self._init_form()
        self.target_label = self._text(self.PREFIX + "Target", self.layout_)
        self._add_inputs()
        self.kind_box = self._combo(self.PREFIX + "Kind", [(_tr(label), data) for label, data in self.KINDS], 14)
        self._row("Kind", self.kind_box)
        self.size_box = self._combo(self.PREFIX + "Size", _size_items(), 14)
        self._row("Size", self.size_box)
        self.size2_box = self._combo(self.PREFIX + "Size2", [], 14)
        self._row("Second size", self.size2_box)
        self.target_port_box = self._combo(self.PREFIX + "TargetPort", [], 14)
        self._row("Place at port", self.target_port_box)
        self.own_port_box = self._combo(self.PREFIX + "OwnPort", [], 14)
        self._row("Mates with port", self.own_port_box)
        self.roll_spin = self._quantity(self.PREFIX + "Roll", "deg", 0.0, -360.0, 360.0)
        self._row("Roll", self.roll_spin)
        self.x_spin = self._quantity(self.PREFIX + "X", "mm", 0.0, -1e9, 1e9)
        self._row("Position X", self.x_spin)
        self.y_spin = self._quantity(self.PREFIX + "Y", "mm", 0.0, -1e9, 1e9)
        self._row("Position Y", self.y_spin)
        self.z_spin = self._quantity(self.PREFIX + "Z", "mm", 0.0, -1e9, 1e9)
        self._row("Position Z", self.z_spin)
        self.rot_spin = self._quantity(self.PREFIX + "RotZ", "deg", 0.0, -360.0, 360.0)
        self._row("Rotation about Z", self.rot_spin)
        self.status = self._text(self.PREFIX + "Status", self.layout_)
        self.layout_.addStretch()
        obj = self.target()
        if obj is not None:
            self.target_ports = Mating.object_ports(obj)
            for p in self.target_ports:
                self.target_port_box.addItem(p["name"], p["name"])
            first = Mating.port_size(obj, self.target_ports[0]["name"])
            if first is not None:
                self.size_box.setCurrentIndex(self.size_box.findData(first))
            else:
                self.size_box.setCurrentIndex(self.size_box.findData(DEFAULT_SIZE))
            self.target_label.setText(_tr("Target: ") + obj.Label)
        else:
            self.target_ports = []
            self.size_box.setCurrentIndex(self.size_box.findData(DEFAULT_SIZE))
            self.target_label.setText(_tr("Target: none, free placement"))
        self._fill_second_sizes()
        self._fill_own_ports()
        self.kind_box.currentIndexChanged.connect(self._kind_or_size_changed)
        self.size_box.currentIndexChanged.connect(self._kind_or_size_changed)
        self._layout_rows()
        self._busy = False
        self.refresh()

    # ---- inputs
    def target(self):
        """The docking target feature, or None (free placement, or the target is gone)."""
        if self._target_ref is None:
            return None
        doc_name, name = self._target_ref
        doc = App.getDocument(doc_name) if doc_name in App.listDocuments() else None
        return None if doc is None else doc.getObject(name)

    def docked(self):
        return self._target_ref is not None

    def kind(self):
        return self.kind_box.currentData()

    def size(self):
        return self.size_box.currentData()

    def size2(self):
        """The second size for a reducer; None for every other kind, whatever the combo holds."""
        return self.size2_box.currentData() if self.kind() == "reducer" else None

    def _fill_second_sizes(self):
        big = RouteSpec.pipe_spec(self.size())
        sch = big["size"].rsplit(" ", 1)[1]
        smalls = sorted((dn2 for dn, dn2 in FitSpec.REDUCER_L if dn == big["dn"]), reverse=True)
        was = self._busy
        self._busy = True
        self.size2_box.clear()
        for dn2 in smalls:
            key = "DN%d Sch %s" % (dn2, sch)
            self.size2_box.addItem(key, key)
        self.size2_box.setEnabled(self.kind() == "reducer")
        self._busy = was

    def _fill_own_ports(self):
        was = self._busy
        self._busy = True
        self.own_port_box.clear()
        try:
            for p in FitSpec.fitting_spec(self.kind(), self.size(), self._any_size2())["ports"]:
                self.own_port_box.addItem(p["name"], p["name"])
        except RoutingError:
            pass
        self._busy = was

    def _any_size2(self):
        return self.size2_box.itemData(0) if self.kind() == "reducer" and self.size2_box.count() else None

    def _kind_or_size_changed(self, *_args):
        if self._busy:
            return
        self._fill_second_sizes()
        self._fill_own_ports()
        self._layout_rows()
        self._changed()

    def _layout_rows(self, *_args):
        docked = self.docked()
        self.size2_box.setEnabled(self.kind() == "reducer")
        self._show_row(self.target_port_box, docked)
        self._show_row(self.own_port_box, docked)
        self._show_row(self.roll_spin, docked)
        for w in (self.x_spin, self.y_spin, self.z_spin, self.rot_spin):
            self._show_row(w, not docked)

    # ---- placement and status
    def placement(self):
        """The ``App.Placement`` of the new fitting in the frame of its container (``RoutingError`` when it cannot be made)."""
        if not self.docked():
            return App.Placement(
                App.Vector(self._value(self.x_spin), self._value(self.y_spin), self._value(self.z_spin)),
                App.Rotation(App.Vector(0, 0, 1), self._value(self.rot_spin)),
            )
        obj = self.target()
        if obj is None:
            raise RoutingError(_tr("the target was deleted"))
        ports = {p["name"]: p for p in Mating.object_ports(obj)}
        target = ports.get(self.target_port_box.currentData())
        if target is None:
            raise RoutingError(_tr("the target has no such port"))
        own = self.own_port_box.currentData()
        if own is None:
            FitSpec.fitting_spec(self.kind(), self.size(), self.size2())  # raises the refusal of the inputs
            raise RoutingError(_tr("the fitting has no port to mate"))
        return Mating.mate_placement(
            self.kind(), self.size(), self.size2(), own, target["position"], target["axis"], self._value(self.roll_spin)
        )

    def evaluate(self):
        """The status text of the current inputs and whether it is a refusal: ``(text, refused)``."""
        try:
            spec = FitSpec.fitting_spec(self.kind(), self.size(), self.size2())
            placement = self.placement()
            text = spec["description"]
            if self.docked():
                own = {p["name"]: p for p in spec["ports"]}.get(self.own_port_box.currentData())
                if own is None:
                    raise RoutingError(_tr("the fitting has no port to mate"))
                at = placement.multVec(App.Vector(*own["position"]))
                text += _tr("; port %s at %.3f, %.3f, %.3f") % (own["name"], at.x, at.y, at.z)
            return text, False
        except RoutingError as e:
            return str(e), True

    def refresh(self):
        text, self.refused = self.evaluate()
        self.say(text)

    # ---- task dialog protocol
    def accept(self):
        text, refused = self.evaluate()
        if refused:
            self.say(text)
            return False
        obj = self.target()
        doc = App.getDocument(self._doc_name) if self._doc_name in App.listDocuments() else None
        if doc is None:
            self.say(_tr("the document was closed"))
            return False
        container = RouteSource.target_container(obj) if self.docked() else None
        gdoc = Gui.getDocument(doc.Name)
        was_modified = gdoc.Modified
        doc.openTransaction(self.TITLE)
        try:
            made = makeFitting(self.kind(), self.size(), self.size2(), self.placement(), doc=doc, container=container)
            doc.recompute()
            if not made.isValid():
                raise RoutingError(made.getStatusString() or _tr("The feature did not recompute"))
        except Exception as e:
            doc.abortTransaction()
            try:
                gdoc.Modified = was_modified  # an aborted transaction leaves the flag set
            except Exception:
                pass
            self.say(str(e) or e.__class__.__name__)
            return False
        doc.commitTransaction()
        self.pieces = [made]
        self.feature = made
        return True


class _TablePanel(_Form):
    """A panel with a status line, a table and a Close button: nothing in the document changes."""

    def getStandardButtons(self):
        return QtWidgets.QDialogButtonBox.Close

    def _table(self, name, headers):
        table = QtWidgets.QTableWidget(0, len(headers), self.form)
        table.setObjectName(name)
        table.setHorizontalHeaderLabels([_tr(h) for h in headers])
        table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        table.setWordWrap(True)
        table.verticalHeader().setVisible(False)
        header = table.horizontalHeader()
        header.setSectionResizeMode(QtWidgets.QHeaderView.ResizeToContents)
        header.setStretchLastSection(True)
        return table

    def _button(self, name, text, callback):
        button = QtWidgets.QPushButton(_tr(text), self.form)
        button.setObjectName(name)
        relay = _Relay(callback, self.form)
        button.clicked.connect(relay.changed)
        button._relay = relay
        return button

    @staticmethod
    def _fill(table, rows):
        table.setRowCount(len(rows))
        for r, cells in enumerate(rows):
            for c, text in enumerate(cells):
                item = QtWidgets.QTableWidgetItem(text)
                item.setToolTip(text)
                table.setItem(r, c, item)

    def refresh(self):
        return


class ClashPanel(_TablePanel):
    """Task panel of the ``Clash check`` command: ``clash_check`` and ``size_mismatches`` of the selected or all features."""

    TITLE = CLASH_TITLE
    PREFIX = "Routing_Clash"
    HEADERS = ("Kind", "First", "Second", "Volume (mm\u00b3)", "Distance (mm)", "Note")

    def __init__(self):
        self._init_form()
        self.snapshot = Sel.selection_snapshot()
        self._chosen = [(f.Document.Name, f.Name) for f in Sel.selected_features()]
        self._doc_name = Gui.ActiveDocument.Document.Name if Gui.ActiveDocument is not None else None
        self._add_inputs()
        self.scope_box = self._combo(
            self.PREFIX + "Scope", [(_tr("Selected objects"), "selected"), (_tr("Whole document"), "document")], 14
        )
        self.scope_box.setCurrentIndex(self.scope_box.findData("selected" if len(self._chosen) >= 2 else "document"))
        self._row("Scope", self.scope_box)
        self.clearance_spin = self._quantity(self.PREFIX + "Clearance", "mm", 0.0, 0.0, 1000.0)
        self._row("Clearance", self.clearance_spin)
        self.limits_label = self._text(self.PREFIX + "Limits", self.layout_)
        self.limits_label.setText(_tr("Overlap volume above 0.001 mm\u00b3\nTouching within 0.000001 mm"))
        self.check_button = self._button(self.PREFIX + "Check", "Check", self.check)
        self.layout_.addWidget(self.check_button)
        self.table = self._table(self.PREFIX + "Table", self.HEADERS)
        self.layout_.addWidget(self.table, 1)
        self._row_relay = _Relay(self._row_clicked, self.form)
        self.table.cellClicked.connect(self._row_relay.cell)
        self.table.itemSelectionChanged.connect(self._row_relay.changed)
        self.status = self._text(self.PREFIX + "Status", self.layout_)
        self._busy = False
        self.result = None

    # ---- inputs
    def features(self):
        """The features the check covers under the current scope."""
        if self.scope_box.currentData() == "selected":
            pairs = self._chosen
        else:
            doc = App.getDocument(self._doc_name) if self._doc_name in App.listDocuments() else None
            return [] if doc is None else Sel.document_features(doc)
        out = []
        for doc_name, name in pairs:
            doc = App.getDocument(doc_name) if doc_name in App.listDocuments() else None
            obj = None if doc is None else doc.getObject(name)
            if obj is not None:
                out.append(obj)
        return out

    def _label(self, name, doc_name=None):
        doc = App.getDocument(doc_name or self._doc_name)
        obj = doc.getObject(name)
        return name if obj is None else obj.Label

    def check(self, *_args):
        """Run the check, fill the table and the status. Nothing in the document changes."""
        feats = self.features()
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        self.table.blockSignals(False)
        self.result = None
        try:
            clearance = self._value(self.clearance_spin)
            result = Clash.clash_check(feats, clearance)
            mismatches = Mating.size_mismatches(feats)
        except RoutingError as e:
            self.say(str(e))
            return
        rows, keys = [], []
        for pair in result["pairs"]:
            volume = pair["volume_mm3"]
            dist = pair["distance_mm"]
            rows.append([
                pair["kind"], self._label(pair["a"]), self._label(pair["b"]),
                _tr("not reported") if volume is None else "%.3f" % volume,
                "" if dist is None else "%.6f" % dist,
                pair["message"] or "",
            ])
            keys.append((pair["a"], pair["b"]))
        for m in mismatches:
            rows.append([
                "mismatch", self._label(m["a"]), self._label(m["b"]), _tr("not reported"), "",
                _tr("outside diameters %.3f and %.3f mm") % (m["od_a"], m["od_b"]),
            ])
            keys.append((m["a"], m["b"]))
        self.table.blockSignals(True)
        self._fill(self.table, rows)
        for r, key in enumerate(keys):
            self.table.item(r, 0).setData(QtCore.Qt.UserRole, key)
        self.table.blockSignals(False)
        self.result = {"pairs": result["pairs"], "mismatches": mismatches}
        count = lambda kind: sum(1 for p in result["pairs"] if p["kind"] == kind)  # noqa: E731
        self.say(
            _tr("Clashes: %d, touching: %d, closer than %.3f mm: %d, size mismatches: %d, errors: %d, pairs checked: %d of %d")
            % (count("clash"), count("touch"), clearance, count("close"), len(mismatches), count("error"),
               result["checked"], result["total"])
        )

    def _row_clicked(self, *_args):
        items = self.table.selectedItems()
        if not items:
            return
        key = self.table.item(items[0].row(), 0).data(QtCore.Qt.UserRole)
        if not key:
            return
        Gui.Selection.clearSelection()
        for name in tuple(key):
            Gui.Selection.addSelection(self._doc_name, name)

    # ---- task dialog protocol
    def accept(self):
        Sel.restore_selection(self.snapshot)
        return True

    def reject(self):
        Sel.restore_selection(self.snapshot)
        return True


class BomPanel(_TablePanel):
    """Task panel of the ``Pipe list`` command: ``bom_rows`` of the active document, savable as CSV."""

    TITLE = BOM_TITLE
    PREFIX = "Routing_Bom"
    HEADERS = (
        "Item", "Kind", "Description", "Size", "Length (mm)", "Total length (mm)", "Quantity", "Mass each (kg)", "Mass (kg)",
    )

    def __init__(self):
        self._init_form()
        self._doc_name = Gui.ActiveDocument.Document.Name
        self.refresh_button = self._button(self.PREFIX + "Refresh", "Refresh", self.refresh)
        self.save_button = self._button(self.PREFIX + "Save", "Save CSV...", self._ask_path)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.refresh_button)
        row.addWidget(self.save_button)
        row.addStretch()
        self.layout_.addLayout(row)
        self.table = self._table(self.PREFIX + "Table", self.HEADERS)
        self.layout_.addWidget(self.table, 1)
        self.status = self._text(self.PREFIX + "Status", self.layout_)
        self._busy = False
        self.refresh()

    def document(self):
        return App.getDocument(self._doc_name)

    @staticmethod
    def _number(value, fmt="%.3f"):
        return "" if value is None else fmt % value

    def refresh(self, *_args):
        """Read the list again: the table and the status line (the staleness error empties the table)."""
        try:
            rows = Route.bom_rows(self.document())
        except (RoutingError, NameError) as e:
            self._fill(self.table, [])
            self.say(str(e))
            return
        self._fill(self.table, [
            [
                "%d" % r["item"], r["kind"], r["description"], r["size"], self._number(r["length_mm"]),
                self._number(r["total_length_mm"]), "%d" % r["quantity"], self._number(r["mass_each_kg"]),
                self._number(r["mass_kg"]),
            ]
            for r in rows
        ])
        self.say(_tr("%d rows, total mass %.3f kg") % (len(rows), sum(r["mass_kg"] for r in rows)))

    def _ask_path(self, *_args):
        path, _filter = QtWidgets.QFileDialog.getSaveFileName(self.form, _tr("Save pipe list"), "pipe-list.csv", _tr("CSV files (*.csv)"))
        if path:
            self.save_csv(path)

    def save_csv(self, path):
        """Write ``bom_csv`` of the document to ``path`` (UTF-8) and say so; the error text when it cannot. True on success."""
        import os

        try:
            text = Route.bom_csv(self.document())
            with open(path, "w", encoding="utf-8", newline="") as fh:
                fh.write(text)
        except (RoutingError, OSError) as e:
            self.say(str(e))
            return False
        self.say(_tr("Saved %s") % os.path.basename(path))
        return True

    # ---- task dialog protocol
    def accept(self):
        return True


class NailboardPanel(_Form):
    """Task panel of the ``Nailboard drawing`` command: ``makeNailboard`` of the selected harness at a chosen root connector."""

    TITLE = NAILBOARD_TITLE
    PREFIX = "Routing_Nailboard"

    def __init__(self, harness=None):
        harness = Sel.resolve_harness() if harness is None else harness
        if harness is None:
            raise RoutingError("select a harness feature first")
        self._key = (harness.Document.Name, harness.Name)
        self.made = None
        self._init_form()
        self.harness_label = self._text(self.PREFIX + "Harness", self.layout_)
        self._add_inputs()
        self.root_box = self._combo(self.PREFIX + "Root", [(n, n) for n in self._connectors()], 14)
        self._row("Root connector", self.root_box)
        self.status = self._text(self.PREFIX + "Status", self.layout_)
        self.layout_.addStretch()
        self._busy = False
        self.refresh()

    # ---- inputs
    def harness(self):
        """The harness feature, or None when it was deleted."""
        doc = App.listDocuments().get(self._key[0])
        return None if doc is None else doc.getObject(self._key[1])

    def _connectors(self):
        harness = self.harness()
        try:
            model = Harness._load(harness.Model)
            return [n["name"] for n in Harness.check_harness(model)["nodes"] if n["kind"] == "connector"]
        except (RoutingError, AttributeError):
            return []

    def root(self):
        return self.root_box.currentData()

    # ---- status
    def evaluate(self):
        """The status text of the current inputs and whether it is a refusal: ``(text, refused)``."""
        harness = self.harness()
        if harness is None:
            return _tr("the harness was deleted"), True
        try:
            layout = Nailboard.flatten(Harness._load(harness.Model), self.root())
        except (RoutingError, TypeError, KeyError) as e:
            return str(e), True
        x0, y0, x1, y1 = layout["extent"]
        r = 2 * Nailboard.NODE_RADIUS
        return (
            _tr("Board %.1f x %.1f mm, %d segments, %d nodes") % (x1 - x0 + r, y1 - y0 + r, len(layout["segments"]), len(layout["nodes"])),
            False,
        )

    def refresh(self):
        harness = self.harness()
        self.harness_label.setText(_tr("Harness: ") + ("" if harness is None else harness.Label))
        text, self.refused = self.evaluate()
        self.say(text)

    # ---- task dialog protocol
    def accept(self):
        harness = self.harness()
        text, refused = self.evaluate()
        if refused:
            self.say(text)
            return False
        doc = harness.Document
        gdoc = Gui.getDocument(doc.Name)
        was_modified = gdoc.Modified
        doc.openTransaction(self.TITLE)
        try:
            made = Nailboard.makeNailboard(harness, doc, root=self.root())
            doc.recompute()
            for value in made.values():
                for obj in value if isinstance(value, list) else [value]:
                    if not obj.isValid():
                        raise RoutingError(obj.getStatusString() or _tr("The feature did not recompute"))
        except Exception as e:
            doc.abortTransaction()
            try:
                gdoc.Modified = was_modified  # an aborted transaction leaves the flag set
            except Exception:
                pass
            self.say(str(e) or e.__class__.__name__)
            return False
        doc.commitTransaction()
        self.made = made
        made["page"].ViewObject.doubleClicked()
        return True


class ExportPanel(_Form):
    """Task panel of the ``Export nailboard`` command: a nailboard page or its wire list as SVG, PDF or DXF. OK writes a file
    and changes nothing in the document."""

    TITLE = EXPORT_TITLE
    PREFIX = "Routing_Export"
    FORMATS = (("SVG", "svg", "SVG files (*.svg)"), ("PDF", "pdf", "PDF files (*.pdf)"), ("DXF", "dxf", "DXF files (*.dxf)"))

    def __init__(self):
        gdoc = Gui.ActiveDocument
        if gdoc is None:
            raise RoutingError("there is no open document")
        self._doc_name = gdoc.Document.Name
        flats = Sel.document_nailboards(gdoc.Document)
        if not flats:
            raise RoutingError("the document has no nailboard")
        chosen = self._default_source(gdoc.Document, flats)
        self._init_form()
        self._add_inputs()
        self.source_box = self._combo(self.PREFIX + "Source", [(f.Label, f.Name) for f in flats], 14)
        self.source_box.setCurrentIndex(self.source_box.findData(chosen.Name))
        self._row("Nailboard", self.source_box)
        self.sheet_box = self._combo(self.PREFIX + "Sheet", [(_tr("Drawing"), "drawing"), (_tr("Wire list"), "wirelist")], 14)
        self._row("Sheet", self.sheet_box)
        self.format_box = self._combo(self.PREFIX + "Format", [(f[0], f[1]) for f in self.FORMATS], 14)
        self._row("Format", self.format_box)
        self.file_edit = QtWidgets.QLineEdit(self.form)
        self.file_edit.setObjectName(self.PREFIX + "File")
        self.file_edit.textChanged.connect(self._relay.changed)
        self.browse_button = QtWidgets.QPushButton(_tr("Browse..."), self.form)
        self.browse_button.setObjectName(self.PREFIX + "Browse")
        self._browse_relay = _Relay(self._ask_path, self.form)
        self.browse_button.clicked.connect(self._browse_relay.changed)
        row = QtWidgets.QWidget(self.form)
        box = QtWidgets.QHBoxLayout(row)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self.file_edit, 1)
        box.addWidget(self.browse_button)
        label = QtWidgets.QLabel(_tr("File"), self.form)
        label.setObjectName(self.PREFIX + "File_Label")
        label.setBuddy(self.file_edit)
        self.inputs.addRow(label, row)
        self._rows[self.file_edit] = label
        self.status = self._text(self.PREFIX + "Status", self.layout_)
        self.layout_.addStretch()
        self._busy = False
        self.refresh()

    @staticmethod
    def _default_source(doc, flats):
        """The nailboard a selected object belongs to (the feature, a page, view, dimension, label or table), else the first."""
        for _top, _name, leaf, _el in Sel._picks():
            flat = Sel.nailboard_of(doc, leaf)
            if flat is not None:
                return flat
        return flats[0]

    # ---- inputs
    def document(self):
        return App.listDocuments().get(self._doc_name)

    def source(self):
        """The nailboard feature chosen, or None when it was deleted."""
        doc = self.document()
        return None if doc is None else doc.getObject(self.source_box.currentData())

    def page(self):
        """The page of the chosen sheet, or None when it was deleted."""
        flat = self.source()
        if flat is None:
            return None
        drawing, wirelist = Sel.nailboard_pages(flat.Document, flat)
        return drawing if self.sheet_box.currentData() == "drawing" else wirelist

    def format(self):
        return self.format_box.currentData()

    def _problem(self, path):
        """The reason an export to ``path`` would be refused, or empty."""
        flat = self.source()
        if flat is None:
            return _tr("the nailboard was deleted")
        if self.page() is None:
            which = "drawing" if self.sheet_box.currentData() == "drawing" else "wire-list"
            return _tr("the %s page of %s was deleted") % (which, flat.Label)
        if not path:
            return _tr("choose a file")
        try:
            Nailboard.check_export_path(path)
        except RoutingError as e:
            return str(e)
        return ""

    def refresh(self):
        path = self.file_edit.text()
        problem = self._problem(path)
        self.say(problem or _tr("Ready to write %s") % os.path.basename(path))

    def _ask_path(self, *_args):
        label, ext, flt = next(f for f in self.FORMATS if f[1] == self.format())
        flat = self.source()
        start = self.file_edit.text() or "%s.%s" % ("nailboard" if flat is None else flat.Label, ext)
        path, _filter = QtWidgets.QFileDialog.getSaveFileName(self.form, _tr("Export nailboard"), start, _tr(flt))
        if path:
            self.file_edit.setText(path)

    def export(self, path):
        """What OK does with ``path``: write the chosen sheet in the chosen format. True on success; otherwise the reason
        is in the status line and nothing is written."""
        problem = self._problem(path)
        if problem:
            self.say(problem)
            return False
        writer = {"svg": Nailboard.export_nailboard_svg, "pdf": Nailboard.export_nailboard_pdf, "dxf": Nailboard.export_nailboard_dxf}
        try:
            writer[self.format()](self.page(), path)
        except RoutingError as e:
            self.say(str(e))
            return False
        self.say(_tr("Saved %s") % os.path.basename(path))
        return True

    # ---- task dialog protocol
    def accept(self):
        return self.export(self.file_edit.text())


class HarnessPanel(_Form):
    """Task panel of the ``Wire harness`` command. New mode: a harness from the selected sketches or Draft wires
    (``harness_from_paths``), with a wire table; edit mode, when one harness feature is selected: the same table and
    parameters loaded from its ``Model``, the nodes and segments kept."""

    PREFIX = "Routing_Harness"
    NEW_TITLE = HARNESS_TITLE
    EDIT_TITLE = EDIT_HARNESS_TITLE
    HEADERS = ("Wire", "From", "To", "Size", "OD (mm)")
    CUSTOM = "custom"
    NAME_COL, FROM_COL, TO_COL, SIZE_COL, OD_COL = range(5)

    def __init__(self, paths=None, harness=None):
        if harness is None and paths is None:
            harness = Sel.resolve_harness()
            paths = [] if harness is not None else Sel.selected_paths()
        self.edit = harness is not None
        if not self.edit and not paths:
            raise RoutingError("select sketches or Draft wires, or one harness feature, first")
        self.TITLE = self.EDIT_TITLE if self.edit else self.NEW_TITLE
        self.made = None
        self.refused = True
        self._connectors = []
        self._loaded = {}
        if self.edit:
            self._key = (harness.Document.Name, harness.Name)
            self._doc_name = harness.Document.Name
            self._paths = []
            model = Harness._load(harness.Model)
            self._model = model if isinstance(model, dict) else {}
        else:
            self._paths = [(p.Document.Name, p.Name) for p in paths]
            self._doc_name = paths[0].Document.Name
            self._model = {}
        self._init_form()
        self._wire_relay = _Relay(self._wire_changed, self.form)
        self.source_label = self._text(self.PREFIX + "Source", self.layout_)
        self._add_inputs()
        self.tol_spin = None
        if not self.edit:
            self.tol_spin = self._quantity(self.PREFIX + "Tol", "mm", HarnessSource.DEFAULT_TOL, 0.0, 1000.0)
            self._row("Merge tolerance", self.tol_spin)
        self.k_spin = self._number_spin(self.PREFIX + "K", 1.25, 1.0, 2.0)
        self._row("Bundle factor", self.k_spin)
        self.bend_spin = self._number_spin(self.PREFIX + "Bend", 10.0, 1.0, 50.0)
        self._row("Bend radius multiple", self.bend_spin)
        self.allowance_spin = self._quantity(self.PREFIX + "Allowance", "mm", 0.0, 0.0, 1e6)
        self._row("End allowance", self.allowance_spin)
        self.nodes_label = QtWidgets.QLabel(self.form)
        self.nodes_label.setObjectName(self.PREFIX + "Nodes")
        self.nodes_label.setWordWrap(True)
        self.nodes_label.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        self._row("Connectors and breakouts", self.nodes_label)
        self.table = self._wire_table()
        self.layout_.addWidget(self.table, 1)
        buttons = QtWidgets.QHBoxLayout()
        self.add_button = self._push(self.PREFIX + "AddWire", "Add wire", self.add_wire)
        self.remove_button = self._push(self.PREFIX + "RemoveWire", "Remove wire", self.remove_wire)
        buttons.addWidget(self.add_button)
        buttons.addWidget(self.remove_button)
        buttons.addStretch()
        self.layout_.addLayout(buttons)
        self.status = self._text(self.PREFIX + "Status", self.layout_)
        self._busy = True
        if self.edit:
            self._load_model()
        self._busy = False
        self.refresh()

    # ---- widgets
    def _number_spin(self, name, value, minimum, maximum):
        spin = QtWidgets.QDoubleSpinBox(self.form)
        spin.setObjectName(name)
        spin.setDecimals(6)
        spin.setRange(minimum, maximum)
        spin.setValue(value)
        QtCore.QObject.connect(spin, QtCore.SIGNAL("valueChanged(double)"), self._relay, QtCore.SLOT("changed()"))
        return spin

    def _push(self, name, text, callback):
        button = QtWidgets.QPushButton(_tr(text), self.form)
        button.setObjectName(name)
        relay = _Relay(callback, self.form)
        button.clicked.connect(relay.changed)
        button._relay = relay
        return button

    def _wire_table(self):
        table = QtWidgets.QTableWidget(0, len(self.HEADERS), self.form)
        table.setObjectName(self.PREFIX + "Wires")
        table.setHorizontalHeaderLabels([_tr(h) for h in self.HEADERS])
        table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        table.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        table.verticalHeader().setVisible(False)
        header = table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(QtWidgets.QHeaderView.ResizeToContents)
        header.setSectionResizeMode(self.NAME_COL, QtWidgets.QHeaderView.Stretch)
        table.cellChanged.connect(self._wire_relay.cell)
        return table

    def _node_combo(self, selected):
        box = QtWidgets.QComboBox(self.table)
        box.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToContents)
        box.setMinimumContentsLength(2)
        self._fill_node_combo(box, selected)
        box.currentIndexChanged.connect(self._wire_relay.changed)
        return box

    def _fill_node_combo(self, box, selected):
        box.blockSignals(True)
        box.clear()
        for name in self._connectors:
            box.addItem(name, name)
        box.setCurrentIndex(box.findData(selected))
        box.blockSignals(False)

    def _size_combo(self, data, label):
        box = QtWidgets.QComboBox(self.table)
        box.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToContents)
        box.setMinimumContentsLength(6)
        for key in Harness.wire_sizes():
            box.addItem(key, key)
        box.addItem(_tr("Custom"), self.CUSTOM)
        box.setCurrentIndex(box.findData(data))
        box.setProperty("prev", data)
        box.setProperty("label", label)
        box.currentIndexChanged.connect(self._wire_relay.changed)
        return box

    def _set_od_item(self, item, size_data):
        flags = item.flags()
        item.setFlags(flags | QtCore.Qt.ItemIsEditable if size_data == self.CUSTOM else flags & ~QtCore.Qt.ItemIsEditable)

    def _add_row(self, name, frm, to, size_data, label, od_text):
        t = self.table
        t.blockSignals(True)
        r = t.rowCount()
        t.insertRow(r)
        t.setItem(r, self.NAME_COL, QtWidgets.QTableWidgetItem(name))
        t.setCellWidget(r, self.FROM_COL, self._node_combo(frm))
        t.setCellWidget(r, self.TO_COL, self._node_combo(to))
        t.setCellWidget(r, self.SIZE_COL, self._size_combo(size_data, label))
        item = QtWidgets.QTableWidgetItem(od_text)
        self._set_od_item(item, size_data)
        t.setItem(r, self.OD_COL, item)
        t.blockSignals(False)

    @staticmethod
    def _od_text(od):
        return repr(float(od))

    def _thin(self, size_data):
        return self._od_text(Harness.wire_od(size_data))

    # ---- wire rows
    def add_wire(self, *_args):
        """Append a wire from the first connector to the second, with the next free name ``W<n>`` and the default size."""
        used = {self._name(r) for r in range(self.table.rowCount())}
        n = self.table.rowCount() + 1
        while "W%d" % n in used:
            n += 1
        first = self._connectors[0] if self._connectors else None
        second = self._connectors[1] if len(self._connectors) > 1 else None
        self._add_row("W%d" % n, first, second, DEFAULT_WIRE_SIZE, "", self._thin(DEFAULT_WIRE_SIZE))
        self.refresh()

    def remove_wire(self, *_args):
        """Remove the selected rows of the wire table."""
        rows = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        for r in rows:
            self.table.removeRow(r)
        self.refresh()

    def _name(self, r):
        item = self.table.item(r, self.NAME_COL)
        return "" if item is None else item.text()

    def _wire_changed(self, *_args):
        if self._busy:
            return
        self._sync_sizes()
        self.refresh()

    def _sync_sizes(self):
        """Follow a changed Size combo: a thin-wall size fills and locks the OD cell; Custom keeps the OD and unlocks it."""
        t = self.table
        t.blockSignals(True)
        for r in range(t.rowCount()):
            box = t.cellWidget(r, self.SIZE_COL)
            data = box.currentData()
            if data != box.property("prev"):
                box.setProperty("prev", data)
                if data == self.CUSTOM:
                    box.setProperty("label", "")
                else:
                    t.item(r, self.OD_COL).setText(self._thin(data))
                self._set_od_item(t.item(r, self.OD_COL), data)
        t.blockSignals(False)

    def wire_rows(self):
        """The wire table as dicts: ``name``, ``from``, ``to``, ``size`` (the combo data), ``label`` (the size a Custom wire
        keeps) and ``od`` (the cell text)."""
        t = self.table
        rows = []
        for r in range(t.rowCount()):
            box = t.cellWidget(r, self.SIZE_COL)
            rows.append({
                "name": self._name(r),
                "from": t.cellWidget(r, self.FROM_COL).currentData(),
                "to": t.cellWidget(r, self.TO_COL).currentData(),
                "size": box.currentData(),
                "label": box.property("label") or "",
                "od": t.item(r, self.OD_COL).text(),
            })
        return rows

    # ---- load (edit mode)
    def _load_model(self):
        m = self._model
        try:
            norm = Harness.check_harness(m)
        except RoutingError:
            norm = None
        src = norm if norm is not None else m
        self._set_connectors([n.get("name") for n in m.get("nodes", []) if isinstance(n, dict) and n.get("kind") == "connector"])
        for key, spin, default in (("k", self.k_spin, 1.25), ("bend_multiple", self.bend_spin, 10.0)):
            value = float(src.get(key, default)) if isinstance(src.get(key, default), (int, float)) else default
            self._loaded[key] = value
            spin.setValue(value)
        allowance = src.get("allowance", 0.0)
        allowance = float(allowance) if isinstance(allowance, (int, float)) else 0.0
        self._loaded["allowance"] = allowance
        self.allowance_spin.setProperty("rawValue", allowance)
        self._loaded["min_straight"] = src.get("min_straight")
        for w in m.get("wires", []):
            if not isinstance(w, dict):
                continue
            size, od = w.get("size") or "", w.get("od")
            try:
                same = size in Harness.wire_sizes() and math.isclose(float(od), Harness.wire_od(size), rel_tol=0.0, abs_tol=1e-12)
            except (TypeError, ValueError):
                same = False
            self._add_row(str(w.get("name", "")), w.get("from"), w.get("to"), size if same else self.CUSTOM, "" if same else size,
                          self._od_text(od) if isinstance(od, (int, float)) else str(od))

    def _param(self, key, value):
        """``value`` (a spin box reading), or the loaded number itself when the box still shows it rounded."""
        loaded = self._loaded.get(key)
        if isinstance(loaded, (int, float)) and abs(value - round(float(loaded), 6)) < 1e-9:
            return float(loaded)
        return value

    # ---- model and status
    def _resolve_paths(self):
        out = []
        for doc_name, name in self._paths:
            doc = App.listDocuments().get(doc_name)
            obj = None if doc is None else doc.getObject(name)
            if obj is None:
                raise RoutingError("a selected path was deleted")
            out.append(obj)
        return out

    def _set_connectors(self, names):
        if names == self._connectors:
            return
        self._connectors = list(names)
        t = self.table
        for r in range(t.rowCount()):
            for col, index in ((self.FROM_COL, 0), (self.TO_COL, 1)):
                box = t.cellWidget(r, col)
                keep = box.currentData()
                want = keep if keep in self._connectors else (self._connectors[index] if len(self._connectors) > index else None)
                self._fill_node_combo(box, want)

    def _skeleton(self):
        """``(nodes and segments model, paths)``: from the selected paths (new) or the harness model (edit); a path refusal
        is a ``RoutingError``."""
        if self.edit:
            doc = App.listDocuments().get(self._doc_name)
            if doc is None or doc.getObject(self._key[1]) is None:
                raise RoutingError("the harness was deleted")
            return {"nodes": self._model.get("nodes", []), "segments": self._model.get("segments", [])}, []
        paths = self._resolve_paths()
        return HarnessSource.harness_from_paths(paths, self._value(self.tol_spin)), paths

    def _table_wires(self):
        """The wires of the table, or the first refusal in the table's order: names, From equal to To, then ``od``."""
        wires, seen = [], set()
        for i, row in enumerate(self.wire_rows()):
            name = row["name"]
            if not name:
                raise RoutingError("wire %d needs a non-empty string name, got %r" % (i + 1, row["name"]))
            if name in seen:
                raise RoutingError("duplicate wire name '%s'" % name)
            seen.add(name)
        for row in self.wire_rows():
            name = row["name"]
            if row["from"] == row["to"]:
                raise RoutingError("wire '%s' runs from connector '%s' to itself" % (name, row["from"]))
            try:
                od = float(row["od"])
            except ValueError:
                raise RoutingError("wire '%s' od must be a number, got %r" % (name, row["od"]))
            if not (0.0 < od <= Harness.WIRE_OD_MAX):
                raise RoutingError("wire '%s' od must be above 0 and at most %g mm, got %.6g" % (name, Harness.WIRE_OD_MAX, od))
            size = row["label"] if row["size"] == self.CUSTOM else row["size"]
            wires.append({"name": name, "from": row["from"], "to": row["to"], "od": od, "size": size})
        return wires

    def model(self):
        """The complete model of the current inputs; a ``RoutingError`` is the status. Also returns the container (new mode)."""
        self._nodes = None
        skeleton, paths = self._skeleton()
        self._nodes = skeleton["nodes"]
        self._set_connectors([n["name"] for n in skeleton["nodes"] if n["kind"] == "connector"])
        if not self.table.rowCount():
            raise RoutingError("Add at least one wire")
        model = {
            "nodes": skeleton["nodes"],
            "segments": skeleton["segments"],
            "wires": self._table_wires(),
            "k": self._param("k", self.k_spin.value()),
            "bend_multiple": self._param("bend_multiple", self.bend_spin.value()),
            "allowance": self._param("allowance", self._value(self.allowance_spin)),
        }
        if self._loaded.get("min_straight") is not None:
            model["min_straight"] = self._loaded["min_straight"]
        plan = Harness.plan_harness(model)  # check_harness first, then the plan
        return model, plan, paths

    def evaluate(self):
        """The status text of the current inputs and whether it is a refusal: ``(text, refused)``."""
        try:
            model, plan, _paths = self.model()
        except RoutingError as e:
            return str(e), True
        except (ReferenceError, TypeError, KeyError, ValueError) as e:
            return str(e) or e.__class__.__name__, True
        nodes = model["nodes"]
        longest = max(w["length"] for w in plan["wires"])
        bundle = max(s["bundle_od"] for s in plan["segments"])
        return (
            _tr("%d segments, %d connectors, %d breakouts, %d wires; longest wire %.1f mm; largest bundle %.2f mm")
            % (len(plan["segments"]), sum(1 for n in nodes if n["kind"] == "connector"),
               sum(1 for n in nodes if n["kind"] == "breakout"), len(plan["wires"]), longest, bundle),
            False,
        )

    def _refresh_lines(self):
        if self.edit:
            doc = App.listDocuments().get(self._doc_name)
            obj = None if doc is None else doc.getObject(self._key[1])
            self.source_label.setText(_tr("Harness: ") + ("" if obj is None else obj.Label))
        else:
            self.source_label.setText(_tr("Paths: %d selected") % len(self._paths))
        nodes = getattr(self, "_nodes", None)
        if nodes is None:
            self.nodes_label.setText("")
            return
        conns = [n["name"] for n in nodes if n["kind"] == "connector"]
        breaks = [n["name"] for n in nodes if n["kind"] == "breakout"]
        self.nodes_label.setText("%s ; %s" % (", ".join(conns), ", ".join(breaks)))

    def refresh(self):
        text, self.refused = self.evaluate()
        self._refresh_lines()
        self.say(text)

    # ---- task dialog protocol
    def harness(self):
        """The harness feature of edit mode, or None when it was deleted."""
        doc = App.listDocuments().get(self._key[0]) if self.edit else None
        return None if doc is None else doc.getObject(self._key[1])

    def accept(self):
        try:
            return self._accept()
        except ReferenceError:
            self.say(_tr("a selected path was deleted"))
            return False

    def _accept(self):
        try:
            model, _plan, paths = self.model()
        except (RoutingError, TypeError, KeyError, ValueError) as e:
            self.say(str(e) or e.__class__.__name__)
            return False
        doc = App.listDocuments()[self._doc_name]
        gdoc = Gui.getDocument(doc.Name)
        was_modified = gdoc.Modified
        doc.openTransaction(self.TITLE)
        try:
            if self.edit:
                obj = self.harness()
                obj.Model = json.dumps(Harness.check_harness(model))
            else:
                obj = Harness.makeHarness(model, doc=doc, container=HarnessSource.harness_container(paths))
            doc.recompute()
            if not obj.isValid():
                raise RoutingError(obj.getStatusString() or _tr("The feature did not recompute"))
        except Exception as e:
            doc.abortTransaction()
            try:
                gdoc.Modified = was_modified  # an aborted transaction leaves the flag set
            except Exception:
                pass
            self.say(str(e) or e.__class__.__name__)
            return False
        doc.commitTransaction()
        self.made = obj
        return True


def show(panel):
    Gui.Control.showDialog(panel)
    return panel
