# SPDX-License-Identifier: LGPL-2.1-or-later
"""GUI tests of the multibody commands, Split panel and view providers (cad-fork G15 slice 2).

Run from TestPartDesignGui. Truth is by construction (box and plane volumes) or a direct call of the
slice 1 API on the same inputs, never the panel's own output.
"""

import os
import tempfile
import unittest

import FreeCAD
import FreeCADGui
from PySide import QtWidgets

import PartDesignMultibody as MB
import PartDesignMultibodyGui as G

V = FreeCAD.Vector
REL = 1e-9
COMMANDS = (
    "PartDesign_MultibodySplit",
    "PartDesign_PieceToBody",
    "PartDesign_BodiesFolder",
    "PartDesign_InsertIntoNewPart",
)


def pump(n=3):
    for _ in range(n):
        QtWidgets.QApplication.processEvents()


def near(a, b, rel=REL):
    return abs(a - b) <= rel * max(abs(a), abs(b), 1.0)


class GuiCase(unittest.TestCase):
    def setUp(self):
        self.doc = FreeCAD.newDocument("MultibodyGui")
        self.gdoc = FreeCADGui.getDocument(self.doc.Name)
        FreeCADGui.ActiveDocument = self.gdoc
        self.body = self.make_body("Body")
        pump()

    def tearDown(self):
        if G.active_panel is not None:
            G.active_panel.reject()
        if FreeCADGui.Control.activeDialog():
            FreeCADGui.Control.closeDialog()
        pump()
        FreeCADGui.Selection.clearSelection()
        FreeCAD.closeDocument(self.doc.Name)

    def make_body(self, name, container=None, active=True):
        body = self.doc.addObject("PartDesign::Body", name)
        if container is not None:
            container.addObject(body)
        box = body.newObject("PartDesign::AdditiveBox", name + "Box")
        box.Length, box.Width, box.Height = 40, 20, 10
        box.Placement = FreeCAD.Placement(V(-20, -10, -5), FreeCAD.Rotation())  # centred: the origin planes cut it
        self.doc.recompute()
        if active:
            self.gdoc.ActiveView.setActiveObject("pdbody", body)
        return body

    def plane(self, body, role="YZ_Plane"):
        return [f for f in body.Origin.OriginFeatures if f.Role == role][0]

    def datum(self, body, x):
        d = body.newObject("PartDesign::Plane", ("Dm%g" % -x) if x < 0 else ("D%g" % x))
        d.AttachmentSupport = [(self.plane(body), "")]
        d.MapMode = "FlatFace"
        d.AttachmentOffset = FreeCAD.Placement(V(0, 0, x), FreeCAD.Rotation())
        self.doc.recompute()
        return d

    def command(self, name):
        FreeCADGui.runCommand(name)
        pump()

    def active(self, name):
        return FreeCADGui.Command.get(name).isActive()

    def select(self, *items):
        FreeCADGui.Selection.clearSelection()
        for item in items:
            FreeCADGui.Selection.addSelection(self.doc.Name, *item)
        pump()

    def panel(self):
        self.assertIsNotNone(G.active_panel, "the Split panel is not open")
        return G.active_panel

    def widget(self, cls, name):
        w = self.panel().form.findChild(cls, name)
        self.assertIsNotNone(w, name)
        return w

    def tools(self):
        lst = self.widget(QtWidgets.QListWidget, "toolList")
        return [lst.item(i).text() for i in range(lst.count())]

    def rows(self):
        labels = [
            w for w in self.panel().form.findChildren(QtWidgets.QLabel) if w.objectName().startswith("pieceLabel_")
        ]
        return [w.text() for w in sorted(labels, key=lambda w: w.objectName())]

    def box_check(self, name):
        return self.widget(QtWidgets.QCheckBox, name)

    def status(self):
        return self.widget(QtWidgets.QLabel, "status").text()

    def bodies(self, exclude=()):
        return [o for o in self.doc.Objects if o.isDerivedFrom("PartDesign::Body") and o not in exclude]

    def pieces_global(self, split):
        out = []
        for s in split.Shape.Solids:
            c = s.copy()
            c.transformShape(MB._body_of(split).getGlobalPlacement().toMatrix())
            out.append(c)
        return out

    def global_bbox(self, obj):
        s = obj.Shape.copy()
        s.Placement = FreeCAD.Placement()
        s.transformShape(obj.getGlobalPlacement().toMatrix())
        return s.BoundBox

    def face_of(self, split, i):
        """Name of a face of the i-th solid (0-based) of the split's shape."""
        solid = split.Shape.Solids[i]
        j = [k for k, f in enumerate(split.Shape.Faces) if any(f.isSame(x) for x in solid.Faces)][0]
        return "Face%d" % (j + 1)

    def assertBox(self, a, b, tol):
        for k in ("XMin", "XMax", "YMin", "YMax", "ZMin", "ZMax"):
            self.assertLess(abs(getattr(a, k) - getattr(b, k)), tol, k)


class TestMultibodyGui(GuiCase):
    def test_view_providers_are_attached_and_piece_hidden(self):
        sp = MB.makeSplit(self.body, [self.datum(self.body, -5)])
        nb = MB.pieceToBody(sp, 2)
        pump()
        piece = nb.BaseFeature
        self.assertIsInstance(sp.ViewObject.Proxy, G.ViewProviderSplit)
        self.assertIsInstance(piece.ViewObject.Proxy, G.ViewProviderSplitPiece)
        self.assertFalse(piece.ViewObject.Visibility)
        self.assertNotEqual(sp.ViewObject.DisplayMode, "None")
        self.assertTrue(os.path.isfile(sp.ViewObject.Proxy.getIcon()))
        self.assertEqual(sp.ViewObject.Proxy.claimChildren(), [])

    def test_commands_have_texts_icons_and_no_shortcut(self):
        texts = {
            "PartDesign_MultibodySplit": "Split body",
            "PartDesign_PieceToBody": "Piece to body",
            "PartDesign_BodiesFolder": "Bodies folder",
            "PartDesign_InsertIntoNewPart": "Insert into new part",
        }
        for name in COMMANDS:
            info = FreeCADGui.Command.get(name).getInfo()
            self.assertEqual(info["menuText"], texts[name])
            self.assertTrue(info["toolTip"] and info["statusTip"], name)
            self.assertFalse(info.get("shortcut"), name)
            self.assertFalse(FreeCADGui.getIcon(info["pixmap"]).isNull(), name)

    def test_commands_sit_in_toolbar_and_menu(self):
        FreeCADGui.activateWorkbench("PartDesignWorkbench")
        pump()
        mw = FreeCADGui.getMainWindow()
        names = ["Split body", "Piece to body", "Bodies folder", "Insert into new part"]
        bars = [
            t for t in mw.findChildren(QtWidgets.QToolBar) if all(any(a.text() == n for a in t.actions()) for n in names)
        ]
        self.assertEqual([t.windowTitle() for t in bars], ["Part Design Modeling Features"])
        order = [a.text() for a in bars[0].actions() if a.text() in names + ["Boolean Operation"]]
        self.assertEqual(order, ["Boolean Operation"] + names)
        found = []
        for top in mw.menuBar().actions():
            menu = top.menu()
            if menu is not None and all(any(a.text() == n for a in menu.actions()) for n in names):
                found.append(top.text().replace("&", ""))
        self.assertEqual(found, ["Part Design"])

    def test_command_activity_rules(self):
        self.assertTrue(self.active("PartDesign_MultibodySplit"))
        self.assertFalse(self.active("PartDesign_PieceToBody"))
        self.assertFalse(self.active("PartDesign_BodiesFolder"))
        empty = self.doc.addObject("PartDesign::Body", "Empty")
        self.gdoc.ActiveView.setActiveObject("pdbody", empty)
        pump()
        self.assertFalse(self.active("PartDesign_MultibodySplit"))  # no solid at the tip
        self.gdoc.ActiveView.setActiveObject("pdbody", self.body)
        self.select((self.body.Name,))
        self.assertTrue(self.active("PartDesign_MultibodySplit"))
        self.command("PartDesign_MultibodySplit")
        self.assertIsNotNone(G.active_panel)
        for name in COMMANDS:
            self.assertFalse(self.active(name), name)  # a task dialog is open

    def test_panel_create_with_origin_plane(self):
        n0 = len(self.doc.Objects)
        self.command("PartDesign_MultibodySplit")
        self.assertIn("tool", self.status())
        self.assertFalse(self.panel().accept())  # no tool yet: refused, the panel stays open
        self.assertIsNotNone(G.active_panel)
        self.select((self.plane(self.body).Name,))
        self.assertEqual(self.tools(), [self.plane(self.body).Label])
        self.assertEqual(self.status(), "")
        self.assertEqual(self.rows(), ["Piece 1: 4000.000 mm³", "Piece 2: 4000.000 mm³"])
        self.assertTrue(self.box_check("keep_1").isChecked() and self.box_check("keep_2").isChecked())
        self.assertFalse(self.box_check("newBody_1").isChecked())
        self.assertTrue(self.panel().accept())
        pump(5)
        self.assertIsNone(G.active_panel)
        self.assertFalse(FreeCADGui.Control.activeDialog())
        split = self.doc.getObject("Split")
        self.assertEqual(list(split.Keep), [])
        self.assertEqual(split.PieceCount, 2)
        self.assertTrue(near(self.body.Shape.Volume, 8000.0))
        self.assertEqual(self.doc.UndoNames[0], "Split body")
        self.doc.undo()
        self.assertEqual(len(self.doc.Objects), n0)
        self.assertEqual(self.body.Tip.Name, "BodyBox")

    def test_panel_result_equals_the_direct_api(self):
        d = self.datum(self.body, -10)
        self.select((d.Name,))  # selected before the command: counts as a pick
        self.command("PartDesign_MultibodySplit")
        self.assertEqual(self.tools(), ["Dm10"])
        self.box_check("keep_2").setChecked(False)
        self.box_check("newBody_2").setChecked(True)
        self.assertEqual(list(self.panel().split.Keep), [1])
        self.assertTrue(self.panel().accept())
        pump(5)
        # the same inputs through the slice 1 API in a second document
        ref = FreeCAD.newDocument("MultibodyGuiRef")
        try:
            rb = ref.addObject("PartDesign::Body", "Body")
            box = rb.newObject("PartDesign::AdditiveBox", "BodyBox")
            box.Length, box.Width, box.Height = 40, 20, 10
            box.Placement = FreeCAD.Placement(V(-20, -10, -5), FreeCAD.Rotation())
            ref.recompute()
            rd = rb.newObject("PartDesign::Plane", "Dm10")
            rd.AttachmentSupport = [([f for f in rb.Origin.OriginFeatures if f.Role == "YZ_Plane"][0], "")]
            rd.MapMode = "FlatFace"
            rd.AttachmentOffset = FreeCAD.Placement(V(0, 0, -10), FreeCAD.Rotation())
            ref.recompute()
            rs = MB.makeSplit(rb, [rd], keep=[1])
            rn = MB.pieceToBody(rs, 2)
            split = self.doc.getObject("Split")
            self.assertTrue(near(split.Shape.Volume, rs.Shape.Volume))
            new = self.bodies(exclude=(self.body,))
            self.assertEqual(len(new), 1)
            self.assertTrue(near(new[0].Shape.Volume, rn.Shape.Volume))
            self.assertEqual(new[0].BaseFeature.Index, rn.BaseFeature.Index)
            self.assertEqual(len(self.doc.Objects), len(ref.Objects))
        finally:
            FreeCAD.closeDocument(ref.Name)

    def test_panel_two_planes_three_pieces_and_keep_list(self):
        d = self.datum(self.body, -10)
        d2 = self.datum(self.body, 10)
        self.command("PartDesign_MultibodySplit")
        self.select((d.Name,))
        self.select((d2.Name,))
        self.assertEqual(len(self.rows()), 3)
        self.assertEqual(self.rows()[1], "Piece 2: 4000.000 mm³")
        self.box_check("keep_2").setChecked(False)
        self.assertEqual(list(self.panel().split.Keep), [1, 3])
        self.box_check("keep_2").setChecked(True)
        self.assertEqual(list(self.panel().split.Keep), [])  # all checked: empty, not every index
        self.box_check("keep_2").setChecked(False)
        self.box_check("newBody_2").setChecked(True)
        self.assertTrue(self.panel().accept())
        pump(5)
        self.assertEqual(list(self.doc.getObject("Split").Keep), [1, 3])
        new = self.bodies(exclude=(self.body,))
        self.assertEqual(len(new), 1)
        self.assertEqual(new[0].BaseFeature.Index, 2)
        self.assertTrue(near(new[0].Shape.Volume, 4000.0))
        self.assertTrue(near(self.body.Shape.Volume, 4000.0))
        self.assertEqual(self.doc.UndoNames[0], "Split body")

    def test_gate_refuses_edges_and_foreign_picks(self):
        other = self.make_body("Other", active=False)
        self.gdoc.ActiveView.setActiveObject("pdbody", self.body)
        self.command("PartDesign_MultibodySplit")
        self.select((self.plane(self.body).Name,))
        self.assertEqual(self.tools(), [self.plane(self.body).Label])
        self.select(("BodyBox", "Edge1"))
        self.select(("OtherBox", "Face1"))
        self.select((self.plane(other).Name,))
        self.assertEqual(self.tools(), [self.plane(self.body).Label])

    def test_gate_admits_a_face_of_a_shape_binder(self):
        sb = self.body.newObject("PartDesign::ShapeBinder", "SB")
        sb.Support = [(self.doc.getObject("BodyBox"), "Face1")]
        self.doc.recompute()
        self.command("PartDesign_MultibodySplit")
        self.select(("SB", "Face1"))
        self.assertEqual(len(self.tools()), 1)
        self.assertTrue(self.tools()[0].startswith("SB:Face"))

    def test_last_kept_piece_is_refused(self):
        self.command("PartDesign_MultibodySplit")
        self.select((self.plane(self.body).Name,))
        self.box_check("keep_1").setChecked(False)
        self.box_check("keep_2").setChecked(False)
        self.assertTrue(self.box_check("keep_2").isChecked())
        self.assertIn("one piece", self.status())
        self.assertEqual(list(self.panel().split.Keep), [2])

    def test_a_tool_that_misses_leaves_the_panel_open(self):
        d = self.datum(self.body, 500)
        undo = list(self.doc.UndoNames)
        self.command("PartDesign_MultibodySplit")
        self.select((d.Name,))
        self.assertIn("nothing was split", self.status())
        self.assertFalse(self.panel().accept())
        self.assertIsNotNone(G.active_panel)
        self.assertTrue(FreeCADGui.Control.activeDialog())
        self.panel().reject()
        pump(5)
        self.assertEqual(list(self.doc.UndoNames), undo)

    def test_a_failing_piece_to_body_keeps_the_panel_open(self):
        self.command("PartDesign_MultibodySplit")
        self.select((self.plane(self.body).Name,))
        n0 = len(self.doc.Objects)
        self.box_check("newBody_1").setChecked(True)
        real = MB.pieceToBody

        def boom(*a, **k):
            real(*a, **k)  # leaves objects behind that the abort must remove
            raise RuntimeError("boom")

        MB.pieceToBody = boom
        try:
            self.assertFalse(self.panel().accept())
        finally:
            MB.pieceToBody = real
        pump(5)
        self.assertIsNotNone(G.active_panel)
        self.assertTrue(FreeCADGui.Control.activeDialog())
        self.assertIn("boom", self.status())
        self.assertEqual(len(self.doc.Objects), n0)
        self.assertEqual(len(self.bodies()), 1)
        # the panel still works: remove the failing choice and accept
        self.box_check("newBody_1").setChecked(False)
        self.assertTrue(self.panel().accept())
        pump(5)
        self.assertEqual(len(self.bodies()), 1)
        self.assertIsNotNone(self.doc.getObject("Split"))

    def test_cancel_restores_everything(self):
        names = [o.Name for o in self.doc.Objects]
        tip = self.body.Tip.Name
        undo = list(self.doc.UndoNames)
        vis = {o.Name: o.ViewObject.Visibility for o in self.doc.Objects if hasattr(o.ViewObject, "Visibility")}
        self.gdoc.Modified = False
        self.command("PartDesign_MultibodySplit")
        self.select((self.plane(self.body).Name,))
        self.assertEqual(len(self.rows()), 2)
        self.panel().reject()
        pump(5)
        self.assertEqual([o.Name for o in self.doc.Objects], names)
        self.assertEqual(self.body.Tip.Name, tip)
        self.assertEqual(list(self.doc.UndoNames), undo)
        self.assertFalse(self.gdoc.Modified)
        for name, v in vis.items():
            self.assertEqual(self.doc.getObject(name).ViewObject.Visibility, v, name)
        self.assertFalse(FreeCADGui.Control.activeDialog())

    def test_edit_mode_ok_and_cancel(self):
        d = self.datum(self.body, -5)
        d2 = self.datum(self.body, 10)
        sp = MB.makeSplit(self.body, [d])
        self.gdoc.setEdit(sp.Name, 0)
        pump()
        self.assertEqual(self.tools(), [d.Label])
        self.select((d2.Name,))
        self.box_check("keep_3").setChecked(False)
        self.assertEqual(list(sp.Keep), [1, 2])
        self.assertTrue(self.panel().accept())
        pump(5)
        self.assertEqual(self.doc.UndoNames[0], "Edit split")
        self.assertEqual(list(sp.Keep), [1, 2])
        self.assertEqual(len(sp.Tools), 2)
        self.gdoc.setEdit(sp.Name, 0)
        pump()
        self.select((self.plane(self.body, "XZ_Plane").Name,))
        self.box_check("keep_1").setChecked(False)
        self.panel().reject()
        pump(5)
        self.assertEqual(list(sp.Keep), [1, 2])
        self.assertEqual([o.Name for o, _ in sp.Tools], [d.Name, d2.Name])

    def test_piece_to_body_on_two_pieces_is_one_undo_step(self):
        sp = MB.makeSplit(self.body, [self.datum(self.body, -5)])
        self.select((sp.Name, self.face_of(sp, 0)))
        self.assertTrue(self.active("PartDesign_PieceToBody"))
        self.assertFalse(self.active("PartDesign_BodiesFolder"))
        self.select((sp.Name, self.face_of(sp, 0)), (sp.Name, self.face_of(sp, 1)))
        n0 = self.doc.UndoCount
        self.command("PartDesign_PieceToBody")
        new = self.bodies(exclude=(self.body,))
        self.assertEqual(sorted(b.BaseFeature.Index for b in new), [1, 2])
        self.assertEqual(self.doc.UndoCount, n0 + 1)
        self.assertEqual(self.doc.UndoNames[0], "Piece to body")
        for b in new:
            self.assertFalse(b.BaseFeature.ViewObject.Visibility)
        self.doc.undo()
        self.assertEqual(self.bodies(), [self.body])

    def test_piece_to_body_in_a_placed_part_follows_the_pieces(self):
        part = self.doc.addObject("App::Part", "Part")
        part.Placement = FreeCAD.Placement(V(100, 0, 0), FreeCAD.Rotation(V(0, 0, 1), 30))
        body = self.make_body("Nested", container=part)
        folder = self.doc.addObject("App::DocumentObjectGroup", "Bodies")
        part.addObject(folder)
        folder.addObject(body)
        sp = MB.makeSplit(body, [self.datum(body, -5)])
        self.select((sp.Name, self.face_of(sp, 1)))
        self.command("PartDesign_PieceToBody")
        new = self.bodies(exclude=(self.body, body))
        self.assertEqual(len(new), 1)
        self.assertEqual(new[0].getParentGeoFeatureGroup(), part)
        self.assertBox(self.global_bbox(new[0]), self.pieces_global(sp)[1].BoundBox, 1e-6)
        part.Placement = FreeCAD.Placement(V(-20, 50, 7), FreeCAD.Rotation(V(1, 1, 0), 70))
        self.doc.recompute()
        self.assertBox(self.global_bbox(new[0]), self.pieces_global(sp)[1].BoundBox, 1e-6)
        body.Placement = FreeCAD.Placement(V(3, 4, 5), FreeCAD.Rotation(V(0, 1, 0), 20))
        self.doc.recompute()
        self.assertBox(self.global_bbox(new[0]), self.pieces_global(sp)[1].BoundBox, 1e-6)

    def test_bodies_folder(self):
        b2 = self.make_body("Second", active=False)
        boxes = {b.Name: self.global_bbox(b) for b in (self.body, b2)}
        self.select((self.body.Name,), (b2.Name,))
        self.assertTrue(self.active("PartDesign_BodiesFolder"))
        n0 = self.doc.UndoCount
        self.command("PartDesign_BodiesFolder")
        folders = [o for o in self.doc.Objects if o.isDerivedFrom("App::DocumentObjectGroup")]
        self.assertEqual(len(folders), 1)
        self.assertEqual(folders[0].Label, "Bodies")
        self.assertEqual(sorted(o.Name for o in folders[0].Group), sorted([self.body.Name, b2.Name]))
        self.assertEqual(self.doc.UndoCount, n0 + 1)
        for b in (self.body, b2):
            self.assertBox(self.global_bbox(b), boxes[b.Name], 1e-9)
        part = self.doc.addObject("App::Part", "Part")
        part.Placement = FreeCAD.Placement(V(100, 0, 0), FreeCAD.Rotation(V(0, 0, 1), 30))
        inside = self.make_body("InPart", container=part, active=False)
        self.select((self.body.Name,), (inside.Name,))
        self.assertFalse(self.active("PartDesign_BodiesFolder"))  # two containers

    def test_insert_into_new_part_asks_refuses_and_creates(self):
        asked = []
        path = os.path.join(tempfile.mkdtemp(), "piece.FCStd")
        original = G.ask_new_part_path
        G.ask_new_part_path = lambda default: asked.append(default) or None
        try:
            self.select((self.body.Name,))
            self.assertFalse(self.active("PartDesign_InsertIntoNewPart"))  # the source is not saved
            self.doc.saveAs(os.path.join(tempfile.mkdtemp(), "source.FCStd"))
            self.select((self.body.Name,))
            self.assertTrue(self.active("PartDesign_InsertIntoNewPart"))
            n = len(FreeCAD.listDocuments())
            self.command("PartDesign_InsertIntoNewPart")
            self.assertEqual(os.path.basename(asked[0]), "source-Body.FCStd")
            self.assertEqual(len(FreeCAD.listDocuments()), n)  # cancelled: nothing created
            G.ask_new_part_path = lambda default: path
            self.command("PartDesign_InsertIntoNewPart")
            self.assertTrue(os.path.isfile(path))
            new = FreeCAD.getDocument("piece")
            try:
                self.assertTrue(near(new.getObject("Body").Shape.Volume, 8000.0))
                self.assertIsInstance(new.getObject("LinkedSolid").ViewObject.Proxy, G.ViewProviderLinkedSolid)
            finally:
                FreeCAD.closeDocument(new.Name)
        finally:
            G.ask_new_part_path = original

    def test_saved_document_restores_the_proxies(self):
        sp = MB.makeSplit(self.body, [self.datum(self.body, -5)])
        MB.pieceToBody(sp, 2)
        path = os.path.join(tempfile.mkdtemp(), "mb.FCStd")
        self.doc.saveAs(path)
        FreeCAD.closeDocument(self.doc.Name)
        self.doc = FreeCAD.openDocument(path)
        self.gdoc = FreeCADGui.getDocument(self.doc.Name)
        pump()
        self.assertIsInstance(self.doc.getObject("Split").ViewObject.Proxy, G.ViewProviderSplit)
        self.assertIsInstance(self.doc.getObject("SplitPiece2").ViewObject.Proxy, G.ViewProviderSplitPiece)
        self.doc.recompute()
        self.assertEqual([o.Name for o in self.doc.Objects if "Invalid" in o.State], [])
        self.assertTrue(near(self.doc.getObject("Body001").Shape.Volume, 5000.0))

    def test_split_and_piece_body_are_drawn_once(self):
        sp = MB.makeSplit(self.body, [self.datum(self.body, -5)])
        nb = MB.pieceToBody(sp, 2)
        pump(5)
        view = self.gdoc.ActiveView
        path = os.path.join(tempfile.mkdtemp(), "v.png")

        def drawn(visible):
            for o in self.doc.Objects:
                if hasattr(o, "ViewObject") and o.ViewObject is not None and hasattr(o.ViewObject, "Visibility"):
                    o.ViewObject.Visibility = o.Name in visible
            pump(5)
            view.fitAll()
            view.saveImage(path, 480, 360, "White")
            from PySide import QtGui

            img = QtGui.QImage(path)
            white = QtGui.QColor(255, 255, 255).rgb()
            return sum(1 for y in range(img.height()) for x in range(img.width()) if img.pixel(x, y) != white)

        self.assertGreater(drawn({sp.Name, self.body.Name}), 100)  # the Split draws (the body shows its tip)
        self.assertGreater(drawn({nb.Name} | {o.Name for o in nb.Group if o.isDerivedFrom('PartDesign::FeatureBase')}), 100)  # the new body draws
        self.assertEqual(nb.BaseFeature.ViewObject.Visibility, False)

    def test_keep_choices_survive_a_new_tool(self):
        d = self.datum(self.body, -10)
        d2 = self.datum(self.body, 10)
        self.select((d.Name,))
        self.command("PartDesign_MultibodySplit")
        self.assertEqual(len(self.rows()), 2)
        self.box_check("keep_2").setChecked(False)
        self.box_check("newBody_2").setChecked(True)
        self.select((d2.Name,))
        self.assertEqual(len(self.rows()), 3)
        self.assertFalse(self.box_check("keep_2").isChecked())
        self.assertTrue(self.box_check("newBody_2").isChecked())
        self.assertEqual(list(self.panel().split.Keep), [1, 3])

    def test_closing_the_document_closes_the_panel(self):
        self.command("PartDesign_MultibodySplit")
        self.assertIsNotNone(G.active_panel)
        other = FreeCAD.newDocument("MultibodyGuiOther")
        try:
            FreeCAD.closeDocument(self.doc.Name)
            pump(10)
            self.assertIsNone(G.active_panel)
            self.assertFalse(FreeCADGui.Control.activeDialog())
            FreeCADGui.Selection.clearSelection()
            ob = other.addObject("PartDesign::AdditiveBox", "B")
            other.recompute()
            FreeCADGui.Selection.addSelection(other.Name, ob.Name, "Edge1")
            self.assertEqual(len(FreeCADGui.Selection.getSelectionEx()), 1)  # the gate is gone
        finally:
            FreeCADGui.Selection.clearSelection()
            FreeCAD.closeDocument(other.Name)
            self.doc = FreeCAD.newDocument("MultibodyGui")
