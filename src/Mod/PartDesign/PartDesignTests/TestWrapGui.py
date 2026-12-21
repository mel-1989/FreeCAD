# SPDX-License-Identifier: LGPL-2.1-or-later
"""GUI tests of the wrap command and panel (cad-fork G15 slice 9a).

Run from TestPartDesignGui. Truth is the closed form of TestWrap (a 20 x 10 rectangle on the R20 shaft raised by 2
adds 420 mm^3, engraved by 2 removes 380 mm^3, imprinted changes nothing). Widgets are driven by their API
(``setCurrentText``, ``setProperty``, ``click``, selections added to the document); no synthetic mouse input is
needed, so a locked screen does not matter.
"""

import os
import unittest

import FreeCAD
import FreeCADGui
from PySide import QtWidgets

import PartDesignFeaturesGui as FG
import PartDesignWrap as PW
import PartDesignWrapGui as WG
from PartDesignTests.TestWrap import R0, SHAFT, Fixture, circle, out_change, rect

NAME = "PartDesign_Wrap"
V = FreeCAD.Vector


def pump(n=3):
    for _ in range(n):
        QtWidgets.QApplication.processEvents()


class TestWrapGui(Fixture, unittest.TestCase):
    def setUp(self):
        self.doc = FreeCAD.newDocument("WrapGui")
        self.gdoc = FreeCADGui.getDocument(self.doc.Name)
        FreeCADGui.ActiveDocument = self.gdoc
        pump()

    def tearDown(self):
        if FG.active_panel is not None:
            FG.active_panel.reject()
        if FreeCADGui.Control.activeDialog():
            FreeCADGui.Control.closeDialog()
        pump()
        FreeCADGui.Selection.clearSelection()
        for name in list(FreeCAD.listDocuments()):
            FreeCAD.closeDocument(name)

    # ---- helpers
    def fresh(self):
        """Close every document and start again (several models in one test)."""
        if FG.active_panel is not None:
            FG.active_panel.reject()
        pump(5)
        FreeCADGui.Selection.clearSelection()
        for name in list(FreeCAD.listDocuments()):
            FreeCAD.closeDocument(name)
        self.setUp()

    def model(self, geo=None, **kw):
        """A shaft of radius 20 (or a tube) with a wrap sketch; ``self.pad`` is the pad, ``self.face`` its cylinder."""
        self.body, self.pad = Fixture.pad(self, self.doc, **kw)
        self.sk = self.sketch(self.body, rect(20, 10) if geo is None else geo)
        self.face = self.cylinder_face(self.pad, kw.get("hole", kw.get("radius", R0)))
        self.gdoc.ActiveView.setActiveObject("pdbody", self.body)
        pump()
        return self.body

    def select(self, *items):
        FreeCADGui.Selection.clearSelection()
        for item in items:
            FreeCADGui.Selection.addSelection(self.doc.Name, *item)
        pump()

    def open(self):
        FreeCADGui.runCommand(NAME)
        pump()
        return self.panel()

    def panel(self):
        self.assertIsNotNone(FG.active_panel, "no panel is open")
        self.assertIsInstance(FG.active_panel, WG.WrapPanel)
        return FG.active_panel

    def w(self, cls, name):
        w = self.panel().form.findChild(cls, name)
        self.assertIsNotNone(w, name)
        return w

    def status(self):
        return self.w(QtWidgets.QLabel, "status").text()

    def depth(self, value=None):
        spin = self.w(QtWidgets.QAbstractSpinBox, "depth")
        if value is not None:
            spin.setProperty("value", FreeCAD.Units.Quantity(value, FreeCAD.Units.Length))
            pump()
        return float(spin.property("rawValue"))

    def set_type(self, kind):
        self.w(QtWidgets.QComboBox, "type").setCurrentText(kind)
        pump()

    def tick(self, name, on=True):
        self.w(QtWidgets.QCheckBox, name).setChecked(on)
        pump()

    def wraps(self):
        return [o for o in self.doc.Objects if isinstance(getattr(o, "Proxy", None), PW.Wrap)]

    def fill(self, kind="Raise", depth=2.0):
        """Sketch and face given to the open panel through the selection, then the type and the depth."""
        self.select((self.sk.Name, ""), (self.pad.Name, self.face))
        if kind != "Raise":
            self.set_type(kind)
        if kind != "Imprint":
            self.depth(depth)

    # ---- the command
    def test_command_texts_icon_and_no_shortcut(self):
        info = FreeCADGui.Command.get(NAME).getInfo()
        self.assertEqual(info["menuText"], "Wrap sketch on face...")
        self.assertTrue(info["toolTip"] and info["statusTip"])
        self.assertFalse(info.get("shortcut"))
        self.assertFalse(FreeCADGui.getIcon(info["pixmap"]).isNull())
        self.assertTrue(os.path.exists(os.path.join(FreeCAD.getHomePath(), "Mod", "PartDesign", "MultibodyIcons", NAME + ".svg")))

    def test_command_sits_after_the_last_feature_command(self):
        import PartDesignLibraryGui as LG

        order = [n for m in (WG, LG) for n, _c in m.COMMANDS]
        self.assertEqual(FG.COMMANDS[-1][0], "PartDesign_SubtractiveBoundary")
        names = [FreeCADGui.Command.get(n).getInfo()["menuText"] for n in [FG.COMMANDS[-1][0]] + order]
        FreeCADGui.activateWorkbench("PartDesignWorkbench")
        pump()
        mw = FreeCADGui.getMainWindow()
        bars = [t for t in mw.findChildren(QtWidgets.QToolBar) if all(any(a.text() == n for a in t.actions()) for n in names)]
        self.assertEqual([t.windowTitle() for t in bars], ["Part Design Modeling Features"])
        self.assertEqual([a.text() for a in bars[0].actions() if a.text() in names], names)
        found = []
        for top in mw.menuBar().actions():
            menu = top.menu()
            if menu is not None and all(any(a.text() == n for a in menu.actions()) for n in names):
                found.append([a.text() for a in menu.actions() if a.text() in names])
        self.assertEqual(found, [names])

    def test_command_activity_rules(self):
        cmd = FreeCADGui.Command.get(NAME)
        self.assertFalse(cmd.isActive())  # an empty document
        self.model()
        self.assertTrue(cmd.isActive())  # an active body with a solid
        FreeCADGui.Selection.clearSelection()
        self.gdoc.ActiveView.setActiveObject("pdbody", None)
        pump()
        self.assertFalse(cmd.isActive())  # no body to start from
        self.select((self.pad.Name, ""))
        self.assertTrue(cmd.isActive())  # a feature selected: its body
        FreeCADGui.Selection.clearSelection()
        self.gdoc.ActiveView.setActiveObject("pdbody", self.body)
        FreeCADGui.runCommand(NAME)
        pump()
        self.assertFalse(cmd.isActive())  # a task dialog is open

    # ---- opening, closing, filling
    def test_opening_and_cancelling_changes_nothing(self):
        self.model()
        self.gdoc.Modified = False
        self.doc.clearUndos()
        before = (sorted(o.Name for o in self.doc.Objects), list(self.doc.UndoNames), self.gdoc.Modified, self.body.Tip.Name)
        panel = self.open()
        self.assertEqual(self.status(), "select a sketch and a cylindrical face")
        self.assertEqual(self.w(QtWidgets.QComboBox, "profile").currentIndex(), -1)
        self.assertEqual(self.w(QtWidgets.QComboBox, "profile").count(), 2)  # the base sketch and the wrap sketch
        self.assertEqual([self.w(QtWidgets.QComboBox, "type").itemText(i) for i in range(3)], ["Raise", "Engrave", "Imprint"])
        self.assertTrue(self.w(QtWidgets.QComboBox, "type").isEnabled())
        self.assertTrue(self.w(QtWidgets.QCheckBox, "preview").isChecked())
        self.assertFalse(self.w(QtWidgets.QCheckBox, "reverse").isChecked())
        self.assertEqual(self.w(QtWidgets.QLineEdit, "face").text(), "")
        self.assertTrue(self.w(QtWidgets.QPushButton, "pickFace"))
        self.assertEqual(self.wraps(), [])
        self.assertTrue(panel.reject())
        pump(5)
        self.assertIsNone(FG.active_panel)
        self.assertFalse(FreeCADGui.Control.activeDialog())
        self.assertEqual((sorted(o.Name for o in self.doc.Objects), list(self.doc.UndoNames), self.gdoc.Modified, self.body.Tip.Name), before)

    def test_a_selected_sketch_and_face_fill_the_panel_in_either_order(self):
        for sketch_first in (True, False):
            self.fresh()
            self.model()
            picks = [(self.sk.Name, ""), (self.pad.Name, self.face)]
            self.select(*(picks if sketch_first else picks[::-1]))
            panel = self.open()
            self.assertEqual(self.w(QtWidgets.QLineEdit, "face").text(), "Pad:" + self.face)
            self.assertEqual(self.w(QtWidgets.QComboBox, "profile").currentText(), self.sk.Label)
            self.assertEqual(len(self.wraps()), 1)
            self.assertEqual(self.status(), "")
            self.assertAlmostEqual(self.wraps()[0].Shape.Volume, SHAFT + 205.0, delta=1e-5)  # the default depth is 1
            panel.reject()
            pump(5)
            self.assertEqual(self.wraps(), [])

    def test_picks_in_the_open_panel_and_the_gate(self):
        self.model()
        other, opad = Fixture.pad(self, self.doc, name="Other")
        self.doc.recompute()
        self.open()
        self.assertEqual(self.status(), "select a sketch and a cylindrical face")
        self.select((self.pad.Name, "Edge1"))  # an edge of a feature: not a face, not a sketch
        self.assertEqual(self.w(QtWidgets.QLineEdit, "face").text(), "")
        self.select((opad.Name, self.cylinder_face(opad, R0)))  # a face of another body
        self.assertEqual(self.w(QtWidgets.QLineEdit, "face").text(), "")
        self.select((self.pad.Name, self.face))
        self.assertEqual(self.w(QtWidgets.QLineEdit, "face").text(), "Pad:" + self.face)
        self.assertEqual(self.status(), "select a sketch")
        self.select((self.sk.Name, ""))
        self.assertEqual(self.w(QtWidgets.QComboBox, "profile").currentText(), self.sk.Label)
        self.assertEqual(self.status(), "")
        self.assertEqual(len(self.wraps()), 1)

    def test_the_profile_list_and_the_pick_face_button(self):
        self.model()
        second = self.sketch(self.body, rect(5, 5), name="Second")
        panel = self.open()
        combo = self.w(QtWidgets.QComboBox, "profile")
        self.assertEqual([combo.itemText(i) for i in range(combo.count())], [s.Label for s in panel._sketches()])
        self.assertIn(second.Label, [combo.itemText(i) for i in range(combo.count())])
        self.select((self.pad.Name, self.face))
        combo.setCurrentIndex(combo.findText(self.sk.Label))
        pump()
        self.assertEqual(self.wraps()[0].Profile, self.sk)
        combo.setCurrentIndex(combo.findText(second.Label))
        pump()
        self.assertEqual(self.wraps()[0].Profile, second)
        self.assertAlmostEqual(self.wraps()[0].Shape.Volume, SHAFT + out_change(25.0, R0, 1.0), delta=1e-5)  # the default depth is 1
        self.w(QtWidgets.QPushButton, "pickFace").click()
        pump()
        self.assertEqual(self.status(), "select a cylindrical face")
        self.assertEqual(len(self.wraps()), 1)

    # ---- building
    def test_all_three_types_built_through_the_widgets(self):
        for kind, change in (("Raise", 420.0), ("Engrave", -380.0), ("Imprint", 0.0)):
            self.fresh()
            self.model()
            panel = self.open()
            self.fill(kind)
            self.assertEqual(self.status(), "", kind)
            fp = self.wraps()[0]
            self.assertEqual(fp.Type, kind)
            self.assertEqual(fp.TypeId, PW.TYPE_IDS[kind])
            self.assertAlmostEqual(fp.Shape.Volume, SHAFT + change, delta=1e-5)
            self.assertEqual(self.w(QtWidgets.QAbstractSpinBox, "depth").isEnabled(), kind != "Imprint")
            self.assertTrue(panel.accept())
            pump(5)
            self.assertIsNone(FG.active_panel)
            self.assertEqual(self.body.Tip, fp)
            self.assertAlmostEqual(self.body.Shape.Volume, SHAFT + change, delta=1e-5)
            self.assertFalse(self.sk.ViewObject.Visibility)

    def test_ok_is_one_undo_step_and_undo_redo_follow(self):
        self.model()
        self.doc.clearUndos()
        panel = self.open()
        self.fill("Raise", 2.0)
        self.depth(3.0)
        self.tick("reverse", True)
        self.tick("reverse", False)
        self.assertTrue(panel.accept())
        pump(5)
        self.assertEqual(self.doc.UndoCount, 1)
        self.assertEqual(len(self.wraps()), 1)
        self.doc.undo()
        self.doc.recompute()
        self.assertEqual(self.wraps(), [])
        self.assertAlmostEqual(self.body.Shape.Volume, SHAFT, delta=1e-5)
        self.doc.redo()
        self.doc.recompute()
        self.assertEqual(len(self.wraps()), 1)
        self.assertAlmostEqual(self.body.Shape.Volume, SHAFT + 645.0, delta=1e-5)  # 200 (23^2 - 20^2) / 40 = 645

    def test_cancel_leaves_the_document_as_it_was(self):
        self.model()
        self.gdoc.Modified = False
        self.doc.clearUndos()
        vis = {o.Name: o.ViewObject.Visibility for o in self.doc.Objects if getattr(o, "ViewObject", None)}
        before = (sorted(o.Name for o in self.doc.Objects), self.body.Tip.Name, self.doc.UndoCount, self.gdoc.Modified)
        panel = self.open()
        self.fill("Raise", 2.0)
        self.assertEqual(len(self.wraps()), 1)
        self.assertTrue(panel.reject())
        pump(5)
        self.assertEqual(self.wraps(), [])
        self.assertEqual((sorted(o.Name for o in self.doc.Objects), self.body.Tip.Name, self.doc.UndoCount, self.gdoc.Modified), before)
        self.assertEqual({o.Name: o.ViewObject.Visibility for o in self.doc.Objects if getattr(o, "ViewObject", None)}, vis)
        self.assertAlmostEqual(self.body.Shape.Volume, SHAFT, delta=1e-5)

    def test_a_refusal_keeps_the_panel_open_with_the_message(self):
        self.model()
        panel = self.open()
        self.fill("Raise", 2.0)
        self.assertEqual(self.status(), "")
        self.depth(0.0)
        self.assertEqual(self.status(), "depth must be positive")
        self.assertFalse(panel.accept())
        self.assertIs(FG.active_panel, panel)
        self.assertEqual(self.status(), "depth must be positive")
        self.assertTrue(self.wraps()[0].Shape.isNull())
        self.depth(2.0)
        self.assertEqual(self.status(), "")
        self.assertAlmostEqual(self.wraps()[0].Shape.Volume, SHAFT + 420.0, delta=1e-5)
        # a face that is not a cylinder
        plane = [("Face%d" % i) for i, f in enumerate(self.pad.Shape.Faces, 1) if type(f.Surface).__name__ == "Plane"][0]
        self.select((self.pad.Name, plane))
        self.assertEqual(self.status(), "the face is not cylindrical")
        self.assertFalse(panel.accept())
        self.select((self.pad.Name, self.face))
        self.assertEqual(self.status(), "")
        self.assertTrue(panel.accept())

    def test_type_can_change_while_making_and_not_while_editing(self):
        self.model()
        panel = self.open()
        self.fill("Raise", 2.0)
        self.set_type("Engrave")
        self.assertEqual(len(self.wraps()), 1)
        self.assertEqual(self.wraps()[0].Type, "Engrave")
        self.assertAlmostEqual(self.wraps()[0].Shape.Volume, SHAFT - 380.0, delta=1e-5)
        self.assertEqual(self.body.Tip, self.wraps()[0])
        self.set_type("Raise")
        self.assertAlmostEqual(self.wraps()[0].Shape.Volume, SHAFT + 420.0, delta=1e-5)
        self.assertTrue(panel.accept())
        pump(5)
        fp = self.wraps()[0]
        self.gdoc.setEdit(fp)
        pump()
        self.assertFalse(self.w(QtWidgets.QComboBox, "type").isEnabled())
        self.assertEqual(self.w(QtWidgets.QComboBox, "type").currentText(), "Raise")

    def test_preview_off_collects_the_values_and_ok_makes_the_wrap(self):
        self.model()
        panel = self.open()
        self.tick("preview", False)
        self.fill("Raise", 3.0)
        self.assertEqual(self.wraps(), [])
        self.assertEqual(self.status(), WG.MSG_PREVIEW_OFF)
        self.assertAlmostEqual(self.body.Shape.Volume, SHAFT, delta=1e-5)
        self.tick("preview", True)
        self.assertEqual(len(self.wraps()), 1)
        self.assertAlmostEqual(self.wraps()[0].Shape.Volume, SHAFT + 645.0, delta=1e-5)
        self.tick("preview", False)
        self.depth(2.0)
        self.assertAlmostEqual(self.wraps()[0].Shape.Volume, SHAFT + 645.0, delta=1e-5)  # held until OK
        self.assertTrue(panel.accept())
        pump(5)
        self.assertAlmostEqual(self.body.Shape.Volume, SHAFT + 420.0, delta=1e-5)
        self.assertEqual(len(self.wraps()), 1)

    def test_preview_off_and_ok_from_the_start(self):
        self.model()
        panel = self.open()
        self.tick("preview", False)
        self.fill("Engrave", 2.0)
        self.assertTrue(panel.accept())
        pump(5)
        self.assertEqual(len(self.wraps()), 1)
        self.assertAlmostEqual(self.body.Shape.Volume, SHAFT - 380.0, delta=1e-5)

    # ---- editing
    def make_wrap(self, kind="Raise", depth=2.0):
        fp = PW.makeWrap(self.body, self.sk, (self.pad, self.face), kind, depth)
        pump()
        return fp

    def test_double_click_opens_the_panel_in_edit_mode(self):
        self.model()
        fp = self.make_wrap()
        self.doc.clearUndos()
        self.assertTrue(fp.ViewObject.doubleClicked())
        pump()
        panel = self.panel()
        self.assertTrue(panel.edit)
        self.assertEqual(self.w(QtWidgets.QLineEdit, "face").text(), "Pad:" + self.face)
        self.assertEqual(self.w(QtWidgets.QComboBox, "profile").currentText(), self.sk.Label)
        self.assertEqual(self.w(QtWidgets.QComboBox, "type").currentText(), "Raise")
        self.assertFalse(self.w(QtWidgets.QComboBox, "type").isEnabled())
        self.assertEqual(self.depth(), 2.0)
        self.depth(3.0)
        self.assertAlmostEqual(fp.Shape.Volume, SHAFT + 645.0, delta=1e-5)
        self.tick("reverse", True)
        self.assertTrue(fp.Reverse)
        self.assertAlmostEqual(fp.Shape.Volume, SHAFT + 645.0, delta=1e-5)
        self.assertTrue(panel.accept())
        pump(5)
        self.assertEqual(self.doc.UndoCount, 1)
        self.assertEqual(self.doc.UndoNames[0], "Edit wrap")
        self.assertEqual(len(self.wraps()), 1)
        self.doc.undo()
        self.doc.recompute()
        self.assertEqual(fp.Depth.Value, 2.0)
        self.assertFalse(fp.Reverse)

    def test_editing_an_imprint_and_cancelling(self):
        self.model()
        fp = self.make_wrap("Imprint", 1.0)
        before = (fp.Depth.Value, fp.Reverse, len(fp.Shape.Faces))
        self.gdoc.setEdit(fp)
        pump()
        self.assertFalse(self.w(QtWidgets.QAbstractSpinBox, "depth").isEnabled())
        self.tick("reverse", True)
        self.assertTrue(self.panel().reject())
        pump(5)
        self.assertEqual((fp.Depth.Value, fp.Reverse, len(fp.Shape.Faces)), before)

    def test_edit_a_wrap_with_a_wrong_face_shows_the_message(self):
        self.model()
        fp = self.make_wrap()
        self.gdoc.setEdit(fp)
        pump()
        plane = [("Face%d" % i) for i, f in enumerate(self.pad.Shape.Faces, 1) if type(f.Surface).__name__ == "Plane"][0]
        self.select((self.pad.Name, plane))
        self.assertEqual(self.status(), "the face is not cylindrical")
        self.assertFalse(self.panel().accept())
        self.assertTrue(self.panel().reject())
        pump(5)
        self.assertNotIn("Invalid", fp.State)
        self.assertAlmostEqual(fp.Shape.Volume, SHAFT + 420.0, delta=1e-5)

    # ---- the document under the panel
    def test_undo_while_the_panel_is_open_and_the_document_closed_under_it(self):
        self.model()
        self.open()
        self.fill("Raise", 2.0)
        self.assertEqual(len(self.wraps()), 1)
        FreeCAD.closeDocument(self.doc.Name)
        pump(8)
        self.assertIsNone(FG.active_panel)
        self.assertFalse(FreeCADGui.Control.activeDialog())

    def test_a_panel_never_opens_twice(self):
        self.model()
        self.open()
        FreeCADGui.runCommand(NAME)
        pump()
        self.assertEqual(len([p for p in [FG.active_panel] if p is not None]), 1)
        self.assertFalse(FreeCADGui.Command.get(NAME).isActive())

    def test_curved_regions_through_the_panel(self):
        self.model(geo=[circle(6)])
        panel = self.open()
        self.fill("Raise", 2.0)
        self.assertEqual(self.status(), "")
        self.assertAlmostEqual(self.wraps()[0].Shape.Volume - SHAFT, 237.504405, delta=0.1)
        self.assertTrue(panel.accept())
