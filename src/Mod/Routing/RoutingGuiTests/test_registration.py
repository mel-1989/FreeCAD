# SPDX-License-Identifier: LGPL-2.1-or-later
"""Routing workbench registration, command info and the active matrix (needs FreeCADGui)."""

import os
import unittest

import FreeCAD
import FreeCADGui as Gui

import Routing  # noqa: F401
from RoutingGuiTests import fixture as F

NAMES = ["Routing_Route", "Routing_Run", "Routing_Fitting", "Routing_Clash", "Routing_Bom", "Routing_Harness", "Routing_Nailboard", "Routing_ExportNailboard"]
PATH_NAMES = NAMES[:2]
NAILBOARD_NAMES = NAMES[6:]


def activate():
    Gui.activateWorkbench("RoutingWorkbench")
    Gui.updateGui()


class _Dummy:
    def getStandardButtons(self):
        return 0


class TestRegistration(unittest.TestCase):
    def setUp(self):
        F.close_everything()
        activate()

    def tearDown(self):
        F.close_everything()

    def test_the_workbench_is_registered_with_its_toolbar_and_menu(self):
        self.assertIn("RoutingWorkbench", Gui.listWorkbenches())
        wb = Gui.getWorkbench("RoutingWorkbench")
        self.assertEqual(wb.MenuText, "Routing")
        self.assertEqual(wb.getToolbarItems().get("Routing"), NAMES)
        self.assertEqual(Gui.Command.get("Routing_Bom").getInfo()["menuText"], "Pipe list")
        self.assertIn("Routing", wb.listMenus())
        import RoutingCommands

        self.assertEqual(RoutingCommands.TOOLBAR, NAMES)
        self.assertEqual(RoutingCommands.MENU, NAMES)

    def test_the_test_suite_is_registered(self):
        self.assertIn("TestRoutingGui", FreeCAD.__unit_test__)

    def test_command_info_icon_and_no_shortcut(self):
        want = {
            "Routing_Route": "Pipe route",
            "Routing_Run": "Fitted run",
            "Routing_Fitting": "Pipe fitting",
            "Routing_Clash": "Clash check",
            "Routing_Bom": "Pipe list",
            "Routing_Harness": "Wire harness",
            "Routing_Nailboard": "Nailboard drawing",
            "Routing_ExportNailboard": "Export nailboard",
        }
        for name in NAMES:
            with self.subTest(name):
                cmd = Gui.Command.get(name)
                info = cmd.getInfo()
                self.assertEqual(info["menuText"], want[name])
                self.assertTrue(info["toolTip"].strip())
                self.assertNotEqual(info["toolTip"], info["menuText"])
                self.assertTrue(info["statusTip"].strip())
                self.assertTrue(os.path.isfile(info["pixmap"]), info["pixmap"])
                icon = Gui.getIcon(info["pixmap"])
                self.assertFalse(icon.isNull())
                self.assertFalse(cmd.getShortcut())

    def test_active_matrix(self):
        F.close_everything()
        for name in NAMES:
            self.assertFalse(Gui.Command.get(name).isActive(), "no document")
        doc = F.new_doc()
        Gui.updateGui()
        self.assertTrue(Gui.Command.get("Routing_Fitting").isActive(), "empty document")
        self.assertFalse(Gui.Command.get("Routing_Clash").isActive(), "empty document")
        self.assertFalse(Gui.Command.get("Routing_Bom").isActive(), "empty document")
        sk = F.sketch(doc, F.PLANAR)
        wire = F.draft_wire(doc, F.CORNER)
        bad = F.sketch(doc, F.CORNER[:2], "Bad", arc=True)
        a, b = F.box(doc, "A", (0, 0, 0)), F.box(doc, "B", (50, 0, 0))
        cases = [
            ((), False, "empty selection"),
            ((sk,), True, "sketch"),
            ((wire,), True, "draft wire"),
            ((bad,), True, "invalid sketch"),
            (((a, "Vertex1"), (a, "Vertex2")), True, "two vertices"),
            (((a, "Vertex1"), (b, "Vertex3"), (a, "Vertex5")), True, "three vertices across objects"),
            (((a, "Vertex1"),), False, "one vertex"),
            ((a,), False, "one solid"),
            (((a, "Face1"),), False, "one face"),
        ]
        for picks, want, text in cases:
            F.select(*picks)
            Gui.updateGui()
            for name in PATH_NAMES:
                self.assertEqual(Gui.Command.get(name).isActive(), want, "%s: %s" % (name, text))
            self.assertTrue(Gui.Command.get("Routing_Fitting").isActive(), text)
            self.assertFalse(Gui.Command.get("Routing_Clash").isActive(), text)
            self.assertFalse(Gui.Command.get("Routing_Bom").isActive(), text)
            self.assertEqual(Gui.Command.get("Routing_Harness").isActive(), text in ("sketch", "draft wire", "invalid sketch"), text)
            for name in NAILBOARD_NAMES:
                self.assertFalse(Gui.Command.get(name).isActive(), "%s: %s" % (name, text))

    def test_clash_and_list_follow_the_number_of_features(self):
        doc = F.new_doc()
        Routing.makeRoute([F.V(0, 0, 0), F.V(300, 0, 0), F.V(300, 300, 0)], "DN50 Sch 40", "LR", doc=doc)
        self.assertTrue(Gui.Command.get("Routing_Bom").isActive(), "one feature")
        self.assertFalse(Gui.Command.get("Routing_Clash").isActive(), "one feature")
        Routing.makeFitting("tee", "DN50 Sch 40", doc=doc)
        self.assertTrue(Gui.Command.get("Routing_Clash").isActive(), "two features")
        Gui.Control.showDialog(_Dummy())
        try:
            for name in NAMES:
                self.assertFalse(Gui.Command.get(name).isActive(), name)
        finally:
            Gui.Control.closeDialog()

    def test_an_open_task_dialog_makes_both_inactive(self):
        doc = F.new_doc()
        sk = F.sketch(doc, F.PLANAR)
        F.select(sk)
        Gui.runCommand("Routing_Route")
        self.assertTrue(Gui.Control.activeDialog())
        F.select(sk)
        for name in NAMES:
            self.assertFalse(Gui.Command.get(name).isActive())
        Gui.Control.closeDialog()
        F.select(sk)
        self.assertTrue(Gui.Command.get("Routing_Route").isActive())
