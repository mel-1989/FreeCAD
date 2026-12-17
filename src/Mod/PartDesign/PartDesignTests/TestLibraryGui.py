# SPDX-License-Identifier: LGPL-2.1-or-later
"""GUI tests of the library commands and the insert panel (cad-fork G15 slice 6b).

Run from TestPartDesignGui. Truth is by construction (slice 6a's closed forms: a through hole is pi r^2 h taken
out of the target) or a direct ``insertLibrary`` on the same inputs, never the panel's own output.
"""

import math
import os
import shutil
import tempfile

import FreeCAD
import FreeCADGui
import Part
from PySide import QtWidgets

import PartDesignLibrary as PL
import PartDesignLibraryGui as LG
from PartDesignTests.TestLibraryFeature import Builders, face_of, vertex_at

V = FreeCAD.Vector
NAMES = ("PartDesign_SaveLibrary", "PartDesign_InsertLibrary")
TEXTS = {NAMES[0]: "Save as library feature...", NAMES[1]: "Insert library feature..."}
TOL = 1e-6


def pump(n=3):
    for _ in range(n):
        QtWidgets.QApplication.processEvents()


class TestLibraryGui(Builders, __import__("unittest").TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="librarygui-")
        self.doc = FreeCAD.newDocument("LibGui")
        self.gdoc = FreeCADGui.getDocument(self.doc.Name)
        FreeCADGui.ActiveDocument = self.gdoc
        self.reports = []
        self.saved = (LG.choose_open_path, LG.choose_save_path, LG.report)
        LG.report = self.reports.append
        pump()

    def tearDown(self):
        LG.choose_open_path, LG.choose_save_path, LG.report = self.saved
        if LG.active_panel is not None:
            LG.active_panel.reject()
        if FreeCADGui.Control.activeDialog():
            FreeCADGui.Control.closeDialog()
        pump()
        FreeCADGui.Selection.clearSelection()
        for name in list(FreeCAD.listDocuments()):
            FreeCAD.closeDocument(name)
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ---- helpers
    def lib(self, name):
        return os.path.join(self.tmp, name + ".FCStd")

    def source(self, make, name, dims=(60, 40, 10)):
        body, box = self.body(self.doc, "Src" + name, dims, box="SrcBox" + name)
        group = make(self.doc, body, (box, face_of(box, (0, 0, 1))), name)
        path = self.lib(name)
        PL.exportLibrary(group, path)
        return path, body, group

    def hole_lib(self, name="hole", **kw):
        return self.source(lambda d, b, f, t: self.hole(d, b, f, t, **kw), name)[0]

    def target(self, name="Tgt", dims=(80, 50, 15)):
        body, box = self.body(self.doc, name, dims, box="TBox" + name)
        self.activate(body)
        return body, box

    def activate(self, body):
        self.gdoc.ActiveView.setActiveObject("pdbody", body)
        pump()

    def select(self, *items):
        FreeCADGui.Selection.clearSelection()
        for item in items:
            FreeCADGui.Selection.addSelection(self.doc.Name, *item)
        pump(5)

    def active(self, name):
        return FreeCADGui.Command.get(name).isActive()

    def open_panel(self, path, select=()):
        LG.choose_open_path = lambda: path
        self.select(*select)
        FreeCADGui.runCommand(NAMES[1])
        pump()
        return self.panel()

    def panel(self):
        self.assertIsNotNone(LG.active_panel, "no panel is open")
        return LG.active_panel

    def widget(self, cls, name):
        w = self.panel().form.findChild(cls, name)
        self.assertIsNotNone(w, name)
        return w

    def status(self):
        return self.widget(QtWidgets.QLabel, "status").text()

    def roles(self):
        w = self.widget(QtWidgets.QListWidget, "roles")
        return [w.item(i).text() for i in range(w.count())]

    def face(self, box, normal=(0, 0, 1)):
        return (box.Name, face_of(box, normal))

    def groups(self, body):
        return len([o for o in self.doc.Objects if o.Name.startswith("LibraryInsert")]), len(self.doc.Objects)

    def state(self, body):
        return (
            sorted(o.Name for o in self.doc.Objects),
            body.Tip.Name,
            {o.Name: o.ViewObject.Visibility for o in self.doc.Objects if getattr(o, "ViewObject", None) and hasattr(o.ViewObject, "Visibility")},
            list(self.doc.UndoNames),
            self.gdoc.Modified,
        )

    def direct_volume(self, path, normal=(0, 0, 1), dims=(80, 50, 15), **kw):
        twin = FreeCAD.newDocument("Twin")
        try:
            body, box = self.body(twin, "TwinBody", dims, box="TwinBox")
            PL.insertLibrary(body, path, picks={"face1": (box, face_of(box, normal))}, **kw)
            return body.Shape.Volume
        finally:
            FreeCAD.closeDocument(twin.Name)
            FreeCAD.setActiveDocument(self.doc.Name)

    def ok(self):
        self.assertTrue(self.panel().accept())
        pump(5)
        self.assertIsNone(LG.active_panel)

    # ---- commands
    def test_commands_have_texts_icons_and_no_shortcut(self):
        for name in NAMES:
            info = FreeCADGui.Command.get(name).getInfo()
            self.assertEqual(info["menuText"], TEXTS[name])
            self.assertTrue(info["toolTip"] and info["statusTip"], name)
            self.assertFalse(info.get("shortcut"), name)
            self.assertFalse(FreeCADGui.getIcon(info["pixmap"]).isNull(), name)
            self.assertTrue(os.path.exists(os.path.join(FreeCAD.getHomePath(), "Mod", "PartDesign", "MultibodyIcons", name + ".svg")), name)

    def test_commands_sit_after_the_boundary_commands(self):
        FreeCADGui.activateWorkbench("PartDesignWorkbench")
        pump()
        mw = FreeCADGui.getMainWindow()
        names = ["Boundary", "Boundary cut", TEXTS[NAMES[0]], TEXTS[NAMES[1]]]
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
        self.assertFalse(self.active(NAMES[0]) or self.active(NAMES[1]))  # an empty document, no body
        src, sbody, group = self.source(lambda d, b, f, t: self.hole(d, b, f, t), "act")
        tgt, _box = self.target()
        self.assertFalse(self.active(NAMES[0]))  # nothing selected
        self.assertTrue(self.active(NAMES[1]))  # a body is active
        self.select((group[1].Name,))  # a solid feature of the source body: both work, the target is its body
        self.assertTrue(self.active(NAMES[0]) and self.active(NAMES[1]))
        self.select((group[0].Name,))  # a sketch alone is no solid feature
        self.assertFalse(self.active(NAMES[0]))
        LG.choose_open_path = lambda: src
        self.select((group[1].Name,))
        FreeCADGui.runCommand(NAMES[1])
        pump()
        self.assertIs(self.panel().body, sbody)
        for name in NAMES:
            self.assertFalse(self.active(name), name)  # a task dialog is open

    # ---- save
    def test_save_selected_features_equals_the_full_export(self):
        body, box = self.body(self.doc, "SrcS", (60, 40, 10), box="SrcBoxS")
        sk, pk, fl = self.hole(self.doc, body, (box, face_of(box, (0, 0, 1))), "S", fillet=True)
        full = PL.exportLibrary([sk, pk, fl], self.lib("full"))
        def snapshot():
            return [(o.Name, o.Label, [x for x in o.State if x != "Expanded"]) for o in self.doc.Objects if o.Name.startswith("Src") or o.Name in ("SkS", "PkS", "FlS")]

        before = (snapshot(), list(self.doc.UndoNames))
        for selection, name in (([pk, fl], "solids"), ([sk, pk, fl], "all")):
            path = self.lib(name)
            LG.choose_save_path = lambda path=path[: -len(".FCStd")]: path  # no suffix: the command adds it
            self.select(*[(o.Name,) for o in selection])
            modified = self.gdoc.Modified
            picked = [x.ObjectName for x in FreeCADGui.Selection.getSelectionEx()]
            FreeCADGui.runCommand(NAMES[0])
            pump()
            self.assertEqual((self.gdoc.Modified, [x.ObjectName for x in FreeCADGui.Selection.getSelectionEx()]), (modified, picked))
            self.assertEqual(PL.readLibrary(path), full)
            target, tbox = self.target("T" + name)
            PL.insertLibrary(target, path, picks={"face1": (tbox, face_of(tbox, (0, 0, 1)))})
            self.assertEqual(len(target.Shape.Solids), 1)
        self.assertEqual(self.reports, [])
        self.assertEqual((snapshot(), before[1]), before)

    def test_save_refusals_are_reported_and_leave_the_file_alone(self):
        body, box = self.body(self.doc, "SrcR", (60, 40, 10), box="SrcBoxR")
        sk, pk = self.hole(self.doc, body, (box, face_of(box, (0, 0, 1))), "R")
        path = self.lib("keep")
        PL.exportLibrary([sk, pk], path)
        with open(path, "rb") as f:
            kept = f.read()
        modified = self.gdoc.Modified
        # the open model's own path
        model = self.lib("model")
        self.doc.saveAs(model)
        self.gdoc.Modified = False
        LG.choose_save_path = lambda: model
        with open(model, "rb") as f:
            model_bytes = f.read()
        self.select((pk.Name,))
        FreeCADGui.runCommand(NAMES[0])
        pump()
        self.assertEqual(len(self.reports), 1)
        self.assertIn("the library file is open", self.reports[0])
        with open(model, "rb") as f:
            self.assertEqual(f.read(), model_bytes)
        # a feature outside the chain
        two = self.hole(self.doc, body, (box, face_of(box, (0, 0, 1))), "R2", centre=(30, 30))
        three = self.hole(self.doc, body, (box, face_of(box, (0, 0, 1))), "R3", centre=(45, 15))
        LG.choose_save_path = lambda: path
        self.gdoc.Modified = False
        self.select((pk.Name,), (three[1].Name,))
        FreeCADGui.runCommand(NAMES[0])
        pump()
        self.assertIn("consecutive", self.reports[-1])
        with open(path, "rb") as f:
            self.assertEqual(f.read(), kept)
        self.assertFalse(self.gdoc.Modified)
        self.assertIsNotNone(two)
        self.assertIsNotNone(modified)

    def test_cancelling_the_file_dialogs_does_nothing(self):
        path, _body, group = self.source(lambda d, b, f, t: self.hole(d, b, f, t), "cancel")
        tgt, _box = self.target()
        LG.choose_save_path = lambda: ""
        LG.choose_open_path = lambda: ""
        self.select((group[1].Name,))
        FreeCADGui.runCommand(NAMES[0])
        FreeCADGui.runCommand(NAMES[1])
        pump()
        self.assertIsNone(LG.active_panel)
        self.assertEqual(self.reports, [])

    # ---- insert
    def test_l1b_insert_through_the_panel(self):
        path = self.hole_lib()
        target, box = self.target()
        n0, tip0 = len(self.doc.Objects), target.Tip
        want = self.direct_volume(path)
        panel = self.open_panel(path)
        self.assertEqual(self.roles(), ["face1: pick a face"])
        self.assertIn("pick a planar face for face1", self.status())
        self.assertEqual(len(self.doc.Objects), n0)
        self.select(self.face(box))
        self.assertEqual(self.roles(), ["face1: %s.%s" % (box.Label, face_of(box, (0, 0, 1)))])
        self.assertEqual(self.widget(QtWidgets.QComboBox, "pickFor").currentText(), "Position")
        self.assertIn("Preview is on", self.status())
        self.assertEqual(len(panel.inserted), 2)
        self.ok()
        self.assertAlmostEqual(target.Shape.Volume, 60000 - 375 * math.pi, delta=TOL)
        self.assertAlmostEqual(target.Shape.Volume, want, delta=1e-9 * want)
        self.assertEqual(self.doc.UndoNames[0], "Insert library feature")
        self.assertEqual(target.Tip.Name, "Pkhole001")
        self.assertTrue(target.Tip.ViewObject.Visibility)
        self.assertFalse(tip0.ViewObject.Visibility)
        self.assertFalse(self.doc.getObject("Skhole001").ViewObject.Visibility)
        self.assertIsNotNone(self.doc.getObject("LibraryInsert"))
        self.doc.undo()
        self.assertEqual((len(self.doc.Objects), target.Tip), (n0, tip0))
        self.assertIsNone(self.doc.getObject("LibraryInsert"))

    def test_faces_selected_before_the_command_fill_the_roles(self):
        path = self.hole_lib("pre")
        target, box = self.target()
        panel = self.open_panel(path, select=[self.face(box, (1, 0, 0))])
        self.assertEqual(len(panel.inserted), 2)
        self.ok()
        self.assertAlmostEqual(target.Shape.Volume, 60000 - 2000 * math.pi, delta=TOL)

    def test_l3_parameter_editor(self):
        vs = self.doc.addObject("App::VarSet", "Params")
        vs.addProperty("App::PropertyLength", "R", "Params", "radius")
        vs.addProperty("App::PropertyLength", "D", "Params", "depth")
        vs.R, vs.D = 5, 4
        body, box = self.body(self.doc, "SrcP", (60, 40, 10), box="SrcBoxP")
        group = self.hole(self.doc, body, (box, face_of(box, (0, 0, 1))), "P", centre=(20, 20), depth="Params.D", radius_param="Params.R")
        path = self.lib("params")
        PL.exportLibrary(group, path)
        target, tbox = self.target()
        panel = self.open_panel(path, select=[self.face(tbox)])
        spin = self.widget(QtWidgets.QDoubleSpinBox, "param_Params_R")
        self.assertEqual(spin.value(), 5.0)
        self.assertAlmostEqual(target.Shape.Volume, 60000 - 100 * math.pi, delta=TOL)
        spin.setValue(8)
        pump()
        self.assertEqual(sum(1 for o in self.doc.Objects if o.Name.startswith("LibraryInsert")), 1)
        self.assertAlmostEqual(target.Shape.Volume, 60000 - 256 * math.pi, delta=TOL)
        self.assertEqual(panel._changed_params(), {"Params.R": 8.0})
        self.ok()
        self.assertEqual(self.doc.UndoNames[0], "Insert library feature")

    def test_l6_position_vertex_and_offset(self):
        path = self.hole_lib("pos", centre=(0, 0))
        target, box = self.target()
        panel = self.open_panel(path, select=[self.face(box)])
        vertex = vertex_at(box, (0, 0, 15))
        self.assertEqual(self.widget(QtWidgets.QComboBox, "pickFor").currentText(), "Position")
        self.select((box.Name, vertex))
        self.assertEqual(self.widget(QtWidgets.QLineEdit, "position").text(), "%s.%s" % (box.Label, vertex))
        self.widget(QtWidgets.QDoubleSpinBox, "offsetX").setValue(20)
        self.widget(QtWidgets.QDoubleSpinBox, "offsetY").setValue(20)
        pump()
        self.assertEqual(sum(1 for o in self.doc.Objects if o.Name.startswith("LibraryInsert")), 1)
        self.assertAlmostEqual(target.Shape.Volume, 60000 - 375 * math.pi, delta=TOL)
        self.assertFalse(target.Shape.isInside(V(20, 20, 7), 1e-6, True))  # the hole sits at (20, 20)
        self.assertTrue(target.Shape.isInside(V(0.5, 0.5, 7), 1e-6, True))
        self.assertTrue(target.Shape.isInside(V(40, 40, 7), 1e-6, True))
        self.assertIsNotNone(panel)
        self.click_clear()
        self.assertEqual(self.widget(QtWidgets.QLineEdit, "position").text(), "")
        self.ok()
        self.assertAlmostEqual(target.Shape.Volume, 60000 - 375 * math.pi, delta=TOL)

    def click_clear(self):
        self.widget(QtWidgets.QPushButton, "positionClear").click()
        pump()

    def test_preview_never_stacks_and_turns_off(self):
        path = self.hole_lib("prev", fillet=True)
        target, box = self.target()
        n0, tip0, vol0 = len(self.doc.Objects), target.Tip, target.Shape.Volume
        panel = self.open_panel(path, select=[self.face(box)])
        n1 = len(self.doc.Objects)

        def single():
            self.assertEqual(sum(1 for o in self.doc.Objects if o.Name.startswith("LibraryInsert")), 1)
            self.assertEqual(len(self.doc.Objects), n1)

        single()
        self.widget(QtWidgets.QComboBox, "pickFor").setCurrentText("Face")
        pump()
        self.select(self.face(box, (1, 0, 0)))  # the pick turns the preview off and takes the group out
        preview = self.widget(QtWidgets.QCheckBox, "preview")
        self.assertFalse(preview.isChecked())
        self.assertEqual((len(self.doc.Objects), target.Tip, target.Shape.Volume), (n0, tip0, vol0))
        preview.setChecked(True)
        pump()
        single()
        for _ in range(3):
            self.widget(QtWidgets.QDoubleSpinBox, "offsetX").setValue(3)
            self.widget(QtWidgets.QDoubleSpinBox, "offsetX").setValue(0)
            pump()
            single()
        self.assertAlmostEqual(target.Shape.Volume, self.direct_volume(path, (1, 0, 0)), delta=1e-9 * target.Shape.Volume)
        preview.setChecked(False)
        pump()
        self.assertEqual((len(self.doc.Objects), target.Tip, target.Shape.Volume), (n0, tip0, vol0))
        self.assertTrue(tip0.ViewObject.Visibility)
        self.assertTrue(self.panel().accept())  # OK inserts the group when it is not in
        pump(5)
        self.assertAlmostEqual(target.Shape.Volume, self.direct_volume(path, (1, 0, 0)), delta=1e-9 * target.Shape.Volume)
        self.assertEqual(self.doc.UndoNames[0], "Insert library feature")
        self.assertIsNotNone(panel)

    def test_a_row_click_with_the_group_in_turns_the_preview_off(self):
        path = self.hole_lib("row")
        target, box = self.target()
        n0 = len(self.doc.Objects)
        self.open_panel(path, select=[self.face(box)])
        self.assertGreater(len(self.doc.Objects), n0)
        self.widget(QtWidgets.QListWidget, "roles").setCurrentRow(0)
        self.widget(QtWidgets.QListWidget, "roles").itemClicked.emit(self.widget(QtWidgets.QListWidget, "roles").item(0))
        pump()
        self.assertFalse(self.widget(QtWidgets.QCheckBox, "preview").isChecked())
        self.assertEqual(len(self.doc.Objects), n0)

    # ---- refusals
    def test_ok_with_a_role_unfilled_is_refused(self):
        path = self.hole_lib("unfilled")
        target, _box = self.target()
        n0 = len(self.doc.Objects)
        panel = self.open_panel(path)
        self.assertFalse(panel.accept())
        self.assertIn("pick a planar face for face1", self.status())
        self.assertIsNotNone(LG.active_panel)
        self.assertEqual(len(self.doc.Objects), n0)

    def test_a_boss_that_falls_off_the_face_is_refused_inside_the_panel(self):
        path, _b, _g = self.source(lambda d, b, f, t: self.boss(d, b, f, t), "boss")
        target, box = self.target()
        n0, tip0 = len(self.doc.Objects), target.Tip
        panel = self.open_panel(path, select=[self.face(box, (0, 1, 0))])
        self.assertIn("the profile does not lie on the target face", self.status())
        self.assertFalse(panel.valid)
        self.assertFalse(panel.accept())
        self.assertEqual((len(self.doc.Objects), target.Tip, panel.inserted), (n0, tip0, []))
        self.widget(QtWidgets.QComboBox, "pickFor").setCurrentText("Face")
        pump()
        self.select(self.face(box))  # a good face afterwards
        self.assertIn("Preview is on", self.status())
        self.assertTrue(panel.accept())
        pump(5)
        self.assertAlmostEqual(target.Shape.Volume, 60000 + 1600, delta=TOL)

    def test_the_gate_refuses_what_the_panel_cannot_use(self):
        path = self.hole_lib("gate")
        target, box = self.target()
        other, obox = self.target("Other", (20, 20, 20))
        self.activate(target)
        cyl = target.newObject("PartDesign::AdditiveCylinder", "Cyl")
        cyl.Radius, cyl.Height = 3, 5
        cyl.Placement = FreeCAD.Placement(V(70, 40, 15), FreeCAD.Rotation())
        self.doc.recompute()
        side = [i for i, f in enumerate(cyl.Shape.Faces, 1) if type(f.Surface).__name__ == "Cylinder"][0]
        cyl_name = cyl.Name
        panel = self.open_panel(path)
        self.assertIsNotNone(panel)
        refused = [(cyl_name, "Face%d" % side), (box.Name, "Edge1"), (obox.Name, face_of(obox, (0, 0, 1))), (box.Name, "Vertex1"), (box.Name, "")]
        for item in refused:
            self.select(item)
            self.assertEqual(self.roles(), ["face1: pick a face"], item)
        self.assertEqual(FreeCADGui.Selection.getSelectionEx(), [])
        self.select(self.face(box))
        group_name = [o for o in panel.inserted if o.TypeId == "PartDesign::Pocket"][0].Name
        self.assertEqual(self.widget(QtWidgets.QComboBox, "pickFor").currentText(), "Position")
        before = (panel.pos, len(panel.inserted))
        self.select((box.Name, face_of(box, (0, 0, 1))))  # a face at Position
        self.select((group_name, "Vertex1"))  # a vertex of the inserted group
        self.assertEqual((panel.pos, len(panel.inserted)), before)
        self.widget(QtWidgets.QComboBox, "pickFor").setCurrentText("Face")
        pump()
        self.select((group_name, "Face1"))  # a face of the inserted group
        self.assertEqual(self.roles(), ["face1: %s.%s" % (box.Label, face_of(box, (0, 0, 1)))])

    def test_a_vertex_off_the_face_is_refused_with_its_message(self):
        path = self.hole_lib("off", centre=(0, 0))
        target, box = self.target()
        panel = self.open_panel(path, select=[self.face(box)])
        self.select((box.Name, vertex_at(box, (0, 0, 0))))
        self.assertIn("the position vertex is not on the face", self.status())
        self.assertFalse(panel.accept())
        self.click_clear()
        self.assertNotIn("not on the face", self.status())
        self.assertTrue(panel.accept())
        pump(5)

    def test_an_unreadable_file_and_a_plain_document_open_no_panel(self):
        target, _box = self.target()
        junk = self.lib("junk")
        with open(junk, "wb") as f:
            f.write(b"junk")
        plain = self.lib("plain")
        self.doc.saveAs(plain)
        for path, text in ((junk, "the library file could not be read"), (plain, "the library has no Library manifest")):
            self.open_panel_expect_none(path)
            self.assertIn(text, self.reports[-1])
        self.assertEqual(len(self.reports), 2)

    def open_panel_expect_none(self, path):
        LG.choose_open_path = lambda: path
        FreeCADGui.runCommand(NAMES[1])
        pump()
        self.assertIsNone(LG.active_panel)

    # ---- Cancel, close, undo off
    def test_cancel_restores_everything(self):
        path = self.hole_lib("cancel", fillet=True)
        target, box = self.target()
        before = self.state(target)
        self.open_panel(path, select=[self.face(box)])
        self.widget(QtWidgets.QComboBox, "pickFor").setCurrentText("Face")
        pump()
        self.select(self.face(box, (1, 0, 0)))
        self.widget(QtWidgets.QCheckBox, "preview").setChecked(True)
        self.widget(QtWidgets.QDoubleSpinBox, "offsetY").setValue(2)
        pump()
        self.assertNotEqual(self.state(target), before)
        self.assertTrue(self.panel().reject())
        pump(5)
        self.assertIsNone(LG.active_panel)
        self.assertEqual(self.state(target), before)

    def test_closing_the_document_with_the_panel_open(self):
        path = self.hole_lib("close")
        target, box = self.target()
        self.open_panel(path, select=[self.face(box)])
        FreeCAD.closeDocument(self.doc.Name)
        pump(5)
        self.assertIsNone(LG.active_panel)
        self.doc = FreeCAD.newDocument("LibGui")

    # ---- origin roles, persistence
    def test_a_library_with_no_face_role(self):
        path, _b, _g = self.source(lambda d, b, f, t: self.origin_pad(d, b, t), "origin")
        target, _box = self.target()
        panel = self.open_panel(path)
        self.assertEqual(self.roles(), [])
        for name in ("pickFor", "position", "positionClear"):
            self.assertFalse(self.widget(QtWidgets.QWidget, name).isEnabled(), name)
        self.assertTrue(self.widget(QtWidgets.QDoubleSpinBox, "offsetX").isEnabled())
        self.assertEqual(len(panel.inserted), 2)
        self.ok()
        self.assertAlmostEqual(target.Shape.Volume, 61000, delta=TOL)

    def test_the_inserted_document_survives_save_and_reopen(self):
        path = self.hole_lib("persist", fillet=True)
        target, box = self.target()
        self.open_panel(path, select=[self.face(box)])
        self.ok()
        volume, tname = target.Shape.Volume, target.Name
        saved = self.lib("saved")
        self.doc.saveAs(saved)
        FreeCAD.closeDocument(self.doc.Name)
        doc = FreeCAD.openDocument(saved)
        try:
            doc.recompute()
            self.assertEqual([o for o in doc.Objects if o.State and "Invalid" in o.State], [])
            self.assertAlmostEqual(doc.getObject(tname).Shape.Volume, volume, delta=1e-9 * volume)
            self.assertIsInstance(doc.getObject("LibraryInsert").Proxy, PL.LibraryInsert)
        finally:
            FreeCAD.closeDocument(doc.Name)
        self.doc = FreeCAD.newDocument("LibGui")

    # ---- slice 6b R1
    def test_r1_a_row_click_sets_pick_for_to_face(self):
        path = self.hole_lib("r1a")
        target, box = self.target()
        self.open_panel(path, select=[self.face(box)])
        combo = self.widget(QtWidgets.QComboBox, "pickFor")
        self.assertEqual(combo.currentText(), "Position")
        roles = self.widget(QtWidgets.QListWidget, "roles")
        roles.itemClicked.emit(roles.item(0))
        pump()
        self.assertEqual(combo.currentText(), "Face")
        combo.setCurrentText("Position")
        roles.setCurrentRow(0)
        roles.itemClicked.emit(roles.item(0))
        pump()
        self.assertEqual(combo.currentText(), "Face")

    def test_r1_changing_pick_for_leaves_the_group_alone(self):
        path = self.hole_lib("r1b")
        target, box = self.target()
        panel = self.open_panel(path, select=[self.face(box)])
        names = [o.Name for o in panel.inserted]
        n = len(self.doc.Objects)
        combo = self.widget(QtWidgets.QComboBox, "pickFor")
        for text in ("Face", "Position", "Face"):
            combo.setCurrentText(text)
            pump()
            self.assertEqual(([o.Name for o in panel.inserted], len(self.doc.Objects)), (names, n))
        self.assertTrue(self.widget(QtWidgets.QCheckBox, "preview").isChecked())

    def test_r1_the_gate_reason_names_the_preview_while_the_group_is_in(self):
        path = self.hole_lib("r1c")
        target, box = self.target()
        panel = self.open_panel(path)
        self.assertNotIn("Preview", panel._gate.notAllowedReason)
        self.select(self.face(box))
        self.assertTrue(panel.inserted)
        self.assertIn("turn Preview off", panel._gate.notAllowedReason)
        self.widget(QtWidgets.QCheckBox, "preview").setChecked(False)
        pump()
        self.assertNotIn("Preview", panel._gate.notAllowedReason)

    # ---- slice 6b R2
    def test_r2_a_folder_is_refused_before_anything_is_written(self):
        body, box = self.body(self.doc, "SrcF", (60, 40, 10), box="SrcBoxF")
        sk, pk = self.hole(self.doc, body, (box, face_of(box, (0, 0, 1))), "F")
        folder = self.lib("folder")
        os.mkdir(folder)
        with open(os.path.join(folder, "keep.txt"), "w") as f:
            f.write("x")
        link = self.lib("folderlink")
        os.symlink(folder, link)
        for target in (folder, link):
            with self.assertRaises(ValueError) as cm:
                PL.exportLibrary([sk, pk], target)
            self.assertIn("the library path is a folder", str(cm.exception))
            self.assertTrue(os.path.isdir(target))
        self.assertTrue(os.path.exists(os.path.join(folder, "keep.txt")))
        LG.choose_save_path = lambda: folder
        self.select((pk.Name,))
        FreeCADGui.runCommand(NAMES[0])
        pump()
        self.assertTrue(os.path.exists(os.path.join(folder, "keep.txt")))

    def test_r2_an_added_suffix_asks_before_replacing(self):
        body, box = self.body(self.doc, "SrcO", (60, 40, 10), box="SrcBoxO")
        sk, pk = self.hole(self.doc, body, (box, face_of(box, (0, 0, 1))), "O")
        existing = self.lib("foo")
        with open(existing, "wb") as f:
            f.write(b"old")
        asked = []
        answers = [False, True]
        saved = LG.confirm_overwrite
        LG.confirm_overwrite = lambda p: (asked.append(p), answers.pop(0))[1]
        try:
            LG.choose_save_path = lambda: existing[: -len(".FCStd")]
            self.select((pk.Name,))
            FreeCADGui.runCommand(NAMES[0])
            pump()
            with open(existing, "rb") as f:
                self.assertEqual(f.read(), b"old")
            FreeCADGui.runCommand(NAMES[0])
            pump()
            self.assertEqual(PL.readLibrary(existing)["members"], ["SkO", "PkO"])
            self.assertEqual(asked, [existing, existing])
            LG.choose_save_path = lambda: existing  # the dialog already asked: no second question
            FreeCADGui.runCommand(NAMES[0])
            pump()
            self.assertEqual(len(asked), 2)
        finally:
            LG.confirm_overwrite = saved

    def test_r2_ok_after_undo_inserts_again_as_one_step(self):
        path = self.hole_lib("r2u")
        target, box = self.target()
        n0 = len(self.doc.Objects)
        steps0 = len(self.doc.UndoNames)
        self.open_panel(path, select=[self.face(box)])
        self.assertGreater(len(self.doc.Objects), n0)
        self.doc.undo()
        pump()
        self.assertEqual(len(self.doc.Objects), n0)
        self.ok()
        self.assertAlmostEqual(target.Shape.Volume, 60000 - 375 * math.pi, delta=TOL)
        self.assertEqual(self.doc.UndoNames[0], "Insert library feature")
        self.assertEqual(self.doc.RedoNames, [])
        self.assertIsNotNone(self.doc.getObject("LibraryInsert"))
        self.doc.undo()
        self.assertEqual(len(self.doc.Objects), n0)
        self.assertEqual(len(self.doc.UndoNames), steps0)

    def test_r2_status_says_the_preview_is_on(self):
        path = self.hole_lib("r2s")
        target, box = self.target()
        self.open_panel(path)
        self.assertIn("pick a planar face", self.status())
        self.select(self.face(box))
        self.assertEqual(self.status(), "Preview is on: turn it off to pick on the body")
        self.widget(QtWidgets.QCheckBox, "preview").setChecked(False)
        pump()
        self.assertEqual(self.status(), "")

    def test_r2_parameters_with_one_property_name_are_labelled_in_full(self):
        for name in ("Va", "Vb"):
            vs = self.doc.addObject("App::VarSet", name)
            vs.addProperty("App::PropertyLength", "R", "Base", "radius")
            vs.R = 5
        body, box = self.body(self.doc, "SrcL", (60, 40, 10), box="SrcBoxL")
        sk = body.newObject("Sketcher::SketchObject", "SkL")
        sk.AttachmentSupport = [(box, face_of(box, (0, 0, 1)))]
        sk.MapMode = "FlatFace"
        sk.addGeometry(Part.Circle(V(20, 20, 0), V(0, 0, 1), 5))
        i = sk.addConstraint(__import__("Sketcher").Constraint("Radius", 0, 5))
        sk.renameConstraint(i, "rr")
        sk.setExpression("Constraints.rr", "Va.R + Vb.R - Va.R")
        self.doc.recompute()
        pk = body.newObject("PartDesign::Pocket", "PkL")
        pk.Profile = sk
        pk.Type = 1
        self.doc.recompute()
        path = self.lib("labels")
        PL.exportLibrary([sk, pk], path)
        target, tbox = self.target()
        self.open_panel(path)
        form = self.panel().form
        labels = {w.buddy().objectName(): w.text() for w in form.findChildren(QtWidgets.QLabel) if w.buddy() is not None}
        self.assertEqual(labels["param_Va_R"], "Va.R")
        self.assertEqual(labels["param_Vb_R"], "Vb.R")
