# SPDX-License-Identifier: LGPL-2.1-or-later
"""The path the Routing commands build along, read from the selection (cad-fork G17 slice 5c-2a). No PySide here: the
commands ask ``source_is_active`` on every selection change, and the panels (``RoutingPanels``) are imported only when one
opens.

Exactly one sketch or Draft wire (the whole object or any of its sub-elements) is the source. Otherwise two or more vertex
picks are: global points in pick order (``Gui.Selection.getCompleteSelection`` keeps the order across objects), in the shared
container of the picked objects or the document root.
"""

import FreeCAD as App
import FreeCADGui as Gui

import RouteSource
from RouteSpec import RoutingError


class Source:
    """The path a panel builds along: ``points`` (global, None when the path was refused with ``error``), the container
    that will hold the features (None for the document root), the document and a ``label`` for the Source line."""

    def __init__(self, label, points, container, doc, error=""):
        self.label = label
        self.points = points
        self.container = container
        self.doc = doc
        self.error = error


def _key(obj):
    return (obj.Document.Name, obj.Name)


def _picks():
    """One ``(top, subname, leaf, element)`` per pick of the whole selection, in global pick order."""
    out = []
    try:
        selection = Gui.Selection.getCompleteSelection(0)
    except Exception:
        return out
    for sel in selection:
        top = sel.Object
        for name in list(sel.SubElementNames) or [""]:
            cut = name.rfind(".") + 1
            prefix, element = name[:cut], name[cut:]
            leaf = top.getSubObject(prefix, 1) if prefix else top
            if leaf is not None and hasattr(leaf, "Document"):
                out.append((top, name, leaf, element))
    return out


def _is_vertex(element):
    return element.startswith("Vertex") and element[6:].isdigit()


def _vertex_point(top, name):
    import Part

    try:
        return App.Vector(Part.getShape(top, name, needSubElement=True, transform=True).Point)
    except Exception:
        return None


def resolve_source():
    """The ``Source`` of the current selection, or None when nothing usable is selected.

    Exactly one sketch or Draft wire (the whole object or any of its sub-elements): that object. Otherwise two or more
    vertex picks: the picks, global points in pick order, in the shared container of the picked objects or the root."""
    picks = _picks()
    leaves = {}
    for _top, _name, leaf, _el in picks:
        leaves.setdefault(_key(leaf), leaf)
    if len(leaves) == 1:
        obj = next(iter(leaves.values()))
        if RouteSource.is_path_object(obj):
            try:
                return Source(obj.Label, RouteSource.path_from_object(obj), RouteSource.target_container(obj), obj.Document)
            except RoutingError as e:
                return Source(obj.Label, None, RouteSource.target_container(obj), obj.Document, str(e))
    points, objects = [], []
    for top, name, leaf, element in picks:
        if _is_vertex(element):
            p = _vertex_point(top, name)
            if p is not None:
                points.append(p)
                objects.append(leaf)
    if len(points) < 2:
        return None
    containers = {}
    for obj in objects:
        c = RouteSource.target_container(obj)
        containers[None if c is None else _key(c)] = c
    container = next(iter(containers.values())) if len(containers) == 1 else None
    return Source("%d picked points" % len(points), points, container, objects[0].Document)


def source_is_active():
    """True when the selection holds a sketch or Draft wire, or two or more vertex picks."""
    try:
        return resolve_source() is not None
    except Exception:
        return False
