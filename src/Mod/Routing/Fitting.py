# SPDX-License-Identifier: LGPL-2.1-or-later
"""Fitting feature, ports and the fitted route builder (cad-fork G17 slice 5b).

A ``Fitting`` is a ``Part::FeaturePython`` whose proxy lives here: ``Kind`` (``elbow90``, ``elbow45``, ``tee``,
``reducer``, ``flange``), ``Spec`` (a pipe key), ``Spec2`` (the small end of a reducer), the usual ``Placement`` and a
display-only ``Report``. The shape is the local solid of ``FitGeom`` moved by ``Placement``; ``fitting_ports`` gives its
ports in the frame of its container. Sources and limits: see ``FitSpec``.

``fit_route`` turns points into a chain of straight pipes (2-point ``Route`` features) and elbow ``Fitting`` features:
each interior turn must be 90 or 45 degrees, the walk carries the axis exactly from one piece to the next so adjacent
end rings coincide, and a turn that is a little off its nominal angle shows up as an end offset, not as a tilted ring.
It is a one-shot builder: editing the points afterwards updates nothing.
Clean room: no piping workbench code was opened.
"""

import json
import math

import FreeCAD

import FitGeom
import FitSpec
import Route
import RouteGeom
import RouteSpec
from Route import is_fitting  # noqa: F401
from RouteSpec import RoutingError

V = FreeCAD.Vector

TURN_TOL_DEFAULT = 0.01
TURN_TOL_MAX = 1.0


def _report_json(spec, volume):
    return json.dumps({
        "variant": spec["variant"],
        "size": spec["size"],
        "description": spec["description"],
        "volume_mm3": volume,
        "ports": spec["ports"],
    })


def feature_spec(obj):
    """The spec of a fitting feature from its ``Kind``, ``Spec`` and ``Spec2`` properties."""
    return FitSpec.fitting_spec(obj.Kind, obj.Spec, obj.Spec2 or None)


class Fitting:
    def __init__(self, obj):
        obj.Proxy = self
        obj.addProperty("App::PropertyString", "Kind", "Fitting", "Fitting kind: elbow90, elbow45, tee, reducer or flange")
        obj.addProperty("App::PropertyString", "Spec", "Fitting", "Pipe key such as DN50 Sch 40 (the large end of a reducer)")
        obj.addProperty("App::PropertyString", "Spec2", "Fitting", "Pipe key of the small end of a reducer")
        obj.addProperty("App::PropertyString", "Report", "Result", "Ports and volume as JSON")
        self._read_only(obj)

    @staticmethod
    def _read_only(obj):
        obj.setEditorMode("Report", 1)

    def onDocumentRestored(self, obj):
        self._read_only(obj)

    def execute(self, obj):
        spec = feature_spec(obj)
        solid = FitGeom.build_fitting(spec)
        obj.Report = _report_json(spec, abs(solid.Volume))
        solid.Placement = obj.Placement
        obj.Shape = solid

    def __getstate__(self):
        return None

    def __setstate__(self, state):
        return None


def _check_placement(placement):
    if placement is None:
        return FreeCAD.Placement()
    if not isinstance(placement, FreeCAD.Placement):
        raise RoutingError("placement must be an App.Placement, got %r" % (placement,))
    q = placement.Rotation.Q
    for v in (placement.Base.x, placement.Base.y, placement.Base.z) + tuple(q):
        if not math.isfinite(v):
            raise RoutingError("placement must be finite")
    return placement


def makeFitting(kind, size, size2=None, placement=None, doc=None, name="Fitting", container=None):
    """Add a fitting feature, recompute it and return it.

    The solid is built once before anything is added, so a refused fitting leaves the document unchanged.
    ``placement`` moves the local solid inside ``container`` (an ``App::Part`` or similar) or the document."""
    spec = FitSpec.fitting_spec(kind, size, size2)
    placement = _check_placement(placement)
    doc = RouteSpec.check_target(doc, name, container)
    FitGeom.build_fitting(spec)
    obj = doc.addObject("Part::FeaturePython", name)
    Fitting(obj)
    obj.Kind = kind
    obj.Spec = size
    obj.Spec2 = size2 or ""
    obj.Placement = placement
    if container is not None:
        container.addObject(obj)
    RouteSpec.attach_view_provider(obj)
    obj.recompute()
    return obj


def fitting_ports(feature):
    """Ports of a fitting feature: ``{"name", "position" (App.Vector), "axis" (unit App.Vector)}`` in the frame of its
    container (the feature's own ``Placement`` applied, not the container's)."""
    if not is_fitting(feature):
        raise RoutingError("%r is not a fitting feature" % (getattr(feature, "Label", feature),))
    spec = feature_spec(feature)
    pl = feature.Placement
    out = []
    for p in spec["ports"]:
        axis = pl.Rotation.multVec(V(*p["axis"]))
        axis.normalize()
        out.append({"name": p["name"], "position": pl.multVec(V(*p["position"])), "axis": axis})
    return out


def _walk_plan(points, dn, turn_tol, min_straight):
    """Merged points, nominal angle per interior point and the straight lengths of a fitted route."""
    pts = RouteGeom.clean_points(points)
    n_seg = len(pts) - 1
    seg = [pts[i + 1] - pts[i] for i in range(n_seg)]
    lengths = [s.Length for s in seg]
    units = [V(s).normalize() for s in seg]
    thetas = []
    for i in range(n_seg - 1):
        dot = max(-1.0, min(1.0, units[i].dot(units[i + 1])))
        thetas.append(math.atan2(units[i].cross(units[i + 1]).Length, dot))
    RouteGeom.check_hairpins(thetas)
    nominal = []
    for i, th in enumerate(thetas):
        deg = math.degrees(th)
        if abs(deg - 90.0) <= turn_tol:
            nominal.append(90)
        elif abs(deg - 45.0) <= turn_tol:
            nominal.append(45)
        else:
            raise RoutingError(
                "the turn at point %d is %.6g degrees; a fitted route takes 90 or 45 degrees (tolerance %.6g degrees)"
                % (i + 1, deg, turn_tol)
            )
    takes = [FitSpec.ELBOW_A90[dn] if n == 90 else FitSpec.ELBOW_B45[dn] for n in nominal]
    straights = []
    for i in range(n_seg):
        before = takes[i - 1] if i > 0 else 0.0
        after = takes[i] if i < n_seg - 1 else 0.0
        s = lengths[i] - before - after
        if s < min_straight:
            raise RoutingError(
                "segment %d is %.6g mm long but its elbows need at least %.6g mm (straight %.6g mm is below the %.6g mm "
                "minimum)" % (i + 1, lengths[i], before + after + min_straight, s, min_straight)
            )
        straights.append(s)
    return pts, units, nominal, takes, straights


def _walk_steps(pts, units, nominal, takes, straights):
    """The pieces of a fitted run in order, and the point where its walk ends.

    Steps are ``("route", start, end)`` and ``("elbow", nominal_deg, placement)``. Used by ``plan_run`` and ``fit_route``
    so the two cannot differ."""
    steps = []
    x = V(units[0])
    p = V(pts[0])
    for i, nom in enumerate(nominal):
        a = takes[i]
        q = p + x * straights[i]
        steps.append(("route", p, q))
        nrm = x.cross(units[i + 1])
        nrm.normalize()
        w = nrm.cross(x)
        vertex = q + x * a
        matrix = FreeCAD.Matrix(x.x, w.x, nrm.x, vertex.x, x.y, w.y, nrm.y, vertex.y, x.z, w.z, nrm.z, vertex.z, 0, 0, 0, 1)
        steps.append(("elbow", nom, FreeCAD.Placement(matrix)))
        th = math.radians(nom)
        x = x * math.cos(th) + w * math.sin(th)
        x.normalize()
        p = vertex + x * a
    q = p + x * straights[-1]
    steps.append(("route", p, q))
    return steps, q


def _plan_run(points, size, turn_tol_deg, min_straight):
    spec = FitSpec._pipe(size, "fitting size")
    dn = spec["dn"]
    turn_tol = RouteSpec._finite(turn_tol_deg, "turn_tol_deg")
    if not 0.0 < turn_tol <= TURN_TOL_MAX:
        raise RoutingError("turn_tol_deg must be above 0 and at most %g degrees, got %.6g" % (TURN_TOL_MAX, turn_tol))
    min_straight = RouteSpec._finite(min_straight, "min_straight")
    if min_straight < 0.0:
        raise RoutingError("min_straight must not be negative, got %.6g mm" % min_straight)
    try:
        pts = [RouteGeom._vector(p, i) for i, p in enumerate(points)]
    except TypeError:
        raise RoutingError("points must be a sequence of 3D points, got %r" % (points,))
    pts, units, nominal, takes, straights = _walk_plan(pts, dn, turn_tol, min_straight)
    steps, end = _walk_steps(pts, units, nominal, takes, straights)
    return spec, nominal, straights, steps, (end - pts[-1]).Length


def plan_run(points, size, turn_tol_deg=TURN_TOL_DEFAULT, min_straight=1e-3):
    """The fitted run ``fit_route`` would build, computed without a document:
    ``{"cuts_mm": [...], "turns_deg": [90 or 45, ...], "end_offset_mm": float}``. Same checks and messages as
    ``fit_route``, which calls it."""
    _, nominal, straights, _, offset = _plan_run(points, size, turn_tol_deg, min_straight)
    return {"cuts_mm": list(straights), "turns_deg": list(nominal), "end_offset_mm": offset}


def fit_route(points, size, doc=None, container=None, turn_tol_deg=TURN_TOL_DEFAULT, min_straight=1e-3, name="Run"):
    """Build a run of pipe and elbows along ``points``: ``{"pieces", "cuts_mm", "end_offset_mm"}``.

    ``pieces`` alternates straight ``Route`` features and elbow ``Fitting`` features in route order, beginning and ending
    with a straight. Every interior turn must be within ``turn_tol_deg`` (0 < tol <= 1) of 90 or 45 degrees. The walk
    starts at the first point along the first segment; ``end_offset_mm`` is the distance from its end to the last point.
    Nothing is added unless every piece builds."""
    doc = RouteSpec.check_target(doc, name, container)
    spec, nominal, straights, steps, offset = _plan_run(points, size, turn_tol_deg, min_straight)
    radius = float(FitSpec.ELBOW_LR[spec["dn"]])

    made = []
    try:
        for step in steps:
            if step[0] == "route":
                made.append(Route.makeRoute([step[1], step[2]], spec, radius, doc=doc, name=name, container=container))
            else:
                made.append(makeFitting(
                    "elbow%d" % step[1], spec["size"], placement=step[2], doc=doc, name=name + "Elbow", container=container,
                ))
    except Exception:
        for obj in made:
            try:
                doc.removeObject(obj.Name)
            except Exception:
                pass
        raise
    return {"pieces": made, "cuts_mm": list(straights), "end_offset_mm": offset}
