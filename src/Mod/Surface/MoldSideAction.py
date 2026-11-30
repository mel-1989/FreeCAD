# SPDX-License-Identifier: LGPL-2.1-or-later

# ***************************************************************************
# *                                                                         *
# *   This program is free software; you can redistribute it and/or modify  *
# *   it under the terms of the GNU Lesser General Public License (LGPL)    *
# *   as published by the Free Software Foundation; either version 2 of     *
# *   the License, or (at your option) any later version.                   *
# *   for detail see the LICENCE text file.                                 *
# *                                                                         *
# *   This program is distributed in the hope that it will be useful,       *
# *   but WITHOUT ANY WARRANTY; without even the implied warranty of        *
# *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the         *
# *   GNU Library General Public License for more details.                  *
# *                                                                         *
# *   You should have received a copy of the GNU Library General Public     *
# *   License along with this program; if not, write to the Free Software   *
# *   Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA  02111-1307  *
# *   USA                                                                   *
# *                                                                         *
# ***************************************************************************

"""Side-action hints for undercut faces of a mould part.

A pure-Python layer over ``MoldAnalysis``. For each connected group of
undercut faces it looks for the direction in which a slide (side core) can
withdraw, for a split into several slides, or for a lifter shift, and says
when there is no release at all. The terms (slide, lifter, undercut) are
generic mould-design practice; the geometry calls (ray sections, tessellation,
``Face.extrude``) are the OCCT and FreeCAD Part API documentation. The input
shape is never modified.

Units: mm. Face indices are 1-based as in ``Face1`` of the shape passed in.

Conventions
-----------
Frame
    Z is the unit pull, X is global X projected into the plane normal to the
    pull (global Y when X is parallel to the pull), Y is Z cross X, exactly as
    ``MoldTooling`` builds its frame. Angles of directions are measured in it.
Samples
    ``nu`` x ``nu`` per face as ``MoldAnalysis`` samples them, moved 1e-4 mm
    along the outward normal. A group above ``max_samples`` is subsampled by
    a constant stride (``ceil(count / max_samples)``), never skipped.
Candidates
    ``n_dirs`` uniform directions in the plane, plus the projections (both
    signs) of the group's planar normals and cylinder, cone and extrusion
    axes. Duplicates within 1e-6 are merged and the list is sorted by angle,
    so every tie is broken by the smaller angle.
Travel
    ``extent`` is the spread of the group's tessellated vertices (deflection
    0.05 mm) along the direction, so it overstates the travel of a feature
    that is shorter than the face it sits on.
"""

import json
import math

import FreeCAD
import Part

import MoldAnalysis as MA
import SurfaceAnalysis as SA

__all__ = ["side_actions", "makeSideActions"]

_OFFSET = 1e-4
_DEFLECTION = 0.05
_TIE = 1e-6
_MERGE = 1e-6
_SPLIT_MAX = 4
_LIFT_MAX = 8
_LIFT_STEPS = (0.25, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0, 8.0, 12.0)
_LIFT_CAP = 0.4
_TWO_PI = 2.0 * math.pi


# ---------------------------------------------------------------------------
# inputs and frame
# ---------------------------------------------------------------------------


def _finite(v):
    return all(math.isfinite(c) for c in (v.x, v.y, v.z))


def _unit(pull):
    try:
        v = FreeCAD.Vector(pull)
    except Exception as exc:
        raise ValueError(f"pull: not a vector: {exc}") from exc
    if not _finite(v):
        raise ValueError("pull direction must be finite")
    return SA._unit(v)


def _check_clearance(clearance):
    try:
        ok = math.isfinite(clearance) and clearance >= 0.0
    except TypeError:
        ok = False
    if not ok:
        raise ValueError(f"clearance: must be a finite number of at least 0, got {clearance!r}")


def _check_count(value, what):
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        try:
            ok = float(value) == int(value) and int(value) >= 1 and not isinstance(value, bool)
        except (TypeError, ValueError, OverflowError):
            ok = False
        if not ok:
            raise ValueError(f"{what}: must be an integer of at least 1, got {value!r}")
    return int(value)


def _axes(pull):
    z = pull
    ref = FreeCAD.Vector(1, 0, 0)
    if z.cross(ref).Length < 1e-9:
        ref = FreeCAD.Vector(0, 1, 0)
    x = ref - z * ref.dot(z)
    x = x * (1.0 / x.Length)
    return x, z.cross(x)


def _angle(d, fx, fy):
    a = math.atan2(d.dot(fy), d.dot(fx)) % _TWO_PI
    return 0.0 if a > _TWO_PI - 1e-9 else a


def _in_plane(v, pull):
    w = v - pull * v.dot(pull)
    if w.Length <= 1e-6:
        return None
    return w * (1.0 / w.Length)


# ---------------------------------------------------------------------------
# groups, candidates, rays
# ---------------------------------------------------------------------------


def _groups(shape, faces):
    """Connected sets (shared edge) of the given 1-based face indices, by smallest index."""
    edges = {i: shape.Faces[i - 1].Edges for i in faces}
    seen, out = set(), []
    for i in faces:
        if i in seen:
            continue
        comp, stack = [], [i]
        seen.add(i)
        while stack:
            a = stack.pop()
            comp.append(a)
            for b in faces:
                if b in seen:
                    continue
                if any(e.isSame(e2) for e in edges[a] for e2 in edges[b]):
                    seen.add(b)
                    stack.append(b)
        out.append(sorted(comp))
    return sorted(out, key=lambda g: g[0])


def _face_axes(face):
    s = face.Surface
    if isinstance(s, Part.Plane):
        return [s.Axis]
    if isinstance(s, (Part.Cylinder, Part.Cone)):
        return [s.Axis]
    if isinstance(s, Part.SurfaceOfExtrusion):
        return [s.Direction]
    return []


def _candidates(shape, group, n_dirs, pull, extra_degrees=()):
    """Directions in the plane, derived ones first on a merge, sorted by angle."""
    fx, fy = _axes(pull)
    found = []

    def add(d):
        if not any((d - e).Length < _MERGE for e in found):
            found.append(d)

    for i in group:
        for a in _face_axes(shape.Faces[i - 1]):
            w = _in_plane(FreeCAD.Vector(a), pull)
            if w is not None:
                add(w)
                add(w * -1.0)
    for k in range(n_dirs):
        t = _TWO_PI * k / n_dirs
        add(fx * math.cos(t) + fy * math.sin(t))
    for deg in extra_degrees:
        t = math.radians(deg)
        add(fx * math.cos(t) + fy * math.sin(t))
    found.sort(key=lambda d: _angle(d, fx, fy))
    return found


def _popcount(x):
    return bin(x).count("1")


def _cover(masks, n, limit):
    """Greedy cover of ``n`` samples; returns ``[(direction, newly_freed_mask)]`` or None."""
    left = (1 << n) - 1
    picks = []
    while left and len(picks) < limit:
        best, gain = -1, 0
        for k, m in enumerate(masks):
            g = _popcount(m & left)
            if g > gain:
                best, gain = k, g
        if best < 0:
            return None
        got = masks[best] & left
        picks.append((best, got))
        left &= ~got
    return None if left else picks


class _Tess:
    """Per-face tessellation vertices, cached; spread along a direction."""

    def __init__(self, shape):
        self._shape = shape
        self._cache = {}

    def verts(self, i):
        if i not in self._cache:
            try:
                vs, _ = self._shape.Faces[i - 1].tessellate(_DEFLECTION)
            except Exception:
                vs = []
            self._cache[i] = vs
        return self._cache[i]

    def spread(self, faces, d):
        vals = [p.dot(d) for i in faces for p in self.verts(i)]
        if not vals:
            return 0.0
        return max(vals) - min(vals)


def _is_blocked(shape, start, d, length):
    return MA._blocked(shape, start, d, length)


def _lifter(shape, starts, cands, pull, length, cap):
    """Smallest shift t with a cover of at most 8 directions: ``(t, picks)`` or None."""
    n = len(starts)
    alive = [list(range(len(cands))) for _ in starts]
    freed = [0] * len(cands)
    neg = pull * -1.0
    for t in _LIFT_STEPS:
        if t > cap:
            break
        for j, s in enumerate(starts):
            keep = []
            for k in alive[j]:
                d = cands[k]
                if _is_blocked(shape, s, d, t + 1e-3):
                    continue
                e = s + d * t
                if not (_is_blocked(shape, e, pull, length) and _is_blocked(shape, e, neg, length)):
                    freed[k] |= 1 << j
                else:
                    keep.append(k)
            alive[j] = keep
        picks = _cover(freed, n, _LIFT_MAX)
        if picks is not None:
            return t, picks
    return None


# ---------------------------------------------------------------------------
# analysis
# ---------------------------------------------------------------------------


def _analyse_group(shape, group, pull, nu, n_dirs, clearance, max_samples, tess, length, diag):
    fx, fy = _axes(pull)
    starts, owner = [], []
    for i in group:
        for _u, _v, n, pt in MA._samples(shape.Faces[i - 1], nu, nu):
            starts.append(pt + n * _OFFSET)
            owner.append(i)
    if len(starts) > max_samples:
        stride = -(-len(starts) // max_samples)
        starts, owner = starts[::stride], owner[::stride]
    n = len(starts)
    res = {"faces": list(group), "kind": "none", "directions": [], "extent": None,
           "travel": None, "samples": n, "free": []}
    if n == 0:
        return res
    cands = _candidates(shape, group, n_dirs, pull)
    masks = []
    for d in cands:
        m = 0
        for j, s in enumerate(starts):
            if not _is_blocked(shape, s, d, length):
                m |= 1 << j
        masks.append(m)
    full = (1 << n) - 1
    free = [k for k, m in enumerate(masks) if m == full]
    if free:
        ext = {k: tess.spread(group, cands[k]) for k in free}
        low = min(ext.values())
        best = next(k for k in free if ext[k] <= low + _TIE)
        res.update(kind="external", directions=[cands[best]], extent=ext[best],
                   free=[cands[k] for k in free])
    else:
        picks = _cover(masks, n, _SPLIT_MAX)
        if picks is not None:
            extent = 0.0
            for k, got in picks:
                faces = sorted({owner[j] for j in range(n) if got >> j & 1})
                extent = max(extent, tess.spread(faces, cands[k]))
            res.update(kind="external_split", directions=[cands[k] for k, _ in picks], extent=extent)
        else:
            cap = _LIFT_CAP * diag
            lc = _candidates(shape, group, n_dirs, pull, extra_degrees=range(0, 360, 45))
            got = _lifter(shape, starts, lc, pull, length, cap)
            if got is not None:
                t, lpicks = got
                res.update(kind="internal", directions=[lc[k] for k, _ in lpicks], extent=t)
    if res["extent"] is not None:
        res["travel"] = res["extent"] + clearance
    return res


def side_actions(shape, pull, nu=3, n_dirs=24, clearance=1.0, max_samples=200):
    """Side-action hints for the undercut faces of ``shape`` for the pull ``pull``.

    Returns ``{"groups": [...], "count": n}``. Each group holds ``faces``
    (sorted 1-based indices of one connected set of undercut faces), ``kind``
    (``external``: one slide direction; ``external_split``: 2 to 4 slides;
    ``internal``: a lifter shift; ``none``: no release found), ``directions``
    (unit vectors perpendicular to the pull), ``extent`` (mm, the lifter shift
    for ``internal``), ``travel`` (``extent + clearance``, ``None`` for
    ``none``), ``samples`` used, and ``free`` (every direction in which all
    samples escape, for ``external`` only). Groups are ordered by their
    smallest face index. Bad arguments or a shape without a solid raise
    ``ValueError``.
    """
    p = _unit(pull)
    _check_clearance(clearance)
    nu = _check_count(nu, "nu")
    n_dirs = _check_count(n_dirs, "n_dirs")
    max_samples = _check_count(max_samples, "max_samples")
    if not isinstance(shape, Part.Shape) or not shape.Solids:
        raise ValueError("shape must hold at least one solid")
    work = shape.copy()
    under = MA.undercut_faces(work, p, 5, 5)["undercut"]
    length = MA._RAY_LENGTH_FACTOR * work.BoundBox.DiagonalLength
    tess = _Tess(work)
    groups = [
        _analyse_group(work, g, p, nu, n_dirs, float(clearance), max_samples, tess, length,
                       work.BoundBox.DiagonalLength)
        for g in _groups(work, under)
    ]
    return {"groups": groups, "count": len(groups)}


# ---------------------------------------------------------------------------
# document object
# ---------------------------------------------------------------------------


def _jsonable(report):
    def vec(v):
        return [v.x, v.y, v.z]

    out = []
    for g in report["groups"]:
        h = dict(g)
        h["directions"] = [vec(d) for d in g["directions"]]
        h["free"] = [vec(d) for d in g["free"]]
        out.append(h)
    return {"groups": out, "count": report["count"]}


def _sweeps(shape, report):
    solids = []
    for g in report["groups"]:
        if g["kind"] not in ("external", "external_split"):
            continue
        for d in g["directions"]:
            for i in g["faces"]:
                solids.append(shape.Faces[i - 1].extrude(d * g["travel"]))
    return Part.makeCompound(solids)


def _source_shape(obj):
    src = obj.Source
    if src is None or not hasattr(src, "Shape") or src.Shape.isNull():
        raise ValueError("source: the source object has no shape")
    return src.Shape.copy()


class SideActions:
    """Proxy of the side-action feature: swept slide volumes plus a JSON ``Report``."""

    def __init__(self, obj):
        obj.Proxy = self
        obj.addProperty("App::PropertyLink", "Source", "Mold", "The part (an object with a solid shape)")
        obj.addProperty("App::PropertyVector", "Pull", "Mold", "Pull direction of the mould")
        obj.addProperty("App::PropertyLength", "Clearance", "Mold", "Extra travel added to each slide")
        obj.addProperty("App::PropertyString", "Report", "Mold", "Side-action report as JSON")
        obj.Pull = FreeCAD.Vector(0, 0, 1)
        obj.Clearance = 1.0
        obj.setEditorMode("Report", 1)

    def execute(self, obj):
        shape = _source_shape(obj)
        res = side_actions(shape, FreeCAD.Vector(obj.Pull), clearance=float(obj.Clearance.Value))
        obj.Report = json.dumps(_jsonable(res))
        obj.Shape = _sweeps(shape, res)

    def onDocumentRestored(self, obj):
        obj.Proxy = self

    def dumps(self):
        return None

    def loads(self, state):
        return None


def makeSideActions(source, pull, clearance=1.0, doc=None):
    """Add a side-action feature for the object ``source`` and return it (not yet recomputed).

    The shape is a compound of the group faces of every ``external`` and
    ``external_split`` group swept along each of its directions by ``travel``. The feature goes into the
    source's container (the document root when there is none) and is built from ``source.Shape`` in that
    container's frame, so ``pull`` is read in that frame.
    """
    p = _unit(pull)
    _check_clearance(clearance)
    if doc is None:
        doc = getattr(source, "Document", None) or FreeCAD.ActiveDocument
    obj = doc.addObject("Part::FeaturePython", "SideActions")
    SideActions(obj)
    obj.Source = source
    obj.Pull = p
    obj.Clearance = float(clearance)
    container = source.getParentGeoFeatureGroup() if hasattr(source, "getParentGeoFeatureGroup") else None
    if container is not None:
        container.addObject(obj)
    if FreeCAD.GuiUp:
        try:
            import MoldGui

            MoldGui.ViewProviderMoldSideActions(obj.ViewObject)
        except Exception as exc:
            FreeCAD.Console.PrintWarning(f"MoldSideAction: no view provider attached to {obj.Name}: {exc}\n")
    return obj
