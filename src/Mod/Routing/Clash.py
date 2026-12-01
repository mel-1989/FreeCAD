# SPDX-License-Identifier: LGPL-2.1-or-later
"""Clash check between route and fitting features (cad-fork G17 slice 5c-1, App only).

Every pair is judged in the global frame. A pair is first screened by its inflated bounding boxes, then by the
shortest distance between the solids; only a pair at distance at most ``d_tol`` (the kernel reports 1e-15 for some real overlaps, so not exactly 0.0) gets a boolean, and that boolean runs in the
local frame of the first piece, never in the placed frame, because the kernel's ``common`` crashes the process on
touching elbow and straight neighbours in placed frames (run 149 probe, FACTS headline 1). Pieces that meet end to end
are *mated* and are not a finding unless they also overlap. Sources: the run 149 probe measurements only; no piping
workbench code was opened.

Limits: solids only, so a route lying inside another's bore without wall contact is not a clash, and a mated pair of
different sizes is not reported; no insulation or support envelope; non-routing solids are not checked.
"""

import math

import FreeCAD

import Fitting
import Route
import RouteGeom
import RouteSpec
from RouteSpec import RoutingError

V = FreeCAD.Vector

# Boxes are inflated by this much beyond the clearance: touching mated pairs can have disjoint boxes by 1e-14 mm.
BOX_MARGIN = 1e-6


def _kind(feature):
    proxy = getattr(feature, "Proxy", None)
    if isinstance(proxy, Route.Route):
        return "route"
    if isinstance(proxy, Fitting.Fitting):
        return "fitting"
    return None


def _label(feature):
    return getattr(feature, "Label", None) or repr(feature)


def _require(feature):
    kind = _kind(feature)
    if kind is None:
        raise RoutingError("%s is not a route or fitting feature of the Routing module" % _label(feature))
    return kind


def _global_placement(feature):
    return FreeCAD.Placement(feature.getGlobalPlacement())


def global_shape(feature):
    """The placed copy of a route or fitting shape: ``Shape.copy()`` with ``Placement`` set to the global placement.

    The global placement already contains the feature's own placement, so it is never multiplied by ``Shape.Placement``."""
    _require(feature)
    try:
        if feature.Shape.isNull():
            raise ValueError("null shape")
        shape = feature.Shape.copy()
        shape.Placement = _global_placement(feature)
    except RoutingError:
        raise
    except Exception:
        raise RoutingError("%s has no valid shape: recompute the document" % _label(feature))
    return shape


def route_ports(route):
    """Ports of a route feature in the frame of its container: ``start`` at the first point with axis ``unit(P0 - P1)``
    and ``end`` at the last with axis ``unit(Pn - Pn-1)``, both outward."""
    if _kind(route) != "route":
        raise RoutingError("%s is not a route feature" % _label(route))
    pts = RouteGeom.clean_points([V(p) for p in route.Points])
    a = pts[0] - pts[1]
    a.normalize()
    b = pts[-1] - pts[-2]
    b.normalize()
    return [
        {"name": "start", "position": V(pts[0]), "axis": a},
        {"name": "end", "position": V(pts[-1]), "axis": b},
    ]


def _global_ports(feature):
    """Ports of a feature in the global frame: the local ports moved by the global placement (axes by its rotation)."""
    kind = _require(feature)
    pl = _global_placement(feature)
    if kind == "route":
        local = route_ports(feature)
    else:
        spec = Fitting.feature_spec(feature)
        local = [{"name": p["name"], "position": V(*p["position"]), "axis": V(*p["axis"])} for p in spec["ports"]]
    out = []
    for p in local:
        axis = pl.Rotation.multVec(p["axis"])
        axis.normalize()
        out.append({"name": p["name"], "position": pl.multVec(p["position"]), "axis": axis})
    return out


def _mate_pairs(ports_a, ports_b, mate_tol):
    pairs = []
    for pa in ports_a:
        for pb in ports_b:
            if (pa["position"] - pb["position"]).Length <= mate_tol and (pa["axis"] + pb["axis"]).Length <= mate_tol:
                pairs.append((pa["name"], pb["name"]))
    return pairs


def is_mated(a, b, mate_tol=1e-6):
    """Port pairs ``(port of a, port of b)`` that meet: positions within ``mate_tol`` and axes opposite, in the global frame."""
    mate_tol = _positive(mate_tol, "mate_tol")
    _require(a)
    _require(b)
    return _mate_pairs(_global_ports(a), _global_ports(b), mate_tol)


def _positive(x, what):
    x = RouteSpec._finite(x, what)
    if x <= 0.0:
        raise RoutingError("%s must be above 0, got %.6g" % (what, x))
    return x


def _not_negative(x, what):
    x = RouteSpec._finite(x, what)
    if x < 0.0:
        raise RoutingError("%s must not be negative, got %.6g" % (what, x))
    return x


def _local_frame(feature):
    """Rigid motion into the local frame of a piece: the inverse of a fitting's global placement, or for a route the motion
    taking its first point to the origin and its first segment to +x."""
    if _kind(feature) == "fitting":
        return _global_placement(feature).inverse()
    ports = _global_ports(feature)
    p0 = ports[0]["position"]
    ax = V(ports[0]["axis"])
    ax.multiply(-1.0)
    rot = FreeCAD.Rotation(ax, V(1, 0, 0))
    return FreeCAD.Placement(rot.multVec(V(-p0.x, -p0.y, -p0.z)), rot)


def _common_volume(feature_a, shape_a, shape_b):
    """Volume of the intersection of two placed shapes, computed in the local frame of ``feature_a``."""
    tr = _local_frame(feature_a)
    a2 = shape_a.copy()
    b2 = shape_b.copy()
    a2.Placement = tr.multiply(shape_a.Placement)
    b2.Placement = tr.multiply(shape_b.Placement)
    return abs(a2.common(b2).Volume)


def clash_check(features, clearance=0.0, v_tol=1e-3, d_tol=1e-6, mate_tol=1e-6):
    """Check every pair of route and fitting features; the pairs that clash, touch, come closer than ``clearance`` or fail.

    Returns ``{"pairs", "checked", "total"}``. ``pairs`` lists, in input order (i < j), only pairs of kind ``clash``
    (overlap volume above ``v_tol`` mm3), ``touch`` (distance at most ``d_tol`` mm, not mated), ``close`` (distance below
    ``clearance`` mm, not mated) or ``error`` (the kernel raised). Mated pairs are listed only when they clash. ``checked``
    counts the pairs that passed the bounding-box screen, ``total`` all pairs. ``volume_mm3`` is None unless the overlap
    was computed. Nothing is added, recomputed or changed."""
    try:
        feats = list(features)
    except TypeError:
        raise RoutingError("features must be a sequence of route and fitting features, got %r" % (features,))
    clearance = _not_negative(clearance, "clearance")
    v_tol = _positive(v_tol, "v_tol")
    d_tol = _not_negative(d_tol, "d_tol")
    mate_tol = _positive(mate_tol, "mate_tol")
    if len(feats) < 2:
        raise RoutingError("a clash check needs at least two features, got %d" % len(feats))
    seen = set()
    for f in feats:
        _require(f)
        key = (f.Document.Name, f.Name)
        if key in seen:
            raise RoutingError("feature %s is listed twice" % _label(f))
        seen.add(key)
    shapes = [global_shape(f) for f in feats]
    ports = [_global_ports(f) for f in feats]
    margin = clearance + BOX_MARGIN
    boxes = []
    for s in shapes:
        bb = FreeCAD.BoundBox(s.BoundBox)
        bb.enlarge(margin)
        boxes.append(bb)
    n = len(feats)
    pairs = []
    checked = 0
    for i in range(n):
        for j in range(i + 1, n):
            if not boxes[i].intersect(boxes[j]):
                continue
            checked += 1
            mated = bool(_mate_pairs(ports[i], ports[j], mate_tol))
            kind, volume, dist, message = None, None, None, None
            try:
                dist = float(shapes[i].distToShape(shapes[j])[0])
                if not (dist > clearance and dist > d_tol):
                    # Not `dist == 0.0`: a real overlap of two pipes crossing can report 7.9e-15 mm (run 149 build, spec
                    # finding); the boolean is safe here because it runs in the local frame of the first piece.
                    if dist <= d_tol:
                        volume = float(_common_volume(feats[i], shapes[i], shapes[j]))
                    if volume is not None and volume > v_tol:
                        kind = "clash"
                    elif not mated:
                        if dist <= d_tol:
                            kind = "touch"
                        elif dist < clearance:
                            kind = "close"
            except Exception as e:
                kind, message = "error", "%s: %s" % (type(e).__name__, e)
            if kind is not None:
                pairs.append({
                    "a": feats[i].Name, "b": feats[j].Name, "kind": kind, "volume_mm3": volume,
                    "distance_mm": dist, "mated": mated, "message": message,
                })
    return {"pairs": pairs, "checked": checked, "total": n * (n - 1) // 2}
