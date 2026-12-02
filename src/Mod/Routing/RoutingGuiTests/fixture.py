# SPDX-License-Identifier: LGPL-2.1-or-later
"""Scenes and helpers shared by the Routing GUI tests."""

import FreeCAD
import FreeCADGui as Gui
import Part

V = FreeCAD.Vector

CORNER = [(0, 0, 0), (500, 0, 0), (500, 500, 0), (500, 500, 500)]
PLANAR = [(0, 0, 0), (500, 0, 0), (500, 500, 0), (1000, 500, 0)]
RUN_30 = [(0, 0, 0), (500, 0, 0), (500 + 400 * 0.8660254037844386, 200.0, 0)]


def close_everything():
    """Close every open task dialog and document (tests start and end here)."""
    if Gui.Control.activeDialog():
        Gui.Control.closeDialog()
    Gui.Selection.clearSelection()
    for name in list(FreeCAD.listDocuments()):
        FreeCAD.closeDocument(name)


def new_doc(name="RoutingGui"):
    doc = FreeCAD.newDocument(name)
    doc.UndoMode = 1
    FreeCAD.setActiveDocument(doc.Name)
    Gui.ActiveDocument = Gui.getDocument(doc.Name)
    return doc


def sketch(doc, points, name="Path", parent=None, arc=False):
    import Sketcher  # noqa: F401

    sk = doc.addObject("Sketcher::SketchObject", name) if parent is None else parent.newObject("Sketcher::SketchObject", name)
    for a, b in zip(points, points[1:]):
        sk.addGeometry(Part.LineSegment(V(*a), V(*b)))
    if arc:
        import math

        sk.addGeometry(Part.ArcOfCircle(Part.Circle(V(0, 0, 0), V(0, 0, 1), 10), 0.0, math.pi / 2))
    doc.recompute()
    return sk


def draft_wire(doc, points):
    import Draft

    wire = Draft.make_wire([V(*p) for p in points], closed=False)
    doc.recompute()
    return wire


def part_with_body_sketch(doc, points):
    """An App::Part turned 90 degrees at (100, 0, 0) holding a Body turned 30 degrees at (10, 20, 30) with a sketch."""
    part = doc.addObject("App::Part", "Part")
    part.Placement = FreeCAD.Placement(V(100, 0, 0), FreeCAD.Rotation(V(0, 0, 1), 90))
    body = doc.addObject("PartDesign::Body", "Body")
    part.addObject(body)
    body.Placement = FreeCAD.Placement(V(10, 20, 30), FreeCAD.Rotation(V(0, 0, 1), 30))
    sk = sketch(doc, points, "Sk", parent=body)
    return part, body, sk


def box(doc, name, at):
    b = doc.addObject("Part::Box", name)
    b.Placement.Base = V(*at)
    doc.recompute()
    return b


def select(*picks):
    """Clear the selection and pick ``(object, subname)`` pairs in order (subname may be omitted)."""
    Gui.Selection.clearSelection()
    for pick in picks:
        obj, sub = pick if isinstance(pick, tuple) else (pick, "")
        Gui.Selection.addSelection(obj.Document.Name, obj.Name, sub)


def snapshot(doc):
    """Object count, undo count, redo count and the Modified flag: what a refusal must leave alone."""
    return (len(doc.Objects), doc.UndoCount, doc.RedoCount, Gui.getDocument(doc.Name).Modified)


def features(doc):
    return [o for o in doc.Objects if type(getattr(o, "Proxy", None)).__name__ in ("Route", "Fitting")]
