# SPDX-License-Identifier: LGPL-2.1-or-later
"""Route sources: the ordered points of a sketch or Draft wire, and the frame a route built from them goes into
(cad-fork G17 slice 5c-2a). Headless: nothing here imports PySide.

``path_from_object`` returns global points. ``target_container`` names the group that should hold a feature built from
``obj`` (a ``PartDesign::Body`` never holds one, so its own container is used). ``to_container_frame`` turns global
points into the frame of that container, which is the frame ``makeRoute`` and ``fit_route`` take their points in.
Refusals are ``RoutingError`` with the object's label first. Sketch geometry other than straight lines is refused, not
approximated. Clean room: written from the FreeCAD Python API.
"""

import FreeCAD

from RouteSpec import RoutingError

V = FreeCAD.Vector

#: two points closer than this (mm) count as the same point when a Draft wire repeats its last point
SAME_POINT = 1e-9

#: a sketch line shorter than this (mm) is refused before the wire is formed
SHORT_EDGE = 1e-6


def _refuse(obj, text):
    raise RoutingError("%s: %s" % (getattr(obj, "Label", obj), text))


def _is_sketch(obj):
    return hasattr(obj, "isDerivedFrom") and obj.isDerivedFrom("Sketcher::SketchObject")


def _is_draft_wire(obj):
    # Draft makes a wire as Part::Part2DObjectPython or, for an open wire, Part::FeaturePython: the proxy type decides
    return (
        getattr(getattr(obj, "Proxy", None), "Type", None) == "Wire"
        and hasattr(obj, "Points")
        and hasattr(obj, "Closed")
    )


def is_path_object(obj):
    """True for a sketch or a Draft wire, the objects ``path_from_object`` reads (valid or not)."""
    return _is_sketch(obj) or _is_draft_wire(obj)


def _global(obj):
    return obj.getGlobalPlacement()


def _sketch_points(obj):
    import Part

    lines = 0
    for i, g in enumerate(obj.Geometry):
        if obj.getConstruction(i):
            continue
        if not isinstance(g, Part.LineSegment):
            _refuse(obj, "arcs are not supported")
        if (g.EndPoint - g.StartPoint).Length < SHORT_EDGE:
            _refuse(obj, "the path has an edge shorter than 0.000001 mm")
        lines += 1
    if lines == 0:
        _refuse(obj, "the path has no edges")
    shape = obj.Shape
    if len(shape.Wires) != 1:
        _refuse(obj, "the sketch has several separate paths")
    wire = shape.Wires[0]
    valence = [0] * len(shape.Vertexes)
    for e in shape.Edges:
        for v in e.Vertexes:
            for k, w in enumerate(shape.Vertexes):
                if v.isSame(w):
                    valence[k] += 1
                    break
    if max(valence) > 2:
        _refuse(obj, "the sketch branches")
    if wire.isClosed():
        _refuse(obj, "the path is closed")
    inverse = obj.Placement.inverse()
    chain = _global(obj)
    return [chain.multVec(inverse.multVec(v.Point)) for v in wire.OrderedVertexes]


def _wire_points(obj):
    points = [V(p) for p in obj.Points]
    while len(points) > 1 and (points[-1] - points[-2]).Length <= SAME_POINT:
        points.pop()
    if len(points) < 2:
        _refuse(obj, "the path has no edges")
    if obj.Closed or (len(points) > 2 and (points[-1] - points[0]).Length <= SAME_POINT):
        _refuse(obj, "the path is closed")
    chain = _global(obj)
    return [chain.multVec(p) for p in points]


def path_from_object(obj):
    """The ordered global points (``App.Vector`` list) of the open path of a sketch of straight lines or a Draft wire."""
    if _is_sketch(obj):
        return _sketch_points(obj)
    if _is_draft_wire(obj):
        return _wire_points(obj)
    return _refuse(obj, "not a sketch or Draft wire")


def target_container(obj):
    """The group a feature built from ``obj`` goes into: its parent group, or the parent of a ``PartDesign::Body``
    when that is the parent; ``None`` for the document root."""
    container = obj.getParentGeoFeatureGroup()
    if container is not None and container.isDerivedFrom("PartDesign::Body"):
        container = container.getParentGeoFeatureGroup()
    return container


def to_container_frame(points, container):
    """``points`` (global) turned into the frame of ``container``; copies of the points when it is ``None``."""
    if container is None:
        return [V(p) for p in points]
    inverse = container.getGlobalPlacement().inverse()
    return [inverse.multVec(V(p)) for p in points]
