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

"""Mould tooling for B-Rep solids: parting loop, parting surface, shut-offs and the core and cavity split.

Builds on ``MoldAnalysis``. The terms (parting surface, shut-off, core and
cavity) are generic mould-design practice; the geometry calls are the OCCT and
FreeCAD API documentation (``Part.makeRuledSurface``, ``Part.makeFilledFace``,
``BOPTools.SplitAPI.slice``, ``Shape.optimalBoundingBox``). The module-level
functions never modify the shapes they are given and touch no document; the
``make...`` functions add ``Part::FeaturePython`` objects with a proxy defined
here, so a reopened file restores them without any prior import.

Distances are in mm. ``pull`` is any non-zero vector and is normalised.

The *default block* of a part is the box, in a frame whose Z axis is ``pull``
(X axis: global X, or global Y when ``pull`` is parallel to X, projected onto
the plane normal to ``pull``), around the part's ``optimalBoundingBox`` grown
by ``margin`` on every side. The block's ``+pull`` face is the cavity face and
its ``-pull`` face the core face.
"""

import functools
import math

import FreeCAD
import Part

import MoldAnalysis as MA
import SurfaceAnalysis as SA

__all__ = [
    "MoldToolingError",
    "parting_loop",
    "parting_surface",
    "shutoff_faces",
    "split_block",
    "makePartingSurface",
    "makeShutoffs",
    "makeCoreCavity",
]

_EPS = 1e-9
_ALIGN_TOL = 1e-9
_PLANE_TOL = 1e-6
_VOLUME_TOL = 1e-7
_SPLIT_TOL = 1e-6
_DISCRETIZE = 200


class MoldToolingError(ValueError):
    """A guard of the mould tooling fired; the message names the guard."""


# ---------------------------------------------------------------------------
# frame and block
# ---------------------------------------------------------------------------


def _unit(pull):
    """Normalised pull; zero, NaN or infinite pull raises ``ValueError``."""
    v = FreeCAD.Vector(pull)
    if not all(math.isfinite(c) for c in (v.x, v.y, v.z)):
        raise ValueError("pull direction must be finite")
    return SA._unit(v)


def _boundary(fn):
    """Wrap kernel failures of a public function in ``MoldToolingError`` (keeping the original message)."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except ValueError:
            raise
        except Exception as exc:
            raise MoldToolingError(f"{fn.__name__}: {type(exc).__name__}: {exc}") from exc

    return wrapper


def _check_margin(margin):
    try:
        ok = math.isfinite(margin) and margin >= 0.0
    except TypeError:
        ok = False
    if not ok:
        raise MoldToolingError(f"margin: must be a finite number of at least 0, got {margin!r}")


def _check_block(block):
    if not isinstance(block, Part.Shape) or block.isNull() or len(block.Solids) != 1:
        raise MoldToolingError("block: must be one solid")


def _frame(pull):
    """Matrix taking pull-frame coordinates to global ones (Z axis is ``pull``)."""
    z = _unit(pull)
    ref = FreeCAD.Vector(1, 0, 0)
    if z.cross(ref).Length < _ALIGN_TOL:
        ref = FreeCAD.Vector(0, 1, 0)
    x = ref - z * ref.dot(z)
    x = x * (1.0 / x.Length)
    y = z.cross(x)
    return FreeCAD.Matrix(
        x.x, y.x, z.x, 0.0,
        x.y, y.y, z.y, 0.0,
        x.z, y.z, z.z, 0.0,
        0.0, 0.0, 0.0, 1.0,
    )


def _is_identity(m):
    return all(abs(m.A[i] - (1.0 if i % 5 == 0 else 0.0)) < 1e-15 for i in range(16))


def _move(shape, m):
    """``shape.transformed(m)``; a shape is returned as it is for the identity.

    (Identity-transforming a ruled skirt with degenerate riser faces makes the
    later general fuse fail, so the identity frame is left alone.)
    """
    if _is_identity(m):
        return shape
    return shape.transformed(m)


def _default_block(shape, pull, margin):
    """The default block (see the module docstring), in global coordinates."""
    m = _frame(pull)
    local = _move(shape.copy(), m.inverse())
    bb = local.optimalBoundingBox(True, False)
    dx = bb.XLength + 2.0 * margin
    dy = bb.YLength + 2.0 * margin
    dz = bb.ZLength + 2.0 * margin
    box = Part.makeBox(dx, dy, dz, FreeCAD.Vector(bb.XMin - margin, bb.YMin - margin, bb.ZMin - margin))
    return _move(box, m)


def _require_solid(shape):
    """A copy of ``shape`` holding only its solids (loose faces, wires and edges are ignored)."""
    if not isinstance(shape, Part.Shape) or shape.isNull() or not shape.Solids:
        raise MoldToolingError("no solid: shape must hold at least one solid")
    if shape.ShapeType == "Solid":
        return shape.copy()
    return Part.makeCompound([sol.copy() for sol in shape.Solids])


# ---------------------------------------------------------------------------
# parting loop
# ---------------------------------------------------------------------------


def _wire_area(wire, frame_inv):
    """Area of the wire's outline projected on the plane normal to the pull."""
    pts = [frame_inv.multVec(p) for p in wire.discretize(Number=_DISCRETIZE)]
    s = 0.0
    for a, b in zip(pts, pts[1:] + pts[:1]):
        s += a.x * b.y - b.x * a.y
    return abs(s) / 2.0


def _chain(edges):
    wires = []
    for group in MA._components(edges):
        chain = [edges[k] for k in group]
        try:
            wire = Part.Wire(Part.__sortEdges__(chain))
        except Exception:
            wire = Part.Wire(chain)
        wires.append(wire)
    return wires


def _lenient_edges(shape, p, min_draft):
    """Parting edges with every draft reading inside (-min_draft, min_draft) counted as positive."""
    lim = min_draft - MA._EPS
    out = []
    all_edges = shape.Edges
    for edge in all_edges:
        fs = MA._edge_faces(shape, edge)
        if len(fs) != 2:
            continue
        try:
            d0 = MA._edge_drafts(fs[0], edge, p)
            d1 = MA._edge_drafts(fs[1], edge, p)
        except Exception:
            continue
        if all((a > -lim and b <= -lim) or (a <= -lim and b > -lim) for a, b in zip(d0, d1)):
            out.append(edge)
    return out


@_boundary
def parting_loop(shape, pull, min_draft=1.0):
    """The closed outer parting wire of ``shape`` for ``pull``.

    Takes the parting edges of ``MoldAnalysis``; when their wires include no
    closed wire, reruns the sign test with every draft reading in
    (-min_draft, min_draft) counted as positive. Of the closed wires returns the
    one whose projection on the plane normal to ``pull`` encloses the largest
    area (other closed wires, such as the rims of a side bore, are not the
    parting loop). Raises ``MoldToolingError`` when neither pass yields a
    closed wire.
    """
    p = _unit(pull)
    work = _require_solid(shape)
    closed = []
    info = MA.parting_line(work, p, min_draft)
    closed = [w for w, c in zip(info["wires"], info["closed"]) if c]
    if not closed:
        edges = _lenient_edges(work, p, min_draft)
        closed = [w for w in _chain(edges) if w.isClosed()]
    if not closed:
        raise MoldToolingError("parting loop: no closed parting wire (no parting line for this pull)")
    inv = _frame(p).inverse()
    return max(closed, key=lambda w: _wire_area(w, inv))


# ---------------------------------------------------------------------------
# parting surface
# ---------------------------------------------------------------------------


def _check_tool(shape, what):
    try:
        ok = shape.isValid()
    except Exception:
        ok = False
    if not ok:
        raise MoldToolingError(f"{what} is not valid")
    try:
        shape.check(True)
    except Exception as exc:
        raise MoldToolingError(f"{what} fails check(True): {exc}")


def _riser_lines(lloop):
    """Lines (point, unit direction) in the pull plane of the loop's riser edges (edges that change level)."""
    lines = []
    for e in lloop.Edges:
        a, b = e.Vertexes[0].Point, e.Vertexes[-1].Point
        if abs(a.z - b.z) <= _PLANE_TOL:
            continue
        dx, dy = b.x - a.x, b.y - a.y
        n = math.hypot(dx, dy)
        if n < 1e-6:
            continue
        lines.append((a.x, a.y, dx / n, dy / n))
    return lines


def _centres(lloop, pts):
    """Candidate scaling centres in the pull plane, best first.

    A rim stepped across a wall folds back on itself in projection, so a ruled
    skirt to a scaled copy only works when the centre lies on the planes of the
    step faces (the risers then extend radially as walls). The intersections of
    non-parallel riser lines come first, then the bounding-box centre moved
    onto each riser line, then the bounding-box centre itself.
    """
    out = []
    lines = _riser_lines(lloop)
    for i in range(len(lines)):
        for j in range(i + 1, len(lines)):
            x1, y1, dx1, dy1 = lines[i]
            x2, y2, dx2, dy2 = lines[j]
            det = dx1 * dy2 - dy1 * dx2
            if abs(det) < 1e-6:
                continue
            t = ((x2 - x1) * dy2 - (y2 - y1) * dx2) / det
            c = (x1 + t * dx1, y1 + t * dy1)
            if not any(math.hypot(c[0] - o[0], c[1] - o[1]) < 1e-6 for o in out):
                out.append(c)
    bx = 0.5 * (min(q.x for q in pts) + max(q.x for q in pts))
    by = 0.5 * (min(q.y for q in pts) + max(q.y for q in pts))
    for x1, y1, dx1, dy1 in lines:
        t = (bx - x1) * dx1 + (by - y1) * dy1
        c = (x1 + t * dx1, y1 + t * dy1)
        if not any(math.hypot(c[0] - o[0], c[1] - o[1]) < 1e-6 for o in out):
            out.append(c)
    out.append((bx, by))
    return out


def _scaled_wire(wire, k, cx, cy):
    """Copy of ``wire`` scaled by ``k`` about (cx, cy) in x and y only (heights kept).

    Each edge is converted to a NURBS curve whose poles are scaled (an exact
    affine map of a rational B-spline); each joint is moved onto the scaled image of the loop's own vertex, so
    the copy is closed and radial riser walls stay radial.
    """
    curves, revs = [], []
    for e in wire.Edges:
        c = e.toNurbs().Edges[0].Curve.copy()
        for i in range(1, c.NbPoles + 1):
            q = c.getPole(i)
            c.setPole(i, FreeCAD.Vector(cx + k * (q.x - cx), cy + k * (q.y - cy), q.z))
        curves.append(c)
        revs.append(e.Orientation == "Reversed")
    n = len(curves)
    for i in range(n):
        j = (i + 1) % n
        end = 1 if revs[i] else curves[i].NbPoles
        start = curves[j].NbPoles if revs[j] else 1
        vtx = wire.Edges[i].Vertexes[0 if revs[i] else -1].Point
        mid = FreeCAD.Vector(cx + k * (vtx.x - cx), cy + k * (vtx.y - cy), vtx.z)
        curves[i].setPole(end, mid)
        curves[j].setPole(start, mid)
    edges = []
    for c, r in zip(curves, revs):
        edge = c.toShape()
        if r:
            edge.reverse()
        edges.append(edge)
    return Part.Wire(edges)


def _slice(mold, tools):
    import BOPTools.SplitAPI as SplitAPI

    try:
        return list(SplitAPI.slice(mold, list(tools), "Split", _SPLIT_TOL).Solids)
    except Exception as exc:
        raise MoldToolingError(f"solid count: the split failed: {exc}")


def _trial_split(shape, p, blk, surf):
    """Raise unless ``surf`` splits the block ``blk`` around ``shape`` into two valid solids."""
    solids = _slice(blk.cut(shape), [surf])
    if len(solids) != 2 or not all(s.isValid() and s.Volume > 0.0 for s in solids):
        raise MoldToolingError(f"parting surface: the skirt gives {len(solids)} solids in a trial split of the block")
    total = sum(s.Volume for s in solids) + sum(s.Volume for s in shape.Solids)
    if abs(total - blk.Volume) > _VOLUME_TOL * abs(blk.Volume):
        raise MoldToolingError("parting surface: the skirt fails the volume identity in a trial split of the block")


@_boundary
def parting_surface(shape, pull, loop=None, margin=10.0, block=None):
    """A surface whose inner boundary is the parting loop and which reaches past the default block.

    Planar loop (all of it at one level normal to ``pull``): a plane face
    normal to ``pull`` minus ``Part.Face(loop)``, one face; it must be valid
    and pass ``check(True)``. Otherwise a skirt: a ruled surface from the loop
    to a copy of itself scaled about a centre in the pull plane (heights kept,
    large enough to lie outside the block on every side), a shell. A skirt must
    be valid and is accepted only when a trial split of the block used gives
    two valid solids that satisfy the volume identity; ``check(True)`` is not
    used on a skirt, because the zero-width radial faces that carry a riser (the
    step wall of a stepped rim) make it report self-intersections that are
    harmless, and it takes tens of seconds on a skew pull. A loop that folds back so that no centre works (a rim
    stepped on two opposite sides) raises ``MoldToolingError``.

    ``block`` (optional) is the caller's block: the surface is sized, and the
    trial split run, on it instead of the default block. A compound is analysed
    through its solids only (loose faces, wires and edges are ignored).
    """
    p = _unit(pull)
    work = _require_solid(shape)
    _check_margin(margin)
    if loop is None:
        loop = parting_loop(work, p)
    m = _frame(p)
    inv = m.inverse()
    if block is None:
        blk = _default_block(work, p, margin)
    else:
        _check_block(block)
        blk = block.copy()
    bb = _move(blk, inv).BoundBox
    lloop = _move(loop.copy(), inv)
    pts = lloop.discretize(Number=_DISCRETIZE)
    zs = [q.z for q in pts]
    try:
        if max(zs) - min(zs) <= _PLANE_TOL:
            cx, cy = _centres(lloop, pts)[-1]
            reach = max(math.hypot(x - cx, y - cy) for x in (bb.XMin, bb.XMax) for y in (bb.YMin, bb.YMax))
            z = sum(zs) / len(zs)
            half = 1.5 * reach + margin
            sq = [
                FreeCAD.Vector(cx - half, cy - half, z),
                FreeCAD.Vector(cx + half, cy - half, z),
                FreeCAD.Vector(cx + half, cy + half, z),
                FreeCAD.Vector(cx - half, cy + half, z),
            ]
            outer = Part.Face(Part.makePolygon(sq + [sq[0]]))
            surf = _move(outer.cut(Part.Face(lloop)), m)
            _check_tool(surf, "parting surface")
            return surf
        last = None
        for cx, cy in _centres(lloop, pts):
            reach = max(math.hypot(x - cx, y - cy) for x in (bb.XMin, bb.XMax) for y in (bb.YMin, bb.YMax))
            r_min = min(math.hypot(q.x - cx, q.y - cy) for q in pts)
            if r_min < 1e-6:
                last = MoldToolingError("parting surface: the loop passes through its own centre")
                continue
            k = max(4.0, 1.25 * reach / r_min)
            outer = _scaled_wire(lloop, k, cx, cy)
            surf = _move(Part.makeRuledSurface(lloop, outer), m)
            if not surf.isValid():
                last = MoldToolingError("parting surface is not valid")
                continue
            try:
                _trial_split(work, p, blk, surf)
            except MoldToolingError as exc:
                last = exc
                continue
            return surf
        raise last
    except MoldToolingError:
        raise
    except Exception as exc:
        raise MoldToolingError(f"parting surface: construction failed: {exc}")


# ---------------------------------------------------------------------------
# shut-offs
# ---------------------------------------------------------------------------


def _same_loop(wire, loop):
    if len(wire.Edges) != len(loop.Edges):
        return False
    return all(any(e.isSame(f) for f in loop.Edges) for e in wire.Edges)


@_boundary
def shutoff_faces(shape, pull, loop=None):
    """One face per through-opening of the part.

    A through-opening is a set of wall faces whose two end loops are both inner
    wires of other faces (a hole or window through a closed end, a bore
    through a wall). The loop that is filled is a planar one when there is
    one (``Part.Face``), otherwise the first (``Part.makeFilledFace`` on the
    whole loop). The parting loop is never an opening. Empty list when the
    part has no through-opening.
    """
    p = _unit(pull)
    work = _require_solid(shape)
    if loop is None:
        loop = parting_loop(work, p)
    # inner wires with the face they bound
    loops = []
    for face in work.Faces:
        outer = face.OuterWire
        for w in face.Wires:
            if w.isSame(outer) or not w.isClosed():
                continue
            if _same_loop(w, loop):
                continue
            loops.append((w, face))
    # wall faces of every loop: faces of its edges other than the face it is a hole in
    walls = []
    for w, owner in loops:
        ws = []
        for e in w.Edges:
            for f in MA._edge_faces(work, e):
                if not f.isSame(owner) and not any(f.isSame(g) for g in ws):
                    ws.append(f)
        walls.append(ws)
    parent = list(range(len(loops)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in range(len(loops)):
        for j in range(i + 1, len(loops)):
            if any(f.isSame(g) for f in walls[i] for g in walls[j]):
                parent[find(i)] = find(j)
    groups = {}
    for i in range(len(loops)):
        groups.setdefault(find(i), []).append(i)
    out = []
    for key in sorted(groups, key=lambda k: min(groups[k])):
        members = groups[key]
        if len(members) < 2:
            continue
        ordered = sorted(members, key=lambda i: (not MA._is_planar(loops[i][0]), i))
        w = loops[ordered[0]][0]
        try:
            if MA._is_planar(w):
                face = Part.Face(Part.Wire(w.Edges))
            else:
                face = Part.makeFilledFace(w.Edges)
        except Exception as exc:
            raise MoldToolingError(f"shut-off: cannot fill an opening loop: {exc}")
        _check_tool(face, "shut-off face")
        out.append(face)
    return out


# ---------------------------------------------------------------------------
# split
# ---------------------------------------------------------------------------


def _block_faces(block, pull):
    """(cavity face plane offset, core face plane offset) of a block along ``pull``."""
    offs = []
    for f in block.Faces:
        try:
            if f.Surface.TypeId != "Part::GeomPlane":
                continue
            n = f.normalAt(*f.Surface.parameter(f.CenterOfMass))
        except Exception:
            continue
        if abs(abs(n.dot(pull)) - 1.0) < 1e-6:
            offs.append(f.CenterOfMass.dot(pull))
    if len(offs) < 2 or max(offs) - min(offs) < _PLANE_TOL:
        raise MoldToolingError("block: needs two faces normal to the pull")
    return max(offs), min(offs)


def _holds(solid, pull, offset):
    for f in solid.Faces:
        try:
            if f.Surface.TypeId != "Part::GeomPlane":
                continue
            n = f.normalAt(*f.Surface.parameter(f.CenterOfMass))
        except Exception:
            continue
        if abs(abs(n.dot(pull)) - 1.0) < 1e-6 and abs(f.CenterOfMass.dot(pull) - offset) < _PLANE_TOL and f.Area > _EPS:
            return True
    return False


@_boundary
def split_block(shape, pull, margin=10.0, block=None, allow_undercuts=False):
    """Split a mould block around ``shape`` into a core and a cavity.

    Returns a dict: ``core`` and ``cavity`` (``Part.Solid``, valid, positive
    volume), ``block``, ``tool`` (parting surface plus shut-offs, a compound)
    and ``shutoffs`` (their count). Guards, in order: zero pull (``ValueError``);
    no solid; an undercut (unless ``allow_undercuts``); no parting loop; an
    invalid tool or shut-off; not exactly two solids; an invalid or empty solid;
    ``core + cavity + part`` differing from the block by more than 1e-7
    relative; the cavity not holding the block's ``+pull`` face or the core not
    holding its ``-pull`` face. Each raises ``MoldToolingError``.
    """
    p = _unit(pull)
    work = _require_solid(shape)
    _check_margin(margin)
    if block is not None:
        _check_block(block)
    if not allow_undercuts:
        und = MA.undercut_faces(work, p)["undercut"]
        if und:
            raise MoldToolingError(f"undercut: faces {und} are blocked in both directions")
    loop = parting_loop(work, p)
    if block is None:
        surf = parting_surface(work, p, loop, margin)
    else:
        surf = parting_surface(work, p, loop, margin, block=block)
    shuts = shutoff_faces(work, p, loop)
    if not surf.isValid():
        raise MoldToolingError("tool: the parting surface is not valid")
    if len(surf.Faces) == 1:
        _check_tool(surf, "tool")
    # a skirt was already proved by a trial split in parting_surface (its
    # check(True) reports harmless faults and takes tens of seconds when the
    # pull is skew); the solid count, solid validity and volume identity
    # guards below judge the real split
    for s in shuts:
        _check_tool(s, "shut-off face")
    tool = Part.makeCompound([surf] + shuts)
    blk = _default_block(work, p, margin) if block is None else block.copy()
    mold = blk.cut(work)
    solids = _slice(mold, [surf] + shuts)
    if len(solids) != 2:
        raise MoldToolingError(f"solid count: the split gave {len(solids)} solids, not 2")
    for s in solids:
        if not s.isValid():
            raise MoldToolingError("solid validity: a split solid is not valid")
        if s.Volume <= 0.0:
            raise MoldToolingError("solid volume: a split solid has volume at most 0")
    part_vol = sum(s.Volume for s in work.Solids)
    total = sum(s.Volume for s in solids) + part_vol
    if abs(total - blk.Volume) > _VOLUME_TOL * abs(blk.Volume):
        raise MoldToolingError(f"volume identity: core + cavity + part = {total} but block = {blk.Volume}")
    hi, lo = _block_faces(blk, p)
    a, b = solids
    if _holds(a, p, hi) and _holds(b, p, lo) and not _holds(a, p, lo) and not _holds(b, p, hi):
        cavity, core = a, b
    elif _holds(b, p, hi) and _holds(a, p, lo) and not _holds(b, p, lo) and not _holds(a, p, hi):
        cavity, core = b, a
    else:
        raise MoldToolingError("cavity face: the solids do not hold the block's +pull and -pull faces")
    return {"core": core, "cavity": cavity, "block": blk, "tool": tool, "shutoffs": len(shuts)}


# ---------------------------------------------------------------------------
# document objects
# ---------------------------------------------------------------------------


def _source_shape(obj):
    src = obj.Source
    if src is None or not hasattr(src, "Shape") or src.Shape.isNull():
        raise MoldToolingError("source: the source object has no shape")
    return src.Shape.copy()


class _ToolingProxy:
    """Base of the proxies: ``Source``, ``Pull`` and ``Margin`` properties."""

    def __init__(self, obj):
        obj.Proxy = self
        obj.addProperty("App::PropertyLink", "Source", "Mold", "The part (an object with a solid shape)")
        obj.addProperty("App::PropertyVector", "Pull", "Mold", "Pull direction of the mould")
        obj.addProperty("App::PropertyLength", "Margin", "Mold", "Margin of the default block around the part")
        obj.Pull = FreeCAD.Vector(0, 0, 1)
        obj.Margin = 10.0

    def _inputs(self, obj):
        return _source_shape(obj), FreeCAD.Vector(obj.Pull), float(obj.Margin.Value)

    def onDocumentRestored(self, obj):
        obj.Proxy = self

    def dumps(self):
        return None

    def loads(self, state):
        return None


class PartingSurface(_ToolingProxy):
    """Proxy of the parting surface feature."""

    def execute(self, obj):
        shape, pull, margin = self._inputs(obj)
        obj.Shape = parting_surface(shape, pull, margin=margin)


class Shutoffs(_ToolingProxy):
    """Proxy of the shut-off feature: a compound of the shut-off faces (empty when there is no opening)."""

    def execute(self, obj):
        shape, pull, _ = self._inputs(obj)
        obj.Shape = Part.makeCompound(shutoff_faces(shape, pull))


class CoreCavity(_ToolingProxy):
    """Proxy of the core and cavity feature.

    The object's ``Shape`` is one compound of exactly two solids, the core first
    and the cavity second.
    """

    def __init__(self, obj):
        super().__init__(obj)
        obj.addProperty("App::PropertyBool", "AllowUndercuts", "Mold", "Split even when the part has undercuts")
        obj.AllowUndercuts = False

    def execute(self, obj):
        shape, pull, margin = self._inputs(obj)
        res = split_block(shape, pull, margin=margin, allow_undercuts=bool(obj.AllowUndercuts))
        obj.Shape = Part.makeCompound([res["core"], res["cavity"]])


def _make(doc, cls, part, pull, margin, name):
    obj = doc.addObject("Part::FeaturePython", name)
    cls(obj)
    obj.Source = part
    obj.Pull = FreeCAD.Vector(pull)
    obj.Margin = margin
    if FreeCAD.GuiUp:
        try:
            import MoldGui

            MoldGui.ViewProviderMoldTooling(obj.ViewObject)
        except Exception as exc:
            FreeCAD.Console.PrintWarning(f"MoldTooling: no view provider attached to {obj.Name}: {exc}\n")
    return obj


def makePartingSurface(doc, part, pull, margin=10.0, name="PartingSurface"):
    """Add a parting surface feature for the object ``part`` and return it (not yet recomputed)."""
    return _make(doc, PartingSurface, part, pull, margin, name)


def makeShutoffs(doc, part, pull, margin=10.0, name="Shutoffs"):
    """Add a shut-off feature for the object ``part`` and return it (not yet recomputed)."""
    return _make(doc, Shutoffs, part, pull, margin, name)


def makeCoreCavity(doc, part, pull, margin=10.0, allow_undercuts=False, name="CoreCavity"):
    """Add a core and cavity feature for the object ``part`` and return it (not yet recomputed).

    The shape is one compound of two solids: core first, then cavity."""
    obj = _make(doc, CoreCavity, part, pull, margin, name)
    obj.AllowUndercuts = allow_undercuts
    return obj
