# SPDX-License-Identifier: LGPL-2.1-or-later
"""Route feature, bend table and bill of materials (cad-fork G17 slice 5a).

A ``Part::FeaturePython`` with a ``Route`` proxy holds the route points (in the frame of its
container), the spec string, the centreline radius and the minimum straight; ``execute`` builds the
tube with ``RouteGeom.build_route``. ``Report`` holds the JSON of ``plan_route`` and ``Length`` the
cut length, both for display only (R148: no function reads a number from them). A tube spec is stored as its size string ``"<od> x <wall> mm"`` (six significant
digits), so a feature built from a tube with more digits uses the rounded values.

Bill of materials: row keys are copied from the weldment BOM (not imported) so a PDM reader can
treat the lines alike. Identical cuts (same kind, family, size and cut length within 1e-6 mm) are
summed into one row. Mass is the solid volume times the steel density. Public sources: see
``RouteSpec``. Clean room: no piping workbench code was opened.
"""

import json
import math
import os

import FreeCAD
import Part

import RouteGeom
import RouteSpec
from RouteSpec import RoutingError

V = FreeCAD.Vector

KEYS = [
    "item", "kind", "description", "family", "size", "length_mm", "total_length_mm", "quantity",
    "mass_each_kg", "mass_kg", "material", "start_angle_deg", "end_angle_deg", "document",
]

CUT_TOL = 1e-6
# Relative difference of a shape volume from its closed form beyond which a feature is stale.
STALE_TOL = 1e-6


def _report_json(plan):
    d = dict(plan)
    d["points"] = [[p.x, p.y, p.z] for p in plan["points"]]
    return json.dumps(d)


class Route:
    def __init__(self, obj):
        obj.Proxy = self
        obj.addProperty("App::PropertyVectorList", "Points", "Route", "Route points in the frame of the container")
        obj.addProperty("App::PropertyString", "Spec", "Route", "Pipe key such as DN50 Sch 40, or a tube size such as 25 x 2 mm")
        obj.addProperty("App::PropertyLength", "Radius", "Route", "Centreline bend radius")
        obj.addProperty("App::PropertyLength", "MinStraight", "Route", "Shortest straight allowed between bends")
        obj.MinStraight = 1e-3
        obj.addProperty("App::PropertyString", "Report", "Result", "Plan of the route as JSON")
        obj.addProperty("App::PropertyLength", "Length", "Result", "Cut length (centreline)")
        self._read_only(obj)

    @staticmethod
    def _read_only(obj):
        for name in ("Report", "Length"):
            obj.setEditorMode(name, 1)

    def onDocumentRestored(self, obj):
        self._read_only(obj)

    def execute(self, obj):
        spec = RouteSpec.spec_from_size(obj.Spec)
        points = [V(p) for p in obj.Points]
        radius = obj.Radius.Value
        min_straight = obj.MinStraight.Value
        plan = RouteGeom.plan_route(points, radius, min_straight)
        solid = RouteGeom.build_route(points, spec, radius, min_straight)
        obj.Report = _report_json(plan)
        obj.Length = plan["cut_length"]
        obj.Shape = solid

    def __getstate__(self):
        return None

    def __setstate__(self, state):
        return None


def makeRoute(points, spec, radius, doc=None, name="Route", container=None):
    """Add a route feature, recompute it and return it.

    ``spec`` is a ``pipe_spec`` or ``tube_spec`` dict or its size string; ``radius`` is a number
    of mm or a bend name (``"LR"``, ``"3R"``, ``"2.5D"``). The route is built once before anything
    is added, so a refused route leaves the document unchanged. ``container`` (an ``App::Part``
    or similar) receives the feature; ``points`` are then in its frame."""
    spec = RouteSpec.spec_from_size(spec)
    if isinstance(radius, str):
        radius = RouteSpec.bend_radius(spec, radius)
    radius = RouteSpec._finite(radius, "radius")
    try:
        pts = [RouteGeom._vector(p, i) for i, p in enumerate(points)]
    except TypeError:
        raise RoutingError("points must be a sequence of 3D points, got %r" % (points,))
    RouteGeom.build_route(pts, spec, radius)
    if doc is None:
        doc = (container.Document if container is not None else None) or FreeCAD.ActiveDocument
        if doc is None:
            raise RoutingError("no document: open one or pass doc")
    obj = doc.addObject("Part::FeaturePython", name)
    Route(obj)
    obj.Points = pts
    obj.Spec = spec["size"]
    obj.Radius = radius
    if container is not None:
        container.addObject(obj)
    obj.recompute()
    return obj


def is_route(obj):
    return getattr(obj, "Proxy", None).__class__.__name__ == "Route"


def _plan(obj):
    return RouteGeom.plan_route([V(p) for p in obj.Points], obj.Radius.Value, obj.MinStraight.Value)


def bend_table(feature):
    """One row per straight: ``{"item", "straight_mm", "rotation_deg", "bend_deg"}``.

    Row k lists straight k, then the rotation of bend k against bend k-1 about that straight and the
    bend angle; the first row has no rotation and the last row no bend."""
    plan = _plan(feature)
    n = plan["bend_count"]
    rows = []
    for i, s in enumerate(plan["straights"]):
        rows.append({
            "item": i + 1,
            "straight_mm": s,
            "rotation_deg": plan["rotations_deg"][i] if i < n else None,
            "bend_deg": plan["thetas_deg"][i] if i < n else None,
        })
    return rows


def _doc_name(doc):
    fn = (doc.FileName or "").rstrip("/\\")
    if fn:
        base = os.path.basename(fn)
        for suffix in (".FCStd.d", ".FCStd"):
            if base.endswith(suffix):
                return base[: -len(suffix)]
        return base
    return doc.Label


def _checked_route(obj):
    """Cut length and bend count of a route from its current inputs (never from ``Length`` or ``Report``).

    Refuses a route whose shape does not match them (edited without a recompute)."""
    plan = _plan(obj)
    spec = RouteSpec.spec_from_size(obj.Spec)
    ro = spec["od"] / 2.0
    expected = math.pi * (ro * ro - (ro - spec["wall"]) ** 2) * plan["cut_length"]
    if abs(abs(obj.Shape.Volume) - expected) > STALE_TOL * expected:
        raise RoutingError("route %s is stale: recompute the document" % obj.Label)
    return spec, plan["cut_length"], plan["bend_count"]


def bom_rows(doc):
    """BOM lines for every route feature of ``doc`` (keys ``KEYS``, items 1..n).

    Numbers come from the plan of the current inputs, like ``bend_table``; ``Report`` and ``Length``
    are display only. A route whose shape is out of date raises ``RoutingError``."""
    feats = [o for o in doc.Objects if is_route(o)]
    bad = [o.Name for o in feats if "Invalid" in o.State or "Error" in o.State]
    if bad:
        raise RoutingError("BOM refused: failed route feature(s) %s" % ", ".join(bad))
    groups = []  # [kind, family, size, cut, bends, mass_each, quantity]
    for obj in feats:
        spec, cut, bends = _checked_route(obj)
        for g in groups:
            if g[0] == spec["kind"] and g[1] == spec["family"] and g[2] == spec["size"] and abs(g[3] - cut) <= CUT_TOL:
                g[6] += 1
                break
        else:
            groups.append([spec["kind"], spec["family"], spec["size"], cut, bends,
                           abs(obj.Shape.Volume) * RouteSpec.DENSITY_KG_MM3, 1])
    name = _doc_name(doc)
    rows = []
    for n, (kind, fam, size, cut, bends, each, qty) in enumerate(groups, 1):
        row = {
            "item": n,
            "kind": kind,
            "description": "%s %s, cut %.3f mm, %d bends" % (fam, size, cut, bends),
            "family": fam,
            "size": size,
            "length_mm": cut,
            "total_length_mm": cut * qty,
            "quantity": qty,
            "mass_each_kg": each,
            "mass_kg": each * qty,
            "material": RouteSpec.MATERIAL,
            "start_angle_deg": None,
            "end_angle_deg": None,
            "document": name,
        }
        rows.append({k: row[k] for k in KEYS})
    return rows
