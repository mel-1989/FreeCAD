# SPDX-License-Identifier: LGPL-2.1-or-later

"""Tests for suppressing a top-level App::Link (G05 slice 4a).

Run with FreeCADCmd -t TestLinkSuppressTop. The GUI tests (a suppressed link draws nothing and keeps its
hidden target's visual unbuilt) are in TestLinkSuppressTopGui, registered in InitGui.py, so only
FreeCAD -t TestLinkSuppressTopGui runs them.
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

    def test_own_shape_of_suppressed_link_does_not_raise(self):
        """R128 LOW 1: Part.getShape of a suppressed link is a shape (or a null shape), never an exception.

        A suppressed link element answers with the shape of its target, so a suppressed top-level link does the
        same (the parent leaves it out through getSubObjects, not through its own shape); a suppressed link
        array answers with a null shape. Source: this fork's own probe of run 128.
        """
        box = self.doc.addObject("Part::Box", "OwnShapeBox")
        link = self.doc.addObject("App::Link", "OwnShapeLink")
        link.LinkedObject = box
        array = self.doc.addObject("App::Link", "OwnShapeArray")
        array.LinkedObject = box
        array.ElementCount = 3
        self.doc.recompute()
        element = array.ElementList[0]
        element.Suppressed = True
        want = _shape_metrics(element)
        link.Suppressed = True
        array.Suppressed = True
        self.doc.recompute()
        self.assertEqual(_shape_metrics(link), want)
        self.assertTrue(Part.getShape(array).isNull())
        link.Suppressed = False
        self.assertEqual(_shape_metrics(link), want)

