# SPDX-License-Identifier: LGPL-2.1-or-later
"""The Wrap command and task panel for PartDesign (cad-fork G15 slice 9a).

One command, ``PartDesign_Wrap`` ("Wrap sketch on face..."), placed after the last command of the
``PartDesignFeaturesGui`` module by the one shared workbench manipulator (no C++). It opens a task panel on the
target body that builds a ``PartDesignWrap`` feature: a sketch of the body (the ``profile`` list), a cylindrical
face (picked in the 3D view or the tree, or filled from the selection, in either order), the type (Raise,
Engrave or Imprint), the depth and ``Reverse``. Double-clicking a wrap in the tree opens the same panel in edit
mode, where the type cannot change.

The panel is a ``PartDesignFeaturesGui._Panel``: one undo transaction (``Wrap`` or ``Edit wrap``), the feature
made by ``makeWrap`` once the sketch and the face are known, every later change written to the feature and
recomputed, the feature's message in ``status``; OK on an invalid feature is refused and the panel stays open;
Cancel aborts the transaction. ``preview`` (on at the start) keeps the wrap in the document while the panel is
open; off, the panel only collects the values, the body stays as it was and OK applies them. The open panel is
``PartDesignFeaturesGui.active_panel`` (also this module's ``active_panel``).

Public sources (no software read): FreeCAD's own Python task panel, selection gate, ``Gui::QuantitySpinBox`` and
workbench manipulator code, and the Qt documentation.
"""

import FreeCAD
import FreeCADGui as Gui
from PySide import QtCore, QtWidgets

import PartDesignFeaturesGui as FG
import PartDesignMultibody as MB
import PartDesignMultibodyGui as MG
import PartDesignWrap as PW

_DEPTH_MAX = 100000.0
MSG_ASK_BOTH = "select a sketch and a cylindrical face"
MSG_ASK_SKETCH = "select a sketch"
MSG_ASK_FACE = "select a cylindrical face"
MSG_PREVIEW_OFF = "Preview is off: the wrap is made when you press OK"


def __getattr__(name):
    # the panel base keeps the open panel in its own module; this module shows the same one
    if name == "active_panel":
        return FG.active_panel
    raise AttributeError(name)


def _tr(text):
    return QtCore.QCoreApplication.translate("PartDesign_Wrap", text)


class WrapPanel(FG._Panel):
    title = "Wrap"
    ask = MSG_ASK_BOTH
    gate_reason = "Pick a sketch of this body, or a face of a feature of this body that comes before the wrap"
    types = tuple(PW.TYPE_IDS.values())

    def __init__(self, body, feature=None):
        self.sketch = None
        self._sketch_dirty = False
        self._applying = False
        super().__init__(body, feature)

    # ---- the form
    def _sketches(self):
        return [o for o in self.body.Group if o.isDerivedFrom("Sketcher::SketchObject")]

    def _build_form(self):
        self._begin_form()
        self.w_profile = self._combo("profile", "Sketch", "The sketch whose closed regions are wrapped; pick it in the 3D view or the tree", [s.Label for s in self._sketches()])
        self.w_profile.setCurrentIndex(-1)
        self.w_pick = QtWidgets.QPushButton(_tr("Pick face"), self.form)
        self.w_pick.setObjectName("pickFace")
        self.w_pick.setAccessibleName(_tr("Pick face"))
        self.w_pick.setToolTip(_tr("Pick the cylindrical face in the 3D view or the tree"))
        relay = FG._Relay(self._pick_face, self.w_pick)
        self.w_pick.clicked.connect(relay.on_bool)
        self._relays.append(relay)
        self.layout.addRow(self.w_pick)
        self.w_face = self._reference_field("face", "Face", "The cylindrical face the sketch is wrapped on; pick it in the 3D view or the tree")
        self.w_type = self._combo("type", "Type", "Raise adds material, Engrave removes it, Imprint splits the face along the region", list(PW.TYPES))
        self.w_depth = self._depth("depth", "Depth", "Height of the raised region or depth of the engraved one", 1.0)
        self.w_reverse = self._check("reverse", "Reverse", "Wrap on the other side of the cylinder: the contact direction is the opposite of the sketch normal")
        self.w_preview = self._check("preview", "Preview", "Keep the wrap in the document while the panel is open", True)
        self._end_form()

    def _depth(self, name, label, tip, value):
        spin = Gui.UiLoader().createWidget("Gui::QuantitySpinBox")
        spin.setParent(self.form)
        spin.setObjectName(name)
        spin.setAccessibleName(_tr(label))
        spin.setToolTip(_tr(tip))
        spin.setProperty("minimum", 0.0)
        spin.setProperty("maximum", _DEPTH_MAX)
        spin.setProperty("singleStep", 1.0)
        spin.setProperty("value", FreeCAD.Units.Quantity(value, FreeCAD.Units.Length))
        relay = FG._Relay(self._changed, spin)
        QtCore.QObject.connect(spin, QtCore.SIGNAL("valueChanged(double)"), relay, QtCore.SLOT("on_float(double)"))
        self._relays.append(relay)
        self._add_row(label, spin)
        return spin

    def _depth_value(self):
        return float(self.w_depth.property("rawValue"))

    def _set_depth_widget(self, value):
        self.w_depth.setProperty("value", FreeCAD.Units.Quantity(value, FreeCAD.Units.Length))

    def _load_feature(self):
        fp = self.feature
        link = fp.Face
        if link and link[0] is not None and link[1]:
            self.ref = (link[0], link[1][0])
        self.sketch = fp.Profile
        if self.sketch is not None:
            self._quiet(self.w_profile, self.w_profile.setCurrentIndex, self._sketch_index(self.sketch))
        self._quiet(self.w_type, self.w_type.setCurrentText, fp.Type)
        self._quiet(self.w_depth, self._set_depth_widget, fp.Depth.Value)
        self._quiet(self.w_reverse, self.w_reverse.setChecked, bool(fp.Reverse))
        self.w_type.setEnabled(False)

    def _sketch_index(self, sketch):
        names = [s.Name for s in self._sketches()]
        return names.index(sketch.Name) if sketch is not None and sketch.Name in names else -1

    # ---- picks
    def admits(self, obj, sub):
        target, elem = FG._resolve(obj, sub)
        if target is None or MB._body_of(target) != self.body:
            return False
        if target.isDerivedFrom("Sketcher::SketchObject"):
            return not elem or elem.startswith("Edge")
        if not elem.startswith("Face") or not target.isDerivedFrom("PartDesign::Feature"):
            return False
        return self._before(target)

    def take(self, obj, sub):
        target, elem = FG._resolve(obj, sub)
        if target.isDerivedFrom("Sketcher::SketchObject"):
            if self.sketch == target:
                return False
            self.sketch = target
            self._sketch_dirty = True
            return True
        if self.ref == (target, elem):
            return False
        self.ref = (target, elem)
        self._ref_dirty = True
        return True

    def _take_selection(self):
        for obj, sub in self._picks():
            self.take(obj, sub)

    def _pick_face(self):
        """The button: forget the face and wait for the next pick."""
        if self._busy or self.done:
            return
        Gui.Selection.clearSelection()
        self.say(_tr(MSG_ASK_FACE))

    def _changed(self):
        if self._busy or self.done:
            return
        index = self.w_profile.currentIndex()
        sketches = self._sketches()
        if 0 <= index < len(sketches) and sketches[index] != self.sketch:
            self.sketch = sketches[index]
            self._sketch_dirty = True
        self.refresh()

    # ---- state
    def _values(self):
        return self.w_type.currentText(), self._depth_value(), self.w_reverse.isChecked()

    def _missing(self):
        if self.sketch is None and self.ref is None:
            return _tr(MSG_ASK_BOTH)
        if self.sketch is None:
            return _tr(MSG_ASK_SKETCH)
        if self.ref is None:
            return _tr(MSG_ASK_FACE)
        return ""

    def _sync(self):
        missing = self._missing()
        if missing and self.feature is None:
            return missing
        if not self.w_preview.isChecked() and not self._applying:
            return _tr(MSG_PREVIEW_OFF) if self.feature is None else self._feature_message() or _tr(MSG_PREVIEW_OFF)
        kind, depth, reverse = self._values()
        fp = self.feature
        if fp is not None and fp.Type != kind:  # the type fixes the feature's class: make it again
            self._remake_for(kind)
            fp = self.feature
        if fp is None:
            try:
                fp = PW.makeWrap(self.body, self.sketch, self.ref, kind, depth, reverse)
            except ValueError as e:
                return str(e)
            self.feature = fp
            self._ref_dirty = self._sketch_dirty = False
            return self._feature_message()
        errors = []
        if self._sketch_dirty:
            errors.append(self._set("Profile", self.sketch))
            self._sketch_dirty = False
        if self._ref_dirty:
            errors.append(self._set("Face", (self.ref[0], [self.ref[1]])))
            self._ref_dirty = False
        errors.append(self._set("Depth", depth))
        errors.append(self._set("Reverse", reverse))
        self.doc.recompute()
        return next((e for e in errors if e), "") or self._feature_message()

    def _remake_for(self, kind):
        """Creation only: replace the feature by one of the other type in the same place."""
        old = self.feature
        prev = old.BaseFeature
        self.body.removeObject(old)
        self.doc.removeObject(old.Name)
        self.body.Tip = prev
        self.feature = None
        self._ref_dirty = self._sketch_dirty = True
        self.doc.recompute()

    def _show_fields(self):
        self.w_face.setText("%s:%s" % (self.ref[0].Label, self.ref[1]) if self.ref is not None else "")
        index = self._sketch_index(self.sketch)
        if self.w_profile.currentIndex() != index:
            self._quiet(self.w_profile, self.w_profile.setCurrentIndex, index)
        self.w_depth.setEnabled(self.w_type.currentText() != "Imprint")

    def accept(self):
        if self.done:
            return True
        if not self.w_preview.isChecked():  # the values were only collected: make the wrap now
            self._applying = True
            try:
                self.refresh()
            finally:
                self._applying = False
        return super().accept()

    def _settle_visibility(self):
        FG._set_visible(self.feature, True)
        FG._set_visible(self.feature.Profile, False)


# ----------------------------------------------------------------------------------------------
# Command
# ----------------------------------------------------------------------------------------------


def edit_feature(feature):
    """Open the panel in edit mode on ``feature`` (a wrap); False when it cannot open."""
    if Gui.Control.activeDialog():
        return False
    body = MB._body_of(feature)
    if body is None or not isinstance(getattr(feature, "Proxy", None), PW.Wrap):
        return False
    WrapPanel(body, feature).show()
    return True


class _WrapCommand(FG._FeatureCommand):
    pixmap = "PartDesign_Wrap"
    menu = "Wrap sketch on face..."
    tip = "Lay the closed regions of a sketch on a cylindrical face and raise them, engrave them or imprint them as lines"
    status = "Wrap a sketch on a cylindrical face of the body"
    panel_class = WrapPanel


COMMANDS = (("PartDesign_Wrap", _WrapCommand),)


def register():
    for name, cls in COMMANDS:
        Gui.addCommand(name, cls())
    MG.place([name for name, _cls in COMMANDS])


register()
