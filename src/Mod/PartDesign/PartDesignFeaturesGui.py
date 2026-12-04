# SPDX-License-Identifier: LGPL-2.1-or-later
"""Dome, rib and indent commands and task panels for PartDesign (cad-fork G15 slice 3b).

Three commands (registered when this module is imported, placed after ``PartDesign_InsertIntoNewPart`` by a
workbench manipulator, no C++): ``PartDesign_Dome``, ``PartDesign_Rib`` and ``PartDesign_Indent``. Each opens a
task panel on the target body; double-clicking a feature made by ``PartDesignFeatures`` opens the same panel in
edit mode (the view providers there call ``edit_feature``).

A panel is one undo transaction (``Dome``, ``Rib``, ``Indent``; ``Edit dome``, ``Edit rib``, ``Edit indent``).
The feature is made by ``makeDome``, ``makeRib`` or ``makeIndent`` once the panel holds its reference (the face,
the sketch or the tool body), and every later change or pick writes the property, recomputes the document and
shows the feature's message in the status line. OK with an invalid feature is refused; Cancel aborts the
transaction and restores the modified flag and every visibility. While a panel is open a selection gate admits
only the references the panel can use. Dome's ``reverse`` recreates the feature as the other type in place and
repairs the references to its elements by geometry. Test seams: ``active_panel`` is the open panel (None
otherwise) with ``.form``, ``.feature``, ``.accept()`` and ``.reject()``.

Public sources (no software read): generic dome, rib and indent practice from public CAD documentation;
FreeCAD's own Python task panel, selection gate and workbench manipulator code
(``Gui.Control.showDialog``, ``Gui.Selection.addSelectionGate``, ``Gui.addWorkbenchManipulator``) and the Qt
documentation.
"""

import re

import FreeCAD
import FreeCADGui as Gui
from PySide import QtCore, QtWidgets

import PartDesignFeatures as PF
import PartDesignMultibody as MB
import PartDesignMultibodyGui as MG

active_panel = None

TOL_MATCH = 1.0e-6
SPIN_RANGE = 1000.0

_ELEMENT = re.compile(r"^(Face|Edge|Vertex)\d+$")


def _tr(text):
    return QtCore.QCoreApplication.translate("PartDesign_Features", text)


# ----------------------------------------------------------------------------------------------
# Selection helpers
# ----------------------------------------------------------------------------------------------


def _split_sub(sub):
    """(path, element) of a sub-name: the element is its last segment when that names a face, edge or vertex."""
    sub = sub or ""
    last = sub.rsplit(".", 1)[-1] if sub else ""
    if _ELEMENT.match(last):
        return sub[: len(sub) - len(last)], last
    return sub, ""


def _resolve(obj, sub):
    """(object, element) of a pick: the object the sub-name leads to (``obj`` itself when it has no path)."""
    path, elem = _split_sub(sub)
    target = obj
    if path:
        try:
            chain = obj.getSubObjectList(path)
            target = chain[-1] if chain else None
        except Exception:
            target = None
    return target, elem


def _owner_body(obj):
    """The body that is ``obj`` or holds it, else None."""
    if obj is None:
        return None
    if obj.isDerivedFrom("PartDesign::Body"):
        return obj
    return MB._body_of(obj)


def _active_body():
    try:
        return Gui.ActiveDocument.ActiveView.getActiveObject("pdbody")
    except Exception:
        return None


def _selected_body():
    for s in MG._selection():
        body = MG._containing_body(s.Object)
        if body is not None:
            return body
    return None


def _snapshot_visibility(doc):
    out = {}
    for o in doc.Objects:
        vo = getattr(o, "ViewObject", None)
        if vo is not None and hasattr(vo, "Visibility"):
            out[o.Name] = vo.Visibility
    return out


def _set_visible(obj, on):
    vo = getattr(obj, "ViewObject", None) if obj is not None else None
    if vo is not None and vo.Visibility != on:
        vo.Visibility = on


# ----------------------------------------------------------------------------------------------
# Panel plumbing
# ----------------------------------------------------------------------------------------------


class _Relay(QtCore.QObject):
    """Receiver of a widget's change signal (a real QObject slot, as in the Surface panels)."""

    def __init__(self, callback, parent):
        super().__init__(parent)
        self._callback = callback

    @QtCore.Slot(float)
    def on_float(self, value):
        self._callback()

    @QtCore.Slot(int)
    def on_int(self, value):
        self._callback()

    @QtCore.Slot(bool)
    def on_bool(self, value):
        self._callback()


class _Gate:
    def __init__(self, panel):
        self.panel = panel
        self.notAllowedReason = panel.gate_reason

    def allow(self, doc, obj, sub):
        try:
            if obj is None or isinstance(obj, str):
                return False
            return bool(self.panel.admits(obj, sub))
        except Exception:
            return False


class _Observer:
    def __init__(self, panel):
        self.panel = panel

    def addSelection(self, doc, obj, sub, pnt):
        self.panel.picked()

    def setSelection(self, doc):
        self.panel.picked()


class _Panel:
    """Base of the three panels: transaction, gate, status, OK and Cancel."""

    title = ""  # "Dome": the transaction of a creation panel; "Edit dome" is derived
    ask = ""  # the status line before the first pick
    gate_reason = ""
    types = ()  # TypeIds of the feature this panel edits

    def __init__(self, body, feature=None):
        global active_panel
        self.body = body
        self.doc = body.Document
        self.docname = self.doc.Name
        self.gdoc = Gui.getDocument(self.doc.Name)
        self.edit = feature is not None
        self.feature = feature
        self.done = False
        self.valid = False
        self.message = ""
        self.ref = None  # what the first pick chose; panels define its form
        self._ref_dirty = False
        self._busy = True
        self._relays = []
        self._pending_clear = False
        self._gate = None
        self._observer = None
        self.modified0 = self.gdoc.Modified
        self.visibility0 = _snapshot_visibility(self.doc)

        self._build_form()
        self.doc.openTransaction(self._transaction_name())
        try:
            if self.edit:
                self._load_feature()
            else:
                self._take_selection()
            active_panel = self
        except Exception:
            self._abort()
            self._unregister()
            if active_panel is self:
                active_panel = None
            raise
        self._busy = False
        self.refresh()

    def _transaction_name(self):
        return "Edit " + self.title.lower() if self.edit else self.title

    # ---- form helpers
    def _begin_form(self):
        form = QtWidgets.QWidget()
        form.setObjectName("PartDesign_%sPanel" % self.title.replace(" ", ""))
        form.setWindowTitle(_tr(self._transaction_name()))
        self.form = form
        self.layout = QtWidgets.QFormLayout(form)
        return form

    def _end_form(self):
        self.status = QtWidgets.QLabel(self.form)
        self.status.setObjectName("status")
        self.status.setAccessibleName(_tr("Status"))
        self.status.setWordWrap(True)
        self.layout.addRow(self.status)

    def _reference_field(self, name, label, tip):
        edit = QtWidgets.QLineEdit(self.form)
        edit.setObjectName(name)
        edit.setReadOnly(True)
        edit.setAccessibleName(_tr(label))
        edit.setToolTip(_tr(tip))
        self._add_row(label, edit)
        return edit

    def _spin(self, name, label, tip, value, suffix=" mm", lo=-SPIN_RANGE, hi=SPIN_RANGE, step=1.0):
        spin = QtWidgets.QDoubleSpinBox(self.form)
        spin.setObjectName(name)
        spin.setDecimals(3)
        spin.setRange(lo, hi)
        spin.setSingleStep(step)
        spin.setSuffix(suffix)
        spin.setValue(value)
        spin.setAccessibleName(_tr(label))
        spin.setToolTip(_tr(tip))
        spin.setKeyboardTracking(False)
        relay = _Relay(self._changed, spin)
        spin.valueChanged.connect(relay.on_float)
        self._relays.append(relay)
        self._add_row(label, spin)
        return spin

    def _combo(self, name, label, tip, items):
        combo = QtWidgets.QComboBox(self.form)
        combo.setObjectName(name)
        combo.addItems(items)
        combo.setAccessibleName(_tr(label))
        combo.setToolTip(_tr(tip))
        relay = _Relay(self._changed, combo)
        combo.currentIndexChanged.connect(relay.on_int)
        self._relays.append(relay)
        self._add_row(label, combo)
        return combo

    def _check(self, name, label, tip, checked=False, callback=None):
        box = QtWidgets.QCheckBox(_tr(label), self.form)
        box.setObjectName(name)
        box.setChecked(checked)
        box.setAccessibleName(_tr(label))
        box.setToolTip(_tr(tip))
        relay = _Relay(callback or self._changed, box)
        box.toggled.connect(relay.on_bool)
        self._relays.append(relay)
        self.layout.addRow(box)
        return box

    def _add_row(self, label, widget):
        lab = QtWidgets.QLabel(_tr(label), self.form)
        lab.setBuddy(widget)
        self.layout.addRow(lab, widget)

    @staticmethod
    def _quiet(widget, setter, value):
        widget.blockSignals(True)
        try:
            setter(value)
        finally:
            widget.blockSignals(False)

    def show(self):
        """Put the panel in the task view; the gate goes in afterwards because showDialog drops a gate."""
        try:
            Gui.Control.showDialog(self)
            self._register()
        except Exception:
            self.reject()
            raise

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

    def _group_limit(self):
        """Index in the body's group below which a feature counts as coming before the edited one."""
        grp = list(self.body.Group)
        if self.feature is not None and self.feature in grp:
            return grp.index(self.feature)
        tip = self.body.Tip
        return grp.index(tip) + 1 if tip in grp else len(grp)

    def _before(self, obj):
        grp = list(self.body.Group)
        return obj in grp and grp.index(obj) < self._group_limit()

    def _picks(self):
        """The admitted (object, sub) pairs of the current selection, in order."""
        out = []
        for s in MG._selection():
            for sub in list(s.SubElementNames) or [""]:
                try:
                    if self.admits(s.Object, sub):
                        out.append((s.Object, sub))
                except Exception:
                    pass
        return out

    def _take_selection(self):
        for obj, sub in self._picks():
            if self.take(obj, sub):
                break

    def picked(self):
        if self.done or self._busy:
            return
        changed = False
        for obj, sub in self._picks():
            changed = self.take(obj, sub) or changed
        if changed:
            self.refresh()
            if not self._pending_clear:
                self._pending_clear = True
                QtCore.QTimer.singleShot(0, self._clear_selection)

    def _clear_selection(self):
        self._pending_clear = False
        if not self.done:
            Gui.Selection.clearSelection()

    # ---- state
    def _changed(self):
        if self._busy or self.done:
            return
        self.refresh()

    def _feature_message(self):
        fp = self.feature
        if fp is None:
            return ""
        if "Invalid" in fp.State:
            return fp.getStatusString() or _tr("The feature did not recompute")
        return ""

    def _set(self, name, value):
        """Write a property; return an error message or ""."""
        fp = self.feature
        try:
            current = getattr(fp, name)
            current = getattr(current, "Value", current)
            try:
                same = bool(current == value)
            except Exception:
                same = False
            if not same:
                setattr(fp, name, value)
        except Exception as e:
            return str(e)
        return ""

    def refresh(self, override=None):
        """Create or update the feature from the widgets, recompute and show the status."""
        if self.done:
            return
        self._busy = True
        try:
            if self.ref is None and self.feature is None:
                message = _tr(self.ask)
                ok = False
            else:
                message = self._sync()
                ok = self.feature is not None and not message
            self._show_fields()
            self.valid = ok
            self.message = message
            self.say(override if override is not None else message)
        finally:
            self._busy = False

    def say(self, text):
        self.status.setText(text or "")

    # ---- task panel protocol
    def getStandardButtons(self):
        return QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel

    def isAllowedAlterDocument(self):
        return True

    def _gone(self):
        """A message when the edited feature (or what it needs) no longer exists, else ''."""
        try:
            if self.doc.getObject(self.feature.Name) != self.feature:
                return _tr("the feature no longer exists")
        except Exception:
            return _tr("the feature no longer exists")
        return ""

    def _place_before(self, obj, anchor):
        """Move ``obj`` just before ``anchor`` in the body's group."""
        grp = [o for o in self.body.Group if o != obj]
        grp.insert(grp.index(anchor), obj)
        if list(self.body.Group) != grp:
            self.body.Group = grp

    def accept(self):
        if self.done:
            return True
        if self.feature is None:
            self.say(_tr(self.ask))
            return False
        gone = self._gone()
        if gone:
            self.valid = False
            self.say(gone)
            return False
        if not self.valid or "Invalid" in self.feature.State:
            self.say(self.message or self._feature_message() or _tr(self.ask))
            return False
        try:
            self._settle_visibility()
        except Exception as e:
            FreeCAD.Console.PrintError("%s: %s\n" % (self.title, e))
        self.doc.commitTransaction()
        self._finish()
        return True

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
        for name, vis in self.visibility0.items():
            _set_visible(self.doc.getObject(name), vis)
        try:
            self.gdoc.Modified = self.modified0
        except Exception:
            pass

    def _finish(self):
        global active_panel
        self.done = True
        self._unregister()
        if active_panel is self:
            active_panel = None
        try:
            self.gdoc.resetEdit()
        except Exception:
            pass
        QtCore.QTimer.singleShot(0, self._close_dialog)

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

    # ---- hooks of the three panels
    def _build_form(self):
        raise NotImplementedError

    def _load_feature(self):
        raise NotImplementedError

    def admits(self, obj, sub):
        raise NotImplementedError

    def take(self, obj, sub):
        raise NotImplementedError

    def _sync(self):
        raise NotImplementedError

    def _show_fields(self):
        raise NotImplementedError

    def _settle_visibility(self):
        pass


# ----------------------------------------------------------------------------------------------
# Dome panel
# ----------------------------------------------------------------------------------------------


class _FlipRefused(Exception):
    pass


class DomePanel(_Panel):
    title = "Dome"
    ask = "select a circular planar face"
    gate_reason = "Pick a face of a feature of this body that comes before the dome"
    types = ("PartDesign::FeatureAdditivePython", "PartDesign::FeatureSubtractivePython")

    def _build_form(self):
        self._begin_form()
        self.w_face = self._reference_field("face", "Face", "The circular planar face the dome stands on; pick it in the 3D view or the tree")
        self.w_height = self._spin("height", "Height", "Height of the dome above the face (depth of the dent)", 1.0)
        self.w_elliptical = self._check("elliptical", "Elliptical", "A half ellipsoid of revolution instead of a spherical cap")
        self.w_reverse = self._check("reverse", "Reverse", "A dent into the solid instead of a dome", callback=self._reverse_changed)
        self._height_touched = False
        self._default_height = 1.0
        self._end_form()

    def _changed(self):
        if self._busy or self.done:
            return
        if self.w_height.value() != self._default_height:
            self._height_touched = True
        self.refresh()

    def _load_feature(self):
        fp = self.feature
        link = fp.Face
        if link and link[0] is not None and link[1]:
            self.ref = (link[0], link[1][0])
        self._height_touched = True
        self._quiet(self.w_height, self.w_height.setValue, fp.Height.Value)
        self._quiet(self.w_elliptical, self.w_elliptical.setChecked, bool(fp.Elliptical))
        self._quiet(self.w_reverse, self.w_reverse.setChecked, bool(fp.Reverse))

    # ---- picks
    def admits(self, obj, sub):
        target, elem = _resolve(obj, sub)
        if target is None or not elem.startswith("Face"):
            return False
        if not target.isDerivedFrom("PartDesign::Feature") or MB._body_of(target) != self.body:
            return False
        return self._before(target)

    def take(self, obj, sub):
        target, elem = _resolve(obj, sub)
        if self.ref == (target, elem):
            return False
        self.ref = (target, elem)
        self._ref_dirty = True
        if not self._height_touched and self.feature is None:
            try:
                radius = PF._circle_of(target.Shape.getElement(elem)).Radius
                self._default_height = radius / 2.0
                self._quiet(self.w_height, self.w_height.setValue, self._default_height)
            except Exception:
                pass
        return True

    # ---- state
    def _values(self):
        return self.w_height.value(), self.w_elliptical.isChecked(), self.w_reverse.isChecked()

    def _sync(self):
        height, elliptical, reverse = self._values()
        fp = self.feature
        if fp is None:
            try:
                fp = PF.makeDome(self.body, self.ref, height, elliptical, reverse)
            except ValueError as e:
                return str(e)
            self.feature = fp
            self._ref_dirty = False
            return self._feature_message()
        errors = []
        if self._ref_dirty:
            errors.append(self._set("Face", (self.ref[0], [self.ref[1]])))
            self._ref_dirty = False
        errors.append(self._set("Height", height))
        errors.append(self._set("Elliptical", elliptical))
        self.doc.recompute()
        return next((e for e in errors if e), "") or self._feature_message()

    def _show_fields(self):
        if self.ref is not None:
            self.w_face.setText("%s:%s" % (self.ref[0].Label, self.ref[1]))
        else:
            self.w_face.setText("")

    # ---- reverse: recreate the feature as the other type and repair the references to its elements
    def _reverse_changed(self):
        if self._busy or self.done:
            return
        want = self.w_reverse.isChecked()
        if self.feature is None or bool(self.feature.Reverse) == want:
            self.refresh()
            return
        self._busy = True
        try:
            self._height_and_flags_to_feature()
            try:
                self._flip(want)
                note = None
            except _FlipRefused as e:
                note = str(e)
            except Exception as e:  # keep the panel usable: the transaction is still open
                FreeCAD.Console.PrintError("Dome: could not flip: %s\n" % e)
                note = "cannot flip: %s" % e
        finally:
            self._busy = False
        if note is not None:
            self._quiet(self.w_reverse, self.w_reverse.setChecked, bool(self.feature.Reverse))
        self.refresh(override=note)

    def _height_and_flags_to_feature(self):
        height, elliptical, _ = self._values()
        self._set("Height", height)
        self._set("Elliptical", elliptical)

    @staticmethod
    def _measure(el):
        """(kind, geometry type, centre, size) of a face, edge or vertex; None for a degenerate edge."""
        try:
            if el.ShapeType == "Face":
                return ("Face", type(el.Surface).__name__, el.CenterOfMass, el.Area)
            if el.ShapeType == "Edge":
                return ("Edge", type(el.Curve).__name__, el.CenterOfMass, el.Length)
            return ("Vertex", "", el.Point, 0.0)
        except Exception:  # a degenerate edge (the pole of a sphere) has no curve
            return None

    @classmethod
    def _fingerprint(cls, shape, sub):
        if not _ELEMENT.match(sub or ""):
            return None
        return cls._measure(shape.getElement(sub))

    @classmethod
    def _match(cls, shape, fp):
        kind, typ, centre, size = fp
        pool = {"Face": shape.Faces, "Edge": shape.Edges, "Vertex": shape.Vertexes}[kind]
        hits = []
        for i, el in enumerate(pool, 1):
            m = cls._measure(el)
            if m is None:
                continue
            _, t, c, s = m
            if t == typ and (c - centre).Length <= TOL_MATCH and abs(s - size) <= TOL_MATCH * max(size, 1.0):
                hits.append("%s%d" % (kind, i))
        return hits[0] if len(hits) == 1 else None

    @staticmethod
    def _link_kind(typ):
        if "LinkSubList" in typ:
            return "sublist"
        if "LinkSub" in typ:
            return "sub"
        if "LinkList" in typ:
            return "linklist"
        if typ.endswith("Link") or "XLink" in typ or "LinkGlobal" in typ or "LinkHidden" in typ or "LinkChild" in typ:
            return "link"
        return None

    def _linkers(self, old):
        """Every object of every open document, except the body, that links to ``old``."""
        out = []
        for d in FreeCAD.listDocuments().values():
            for o in d.Objects:
                if o == old or o == self.body:
                    continue
                try:
                    if old in o.OutList:
                        out.append(o)
                except Exception:
                    pass
        return out

    def _gather_refs(self, old):
        """Every link property of another object that names ``old``, with the geometry of each named element."""
        refs = []
        for obj in self._linkers(old):
            for prop in obj.PropertiesList:
                if prop == "BaseFeature":
                    continue
                kind = self._link_kind(obj.getTypeIdOfProperty(prop))
                if kind is None:
                    continue
                try:
                    value = getattr(obj, prop)
                except Exception:
                    continue
                if kind == "link":
                    items = [(value, None)] if value is not None else []
                elif kind == "linklist":
                    items = [(o, None) for o in (value or [])]
                elif kind == "sub":
                    items = [value] if value else []
                else:
                    items = list(value or [])
                entries, hit = [], False
                for item in items:
                    target, subs = item
                    if subs is not None:
                        subs = [subs] if isinstance(subs, str) else list(subs)
                    if target != old:
                        entries.append((target, subs, None))
                        continue
                    hit = True
                    prints = []
                    for sub in subs or []:
                        if sub == "":
                            prints.append(None)
                            continue
                        try:
                            fp = self._fingerprint(old.Shape, sub)
                        except Exception:
                            fp = None
                        if fp is None:
                            raise _FlipRefused("cannot flip: %s" % obj.Label)
                        prints.append(fp)
                    entries.append((target, subs, prints))
                if hit:
                    refs.append((obj, prop, kind, entries))
        return refs

    def _rebuild(self, reverse, refs, linkers):
        """Replace the feature by one of the other type in the same place; return the first object that does
        not link to the new feature (no unique element match, or a link that could not be set), else None."""
        old, body, doc = self.feature, self.body, self.doc
        label, prev, tip0 = old.Label, old.BaseFeature, body.Tip
        tip_was_old = tip0 == old
        names0 = [o.Name for o in body.Group]
        old_name = old.Name
        face = old.Face
        exprs = [(str(p), str(e)) for p, e in (old.ExpressionEngine or []) if str(p).lstrip(".") != "Reverse"]
        height, elliptical = old.Height.Value, bool(old.Elliptical)
        vis_old = getattr(old, "ViewObject", None) is not None and old.ViewObject.Visibility
        vis_prev = prev.ViewObject.Visibility if prev is not None and getattr(prev, "ViewObject", None) else None
        body.removeObject(old)
        doc.removeObject(old.Name)
        body.Tip = prev
        new = PF.makeDome(body, (face[0], list(face[1])), height, elliptical, reverse)
        new.Label = label
        for prop, expr in exprs:  # an expression on the dome (Height = Sheet.hh) keeps working on its replacement
            try:
                new.setExpression(prop, expr)
            except Exception as e:
                FreeCAD.Console.PrintWarning("%s: could not keep the expression on %s: %s\n" % (label, prop, e))
        self.feature = new
        bad = None
        for obj, prop, kind, entries in refs:
            value = []
            for target, subs, prints in entries:
                if prints is None:
                    value.append((target, subs))
                    continue
                names = []
                for sub, fp in zip(subs or [], prints):
                    if fp is None:
                        names.append(sub)
                        continue
                    name = None if new.Shape.isNull() else self._match(new.Shape, fp)
                    if name is None:
                        bad = bad or obj
                        name = sub
                    names.append(name)
                value.append((new, names if subs is not None else None))
            try:
                if kind == "link":
                    setattr(obj, prop, value[0][0])
                elif kind == "linklist":
                    setattr(obj, prop, [v[0] for v in value])
                elif kind == "sub":
                    setattr(obj, prop, value[0])
                else:
                    setattr(obj, prop, value)
            except Exception:
                bad = bad or obj
        # the group keeps its order: the new feature takes the old one's place
        wanted = []
        for n in names0:
            o = new if n == old_name else doc.getObject(n)
            if o is not None:
                wanted.append(o)
        if list(body.Group) != wanted:
            try:
                body.Group = wanted
            except Exception:
                pass
        body.Tip = new if tip_was_old else tip0
        doc.recompute()
        _set_visible(new, vis_old)
        if prev is not None and vis_prev is not None:
            _set_visible(prev, vis_prev)
        for o in linkers:
            try:
                if new not in o.OutList:
                    bad = bad or o
            except Exception:
                bad = bad or o
        return bad

    def _trial_shape(self, old, reverse):
        """The shape the flipped feature would have, built in a scratch document that is closed again."""
        tdoc = FreeCAD.newDocument("FlipTrial", "FlipTrial", True, True)
        try:
            base = tdoc.addObject("Part::Feature", "Base")
            base.Shape = old.BaseFeature.Shape.copy()
            src = tdoc.addObject("Part::Feature", "FaceSrc")
            src.Shape = old.Face[0].Shape.copy()
            body = tdoc.addObject("PartDesign::Body", "Body")
            body.BaseFeature = base
            tdoc.recompute()
            fp = PF.makeDome(body, (src, old.Face[1][0]), old.Height.Value, bool(old.Elliptical), reverse)
            return None if fp.Shape.isNull() else fp.Shape.copy()
        except Exception:
            return None
        finally:
            FreeCAD.closeDocument(tdoc.Name)

    def _precheck(self, old, reverse, refs):
        """Refuse, before anything is removed or made, a flip that cannot keep every dependent right."""
        if any(str(p).lstrip(".") == "Reverse" for p, _e in (old.ExpressionEngine or [])):
            raise _FlipRefused("cannot flip: an expression on Reverse would fight the flip (Reverse is fixed when the feature is made)")
        name = re.compile(r"(?<![\w])%s(?![\w])" % re.escape(old.Name))
        labels = ("<<%s>>" % old.Label, "<<%s>>" % old.Name)
        for d in FreeCAD.listDocuments().values():
            for o in d.Objects:
                if o == old:
                    continue
                for item in getattr(o, "ExpressionEngine", None) or []:
                    expr = str(item[1])
                    if name.search(expr) or any(t in expr for t in labels):
                        raise _FlipRefused("cannot flip: %s (an expression refers to the dome)" % o.Label)
        wanted = [(obj, fp) for obj, _p, _k, entries in refs for _t, _s, prints in entries for fp in (prints or []) if fp]
        if wanted:
            shape = self._trial_shape(old, reverse)
            for obj, fp in wanted:
                if shape is None or self._match(shape, fp) is None:
                    raise _FlipRefused("cannot flip: %s (no matching element on the %s)" % (obj.Label, _tr("dent" if reverse else "dome")))

    def _flip(self, reverse):
        old = self.feature
        was = bool(old.Reverse)
        refs = self._gather_refs(old)
        linkers = self._linkers(old)
        self._precheck(old, reverse, refs)
        bad = self._rebuild(reverse, refs, linkers)
        if bad is None:
            return
        self._rebuild(was, refs, linkers)
        for o in linkers:
            try:
                o.touch()
            except Exception:
                pass
        self.doc.recompute()  # put the feature back as it was, references repaired from the same prints
        raise _FlipRefused("cannot flip: %s (no matching element on the %s)" % (bad.Label, _tr("dome" if was else "dent")))


# ----------------------------------------------------------------------------------------------
# Rib panel
# ----------------------------------------------------------------------------------------------


class RibPanel(_Panel):
    title = "Rib"
    ask = "select a sketch with one straight line"
    gate_reason = "Pick a sketch of this body, or an edge of one"
    types = ("PartDesign::FeatureAdditivePython",)

    def _build_form(self):
        self._begin_form()
        self.w_profile = self._reference_field("profile", "Profile", "The sketch holding the one straight line; pick it in the 3D view or the tree")
        self.w_thickness = self._spin("thickness", "Thickness", "Thickness of the wall", 2.0)
        self.w_side = self._combo("side", "Side", "Both: centred on the profile; One: the positive side; Other: the negative side", PF.Rib.SIDES)
        self.w_direction = self._combo("direction", "Direction", "Parallel: thickness across the sketch plane; Normal: thickness in the plane", PF.Rib.DIRECTIONS)
        self.w_draft = self._spin("draft", "Draft", "Draft of the long faces, Parallel ribs only", 0.0, suffix=" °")
        self.w_reverse = self._check("reverse", "Reverse", "Grow the rib the other way")
        self.w_extend = self._check("extendEnds", "Extend ends", "Extend the line along itself until it meets the body", checked=True)
        self._end_form()

    def _load_feature(self):
        fp = self.feature
        if fp.Profile is not None:
            self.ref = fp.Profile
        self._quiet(self.w_thickness, self.w_thickness.setValue, fp.Thickness.Value)
        self._quiet(self.w_draft, self.w_draft.setValue, fp.Draft.Value)
        self._quiet(self.w_side, self.w_side.setCurrentText, fp.Side)
        self._quiet(self.w_direction, self.w_direction.setCurrentText, fp.Direction)
        self._quiet(self.w_reverse, self.w_reverse.setChecked, bool(fp.Reverse))
        self._quiet(self.w_extend, self.w_extend.setChecked, bool(fp.ExtendEnds))

    def admits(self, obj, sub):
        target, elem = _resolve(obj, sub)
        if target is None or not target.isDerivedFrom("Sketcher::SketchObject"):
            return False
        if elem and not elem.startswith("Edge"):
            return False
        return MB._body_of(target) == self.body

    def take(self, obj, sub):
        target, _ = _resolve(obj, sub)
        if self.ref == target:
            return False
        self.ref = target
        self._ref_dirty = True
        return True

    def _values(self):
        return (
            self.w_thickness.value(),
            self.w_side.currentText(),
            self.w_direction.currentText(),
            self.w_reverse.isChecked(),
            self.w_draft.value(),
            self.w_extend.isChecked(),
        )

    def _sync(self):
        thickness, side, direction, reverse, draft, extend = self._values()
        fp = self.feature
        if fp is None:
            try:
                fp = PF.makeRib(self.body, self.ref, thickness, side, direction, reverse, draft, extend)
            except ValueError as e:
                return str(e)
            self.feature = fp
            self._ref_dirty = False
            return self._feature_message()
        errors = []
        if self._ref_dirty:
            errors.append(self._set("Profile", self.ref))
            self._ref_dirty = False
        for name, value in (("Thickness", thickness), ("Side", side), ("Direction", direction), ("Reverse", reverse),
                            ("Draft", draft), ("ExtendEnds", extend)):
            errors.append(self._set(name, value))
        self.doc.recompute()
        return next((e for e in errors if e), "") or self._feature_message()

    def _show_fields(self):
        self.w_profile.setText(self.ref.Label if self.ref is not None else "")

    def _settle_visibility(self):
        _set_visible(self.feature, True)
        _set_visible(self.feature.Profile, False)


# ----------------------------------------------------------------------------------------------
# Indent panel
# ----------------------------------------------------------------------------------------------


def _binder_body(binder):
    """The body a shape binder of the target body wraps, else None."""
    for item in binder.Support or []:
        body = _owner_body(item[0])
        if body is not None:
            return body
    return None


class IndentPanel(_Panel):
    title = "Indent"
    ask = "select a tool body"
    gate_reason = "Pick another body that has a solid, or a shape binder of this body"
    types = ("PartDesign::FeatureSubtractivePython",)

    def _build_form(self):
        self._begin_form()
        self.w_tool = self._reference_field("tool", "Tool", "The body whose shape is pressed into this body; pick it in the 3D view or the tree")
        self.w_clearance = self._spin("clearance", "Clearance", "Offset of the tool before it is removed", 0.0)
        self.w_thickness = self._spin("thickness", "Thickness", "Wrap: material added outside the body around the cut", 0.0)
        self.w_join = self._combo("join", "Join", "Intersection keeps corners, Arc rounds them", list(PF.JOINS))
        self._created = set()
        self._end_form()

    def _load_feature(self):
        fp = self.feature
        self.ref = fp.Tool
        self._quiet(self.w_clearance, self.w_clearance.setValue, fp.Clearance.Value)
        self._quiet(self.w_thickness, self.w_thickness.setValue, fp.Thickness.Value)
        self._quiet(self.w_join, self.w_join.setCurrentText, fp.Join)

    def _tool_of(self, obj, sub):
        """The tool a pick stands for: a shape binder of the target body, or the other body it belongs to."""
        target, _ = _resolve(obj, sub)
        if target is None:
            return None
        if target.isDerivedFrom("PartDesign::SubShapeBinder") and MB._body_of(target) == self.body:
            grp = list(self.body.Group)
            limit = grp.index(self.feature) if self.feature in grp else len(grp)
            return target if grp.index(target) < limit else None
        owner = _owner_body(target)
        if owner is None or owner == self.body or not MG._has_solid(owner.Shape):
            return None
        return owner

    def admits(self, obj, sub):
        return self._tool_of(obj, sub) is not None

    def take(self, obj, sub):
        tool = self._tool_of(obj, sub)
        if tool is None or tool == self.ref:
            return False
        if self.feature is not None and self.feature.Tool is not None:
            current = self.feature.Tool
            if tool == current or (tool.isDerivedFrom("PartDesign::Body") and _binder_body(current) == tool):
                self.ref = tool
                return False
        self.ref = tool
        self._ref_dirty = True
        return True

    def _values(self):
        return self.w_clearance.value(), self.w_thickness.value(), self.w_join.currentText()

    def _sync(self):
        clearance, thickness, join = self._values()
        fp = self.feature
        if fp is None:
            try:
                fp = PF.makeIndent(self.body, self.ref, clearance, thickness, join)
            except ValueError as e:
                return str(e)
            self.feature = fp
            self._ref_dirty = False
            self._created.add(fp.Tool.Name)
            return self._feature_message()
        errors = []
        if self._ref_dirty:
            errors.append(self._repoint_tool())
            self._ref_dirty = False
        errors.append(self._set("Clearance", clearance))
        errors.append(self._set("Thickness", thickness))
        errors.append(self._set("Join", join))
        self.doc.recompute()
        return next((e for e in errors if e), "") or self._feature_message()

    def _gone(self):
        msg = super()._gone()
        if msg:
            return msg
        try:
            tool = self.feature.Tool
            if tool is None or self.doc.getObject(tool.Name) != tool:
                return _tr("the tool body no longer exists")
            sources = [i[0] for i in tool.Support or []]
            if not sources or any(src is None or self.doc.getObject(src.Name) is None for src in sources):
                return _tr("the tool body no longer exists")
        except Exception:
            return _tr("the tool body no longer exists")
        return ""

    def _removable(self, binder):
        """A binder the indent (or this panel) made and nothing else uses."""
        if binder is None or not binder.isDerivedFrom("PartDesign::SubShapeBinder"):
            return False
        others = [o for o in binder.InList if o not in (self.body, self.feature)]
        return not others and (binder.Name in self._created or binder.Name.startswith("IndentTool"))

    def _repoint_tool(self):
        fp, old = self.feature, self.feature.Tool
        try:
            if self.ref.isDerivedFrom("PartDesign::Body"):
                binder = self.body.newObject("PartDesign::SubShapeBinder", "IndentTool")
                binder.Support = [(self.ref, "")]
                self._created.add(binder.Name)
                self._place_before(binder, fp)
            else:
                binder = self.ref
            fp.Tool = binder
            self.doc.recompute()
            if old is not None and old != binder and self._removable(old):
                self.body.removeObject(old)
                self.doc.removeObject(old.Name)
        except Exception as e:
            return str(e)
        return ""

    def _show_fields(self):
        ref = self.ref
        if ref is not None and ref.isDerivedFrom("PartDesign::SubShapeBinder"):
            ref = _binder_body(ref) or ref
        self.w_tool.setText(ref.Label if ref is not None else "")

    def _settle_visibility(self):
        fp = self.feature
        binder = fp.Tool
        _set_visible(fp, True)
        if binder is not None:
            source = _binder_body(binder)
            _set_visible(binder, False)
            if source is not None and source != self.body:
                _set_visible(source, False)


# ----------------------------------------------------------------------------------------------
# Twisted sweep panel
# ----------------------------------------------------------------------------------------------

PICK_FOR = ("Profile", "Spine", "Guide")
TWIST_RANGE = 1440.0


def _closed_profile(sketch):
    """True when the sketch holds exactly one closed wire."""
    try:
        shape = sketch.Shape
        return not shape.isNull() and len(shape.Wires) == 1 and len(shape.Edges) == len(shape.Wires[0].Edges) and shape.Wires[0].isClosed()
    except Exception:
        return False


_INTERNAL_FACE = re.compile(r"^InternalFace\d+$")


def _pick_ref(obj, sub):
    """(object, element) of a pick on a sketch or feature: ``InternalFaceN`` counts as an element; a sketch's axes,
    root point and any other named element give (None, "")."""
    sub = sub or ""
    path, elem = _split_sub(sub)
    if not elem and sub:
        last = sub.rsplit(".", 1)[-1]
        if _INTERNAL_FACE.match(last):
            path, elem = sub[: len(sub) - len(last)], last
        elif last:
            return None, ""
    target = obj
    if path:
        try:
            chain = obj.getSubObjectList(path)
            target = chain[-1] if chain else None
        except Exception:
            target = None
    return target, elem


class TwistPanel(_Panel):
    title = "Twisted sweep"
    gate_reason = "Pick a sketch or an edge of this body for the field named in Pick for"
    types = ("PartDesign::FeatureAdditivePython",)
    subtractive = False

    def __init__(self, body, feature=None):
        self.profile = None  # the sketch
        self.spine = None  # (object, element) with element "" for a whole sketch
        self.guide = None
        self._dirty = set()
        super().__init__(body, feature)

    def _transaction_name(self):
        return "Edit twisted sweep" if self.edit else self.title

    @property
    def ref(self):
        """The base class asks whether the first reference is set: here, whether the pair exists."""
        return (self.profile, self.spine) if self.profile is not None and self.spine is not None else None

    @ref.setter
    def ref(self, value):
        pass

    @property
    def ask(self):
        return "select a closed sketch as the profile" if self.profile is None else "select a line or arc as the spine"

    def _build_form(self):
        self._begin_form()
        self.w_pick = self._combo("pickFor", "Pick for", "Where the next pick in the 3D view or the tree goes", list(PICK_FOR))
        self.w_profile = self._reference_field("profile", "Profile", "The closed sketch that is swept")
        self.w_spine = self._reference_field("spine", "Spine", "The line or arc the profile follows: a sketch, a sketch edge or an edge of an earlier feature")
        self.w_guide = self._reference_field("guide", "Guide", "Optional straight line beside a straight spine that sets the scale along it")
        self.w_clear = QtWidgets.QPushButton(_tr("Clear guide"), self.form)
        self.w_clear.setObjectName("clearGuide")
        self.w_clear.setAccessibleName(_tr("Clear guide"))
        self.w_clear.clicked.connect(self._clear_guide)
        self.w_clear.setEnabled(False)
        self.layout.addRow(self.w_clear)
        self.w_twist = self._spin("twist", "Twist", "Total turn of the profile about the spine, right-handed about its direction", 0.0, suffix=" °", lo=-TWIST_RANGE, hi=TWIST_RANGE)
        self.w_scale = self._spin("endScale", "End scale", "Scale of the profile at the spine's end", 1.0, suffix="", lo=0.01, hi=100.0, step=0.1)
        self.w_reverse = self._check("reverse", "Reverse", "Take the spine in the opposite direction: the profile sits at its other end")
        self._end_form()

    # ---- loading
    def _load_feature(self):
        fp = self.feature
        self.profile = fp.Profile
        if fp.Spine and fp.Spine[0] is not None:
            subs = list(fp.Spine[1] or [])
            self.spine = (fp.Spine[0], subs[0] if subs else "")
        if fp.Guide and fp.Guide[0] is not None:
            subs = list(fp.Guide[1] or [])
            self.guide = (fp.Guide[0], subs[0] if subs else "")
        self._quiet(self.w_twist, self.w_twist.setValue, fp.Twist.Value)
        self._quiet(self.w_scale, self.w_scale.setValue, fp.EndScale)
        self._quiet(self.w_reverse, self.w_reverse.setChecked, bool(getattr(fp, "Reverse", False)))
        self._quiet(self.w_pick, self.w_pick.setCurrentIndex, 0)
        self._guide_widgets()

    def _take_selection(self):
        """The command's selection: a closed sketch becomes the profile, then the next admissible pick the spine."""
        taken = False
        for s in MG._selection():
            for sub in list(s.SubElementNames) or [""]:
                try:
                    if self.profile is None:
                        target, elem = _pick_ref(s.Object, sub)
                        if target is None or not target.isDerivedFrom("Sketcher::SketchObject") or not _closed_profile(target):
                            continue
                    if self.admits(s.Object, sub):
                        taken = self.take(s.Object, sub) or taken
                except Exception:
                    pass
        if taken:
            QtCore.QTimer.singleShot(0, self._clear_selection)

    # ---- gate
    def _pick_for(self):
        return PICK_FOR[max(0, self.w_pick.currentIndex())]

    def admits(self, obj, sub):
        target, elem = _pick_ref(obj, sub)
        if target is None:
            return False
        what = self._pick_for()
        if what == "Profile":
            if not target.isDerivedFrom("Sketcher::SketchObject") or MB._body_of(target) != self.body:
                return False
            return elem == "" or elem.startswith("Edge") or elem.startswith("InternalFace")
        if elem and not elem.startswith("Edge"):
            return False
        if what == "Guide" and self.spine is None:
            return False
        if target == self.profile or (what == "Guide" and self.spine == (target, elem)):
            return False
        if target.isDerivedFrom("Sketcher::SketchObject"):
            return MB._body_of(target) == self.body
        if not elem or target == self.feature or target.isDerivedFrom("PartDesign::Body"):
            return False
        return MB._body_of(target) == self.body and self._before(target)

    def take(self, obj, sub):
        target, elem = _pick_ref(obj, sub)
        if target is None:
            return False
        what = self._pick_for()
        if what == "Profile":
            if self.profile == target:
                return False
            self.profile = target
            self._dirty.add("Profile")
            self._quiet(self.w_pick, self.w_pick.setCurrentIndex, 1)
            return True
        ref = (target, elem if elem.startswith("Edge") else "")
        if what == "Spine":
            if self.spine == ref:
                return False
            self.spine = ref
            self._dirty.add("Spine")
            self._quiet(self.w_pick, self.w_pick.setCurrentIndex, 2)
            return True
        if self.guide == ref:
            return False
        self.guide = ref
        self._dirty.add("Guide")
        self._guide_widgets()
        return True

    def _guide_widgets(self):
        on = self.guide is not None
        if on:
            self._quiet(self.w_scale, self.w_scale.setValue, 1.0)
        self.w_scale.setEnabled(not on)
        self.w_scale.setToolTip(_tr("a guide sets the scale") if on else _tr("Scale of the profile at the spine's end"))
        self.w_clear.setEnabled(on)

    def _clear_guide(self):
        if self.done or self.guide is None:
            return
        self.guide = None
        self._dirty.add("Guide")
        self._guide_widgets()
        self.refresh()

    # ---- feature
    @staticmethod
    def _label(ref):
        if ref is None:
            return ""
        obj, elem = ref
        return "%s:%s" % (obj.Label, elem) if elem else obj.Label

    @staticmethod
    def _link(ref):
        if ref is None:
            return None
        return (ref[0], [ref[1]] if ref[1] else [])

    def _sync(self):
        fp = self.feature
        twist, scale, reverse = self.w_twist.value(), self.w_scale.value(), self.w_reverse.isChecked()
        if fp is None:
            if self.profile is None or self.spine is None:
                return _tr(self.ask)
            try:
                fp = PF.makeTwistSweep(self.body, self.profile, self.spine[0] if not self.spine[1] else self.spine, twist, scale,
                                       guide=(self.guide[0] if not self.guide[1] else self.guide) if self.guide else None,
                                       subtractive=self.subtractive, reverse=reverse)
            except ValueError as e:
                return str(e)
            self.feature = fp
            self._dirty.clear()
            _set_visible(fp, True)
            return self._feature_message()
        errors = []
        if "Profile" in self._dirty:
            errors.append(self._set("Profile", self.profile))
        if "Spine" in self._dirty:
            errors.append(self._set("Spine", self._link(self.spine)))
        if "Guide" in self._dirty:
            errors.append(self._set("Guide", self._link(self.guide) if self.guide else None))
        self._dirty.clear()
        errors.append(self._set("Twist", twist))
        errors.append(self._set("EndScale", scale))
        errors.append(self._set("Reverse", reverse))
        self.doc.recompute()
        return next((e for e in errors if e), "") or self._feature_message()

    def _gone(self):
        msg = super()._gone()
        if msg:
            return msg
        fp = self.feature
        try:
            for ref in (self.profile, self.spine[0] if self.spine else None, self.guide[0] if self.guide else None):
                if ref is not None and self.doc.getObject(ref.Name) != ref:
                    return _tr("a sketch or feature the sweep uses no longer exists")
            if fp.Profile is None or not fp.Spine or fp.Spine[0] is None:
                return _tr("a sketch or feature the sweep uses no longer exists")
        except Exception:
            return _tr("a sketch or feature the sweep uses no longer exists")
        return ""

    def _show_fields(self):
        self.w_profile.setText(self.profile.Label if self.profile is not None else "")
        self.w_spine.setText(self._label(self.spine))
        self.w_guide.setText(self._label(self.guide))

    def _settle_visibility(self):
        fp = self.feature
        _set_visible(fp, True)
        _set_visible(fp.BaseFeature, False)
        for obj in (fp.Profile, fp.Spine[0] if fp.Spine else None, fp.Guide[0] if fp.Guide else None):
            if obj is not None and obj.isDerivedFrom("Sketcher::SketchObject"):
                _set_visible(obj, False)


class TwistCutPanel(TwistPanel):
    title = "Twisted sweep cut"
    types = ("PartDesign::FeatureSubtractivePython",)
    subtractive = True


# ----------------------------------------------------------------------------------------------
# Boundary panel
# ----------------------------------------------------------------------------------------------

BOUNDARY_PICK_FOR = ("Profile", "Guide")
MSG_NEED_PROFILES = "select at least two closed sketches as profiles"
MSG_NEED_GUIDES = "select at least two guide edges"
MSG_DEPENDS = "that sketch depends on the boundary and cannot be one of its profiles or guides"


def _open_edge(obj, elem):
    """True when ``elem`` names an edge of ``obj`` that exists and is not closed."""
    try:
        edge = obj.Shape.getElement(elem)
        return edge.ShapeType == "Edge" and not edge.isClosed()
    except Exception:
        return False


class BoundaryPanel(_Panel):
    title = "Boundary"
    gate_reason = "Pick a closed sketch of this body as a profile, or a sketch or an open edge as a guide, as named in Pick for"
    types = ("PartDesign::FeatureAdditivePython",)
    subtractive = False

    def __init__(self, body, feature=None):
        self.profiles = []  # sketches, first and last are the ends
        self.guides = []  # (object, "EdgeN") rows
        self._dirty = set()
        super().__init__(body, feature)

    def _transaction_name(self):
        return "Edit boundary" if self.edit else self.title

    @property
    def ref(self):
        """The base class asks whether the references exist: here, whether both minimums are met."""
        return True if len(self.profiles) >= 2 and len(self.guides) >= 2 else None

    @ref.setter
    def ref(self, value):
        pass

    @property
    def ask(self):
        return MSG_NEED_PROFILES if len(self.profiles) < 2 else MSG_NEED_GUIDES

    def _build_form(self):
        self._begin_form()
        self.w_pick = self._combo("pickFor", "Pick for", "Where the next pick in the 3D view or the tree goes", list(BOUNDARY_PICK_FOR))
        self.w_profiles = self._list("profiles", "Profiles", "The closed sketches in order: the first and last are the ends")
        row = QtWidgets.QHBoxLayout()
        self.w_up = self._button("profileUp", "Up", "Move the profile one place towards the first end", self._profile_up, row)
        self.w_down = self._button("profileDown", "Down", "Move the profile one place towards the last end", self._profile_down, row)
        self.w_remove_profile = self._button("profileRemove", "Remove profile", "Take the profile out of the list", self._profile_remove, row)
        self.layout.addRow(row)
        self.w_guides = self._list("guides", "Guides", "One row per guide edge, each running from the first profile to the last")
        self.w_remove_guide = QtWidgets.QPushButton(_tr("Remove guide"), self.form)
        self.w_remove_guide.setObjectName("guideRemove")
        self.w_remove_guide.setAccessibleName(_tr("Remove guide"))
        self.w_remove_guide.setToolTip(_tr("Take the guide edge out of the list"))
        self.w_remove_guide.clicked.connect(self._guide_remove)
        self.layout.addRow(self.w_remove_guide)
        self._end_form()
        self._buttons()

    def _list(self, name, label, tip):
        widget = QtWidgets.QListWidget(self.form)
        widget.setObjectName(name)
        widget.setAccessibleName(_tr(label))
        widget.setToolTip(_tr(tip))
        widget.setMaximumHeight(110)
        relay = _Relay(self._buttons, widget)
        widget.currentRowChanged.connect(relay.on_int)
        self._relays.append(relay)
        self._add_row(label, widget)
        return widget

    def _button(self, name, label, tip, slot, layout):
        button = QtWidgets.QPushButton(_tr(label), self.form)
        button.setObjectName(name)
        button.setAccessibleName(_tr(label))
        button.setToolTip(_tr(tip))
        button.clicked.connect(slot)
        layout.addWidget(button)
        return button

    def _buttons(self):
        n, row = len(self.profiles), self.w_profiles.currentRow()
        self.w_up.setEnabled(0 < row < n)
        self.w_down.setEnabled(0 <= row < n - 1)
        self.w_remove_profile.setEnabled(0 <= row < n)
        self.w_remove_guide.setEnabled(0 <= self.w_guides.currentRow() < len(self.guides))

    # ---- loading
    def _load_feature(self):
        fp = self.feature
        self.profiles = [p for p in fp.Profiles if p is not None]
        for link in fp.Guides:
            if link and link[0] is not None:
                for sub in link[1] or ():
                    self.guides.append((link[0], sub))
        self._quiet(self.w_pick, self.w_pick.setCurrentIndex, 0)

    def _take_selection(self):
        """The command's selection: closed sketches in order become the profiles, everything else admissible a guide."""
        taken = False
        for s in MG._selection():
            for sub in list(s.SubElementNames) or [""]:
                try:
                    target, elem = _pick_ref(s.Object, sub)
                    if target is None:
                        continue
                    if self._profile_ok(target, elem):
                        if target not in self.profiles:
                            self.profiles.append(target)
                            self._dirty.add("Profiles")
                            taken = True
                    elif self._guide_rows(target, elem):
                        for row in self._guide_rows(target, elem):
                            self.guides.append(row)
                            self._dirty.add("Guides")
                            taken = True
                except Exception:
                    pass
        if len(self.profiles) >= 2:
            self._quiet(self.w_pick, self.w_pick.setCurrentIndex, 1)
        if taken:
            QtCore.QTimer.singleShot(0, self._clear_selection)

    # ---- gate
    def _pick_for(self):
        return BOUNDARY_PICK_FOR[max(0, self.w_pick.currentIndex())]

    def _guide_sketches(self):
        return [g[0] for g in self.guides]

    def _depends(self, target):
        """True when ``target`` depends on the boundary being edited (using it would close a cycle)."""
        fp = self.feature
        try:
            return fp is not None and target != fp and fp in target.OutListRecursive
        except Exception:
            return False

    def _refuse_cycle(self, target):
        if self._depends(target):
            self.say(_tr(MSG_DEPENDS))
            return True
        return False

    def _profile_ok(self, target, elem):
        if not target.isDerivedFrom("Sketcher::SketchObject") or MB._body_of(target) != self.body:
            return False
        if self._depends(target):
            return False
        if elem and not (elem.startswith("Edge") or elem.startswith("InternalFace")):
            return False
        return _closed_profile(target) and target not in self.profiles and target not in self._guide_sketches()

    def _guide_rows(self, target, elem):
        """The new guide rows a pick of ``target`` (with ``elem``) would add; none when it is not admissible."""
        if elem and not elem.startswith("Edge"):
            return []
        if target.isDerivedFrom("PartDesign::Body") or target == self.feature or MB._body_of(target) != self.body:
            return []
        if self._depends(target):
            return []
        if target.isDerivedFrom("Sketcher::SketchObject"):
            if target in self.profiles or (not elem and _closed_profile(target)):
                return []  # a whole closed sketch is a profile, never a set of guides
            names = [elem] if elem else ["Edge%d" % (i + 1) for i in range(len(target.Shape.Edges))]
        else:
            if not elem or not self._before(target):
                return []
            names = [elem]
        return [(target, n) for n in names if _open_edge(target, n) and (target, n) not in self.guides]

    def admits(self, obj, sub):
        target, elem = _pick_ref(obj, sub)
        if target is None:
            return False
        if self._refuse_cycle(target):
            return False
        if self._pick_for() == "Profile" or self._whole_profile(target, elem):
            return self._profile_ok(target, elem)
        return bool(self._guide_rows(target, elem))

    def _whole_profile(self, target, elem):
        """A whole sketch that is one closed wire is a profile whatever Pick for says."""
        return not elem and target.isDerivedFrom("Sketcher::SketchObject") and _closed_profile(target)

    def take(self, obj, sub):
        if not self.admits(obj, sub):
            return False
        target, elem = _pick_ref(obj, sub)
        if self._pick_for() == "Profile" or self._whole_profile(target, elem):
            if self._pick_for() != "Profile" and len(self.profiles) >= 2:
                self.profiles.insert(len(self.profiles) - 1, target)  # between the ends, before the last profile
            else:
                self.profiles.append(target)
            self._dirty.add("Profiles")
            if len(self.profiles) == 2:
                self._quiet(self.w_pick, self.w_pick.setCurrentIndex, 1)
            return True
        self.guides += self._guide_rows(target, elem)
        self._dirty.add("Guides")
        return True

    # ---- list buttons
    def _profile_up(self):
        row = self.w_profiles.currentRow()
        if self.done or not 0 < row < len(self.profiles):
            return
        self.profiles[row - 1], self.profiles[row] = self.profiles[row], self.profiles[row - 1]
        self._dirty.add("Profiles")
        self._cursor = ("profiles", row - 1)
        self.refresh()

    def _profile_down(self):
        row = self.w_profiles.currentRow()
        if self.done or not 0 <= row < len(self.profiles) - 1:
            return
        self.profiles[row + 1], self.profiles[row] = self.profiles[row], self.profiles[row + 1]
        self._dirty.add("Profiles")
        self._cursor = ("profiles", row + 1)
        self.refresh()

    def _profile_remove(self):
        row = self.w_profiles.currentRow()
        if self.done or not 0 <= row < len(self.profiles):
            return
        del self.profiles[row]
        self._dirty.add("Profiles")
        self._cursor = ("profiles", min(row, len(self.profiles) - 1))
        self.refresh()

    def _guide_remove(self):
        row = self.w_guides.currentRow()
        if self.done or not 0 <= row < len(self.guides):
            return
        del self.guides[row]
        self._dirty.add("Guides")
        self._cursor = ("guides", min(row, len(self.guides) - 1))
        self.refresh()

    # ---- feature
    def _guide_links(self):
        """[(object, [EdgeN, ...])], one entry per object in order of first appearance."""
        out = []
        for obj, name in self.guides:
            for entry in out:
                if entry[0] == obj:
                    entry[1].append(name)
                    break
            else:
                out.append((obj, [name]))
        return out

    def _sync(self):
        fp = self.feature
        if fp is None:
            if len(self.profiles) < 2 or len(self.guides) < 2:
                return _tr(self.ask)
            before = list(self.body.Group)
            try:
                fp = PF.makeBoundary(self.body, list(self.profiles), self._guide_links(), subtractive=self.subtractive)
            except Exception as e:
                for obj in [o for o in self.body.Group if o not in before]:
                    try:
                        self.doc.removeObject(obj.Name)
                    except Exception:
                        pass
                return str(e)
            self.feature = fp
            self._dirty.clear()
            _set_visible(fp, True)
            return self._feature_message()
        if not self._dirty:
            return self._feature_message()
        errors = []
        try:
            if "Profiles" in self._dirty and [o.Name for o in fp.Profiles] != [o.Name for o in self.profiles]:
                fp.Profiles = list(self.profiles)
            if "Guides" in self._dirty:
                links = self._guide_links()
                if [(o.Name, tuple(s)) for o, s in fp.Guides] != [(o.Name, tuple(s)) for o, s in links]:
                    fp.Guides = links
        except Exception as e:
            errors.append(str(e))
        self._dirty.clear()
        self.doc.recompute()
        return next((e for e in errors if e), "") or self._feature_message()

    def _gone(self):
        msg = super()._gone()
        if msg:
            return msg
        text = _tr("a sketch or feature the boundary uses no longer exists")
        try:
            for obj in self.profiles + self._guide_sketches():
                if self.doc.getObject(obj.Name) != obj:
                    return text
            if not self.feature.Profiles or not self.feature.Guides:
                return text
        except Exception:
            return text
        return ""

    @staticmethod
    def _fill(widget, texts, row):
        if [widget.item(i).text() for i in range(widget.count())] != texts:
            widget.blockSignals(True)
            try:
                widget.clear()
                widget.addItems(texts)
            finally:
                widget.blockSignals(False)
        widget.blockSignals(True)
        try:
            widget.setCurrentRow(min(row, len(texts) - 1) if texts and row >= 0 else -1)
        finally:
            widget.blockSignals(False)

    def _show_fields(self):
        cursor = getattr(self, "_cursor", None)
        self._cursor = None
        prow, grow = self.w_profiles.currentRow(), self.w_guides.currentRow()
        if cursor is not None:
            if cursor[0] == "profiles":
                prow = cursor[1]
            else:
                grow = cursor[1]
        self._fill(self.w_profiles, [p.Label for p in self.profiles], prow)
        self._fill(self.w_guides, ["%s:%s" % (o.Label, n) for o, n in self.guides], grow)
        self._buttons()

    def _settle_visibility(self):
        fp = self.feature
        _set_visible(fp, True)
        _set_visible(fp.BaseFeature, False)
        for obj in list(fp.Profiles) + [o for o, _s in self.guides] + [g[0] for g in fp.Guides if g]:
            if obj is not None and obj.isDerivedFrom("Sketcher::SketchObject"):
                _set_visible(obj, False)


class BoundaryCutPanel(BoundaryPanel):
    title = "Boundary cut"
    types = ("PartDesign::FeatureSubtractivePython",)
    subtractive = True


# ----------------------------------------------------------------------------------------------
# Commands
# ----------------------------------------------------------------------------------------------


def edit_feature(feature):
    """Open the panel in edit mode on ``feature`` (a dome, dent, rib or indent); False when it cannot open."""
    if Gui.Control.activeDialog():
        return False
    proxy = getattr(feature, "Proxy", None)
    body = MB._body_of(feature)
    if body is None:
        return False
    if isinstance(proxy, PF.Dome):
        cls = DomePanel
    elif isinstance(proxy, PF.Rib):
        cls = RibPanel
    elif isinstance(proxy, PF.Indent):
        cls = IndentPanel
    elif isinstance(proxy, PF.TwistSweep):
        cls = TwistCutPanel if feature.TypeId == "PartDesign::FeatureSubtractivePython" else TwistPanel
    elif isinstance(proxy, PF.Boundary):
        cls = BoundaryCutPanel if feature.TypeId == "PartDesign::FeatureSubtractivePython" else BoundaryPanel
    else:
        return False
    cls(body, feature).show()
    return True


class _FeatureCommand(MG._Command):
    panel_class = None

    def _target(self):
        return _selected_body() or _active_body()

    def _rule(self):
        body = self._target()
        return body is not None and MG._tip_has_solid(body)

    def Activated(self):
        body = self._target()
        if body is None:
            return
        self.panel_class(body).show()


class _DomeCommand(_FeatureCommand):
    pixmap = "PartDesign_Dome"
    menu = "Dome"
    tip = "Raise a spherical or elliptical dome on a circular planar face, or press it in as a dent with Reverse"
    status = "Add a dome to a circular face of the body"
    panel_class = DomePanel


class _RibCommand(_FeatureCommand):
    pixmap = "PartDesign_Rib"
    menu = "Rib"
    tip = "Thicken the one straight line of a sketch into a wall that grows until it meets the body"
    status = "Add a rib from a sketch line"
    panel_class = RibPanel


class _IndentCommand(_FeatureCommand):
    pixmap = "PartDesign_Indent"
    menu = "Indent"
    tip = "Press another body into this one: remove the tool body, offset by a clearance, from the solid"
    status = "Indent the body with the shape of another body"
    panel_class = IndentPanel

    def _target(self):
        return _active_body() or _selected_body()

    def _rule(self):
        body = self._target()
        if body is None or not MG._tip_has_solid(body):
            return False
        return any(
            o.isDerivedFrom("PartDesign::Body") and o != body and MG._has_solid(o.Shape) for o in body.Document.Objects
        )


class _TwistCommand(_FeatureCommand):
    pixmap = "PartDesign_TwistSweep"
    menu = "Twisted sweep"
    tip = "Sweep a closed sketch along a line or arc while it turns and scales, and add the result to the body"
    status = "Add a twisted, scaled sweep of a sketch along a line or arc"
    panel_class = TwistPanel

    def _target(self):
        sel = MG._selection()
        if sel:
            body = MG._containing_body(sel[0].Object)
            if body is not None:
                return body
        return _active_body()

    def _rule(self):
        return self._target() is not None


class _TwistCutCommand(_TwistCommand):
    pixmap = "PartDesign_SubtractiveTwistSweep"
    menu = "Twisted sweep cut"
    tip = "Sweep a closed sketch along a line or arc while it turns and scales, and cut the result out of the body"
    status = "Cut a twisted, scaled sweep of a sketch along a line or arc out of the body"
    panel_class = TwistCutPanel

    def _rule(self):
        body = self._target()
        return body is not None and MG._tip_has_solid(body)


class _BoundaryCommand(_TwistCommand):
    pixmap = "PartDesign_Boundary"
    menu = "Boundary"
    tip = "Add the solid bounded by closed sketches and guide curves, one surface between each pair of neighbouring guides"
    status = "Add a boundary solid from profile sketches and guides"
    panel_class = BoundaryPanel


class _BoundaryCutCommand(_BoundaryCommand):
    pixmap = "PartDesign_SubtractiveBoundary"
    menu = "Boundary cut"
    tip = "Cut the solid bounded by closed sketches and guide curves out of the body"
    status = "Cut a boundary solid made from profile sketches and guides out of the body"
    panel_class = BoundaryCutPanel

    def _rule(self):
        body = self._target()
        return body is not None and MG._tip_has_solid(body)


COMMANDS = (
    ("PartDesign_Dome", _DomeCommand),
    ("PartDesign_Rib", _RibCommand),
    ("PartDesign_Indent", _IndentCommand),
    ("PartDesign_TwistSweep", _TwistCommand),
    ("PartDesign_SubtractiveTwistSweep", _TwistCutCommand),
    ("PartDesign_Boundary", _BoundaryCommand),
    ("PartDesign_SubtractiveBoundary", _BoundaryCutCommand),
)


class _Manipulator:
    """Appends the commands after PartDesign_InsertIntoNewPart in the Modeling Features toolbar and the Part Design menu."""

    toolbar = "Part Design Modeling Features"

    def modifyToolBars(self):
        return [{"append": name, "toolBar": self.toolbar} for name, _cls in COMMANDS]

    def modifyMenuBar(self):
        out, anchor = [], "PartDesign_InsertIntoNewPart"
        for name, _cls in COMMANDS:
            out.append({"insert": name, "menuItem": anchor, "after": ""})
            anchor = name
        return out


class _DocumentWatcher:
    """Closes the open panel when its document is closed under it (checked one turn of the event loop later)."""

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
_manipulator = None


def register():
    global _manipulator, _document_watcher
    for name, cls in COMMANDS:
        Gui.addCommand(name, cls())
    if _document_watcher is None:
        _document_watcher = _DocumentWatcher()
        FreeCAD.addDocumentObserver(_document_watcher)
    if _manipulator is None:
        _manipulator = _Manipulator()
        Gui.addWorkbenchManipulator(_manipulator)


register()
