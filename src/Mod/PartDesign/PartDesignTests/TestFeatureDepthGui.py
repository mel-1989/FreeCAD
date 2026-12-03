# SPDX-License-Identifier: LGPL-2.1-or-later
"""GUI tests of the dome, rib and indent commands and panels (cad-fork G15 slice 3b).

Run from TestPartDesignGui. Truth is by construction (the slice 3a volumes, closed forms) or a direct call of
``PartDesignFeatures`` on the same inputs, never the panel's own output.
"""

import os
import tempfile

import FreeCAD
import FreeCADGui
from PySide import QtWidgets

import PartDesignFeatures as PF
import PartDesignFeaturesGui as G
import PartDesignMultibody as MB
from PartDesignTests.TestFeatureDepth import FeatureCase, TOL, cap_volume

V = FreeCAD.Vector
COMMANDS = ("PartDesign_Dome", "PartDesign_Rib", "PartDesign_Indent")


def pump(n=3):
    for _ in range(n):
        QtWidgets.QApplication.processEvents()


class TestFeatureDepthGui(FeatureCase):
    def setUp(self):
        super().setUp()
        self.gdoc = FreeCADGui.getDocument(self.doc.Name)
        FreeCADGui.ActiveDocument = self.gdoc
        pump()

    def tearDown(self):
        if G.active_panel is not None:
            G.active_panel.reject()
        if FreeCADGui.Control.activeDialog():
            FreeCADGui.Control.closeDialog()
        pump()
        FreeCADGui.Selection.clearSelection()
        for name in list(FreeCAD.listDocuments()):
            FreeCAD.closeDocument(name)

    # ---- helpers
    def activate(self, body):
        self.gdoc.ActiveView.setActiveObject("pdbody", body)
        pump()

    def select(self, *items):
        FreeCADGui.Selection.clearSelection()
        for item in items:
            FreeCADGui.Selection.addSelection(self.doc.Name, *item)
        pump()

    def command(self, name):
        FreeCADGui.runCommand(name)
        pump()

    def active(self, name):
        return FreeCADGui.Command.get(name).isActive()

    def panel(self):
        self.assertIsNotNone(G.active_panel, "no panel is open")
        return G.active_panel

    def widget(self, cls, name):
        w = self.panel().form.findChild(cls, name)
        self.assertIsNotNone(w, name)
        return w

    def status(self):
        return self.widget(QtWidgets.QLabel, "status").text()

    def spin(self, name, value):
        self.widget(QtWidgets.QDoubleSpinBox, name).setValue(value)
        pump()

    def tick(self, name, on=True):
        self.widget(QtWidgets.QCheckBox, name).setChecked(on)
        pump()

    def text(self, name):
        return self.widget(QtWidgets.QLineEdit, name).text()

    def face_at(self, feature, z):
        """The planar face of ``feature`` whose centroid is at height ``z``, as 'FaceN'."""
        for i, f in enumerate(feature.Shape.Faces, 1):
            if type(f.Surface).__name__ == "Plane" and abs(f.CenterOfMass.z - z) < 1e-6:
                return "Face%d" % i
        self.fail("no face at z=%g" % z)

    def state(self):
        return (
            sorted(o.Name for o in self.doc.Objects),
            {o.Name: o.ViewObject.Visibility for o in self.doc.Objects if getattr(o, "ViewObject", None)},
            list(self.doc.UndoNames),
        )

    def dome_body(self, height=3.0, length=5.0, elliptical=False):
        body, pad = self.cylinder(length=length)
        self.activate(body)
        dome = PF.makeDome(body, (pad, self.face_at(pad, length)), height, elliptical)
        pump()
        return body, pad, dome

    # ---- commands
    def test_commands_have_texts_icons_and_no_shortcut(self):
        texts = {"PartDesign_Dome": "Dome", "PartDesign_Rib": "Rib", "PartDesign_Indent": "Indent"}
        for name in COMMANDS:
            info = FreeCADGui.Command.get(name).getInfo()
            self.assertEqual(info["menuText"], texts[name])
            self.assertTrue(info["toolTip"] and info["statusTip"], name)
            self.assertFalse(info.get("shortcut"), name)
            self.assertFalse(FreeCADGui.getIcon(info["pixmap"]).isNull(), name)

    def test_commands_sit_after_insert_into_new_part(self):
        FreeCADGui.activateWorkbench("PartDesignWorkbench")
        pump()
        mw = FreeCADGui.getMainWindow()
        names = ["Insert into new part", "Dome", "Rib", "Indent"]
        bars = [t for t in mw.findChildren(QtWidgets.QToolBar) if all(any(a.text() == n for a in t.actions()) for n in names)]
        self.assertEqual([t.windowTitle() for t in bars], ["Part Design Modeling Features"])
        self.assertEqual([a.text() for a in bars[0].actions() if a.text() in names], names)
        found = []
        for top in mw.menuBar().actions():
            menu = top.menu()
            if menu is not None and all(any(a.text() == n for a in menu.actions()) for n in names):
                found.append((top.text().replace("&", ""), [a.text() for a in menu.actions() if a.text() in names]))
        self.assertEqual(found, [("Part Design", names)])

    def test_command_activity_rules(self):
        body, pad = self.cylinder()
        self.activate(body)
        self.assertTrue(self.active("PartDesign_Dome") and self.active("PartDesign_Rib"))
        self.assertFalse(self.active("PartDesign_Indent"))  # no other body
        empty = self.doc.addObject("PartDesign::Body", "Empty")
        self.assertFalse(self.active("PartDesign_Indent"))  # the other body has no solid
        self.activate(empty)
        self.assertFalse(self.active("PartDesign_Dome"))  # no solid at the tip
        self.activate(body)
        other, _ = self.box("Other")
        self.assertTrue(self.active("PartDesign_Indent"))
        self.select((other.Name + "Box", "Face1"))
        self.assertTrue(self.active("PartDesign_Dome"))  # the selection's body is the target, and it has a solid
        self.command("PartDesign_Dome")
        self.assertIsNotNone(G.active_panel)
        for name in COMMANDS:
            self.assertFalse(self.active(name), name)  # a task dialog is open

    # ---- dome
    def test_dome_from_a_selected_face(self):
        body, pad = self.cylinder()
        self.activate(body)
        n0, tip0 = len(self.doc.Objects), body.Tip
        self.select((pad.Name, self.face_at(pad, 5)))
        self.command("PartDesign_Dome")
        p = self.panel()
        self.assertIsNotNone(p.feature)
        self.assertEqual(self.text("face"), "BodyPad:Face3")
        self.assertAlmostEqual(self.widget(QtWidgets.QDoubleSpinBox, "height").value(), 5.0)  # half the radius
        self.assertEqual(self.status(), "")
        self.spin("height", 3)
        self.assertTrue(p.accept())
        pump(5)
        self.assertIsNone(G.active_panel)
        self.assertFalse(FreeCADGui.Control.activeDialog())
        self.assertAlmostEqual(body.Shape.Volume, 2056.172392, delta=TOL)
        direct = cap_volume(10, 3) + pad.Shape.Volume
        self.assertAlmostEqual(body.Shape.Volume, direct, delta=1e-9 * direct)
        self.assertEqual(self.doc.UndoNames[0], "Dome")
        self.assertFalse(pad.ViewObject.Visibility)
        self.assertTrue(body.Tip.ViewObject.Visibility)
        self.assertIsInstance(body.Tip.ViewObject.Proxy, PF.ViewProviderDome)
        self.doc.undo()
        self.assertEqual(len(self.doc.Objects), n0)
        self.assertEqual(body.Tip, tip0)

    def test_dome_picked_after_the_panel_opens_and_elliptical(self):
        body, pad = self.cylinder()
        self.activate(body)
        self.command("PartDesign_Dome")
        p = self.panel()
        self.assertIsNone(p.feature)
        self.assertIn("select a circular planar face", self.status())
        self.assertFalse(p.accept())
        self.assertIsNotNone(G.active_panel)
        self.select((pad.Name, self.face_at(pad, 5)))
        self.assertIsNotNone(p.feature)
        self.tick("elliptical")
        self.spin("height", 10)
        self.assertEqual(self.status(), "")
        self.assertTrue(p.accept())
        pump(5)
        self.assertAlmostEqual(body.Shape.Volume, 3665.191429, delta=TOL)
        self.assertEqual(self.doc.UndoNames[0], "Dome")

    def test_dome_reverse_in_a_creation_panel_makes_a_dent(self):
        body, pad = self.cylinder(length=15)
        self.activate(body)
        self.select((pad.Name, self.face_at(pad, 15)))
        self.command("PartDesign_Dome")
        self.spin("height", 3)
        self.tick("reverse")
        p = self.panel()
        self.assertEqual(p.feature.TypeId, "PartDesign::FeatureSubtractivePython")
        self.assertEqual(p.feature.Label, "Dome")
        self.assertTrue(p.accept())
        pump(5)
        self.assertAlmostEqual(body.Shape.Volume, 4227.012915, delta=TOL)
        self.assertEqual(self.doc.UndoNames[0], "Dome")
        self.assertEqual(len([o for o in self.doc.Objects if o.Name.startswith("Dome")]), 1)

    def test_dome_refusals_keep_the_panel_open(self):
        body, pad = self.cylinder()
        self.activate(body)
        self.select((pad.Name, self.face_at(pad, 5)))
        self.command("PartDesign_Dome")
        n = len(self.doc.Objects)
        self.spin("height", 0)
        self.assertIn("dome height must be positive", self.status())
        self.assertFalse(self.panel().accept())
        self.assertIsNotNone(G.active_panel)
        self.spin("height", 12)
        self.assertIn("exceeds the face radius", self.status())
        self.assertFalse(self.panel().accept())
        self.assertEqual(len(self.doc.Objects), n)
        self.panel().reject()
        pump(5)
        self.select((pad.Name, "Face1"))  # the side face
        self.command("PartDesign_Dome")
        self.assertIn("the face is not planar", self.status())
        self.panel().reject()
        pump(5)
        tbody, box = self.box("Slab")
        self.activate(tbody)
        self.select((box.Name, self.face_at(box, 10)))
        self.command("PartDesign_Dome")
        self.assertIn("the face is not a single circle", self.status())
        self.assertFalse(self.panel().accept())

    def test_dome_gate_refuses_the_dome_later_features_and_other_bodies(self):
        body, pad, dome = self.dome_body()
        later = body.newObject("PartDesign::AdditiveBox", "Later")
        later.Length, later.Width, later.Height = 2, 2, 2
        later.Placement = FreeCAD.Placement(V(30, 30, 0), FreeCAD.Rotation())
        other, obox = self.box("Other")
        self.doc.recompute()
        body.Tip = dome  # the later box stays in the group, after the dome
        self.doc.recompute()
        self.gdoc.setEdit(dome)
        pump()
        p = self.panel()
        self.assertEqual(self.text("face"), "BodyPad:Face3")
        before = tuple(dome.Face[1])
        for item in ((dome.Name, "Face1"), (later.Name, "Face1"), (obox.Name, "Face1"), (pad.Name, "Edge1")):
            self.select(item)
            self.assertEqual(self.text("face"), "BodyPad:Face3", item)
            self.assertEqual(tuple(dome.Face[1]), before, item)
        self.select((pad.Name, "Face2"))  # the bottom face: before the dome, admitted
        self.assertEqual(self.text("face"), "BodyPad:Face2")
        p.reject()
        pump(5)
        self.assertEqual(tuple(dome.Face[1]), before)

    def test_cancel_restores_objects_tip_visibility_and_modified_flag(self):
        body, pad = self.cylinder()
        self.activate(body)
        for modified in (True, False):
            self.gdoc.Modified = modified
            before, tip = self.state(), body.Tip
            self.select((pad.Name, self.face_at(pad, 5)))
            self.command("PartDesign_Dome")
            self.spin("height", 2)
            self.assertNotEqual(self.state(), before)
            self.panel().reject()
            pump(5)
            self.assertIsNone(G.active_panel)
            self.assertEqual(self.state(), before)
            self.assertEqual(body.Tip, tip)
            self.assertEqual(self.gdoc.Modified, modified)
            self.assertTrue(pad.ViewObject.Visibility)

    def test_reverse_flip_repairs_a_fillet_and_a_sketch_support(self):
        body, pad, dome = self.dome_body()
        edge = [i for i, e in enumerate(dome.Shape.Edges, 1) if abs(e.CenterOfMass.z) < 1e-6 and e.Length > 60][0]
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (dome, ["Edge%d" % edge])
        fillet.Radius = 1
        self.doc.recompute()
        sk = body.newObject("Sketcher::SketchObject", "OnBottom")
        sk.AttachmentSupport = [(dome, self.face_at(dome, 0))]
        sk.MapMode = "FlatFace"
        self.doc.recompute()
        removed = dome.Shape.Volume - fillet.Shape.Volume
        centre = fillet.Base[0].Shape.getElement(fillet.Base[1][0]).CenterOfMass
        place = sk.Placement
        self.assertNotIn("Invalid", fillet.State)
        names = sorted(o.Name for o in self.doc.Objects)
        self.gdoc.setEdit(dome)
        pump()
        self.tick("reverse")
        p = self.panel()
        self.assertEqual(self.status(), "")
        self.assertEqual(p.feature.TypeId, "PartDesign::FeatureSubtractivePython")
        self.assertTrue(p.accept())
        pump(5)
        new = self.doc.getObject(p.feature.Name)
        self.assertEqual(new.Label, "Dome")
        self.assertEqual(body.Tip, fillet)
        self.assertEqual(list(body.Group).index(new), list(body.Group).index(pad) + 1)
        self.assertAlmostEqual(new.Shape.Volume, 1570.796327 - 485.376065, delta=TOL)
        self.assertNotIn("Invalid", fillet.State, fillet.getStatusString())
        self.assertAlmostEqual(new.Shape.Volume - fillet.Shape.Volume, removed, delta=TOL)
        self.assertLess((fillet.Base[0].Shape.getElement(fillet.Base[1][0]).CenterOfMass - centre).Length, 1e-9)
        self.assertLess((sk.Placement.Base - place.Base).Length, 1e-9)
        self.assertLess(abs(sk.Placement.Rotation.Angle - place.Rotation.Angle), 1e-9)
        self.assertEqual(self.doc.UndoNames[0], "Edit dome")
        self.doc.undo()
        old = self.doc.getObject("Dome")
        self.assertEqual(old.TypeId, "PartDesign::FeatureAdditivePython")
        self.assertEqual(sorted(o.Name for o in self.doc.Objects), names)
        self.doc.recompute()
        self.assertNotIn("Invalid", fillet.State)
        self.assertAlmostEqual(old.Shape.Volume - fillet.Shape.Volume, removed, delta=TOL)
        self.assertEqual(sk.AttachmentSupport[0][0], old)

    def test_reverse_flip_refuses_a_reference_without_a_unique_match(self):
        body, pad, dome = self.dome_body()
        cap = [i for i, f in enumerate(dome.Shape.Faces, 1) if type(f.Surface).__name__ == "Sphere"][0]
        binder = body.newObject("PartDesign::ShapeBinder", "CapBinder")
        binder.Support = [(dome, "Face%d" % cap)]
        self.doc.recompute()
        self.gdoc.setEdit(dome)
        pump()
        self.tick("reverse")
        p = self.panel()
        self.assertTrue(self.status().startswith("cannot flip: CapBinder"), self.status())
        self.assertFalse(self.widget(QtWidgets.QCheckBox, "reverse").isChecked())
        self.assertEqual(p.feature.TypeId, "PartDesign::FeatureAdditivePython")
        self.assertEqual(p.feature.Label, "Dome")
        self.assertEqual(binder.Support[0][0], p.feature)
        self.assertAlmostEqual(p.feature.Shape.Volume, 1570.796327 + cap_volume(10, 3), delta=TOL)

    def test_dome_edit_mode_ok_then_cancel(self):
        body, pad, dome = self.dome_body()
        self.assertIsInstance(dome.ViewObject.Proxy, PF.ViewProviderDome)
        dome.ViewObject.doubleClicked()
        pump()
        p = self.panel()
        self.assertIs(p.feature, dome)
        self.assertEqual(self.text("face"), "BodyPad:Face3")
        self.assertAlmostEqual(self.widget(QtWidgets.QDoubleSpinBox, "height").value(), 3.0)
        self.spin("height", 8)
        self.assertTrue(p.accept())
        pump(5)
        self.assertEqual(self.doc.UndoNames[0], "Edit dome")
        self.assertAlmostEqual(body.Shape.Volume, 1570.796327 + cap_volume(10, 8), delta=TOL)
        self.assertIsNone(self.gdoc.getInEdit())
        self.gdoc.setEdit(dome)
        pump()
        self.spin("height", 4)
        self.panel().reject()
        pump(5)
        self.assertAlmostEqual(dome.Height.Value, 8.0)
        self.assertAlmostEqual(body.Shape.Volume, 1570.796327 + cap_volume(10, 8), delta=TOL)
        self.assertIsNone(self.gdoc.getInEdit())

    # ---- rib
    def rib_case(self):
        rbody = self.pocketed()
        self.activate(rbody)
        return rbody, self.sketch_y12(rbody)

    def test_rib_from_a_selected_sketch(self):
        rbody, sk = self.rib_case()
        self.select((sk.Name,))
        self.command("PartDesign_Rib")
        p = self.panel()
        self.assertEqual(self.text("profile"), sk.Label)
        self.assertAlmostEqual(self.widget(QtWidgets.QDoubleSpinBox, "thickness").value(), 2.0)
        self.assertIn("rib does not meet the body", self.status())  # grows toward the open top by default
        self.spin("thickness", 3)
        self.tick("reverse")
        self.assertEqual(self.status(), "")
        self.assertTrue(p.accept())
        pump(5)
        self.assertAlmostEqual(rbody.Shape.Volume - 4672.0, 600.0, delta=TOL)
        self.assertFalse(sk.ViewObject.Visibility)
        self.assertEqual(self.doc.UndoNames[0], "Rib")
        self.assertIsInstance(rbody.Tip.ViewObject.Proxy, PF.ViewProviderRib)

    def test_rib_ends_draft_and_normal_direction(self):
        rbody, sk = self.rib_case()
        self.command("PartDesign_Rib")
        p = self.panel()
        self.assertIn("select a sketch with one straight line", self.status())
        self.assertFalse(p.accept())
        self.select((sk.Name, "Edge1"))  # an edge of the sketch counts as the sketch
        self.spin("thickness", 3)
        self.tick("reverse")
        self.tick("extendEnds", False)
        self.assertAlmostEqual(p.feature.Shape.Volume - 4672.0, 300.0, delta=TOL)
        self.tick("extendEnds", True)
        self.spin("draft", 5)
        self.assertAlmostEqual(p.feature.Shape.Volume - 4672.0, 687.488664, delta=TOL)
        p.reject()
        pump(5)
        sk2 = self.sketch_z12(rbody)
        self.command("PartDesign_Rib")
        self.select((sk2.Name,))
        combo = self.widget(QtWidgets.QComboBox, "direction")
        combo.setCurrentIndex(combo.findText("Normal"))
        self.spin("thickness", 3)
        self.tick("reverse")
        self.assertAlmostEqual(self.panel().feature.Shape.Volume - 4672.0, 1200.0, delta=TOL)
        self.assertTrue(self.panel().accept())

    def test_rib_refusals_and_gate(self):
        rbody, sk = self.rib_case()
        self.select((sk.Name,))
        self.command("PartDesign_Rib")
        self.tick("reverse")
        self.spin("thickness", 0)
        self.assertIn("thickness must be positive", self.status())
        self.assertFalse(self.panel().accept())
        self.spin("thickness", 3)
        self.spin("draft", 45)
        self.assertIn("draft angle", self.status())
        self.assertFalse(self.panel().accept())
        self.spin("draft", 0)
        self.assertEqual(self.status(), "")
        self.select(("Pocket", "Face1"))  # not a sketch
        self.assertEqual(self.text("profile"), sk.Label)
        self.assertIs(self.panel().feature.Profile, sk)

    # ---- indent
    def indent_case(self):
        target, tool = self.two_boxes()
        self.activate(target)
        return target, tool

    def test_indent_with_the_tool_picked_as_a_face_of_its_feature(self):
        target, tool = self.indent_case()
        self.command("PartDesign_Indent")
        p = self.panel()
        self.assertIn("select a tool body", self.status())
        self.assertFalse(p.accept())
        self.select(("ToolBodyBox", "Face3"))  # a face of the tool body's feature: the panel climbs to the body
        self.assertEqual(self.text("tool"), tool.Label)
        self.spin("clearance", 0.5)
        self.assertTrue(p.accept())
        pump(5)
        ind = target.Tip
        self.assertAlmostEqual(8000.0 - target.Shape.Volume, 665.5, delta=TOL)
        self.assertTrue(ind.Tool.isDerivedFrom("PartDesign::SubShapeBinder"))
        self.assertEqual(MB._body_of(ind.Tool), target)
        self.assertFalse(tool.ViewObject.Visibility)
        self.assertFalse(ind.Tool.ViewObject.Visibility)
        self.assertEqual(self.doc.UndoNames[0], "Indent")
        self.assertIsInstance(ind.ViewObject.Proxy, PF.ViewProviderIndent)

    def test_indent_arc_and_wrap_with_the_tool_picked_in_the_tree(self):
        target, tool = self.indent_case()
        self.select((tool.Name,))
        self.command("PartDesign_Indent")
        self.assertEqual(self.text("tool"), tool.Label)
        self.spin("clearance", 1)
        combo = self.widget(QtWidgets.QComboBox, "join")
        combo.setCurrentIndex(combo.findText("Arc"))
        self.assertAlmostEqual(8000.0 - self.panel().feature.Shape.Volume, 849.218285, delta=TOL)
        combo.setCurrentIndex(combo.findText("Intersection"))
        self.spin("clearance", 0.5)
        self.spin("thickness", 1)
        self.assertAlmostEqual(self.panel().feature.Shape.Volume, 7767.5, delta=TOL)
        self.assertTrue(self.panel().accept())

    def test_indent_refusals_gate_and_cancel(self):
        target, tool = self.indent_case()
        before = self.state()
        self.command("PartDesign_Indent")
        self.select((tool.Name,))
        self.spin("clearance", -1)
        self.assertIn("must not be negative", self.status())
        self.assertFalse(self.panel().accept())
        self.spin("clearance", 0)
        self.select(("TargetBox", "Face1"))  # a feature of the target body
        self.assertEqual(self.text("tool"), tool.Label)
        tool.Placement = FreeCAD.Placement(V(100, 0, 0), FreeCAD.Rotation())
        self.doc.recompute()
        self.panel().refresh()
        self.assertIn("the tool does not touch the target", self.status())
        self.assertFalse(self.panel().accept())
        self.panel().reject()
        pump(5)
        tool.Placement = FreeCAD.Placement(V(15, 5, 5), FreeCAD.Rotation())
        self.doc.recompute()
        after = self.state()
        self.assertEqual(after[0], before[0])
        self.assertEqual(after[1], before[1])

    def test_indent_edit_changes_the_tool_and_leaves_no_orphan_binder(self):
        target, tool = self.indent_case()
        third, _ = self.box("Third", (6, 6, 6), at=(17, 7, 5))
        ind = PF.makeIndent(target, tool, clearance=0.5)
        pump()
        ind.ViewObject.doubleClicked()
        pump()
        p = self.panel()
        self.assertIs(p.feature, ind)
        self.assertEqual(self.text("tool"), tool.Label)
        self.select((third.Name,))
        self.assertEqual(self.text("tool"), third.Label)
        self.assertAlmostEqual(8000.0 - ind.Shape.Volume, 269.5, delta=TOL)
        self.assertTrue(p.accept())
        pump(5)
        binders = [o for o in target.Group if o.isDerivedFrom("PartDesign::SubShapeBinder")]
        self.assertEqual(len(binders), 1)
        self.assertEqual(binders[0].Support[0][0], third)
        self.assertIs(ind.Tool, binders[0])
        self.assertEqual(self.doc.UndoNames[0], "Edit indent")
        self.assertIsNone(self.gdoc.getInEdit())

    # ---- document and persistence
    def test_closing_the_document_closes_the_panel(self):
        body, pad = self.cylinder()
        self.activate(body)
        self.select((pad.Name, self.face_at(pad, 5)))
        self.command("PartDesign_Dome")
        self.assertIsNotNone(G.active_panel)
        FreeCAD.closeDocument(self.doc.Name)
        pump(5)
        self.assertIsNone(G.active_panel)
        self.assertFalse(FreeCADGui.Control.activeDialog())

    def test_save_and_reopen_restores_the_view_providers(self):
        dbody, pad, dome = self.dome_body()
        rbody = self.pocketed()
        rib = PF.makeRib(rbody, self.sketch_y12(rbody), 3, reverse=True)
        target, tool = self.two_boxes()
        ind = PF.makeIndent(target, tool, clearance=0.5)
        volumes = {o.Name: o.Shape.Volume for o in (dome, rib, ind)}
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "features.FCStd")
            self.doc.saveAs(path)
            FreeCAD.closeDocument(self.doc.Name)
            doc = FreeCAD.openDocument(path)
            self.doc = doc
            self.gdoc = FreeCADGui.getDocument(doc.Name)
            FreeCADGui.ActiveDocument = self.gdoc
            pump()
            for name, cls in (("Dome", PF.ViewProviderDome), ("Rib", PF.ViewProviderRib), ("Indent", PF.ViewProviderIndent)):
                fp = doc.getObject(name)
                self.assertIsInstance(fp.ViewObject.Proxy, cls, name)
                self.assertTrue(os.path.isfile(fp.ViewObject.Proxy.getIcon()), name)
            doc.recompute()
            for o in doc.Objects:
                self.assertNotIn("Invalid", o.State, o.Name)
            for name, vol in volumes.items():
                self.assertAlmostEqual(doc.getObject(name).Shape.Volume, vol, delta=1e-12 * vol)
            doc.getObject("Rib").ViewObject.doubleClicked()
            pump()
            self.assertIsInstance(self.panel(), G.RibPanel)
            self.panel().reject()
            pump(5)
            self.assertIsNone(self.gdoc.getInEdit())

    # ---- repair R1
    def flip_linkers(self, body, dome, cap=False):
        other, _ = self.box("Elsewhere")
        face = [i for i, f in enumerate(dome.Shape.Faces, 1) if (type(f.Surface).__name__ == "Sphere") == cap][-1]
        binder = other.newObject("PartDesign::SubShapeBinder", "FarBinder")
        binder.Support = [(dome, "Face%d" % face)]
        link = self.doc.addObject("App::Link", "DomeLink")
        link.LinkedObject = dome
        offset = self.doc.addObject("Part::Offset", "DomeOffset")
        offset.Source = dome
        self.doc.recompute()
        return binder, link, offset

    def test_flip_repoints_binders_links_and_offsets_to_the_new_dome(self):
        body, pad, dome = self.dome_body()
        binder, link, offset = self.flip_linkers(body, dome)
        self.assertIs(binder.Support[0][0], dome)
        self.gdoc.setEdit(dome)
        pump()
        self.tick("reverse")
        p = self.panel()
        self.assertEqual(self.status(), "")
        new = p.feature
        self.assertEqual(new.TypeId, "PartDesign::FeatureSubtractivePython")
        self.assertEqual(binder.Support[0][0], new)
        self.assertTrue(binder.Support[0][1][0].startswith("Face"))
        self.assertEqual(link.LinkedObject, new)
        self.assertEqual(offset.Source, new)
        self.assertTrue(p.accept())
        pump(5)
        self.assertEqual(link.LinkedObject, new)

    def test_flip_with_a_reference_on_the_cap_is_refused_and_changes_nothing(self):
        body, pad, dome = self.dome_body()
        binder, link, offset = self.flip_linkers(body, dome, cap=True)
        self.gdoc.setEdit(dome)
        pump()
        self.tick("reverse")
        p = self.panel()
        self.assertTrue(self.status().startswith("cannot flip: "), self.status())
        self.assertFalse(self.widget(QtWidgets.QCheckBox, "reverse").isChecked())
        self.assertEqual(p.feature.TypeId, "PartDesign::FeatureAdditivePython")
        self.assertEqual(binder.Support[0][0], p.feature)
        self.assertEqual(link.LinkedObject, p.feature)
        self.assertEqual(offset.Source, p.feature)

    def test_flip_keeps_the_group_order(self):
        body, pad, dome = self.dome_body()
        later = body.newObject("PartDesign::AdditiveBox", "Later")
        later.Length, later.Width, later.Height = 2, 2, 2
        later.Placement = FreeCAD.Placement(V(30, 30, 0), FreeCAD.Rotation())
        body.Tip = dome
        sk = body.newObject("Sketcher::SketchObject", "Between")
        body.Tip = later
        self.doc.recompute()
        order = [o.Label for o in body.Group]
        self.assertEqual(order.index("Between"), order.index("Dome") + 1)
        self.gdoc.setEdit(dome)
        pump()
        self.tick("reverse")
        self.assertTrue(self.panel().accept())
        pump(5)
        self.assertEqual([o.Label for o in body.Group], order)
        self.assertEqual(body.Tip, later)

    def test_the_gate_is_active_while_a_panel_is_open(self):
        body, pad, dome = self.dome_body()
        self.gdoc.setEdit(dome)
        pump()
        self.select((dome.Name, "Face1"))
        self.assertEqual(FreeCADGui.Selection.getSelectionEx(), [])
        self.select((pad.Name, "Face2"))  # admitted: taken as the pick, then cleared
        self.assertEqual(self.text("face"), "BodyPad:Face2")

    def test_a_new_tool_binder_sits_before_the_indent(self):
        target, tool = self.indent_case()
        third, _ = self.box("Third", (6, 6, 6), at=(17, 7, 5))
        ind = PF.makeIndent(target, tool, clearance=0.5)
        ind.ViewObject.doubleClicked()
        pump()
        self.select((third.Name,))
        self.assertTrue(self.panel().accept())
        pump(5)
        group = list(target.Group)
        self.assertLess(group.index(ind.Tool), group.index(ind))
        self.assertEqual(target.Tip, ind)

    def test_ok_is_refused_when_the_feature_or_the_tool_body_is_gone(self):
        body, pad, dome = self.dome_body()
        self.gdoc.setEdit(dome)
        pump()
        self.doc.removeObject(dome.Name)
        self.assertFalse(self.panel().accept())
        self.assertIn("no longer exists", self.status())
        self.panel().reject()
        pump(5)
        target, tool = self.indent_case()
        ind = PF.makeIndent(target, tool, clearance=0.5)
        ind.ViewObject.doubleClicked()
        pump()
        self.doc.removeObject(tool.Name)
        self.assertFalse(self.panel().accept())
        self.assertIn("no longer exists", self.status())

    # ---- repair R2: a refused flip is decided first and changes nothing
    def refused_flip(self, dome, body):
        before = ([o.Name for o in body.Group], list(self.doc.UndoNames), len(self.doc.Objects))
        self.gdoc.setEdit(dome)
        pump()
        self.tick("reverse")
        p = self.panel()
        self.assertTrue(self.status().startswith("cannot flip: "), self.status())
        self.assertIs(p.feature, dome)
        self.assertEqual(dome.TypeId, "PartDesign::FeatureAdditivePython")
        self.assertFalse(self.widget(QtWidgets.QCheckBox, "reverse").isChecked())
        self.assertEqual(([o.Name for o in body.Group], list(self.doc.UndoNames), len(self.doc.Objects)), before)
        return p

    def test_flip_refused_for_an_expression_on_the_dome_volume(self):
        body, pad, dome = self.dome_body()
        bx = self.doc.addObject("Part::Box", "Bx")
        bx.setExpression("Length", "Dome.Shape.Volume / 100")
        self.doc.recompute()
        value = bx.Length.Value
        p = self.refused_flip(dome, body)
        self.assertIn("cannot flip: Bx", self.status())
        self.doc.recompute()
        self.assertNotIn("Invalid", bx.State)
        self.assertAlmostEqual(bx.Length.Value, value, delta=1e-9)
        self.assertTrue(p.accept())
        pump(5)
        self.assertAlmostEqual(bx.Length.Value, value, delta=1e-9)
        self.assertEqual(dome.TypeId, "PartDesign::FeatureAdditivePython")

    def test_flip_refused_for_an_expression_on_the_dome_label(self):
        body, pad, dome = self.dome_body()
        bz = self.doc.addObject("Part::Box", "Bz")
        bz.setExpression("Height", "<<Dome>>.Height + 1 mm")
        self.doc.recompute()
        value = bz.Height.Value
        p = self.refused_flip(dome, body)
        self.assertIn("cannot flip: Bz", self.status())
        self.doc.recompute()
        self.assertNotIn("Invalid", bz.State)
        self.assertAlmostEqual(bz.Height.Value, value, delta=1e-9)
        self.assertTrue(p.accept())
        pump(5)
        self.assertAlmostEqual(bz.Height.Value, 4.0, delta=1e-9)

    def test_binder_refusal_leaves_a_bound_expression_fresh(self):
        body, pad, dome = self.dome_body()
        binder, link, offset = self.flip_linkers(body, dome, cap=True)
        bx = self.doc.addObject("Part::Box", "Bx")
        bx.setExpression("Length", "BodyPad.Shape.Volume / 100")
        self.doc.recompute()
        value = bx.Length.Value
        p = self.refused_flip(dome, body)
        self.assertEqual(binder.Support[0][0], dome)
        self.assertEqual(link.LinkedObject, dome)
        self.doc.recompute()
        self.assertNotIn("Invalid", bx.State)
        self.assertAlmostEqual(bx.Length.Value, value, delta=1e-9)
        self.assertTrue(p.accept())

    # ---- R0 of slice 4a: expressions on the dome survive a flip
    def sheet_dome(self):
        body, pad = self.cylinder(length=5.0)
        self.activate(body)
        sheet = self.doc.addObject("Spreadsheet::Sheet", "Sheet")
        sheet.set("A1", "=3 mm")
        sheet.setAlias("A1", "hh")
        self.doc.recompute()
        dome = PF.makeDome(body, (pad, self.face_at(pad, 5.0)), 3.0, False)
        dome.setExpression("Height", "Sheet.hh")
        self.doc.recompute()
        pump()
        return body, pad, dome, sheet

    def set_cell(self, sheet, value):
        sheet.set("A1", "=%g mm" % value)
        self.doc.recompute()

    def flip_via_panel(self, dome, on=True):
        self.gdoc.setEdit(dome)
        pump()
        self.tick("reverse", on)
        return self.panel()

    def test_flip_keeps_a_height_expression_alive(self):
        body, pad, dome, sheet = self.sheet_dome()
        p = self.flip_via_panel(dome)
        self.assertEqual(self.status(), "")
        new = p.feature
        self.assertEqual(new.TypeId, "PartDesign::FeatureSubtractivePython")
        self.assertEqual([(str(a), str(b)) for a, b in new.ExpressionEngine], [("Height", "Sheet.hh")])
        self.assertTrue(p.accept())
        pump(5)
        new = self.doc.getObject(new.Name)
        self.set_cell(sheet, 1.0)
        self.assertAlmostEqual(new.Height.Value, 1.0, delta=1e-9)
        self.assertAlmostEqual(new.Shape.Volume, 1570.796327 - cap_volume(10.0, 1.0), delta=TOL)
        self.assertNotIn("Invalid", new.State)

    def test_flip_then_undo_keeps_the_expression_on_the_dome(self):
        body, pad, dome, sheet = self.sheet_dome()
        p = self.flip_via_panel(dome)
        self.assertTrue(p.accept())
        pump(5)
        self.doc.undo()
        old = self.doc.getObject("Dome")
        self.assertEqual(old.TypeId, "PartDesign::FeatureAdditivePython")
        self.assertEqual([(str(a), str(b)) for a, b in old.ExpressionEngine], [("Height", "Sheet.hh")])
        self.set_cell(sheet, 2.0)
        self.assertAlmostEqual(old.Height.Value, 2.0, delta=1e-9)

    def test_two_flips_keep_the_expression(self):
        body, pad, dome, sheet = self.sheet_dome()
        p = self.flip_via_panel(dome)
        self.assertTrue(p.accept())
        pump(5)
        again = self.doc.getObject(p.feature.Name)
        p2 = self.flip_via_panel(again, False)
        self.assertEqual(self.status(), "")
        self.assertTrue(p2.accept())
        pump(5)
        last = self.doc.getObject(p2.feature.Name)
        self.assertEqual(last.TypeId, "PartDesign::FeatureAdditivePython")
        self.assertEqual([(str(a), str(b)) for a, b in last.ExpressionEngine], [("Height", "Sheet.hh")])
        self.set_cell(sheet, 2.0)
        self.assertAlmostEqual(last.Height.Value, 2.0, delta=1e-9)
        self.assertNotIn("Invalid", last.State)

    def test_flip_then_cancel_keeps_the_expression_on_the_original(self):
        body, pad, dome, sheet = self.sheet_dome()
        p = self.flip_via_panel(dome)
        p.reject()
        pump(5)
        old = self.doc.getObject("Dome")
        self.assertIsNotNone(old)
        self.assertEqual(old.TypeId, "PartDesign::FeatureAdditivePython")
        self.assertEqual([(str(a), str(b)) for a, b in old.ExpressionEngine], [("Height", "Sheet.hh")])
        self.set_cell(sheet, 2.0)
        self.assertAlmostEqual(old.Height.Value, 2.0, delta=1e-9)

    def test_flip_refused_for_an_expression_on_reverse(self):
        body, pad = self.cylinder(length=5.0)
        self.activate(body)
        sheet = self.doc.addObject("Spreadsheet::Sheet", "Sheet")
        sheet.set("A1", "=0")
        sheet.setAlias("A1", "rev")
        self.doc.recompute()
        dome = PF.makeDome(body, (pad, self.face_at(pad, 5.0)), 3.0, False)
        dome.setExpression("Reverse", "Sheet.rev")
        self.doc.recompute()
        self.assertNotIn("Invalid", dome.State)
        p = self.refused_flip(dome, body)
        self.assertIn("Reverse", self.status())
        self.assertTrue(p.accept())
        pump(5)
        self.assertEqual(dome.TypeId, "PartDesign::FeatureAdditivePython")
        self.assertNotIn("Invalid", dome.State)

    def test_twist_sweep_view_provider_is_attached_and_survives_reopen(self):
        import Part
        from PartDesignTests.TestTwistSweep import square
        body, box = self.box("Slab", (60, 60, 10))
        p0 = FreeCAD.Vector(30, 30, 10)
        prof = body.newObject("Sketcher::SketchObject", "Profile")
        prof.Placement = FreeCAD.Placement(p0, FreeCAD.Rotation())
        for g in square(5, 20, 0):
            prof.addGeometry(g)
        sp = body.newObject("Sketcher::SketchObject", "Spine")
        sp.Placement = FreeCAD.Placement(p0, FreeCAD.Rotation(FreeCAD.Vector(1, 0, 0), FreeCAD.Vector(0, 0, 1)))
        sp.addGeometry(Part.LineSegment(FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(50, 0, 0)))
        self.doc.recompute()
        fp = PF.makeTwistSweep(body, prof, sp, 90.0, 1.0)
        pump()
        self.assertIsInstance(fp.ViewObject.Proxy, PF.ViewProviderTwistSweep)
        self.assertFalse(FreeCADGui.getIcon(":/icons/PartDesign_AdditivePipe.svg").isNull())
        path = os.path.join(tempfile.mkdtemp(), "twist.FCStd")
        name = fp.Name
        self.doc.saveAs(path)
        FreeCAD.closeDocument(self.doc.Name)
        self.doc = FreeCAD.openDocument(path)
        pump()
        again = self.doc.getObject(name)
        self.assertIsInstance(again.Proxy, PF.TwistSweep)
        self.assertIsNotNone(again.ViewObject.Proxy)
