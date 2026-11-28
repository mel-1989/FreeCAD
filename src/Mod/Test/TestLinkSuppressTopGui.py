# SPDX-License-Identifier: LGPL-2.1-or-later

"""GUI tests for suppressing a top-level App::Link (G05 slice 4a, repair R128).

Registered in InitGui.py, so only FreeCAD -t TestLinkSuppressTopGui runs them (FreeCADCmd never loads this
module). The headless tests are in TestLinkSuppressTop.
"""

import os
import tempfile
import unittest

import FreeCAD as App
from pivy import coin

from TestLinkSuppressTop import _build


def _points(node):
    """The number of coordinate points under a Coin node."""
    action = coin.SoSearchAction()
    action.setType(coin.SoCoordinate3.getClassTypeId())
    action.setInterest(coin.SoSearchAction.ALL)
    action.apply(node)
    paths = action.getPaths()
    return sum(paths[i].getTail().point.getNum() for i in range(paths.getLength()))


class TestLinkSuppressTopGui(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("TestLinkSuppressTopGui")

    def tearDown(self):
        if self.doc is not None:
            App.closeDocument(self.doc.Name)

    @unittest.skipUnless(App.GuiUp, "Requires the FreeCAD GUI")
    def test_gui_unbuilt_visual_and_picture(self):
        part, links = _build(self.doc, "G", 2)
        targets = [link.LinkedObject for link in links]

        # Shown link: the hidden target builds its visual for the link, and the link draws it.
        shown_points = _points(links[0].ViewObject.RootNode)
        self.assertGreater(shown_points, 0)
        self.assertGreater(_points(targets[0].ViewObject.RootNode), 0)

        links[0].Suppressed = True
        self.doc.recompute()
        self.assertEqual(_points(links[0].ViewObject.RootNode), 0)
        self.assertGreater(_points(links[1].ViewObject.RootNode), 0)

        links[0].Suppressed = False
        self.doc.recompute()
        self.assertEqual(_points(links[0].ViewObject.RootNode), shown_points)

    @unittest.skipUnless(App.GuiUp, "Requires the FreeCAD GUI")
    def test_gui_reopen_suppressed_keeps_target_visual_unbuilt(self):
        part, links = _build(self.doc, "H", 2)
        links[0].Suppressed = True
        self.doc.recompute()
        with tempfile.TemporaryDirectory() as directory:
            filename = os.path.join(directory, "TopSuppressGui.FCStd")
            self.doc.saveAs(filename)
            App.closeDocument(self.doc.Name)
            self.doc = None
            self.doc = App.openDocument(filename)
            targets = [self.doc.getObject("H_Box0"), self.doc.getObject("H_Box1")]
            link0 = self.doc.getObject("H_Link0")
            link1 = self.doc.getObject("H_Link1")
            self.assertEqual(_points(targets[0].ViewObject.RootNode), 0)
            self.assertGreater(_points(targets[1].ViewObject.RootNode), 0)
            shown = _points(link1.ViewObject.RootNode)

            link0.Suppressed = False
            self.doc.recompute()
            self.assertGreater(_points(targets[0].ViewObject.RootNode), 0)
            self.assertGreater(_points(link0.ViewObject.RootNode), 0)
            # The link that stayed shown is unchanged.
            self.assertEqual(_points(link1.ViewObject.RootNode), shown)

    @unittest.skipUnless(App.GuiUp, "Requires the FreeCAD GUI")
    def test_gui_shared_target_unaffected(self):
        box = self.doc.addObject("Part::Box", "Shared")
        box.ViewObject.Visibility = False
        a = self.doc.addObject("App::Link", "LA")
        b = self.doc.addObject("App::Link", "LB")
        a.LinkedObject = box
        b.LinkedObject = box
        self.doc.recompute()
        before = _points(b.ViewObject.RootNode)
        self.assertGreater(before, 0)
        a.Suppressed = True
        self.doc.recompute()
        self.assertEqual(_points(b.ViewObject.RootNode), before)
        self.assertGreater(_points(box.ViewObject.RootNode), 0)
