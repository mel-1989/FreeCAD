# SPDX-License-Identifier: LGPL-2.1-or-later
"""Routing workbench registration, command info and the active matrix (needs FreeCADGui)."""

import os
import unittest

import FreeCAD
import FreeCADGui as Gui

import Routing  # noqa: F401
from RoutingGuiTests import fixture as F

NAMES = ["Routing_Route", "Routing_Run"]


def activate():
    Gui.activateWorkbench("RoutingWorkbench")
    Gui.updateGui()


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
        self.assertIn("Routing", wb.listMenus())

    def test_the_test_suite_is_registered(self):
        self.assertIn("TestRoutingGui", FreeCAD.__unit_test__)

    def test_command_info_icon_and_no_shortcut(self):
        want = {"Routing_Route": "Pipe route", "Routing_Run": "Fitted run"}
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
            for name in NAMES:
                self.assertEqual(Gui.Command.get(name).isActive(), want, "%s: %s" % (name, text))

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
