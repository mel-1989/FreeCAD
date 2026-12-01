# SPDX-License-Identifier: LGPL-2.1-or-later
"""Clash check between route and fitting features (cad-fork G17 slice 5c-1, App only).

Every pair is judged in the global frame. A pair is first screened by its inflated bounding boxes, then by the
shortest distance between the solids; only a pair at distance at most ``d_tol`` (the kernel reports 1e-15 for some real overlaps, so not exactly 0.0) gets a boolean, and that boolean runs in the
local frame of the first piece, never in the placed frame, because the kernel's ``common`` crashes the process on
touching elbow and straight neighbours in placed frames (run 149 probe, FACTS headline 1). Pieces that meet end to end
are *mated* and are not a finding unless they also overlap. Sources: the run 149 probe measurements only; no piping
workbench code was opened.

R157 (run 150): a pair at distance at most ``d_tol`` is first judged by a point witness (boundary and mid-wall samples of
each piece tested against the other), because the kernel's boolean of a toroidal elbow against a cylinder can return an exact
0.0 for a real overlap of several thousand mm3. Sources: the run 150 probe measurements and OCCT's public API only.

Limits: solids only, so a route lying inside another's bore without wall contact is not a clash, and a mated pair of
different sizes is not reported; no insulation or support envelope; non-routing solids are not checked.
"""

import math
import random

import FreeCAD
import Part

import FitSpec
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
        if feature.Shape.isNull() or not feature.Shape.Solids:
            raise ValueError("null or empty shape")
        shape = feature.Shape.copy()
        shape.Placement = _global_placement(feature)
        if not shape.isValid():
            raise ValueError("invalid shape")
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


def _number(x, what):
    """A finite real number; booleans and numeric strings are refused."""
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        raise RoutingError("%s must be a number, got %r" % (what, x))
    x = float(x)
    if not math.isfinite(x):
        raise RoutingError("%s must be finite, got %r" % (what, x))
    return x


def _positive(x, what):
    x = _number(x, what)
    if x <= 0.0:
        raise RoutingError("%s must be above 0, got %.6g" % (what, x))
    return x


def _not_negative(x, what):
    x = _number(x, what)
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


def _local_pair(feature_a, shape_a, shape_b):
    """Both placed shapes moved by the same rigid motion into the local frame of piece ``a``; also the motion itself."""
    tr = _local_frame(feature_a)
    a2 = shape_a.copy()
    b2 = shape_b.copy()
    a2.Placement = tr.multiply(shape_a.Placement)
    b2.Placement = tr.multiply(shape_b.Placement)
    return a2, b2, tr


# ---------------------------------------------------------------------------------------------------------------------
# Point witness (R157). The kernel's boolean of a toroidal elbow against a cylinder is unreliable within about 0.1 mm of
# an axis intersection (an exact 0.0 for a true overlap of about 9,500 mm3), so a pair at distance at most ``d_tol`` is
# decided by sampled points: a boundary sample of one piece lying deeper than WITNESS_DEPTH inside the other is a clash.

WITNESS_DEPTH = 1e-4
OCC_TOL = 1e-7
GRID_FACTOR = 1.0
_sqrt = math.sqrt


def _term(t, x, y, z):
    """Implicit term of a cylinder (kind 1), cone (2), torus (3) or half-space (0); negative on the material side."""
    k, cx, cy, cz, ax, ay, az, p1, p2, sg = t
    dx = x - cx
    dy = y - cy
    dz = z - cz
    s = dx * ax + dy * ay + dz * az
    if k == 0:
        return s
    r2 = dx * dx + dy * dy + dz * dz - s * s
    r = _sqrt(r2) if r2 > 0.0 else 0.0
    if k == 1:
        g = r - p1
    elif k == 2:
        g = r - (p1 + s * p2)
    else:
        e = r - p1
        g = _sqrt(e * e + s * s) - p2
    return sg * g


class _Classifier:
    """Point-in-solid test built from a piece's own curved faces: material is the union of the outer segments minus the union
    of the bore segments, each segment a cylinder, cone or torus term cut by the half-spaces of its circular edges. It is
    checked against ``Shape.isInside`` at sampled points; ``valid`` is False when a face type is unknown or the two
    disagree, and then the caller uses ``isInside``. Deterministic: its own seeded generator."""

    def __init__(self, shape, wall):
        self.shape = shape
        self.outer = []
        self.bore = []
        self.valid = True
        self._rng = random.Random(1)
        try:
            self._build()
            if self.valid:
                self._validate(wall)
        except Exception:
            self.valid = False

    def _build(self):
        for f in self.shape.Faces:
            S = f.Surface
            nm = S.__class__.__name__
            if nm == "Plane":
                continue
            u0, u1, v0, v1 = f.ParameterRange
            um, vm = 0.5 * (u0 + u1), 0.5 * (v0 + v1)
            p = S.value(um, vm)
            n = f.normalAt(um, vm)
            if nm == "Cylinder":
                k, p1, p2 = 1, S.Radius, 0.0
            elif nm == "Cone":
                k, p1, p2 = 2, S.Radius, math.tan(S.SemiAngle)
            elif nm == "Toroid":
                k, p1, p2 = 3, S.MajorRadius, S.MinorRadius
            else:
                self.valid = False
                return
            c, a = S.Center, S.Axis
            t = (k, c.x, c.y, c.z, a.x, a.y, a.z, p1, p2, 1.0)
            g0 = _term(t, p.x, p.y, p.z)
            g1 = _term(t, p.x + n.x * 1e-3, p.y + n.y * 1e-3, p.z + n.z * 1e-3)
            sg = 1.0 if g1 > g0 else -1.0
            t = t[:-1] + (sg,)
            slabs = []
            wire_edges = f.Wires[0].OrderedEdges if f.Wires else []
            for e in f.Edges:
                if sum(1 for e2 in wire_edges if e2.isSame(e)) > 1:
                    continue  # seam
                cv = e.Curve
                cname = cv.__class__.__name__
                if cname != "Circle":
                    if cname == "Line":
                        continue
                    self.valid = False
                    return
                cc, cn = cv.Center, cv.Axis
                if abs((p - cc).dot(cn)) < 1e-9:
                    continue
                sgn = 1.0 if (p - cc).dot(cn) < 0 else -1.0
                slabs.append((0, cc.x, cc.y, cc.z, cn.x * sgn, cn.y * sgn, cn.z * sgn, 0.0, 0.0, 1.0))
            (self.outer if sg > 0 else self.bore).append((t, tuple(slabs)))
        if not self.outer:
            self.valid = False

    def _validate(self, wall):
        for f in self.shape.Faces:
            u0, u1, v0, v1 = f.ParameterRange
            for _ in range(3):
                u = self._rng.uniform(u0, u1)
                v = self._rng.uniform(v0, v1)
                p = f.valueAt(u, v)
                n = f.normalAt(u, v)
                if f.Surface.__class__.__name__ == "Plane" and not f.isInside(p, 1e-6, True):
                    continue
                for o in (-1.5, -0.5, 0.5, 1.5):
                    q = p + n * (o * wall)
                    if self.shape.isInside(q, OCC_TOL, False) != self.deep(q.x, q.y, q.z, 0.0):
                        self.valid = False
                        return

    def deep(self, x, y, z, m):
        """Inside the material by more than ``m`` (``m`` < 0: inside or within ``|m|`` of it)."""
        ok = False
        am = abs(m)
        for t, slabs in self.outer:
            if _term(t, x, y, z) >= -m:
                continue
            for sl in slabs:
                if _term(sl, x, y, z) >= -m:
                    break
            else:
                ok = True
                break
        if not ok:
            return False
        for t, slabs in self.bore:
            if _term(t, x, y, z) > -m:
                for sl in slabs:
                    if _term(sl, x, y, z) > am:
                        break
                else:
                    return False
        return True


def _arc_lengths(S, u0, u1, v0, v1):
    def poly(fn, a, b):
        length = 0.0
        p = fn(a)
        for k in range(1, 13):
            q = fn(a + (b - a) * k / 12.0)
            length += (q - p).Length
            p = q
        return length

    um, vm = 0.5 * (u0 + u1), 0.5 * (v0 + v1)
    return (max(poly(lambda u: S.value(u, vv), u0, u1) for vv in (v0, vm, v1)),
            max(poly(lambda v: S.value(uu, v), v0, v1) for uu in (u0, um, u1)))


def _grid(face, box, step, cell=8):
    """UV grid points of a face with arc-length spacing at most ``step``, generated in cells of ``cell`` x ``cell`` and only
    for cells that come within ``box``; yields ``(point, u, v)``."""
    S = face.Surface
    u0, u1, v0, v1 = face.ParameterRange
    Lu, Lv = _arc_lengths(S, u0, u1, v0, v1)
    nu = max(1, int(math.ceil(Lu / step)))
    nv = max(1, int(math.ceil(Lv / step)))
    ncu = max(1, int(math.ceil(nu / cell)))
    ncv = max(1, int(math.ceil(nv / cell)))
    du = (u1 - u0) / ncu
    dv = (v1 - v0) / ncv
    mg = math.hypot(Lu / ncu, Lv / ncv)
    x0, x1 = box.XMin - mg, box.XMax + mg
    y0, y1 = box.YMin - mg, box.YMax + mg
    z0, z1 = box.ZMin - mg, box.ZMax + mg
    corner = {}

    def near(i, j):
        k = (i, j)
        if k not in corner:
            p = S.value(u0 + du * i, v0 + dv * j)
            corner[k] = x0 <= p.x <= x1 and y0 <= p.y <= y1 and z0 <= p.z <= z1
        return corner[k]

    seen = set()
    for ci in range(ncu):
        for cj in range(ncv):
            if not (near(ci, cj) or near(ci + 1, cj) or near(ci, cj + 1) or near(ci + 1, cj + 1)):
                continue
            for i in range(ci * nu // ncu, (ci + 1) * nu // ncu + 1):
                for j in range(cj * nv // ncv, (cj + 1) * nv // ncv + 1):
                    if (i, j) in seen:
                        continue
                    seen.add((i, j))
                    u = u0 + (u1 - u0) * i / nu
                    v = v0 + (v1 - v0) * j / nv
                    yield S.value(u, v), u, v


def _wall(feature):
    """Wall thickness of the spec a piece was made with (the thinner end for a reducer)."""
    if _kind(feature) == "route":
        return RouteSpec.spec_from_size(feature.Spec)["wall"]
    spec = Fitting.feature_spec(feature)
    big, small = FitSpec.pipe_keys_of(spec)
    wall = big["wall"]
    if small is not None:
        wall = min(wall, small["wall"])
    return wall


class _Piece:
    """One feature's placed shape with what the witness needs, built once per call."""

    def __init__(self, feature, shape):
        self.feature = feature
        self.shape = shape
        self.wall = _wall(feature)
        self.torus = any(f.Surface.__class__.__name__ == "Toroid" for f in shape.Faces)
        self._cls = None

    @property
    def cls(self):
        if self._cls is None:
            self._cls = _Classifier(self.shape, self.wall)
        return self._cls


class _Pair:
    """The two pieces of a pair and, built on demand, their copies in the local frame of piece ``a``."""

    def __init__(self, a, b):
        self.a = a
        self.b = b
        self._loc = None
        self._bnd = {}

    def local(self):
        if self._loc is None:
            a2, b2, tr = _local_pair(self.a.feature, self.a.shape, self.b.shape)
            self._loc = ((a2, b2), tr)
        return self._loc

    def inside(self, piece, q, depth):
        """``q`` (global) lies inside ``piece`` by more than ``depth``: the analytic classifier when it validated, else
        ``isInside`` in the local frame of piece ``a``."""
        c = piece.cls
        if c.valid:
            return c.deep(q.x, q.y, q.z, depth)
        (a2, b2), tr = self.local()
        shape = a2 if piece is self.a else b2
        ql = tr.multVec(q)
        if not shape.isInside(ql, OCC_TOL, False):
            return False
        if depth > OCC_TOL:
            key = id(piece)
            if key not in self._bnd:
                self._bnd[key] = Part.Compound(shape.Faces)
            if self._bnd[key].distToShape(Part.Vertex(ql))[0] <= depth:
                return False
        return True


def _witness(pair, depth=WITNESS_DEPTH):
    """True when a boundary or mid-wall sample of one piece lies deeper than ``depth`` inside the other, in either direction.

    Samples are taken on the faces that meet the intersection of the two bounding boxes (each enlarged by 1e-6 mm), on a grid
    whose arc-length spacing is at most half the thinner wall of the pair. Each boundary sample is also moved inward along the
    face normal by half its own piece's wall and kept when it lies inside its own piece. Exits on the first hit."""
    step = 0.5 * min(pair.a.wall, pair.b.wall) * GRID_FACTOR
    for src, tgt in ((pair.b, pair.a), (pair.a, pair.b)):
        tb, sb = tgt.shape.BoundBox, src.shape.BoundBox
        lo = FreeCAD.BoundBox(max(tb.XMin, sb.XMin) - 1e-6, max(tb.YMin, sb.YMin) - 1e-6, max(tb.ZMin, sb.ZMin) - 1e-6,
                              min(tb.XMax, sb.XMax) + 1e-6, min(tb.YMax, sb.YMax) + 1e-6, min(tb.ZMax, sb.ZMax) + 1e-6)
        if lo.XMin > lo.XMax or lo.YMin > lo.YMax or lo.ZMin > lo.ZMax:
            continue
        search = FreeCAD.BoundBox(lo)
        search.enlarge(0.5 * src.wall)  # mid-wall samples sit half a wall inside their boundary sample
        half = 0.5 * src.wall
        for f in src.shape.Faces:
            planar = f.Surface.__class__.__name__ == "Plane"
            for p, u, v in _grid(f, search, step):
                if not (search.XMin <= p.x <= search.XMax and search.YMin <= p.y <= search.YMax
                        and search.ZMin <= p.z <= search.ZMax):
                    continue
                n = f.normalAt(u, v)
                mid = V(p.x - n.x * half, p.y - n.y * half, p.z - n.z * half)
                for q, is_mid in ((p, False), (mid, True)):
                    if not (lo.XMin <= q.x <= lo.XMax and lo.YMin <= q.y <= lo.YMax and lo.ZMin <= q.z <= lo.ZMax):
                        continue
                    if planar and not is_mid:
                        # the grid covers a planar face's whole parameter rectangle: keep the points on the face itself
                        if src.cls.valid:
                            if not src.cls.deep(p.x, p.y, p.z, -1e-6):
                                continue
                        elif not f.isInside(p, 1e-6, True):
                            continue
                    if not pair.inside(tgt, q, depth):
                        continue
                    if is_mid and not pair.inside(src, q, OCC_TOL):
                        continue
                    return True
    return False


def _boolean(pair):
    """``(volume, usable, why)`` of the common of the pair in the local frame of piece ``a``. A volume is usable when it is
    finite, not negative, at most the smaller piece's volume, and the result shape is valid."""
    (a2, b2), _tr = pair.local()
    common = a2.common(b2)
    vol = float(common.Volume)
    small = min(abs(a2.Volume), abs(b2.Volume))
    if not math.isfinite(vol):
        return vol, False, "volume is not finite"
    if vol < 0.0:
        return vol, False, "volume is negative"
    if vol > small * (1.0 + 1e-9):
        return vol, False, "volume exceeds the smaller piece"
    if not common.isNull() and not common.isValid():
        return vol, False, "result shape is invalid"
    return vol, True, None


TORUS_MESSAGE = "volume not reported: the kernel boolean is unreliable on bends"
UNUSABLE_MESSAGE = "volume not reported: boolean unusable"


def _judge(pair, dist, mated, clearance, v_tol, d_tol):
    """``(kind, volume, message)`` of one pair past the box and distance screens (kind None when not listed)."""
    if dist <= d_tol:
        try:
            hit = _witness(pair)
        except Exception as e:
            return "error", None, "witness raised %s: %s" % (type(e).__name__, e)
        vol, usable, why, raised = None, False, None, None
        if hit or not mated:  # a mated pair with a silent witness skips the boolean (run 150 K7: 1.48 s with it)
            try:
                vol, usable, why = _boolean(pair)
            except Exception as e:
                raised = "boolean raised %s: %s" % (type(e).__name__, e)
        if hit or (usable and vol > v_tol):
            if pair.a.torus or pair.b.torus:
                return "clash", None, TORUS_MESSAGE
            if usable:
                return "clash", vol, None
            return "clash", None, UNUSABLE_MESSAGE
        if raised is not None:
            return "error", None, raised
        if not mated and not usable:
            return "error", None, "boolean unusable (%s) and the witness found nothing" % why
        if not mated:
            return "touch", vol, None
        return None, None, None
    if dist < clearance and not mated:
        return "close", None, None
    return None, None, None


def clash_check(features, clearance=0.0, v_tol=1e-3, d_tol=1e-6, mate_tol=1e-6):
    """Check every pair of route and fitting features; the pairs that clash, touch, come closer than ``clearance`` or fail.

    Returns ``{"pairs", "checked", "total"}``. ``pairs`` lists, in input order (i < j), only pairs of kind ``clash`` (a point
    witness hit, or an overlap volume above ``v_tol`` mm3), ``touch`` (distance at most ``d_tol`` mm, not mated), ``close``
    (distance below ``clearance`` mm, not mated) or ``error`` (the kernel raised or returned an unusable boolean with a silent
    witness). Mated pairs are listed only when they clash. ``checked`` counts the pairs that passed the bounding-box screen,
    ``total`` all pairs. ``volume_mm3`` is the kernel's overlap volume only when it is usable and no piece of the pair has a
    toroidal face; otherwise it is None and ``message`` says so while ``kind`` stays ``clash``. Nothing is added, recomputed
    or changed."""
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
    pieces = [_Piece(f, s) for f, s in zip(feats, shapes)]
    margin = clearance + BOX_MARGIN
    boxes = []
    for s in shapes:
        bb = FreeCAD.BoundBox(s.BoundBox)
        bb.enlarge(margin)
        boxes.append(bb)
    n = len(feats)
    out = []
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
                    # finding); the witness and the boolean are safe here because the boolean runs in the local frame of
                    # the first piece.
                    kind, volume, message = _judge(_Pair(pieces[i], pieces[j]), dist, mated, clearance, v_tol, d_tol)
            except Exception as e:
                kind, volume, message = "error", None, "distToShape raised %s: %s" % (type(e).__name__, e)
            if kind is not None:
                out.append({
                    "a": feats[i].Name, "b": feats[j].Name, "kind": kind, "volume_mm3": volume,
                    "distance_mm": dist, "mated": mated, "message": message,
                })
    return {"pairs": out, "checked": checked, "total": n * (n - 1) // 2}
