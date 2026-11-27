# SPDX-License-Identifier: LGPL-2.1-or-later

"""Tests for suppressing a top-level App::Link (G05 slice 4a).

Run with FreeCADCmd -t TestLinkSuppressTop, or FreeCAD -t TestLinkSuppressTop to include the GUI
tests (a suppressed link draws nothing and keeps its hidden target's visual unbuilt).
"""

import os
import tempfile
import unittest

import FreeCAD as App
import Part


def _shape_metrics(obj):
    shape = Part.getShape(obj)
    box = shape.BoundBox
    return (
        len(shape.Solids),
        round(shape.Volume, 9),
        round(shape.Area, 9),
        tuple(round(v, 9) for v in (box.XMin, box.YMin, box.ZMin, box.XMax, box.YMax, box.ZMax)),
    )


def _build(doc, name, count, skip=()):
    """An App::Part of links to `count` distinct hidden boxes, leaving out the indices in `skip`."""
    part = doc.addObject("App::Part", name)
    links = []
    for i in range(count):
        box = doc.addObject("Part::Box", "%s_Box%d" % (name, i))
        box.Length = 10 + i
        box.Placement = App.Placement(App.Vector(30 * i, 0, 0), App.Rotation())
        if App.GuiUp:
            box.ViewObject.Visibility = False
        if i in skip:
            continue
        link = doc.addObject("App::Link", "%s_Link%d" % (name, i))
        link.LinkedObject = box
        part.addObject(link)
        links.append(link)
    doc.recompute()
    return part, links


class TestLinkSuppressTop(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("TestLinkSuppressTop")

    def tearDown(self):
        if self.doc is not None:
            App.closeDocument(self.doc.Name)

    def test_property_defaults_to_false(self):
        part, links = _build(self.doc, "P", 2)
        self.assertTrue(hasattr(links[0], "Suppressed"))
        self.assertFalse(links[0].Suppressed)

    def test_shape_and_subobjects_equal_built_without(self):
        part, links = _build(self.doc, "A", 6)
        without, _ = _build(self.doc, "B", 6, skip=(1, 4))
        before = _shape_metrics(part)
        names = part.getSubObjects()

        links[1].Suppressed = True
        links[4].Suppressed = True
        self.doc.recompute()

        self.assertEqual(_shape_metrics(part), _shape_metrics(without))
        self.assertEqual(len(part.getSubObjects()), len(names) - 2)
        self.assertEqual(len(part.getSubObjects()), len(without.getSubObjects()))
        self.assertEqual(links[1].getSubObjects(), ())
        self.assertFalse(links[1].hasChildElement())

        links[1].Suppressed = False
        links[4].Suppressed = False
        self.doc.recompute()
        self.assertEqual(_shape_metrics(part), before)
        self.assertEqual(part.getSubObjects(), names)

    def test_nested_part_and_group_exclusion(self):
        outer = self.doc.addObject("App::Part", "Outer")
        inner, links = _build(self.doc, "I", 3)
        outer.addObject(inner)
        self.doc.recompute()
        full = _shape_metrics(outer)
        links[0].Suppressed = True
        self.doc.recompute()
        self.assertEqual(_shape_metrics(outer)[0], full[0] - 1)
        self.assertLess(_shape_metrics(outer)[1], full[1])

    def test_round_trip_save_reopen_undo(self):
        part, links = _build(self.doc, "R", 4)
        full = _shape_metrics(part)
        self.doc.UndoMode = 1
        self.doc.openTransaction("Suppress link")
        links[2].Suppressed = True
        self.doc.commitTransaction()
        self.doc.recompute()
        suppressed = _shape_metrics(part)
        self.assertNotEqual(suppressed, full)

        self.doc.undo()
        self.doc.recompute()
        self.assertFalse(links[2].Suppressed)
        self.assertEqual(_shape_metrics(part), full)
        self.doc.redo()
        self.doc.recompute()
        self.assertTrue(links[2].Suppressed)
        self.assertEqual(_shape_metrics(part), suppressed)

        with tempfile.TemporaryDirectory() as directory:
            filename = os.path.join(directory, "TopSuppress.FCStd")
            self.doc.saveAs(filename)
            App.closeDocument(self.doc.Name)
            self.doc = None
            self.doc = App.openDocument(filename)
            part = self.doc.getObject("R")
            link = self.doc.getObject("R_Link2")
            self.assertTrue(link.Suppressed)
            self.assertEqual(_shape_metrics(part), suppressed)
            link.Suppressed = False
            self.doc.recompute()
            self.assertEqual(_shape_metrics(part), full)

    def test_copy_keeps_flag(self):
        part, links = _build(self.doc, "C", 2)
        links[0].Suppressed = True
        copy = self.doc.copyObject(links[0])
        self.assertTrue(copy.Suppressed)

    @unittest.skipUnless(App.GuiUp, "Requires the FreeCAD GUI")
    def test_gui_unbuilt_visual_and_picture(self):
        from pivy import coin

        def points(node):
            action = coin.SoSearchAction()
            action.setType(coin.SoCoordinate3.getClassTypeId())
            action.setInterest(coin.SoSearchAction.ALL)
            action.apply(node)
            paths = action.getPaths()
            return sum(paths[i].getTail().point.getNum() for i in range(paths.getLength()))

        part, links = _build(self.doc, "G", 2)
        targets = [link.LinkedObject for link in links]

        # Shown link: the hidden target builds its visual for the link, and the link draws it.
        shown_points = points(links[0].ViewObject.RootNode)
        self.assertGreater(shown_points, 0)
        self.assertGreater(points(targets[0].ViewObject.RootNode), 0)

        links[0].Suppressed = True
        self.doc.recompute()
        self.assertEqual(points(links[0].ViewObject.RootNode), 0)
        self.assertGreater(points(links[1].ViewObject.RootNode), 0)

        links[0].Suppressed = False
        self.doc.recompute()
        self.assertEqual(points(links[0].ViewObject.RootNode), shown_points)

    @unittest.skipUnless(App.GuiUp, "Requires the FreeCAD GUI")
    def test_gui_reopen_suppressed_keeps_target_visual_unbuilt(self):
        from pivy import coin

        def points(node):
            action = coin.SoSearchAction()
            action.setType(coin.SoCoordinate3.getClassTypeId())
            action.setInterest(coin.SoSearchAction.ALL)
            action.apply(node)
            paths = action.getPaths()
            return sum(paths[i].getTail().point.getNum() for i in range(paths.getLength()))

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
            self.assertEqual(points(targets[0].ViewObject.RootNode), 0)
            self.assertGreater(points(targets[1].ViewObject.RootNode), 0)
            shown = points(link1.ViewObject.RootNode)

            link0.Suppressed = False
            self.doc.recompute()
            self.assertGreater(points(targets[0].ViewObject.RootNode), 0)
            self.assertGreater(points(link0.ViewObject.RootNode), 0)
            # The link that stayed shown is unchanged.
            self.assertEqual(points(link1.ViewObject.RootNode), shown)

    @unittest.skipUnless(App.GuiUp, "Requires the FreeCAD GUI")
    def test_gui_shared_target_unaffected(self):
        from pivy import coin

        def points(node):
            action = coin.SoSearchAction()
            action.setType(coin.SoCoordinate3.getClassTypeId())
            action.setInterest(coin.SoSearchAction.ALL)
            action.apply(node)
            paths = action.getPaths()
            return sum(paths[i].getTail().point.getNum() for i in range(paths.getLength()))

        box = self.doc.addObject("Part::Box", "Shared")
        box.ViewObject.Visibility = False
        a = self.doc.addObject("App::Link", "LA")
        b = self.doc.addObject("App::Link", "LB")
        a.LinkedObject = box
        b.LinkedObject = box
        self.doc.recompute()
        before = points(b.ViewObject.RootNode)
        self.assertGreater(before, 0)
        a.Suppressed = True
        self.doc.recompute()
        self.assertEqual(points(b.ViewObject.RootNode), before)
        self.assertGreater(points(box.ViewObject.RootNode), 0)
