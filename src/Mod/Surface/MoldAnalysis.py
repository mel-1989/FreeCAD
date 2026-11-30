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

"""Mould analysis for B-Rep solids: draft, undercuts and the parting line.

A pure-Python layer over the Part bindings and ``SurfaceAnalysis``. It never
creates or touches a document, defines no document object type and never
modifies the shapes it is given. The terms (draft angle, undercut, parting
line) are generic mould-design practice; the geometry calls are the OCCT and
FreeCAD API documentation.

Units: distances in mm, angles in degrees. Face and edge indices are 1-based
as in ``Face1`` and ``Edge1`` of the shape passed in.

Conventions
-----------
Pull
    Any non-zero vector, normalised internally; a zero vector raises
    ``ValueError``. A shape must hold at least one solid (``ValueError``
    otherwise); a compound of several solids is analysed per face.
Draft sign
    ``SurfaceAnalysis.draft_angle``: it follows ``face.normalAt`` and the
    face's orientation, so a reversed face flips sign.
Every face is reported
    If the open grid of ``SurfaceAnalysis`` yields no sample inside a trimmed
    face, the grid is densified (20x20, then 50x50) and, failing that, one
    interior point of the face's tessellation is used. Samples where the
    normal cannot be evaluated (poles, apexes) are dropped.
Rays
    A ray is a segment from the sample point, offset 1e-4 mm along the outward
    normal, to 1.1 times the bounding-box diagonal of the shape along the
    direction. It is blocked if its section with the shape has any vertex or
    edge more than 1e-6 mm from the start.
Parting edges
    An edge with one adjacent face, or one face on both sides (a seam), is
    never a parting edge.
    Limit: a rim made of fillets has no parting edge under this rule, because
    the fillet faces read ``mixed`` and no edge changes sign, so ``edges`` is
    empty and no warning is given.
"""

import math

import FreeCAD
import Part

import SurfaceAnalysis as SA

__all__ = ["draft_report", "undercut_faces", "parting_edges", "parting_line"]

_RAY_OFFSET = 1e-4
_RAY_HIT_TOL = 1e-6
_RAY_LENGTH_FACTOR = 1.1
_PLANAR_TOL = 1e-6
_DENSIFY = ((20, 20), (50, 50))
# A face reads "at least min_draft" within floating-point noise: a 3 degree
# wall evaluates to 2.9999999999999996 and must still pass a 3.0 threshold.
_EPS = 1e-9


def _check(shape, pull):
    p = SA._unit(pull)
    if not isinstance(shape, Part.Shape) or not shape.Solids:
        raise ValueError("shape must hold at least one solid")
    return p


def _tessellation_point(face):
    """One interior (u, v) from the face's tessellation, or None."""
    for tol in (0.1, 0.01, 0.001):
        try:
            verts, tris = face.tessellate(tol * max(face.BoundBox.DiagonalLength, 1e-3))
        except Exception:
            continue
        best, best_area = None, -1.0
        for a, b, c in tris:
            pa, pb, pc = verts[a], verts[b], verts[c]
            area = (pb - pa).cross(pc - pa).Length
            if area > best_area:
                best, best_area = (pa + pb + pc) * (1.0 / 3.0), area
        if best is None:
            continue
        try:
            u, v = face.Surface.parameter(best)
            face.normalAt(u, v)
        except Exception:
            continue
        return (u, v)
    return None


def _samples(face, nu, nv):
    """(u, v, normal, point) samples of a face, never empty for a valid face."""
    for gu, gv in ((nu, nv),) + _DENSIFY:
        out = _evaluate(face, SA._grid(face, gu, gv))
        if out:
            return out
    uv = _tessellation_point(face)
    return _evaluate(face, [uv] if uv else [])


def _evaluate(face, uvs):
    out = []
    for u, v in uvs:
        try:
            n = face.normalAt(u, v)
            pt = face.valueAt(u, v)
        except Exception:
            continue
        if any(math.isnan(c) for c in (n.x, n.y, n.z)):
            continue
        out.append((u, v, n, pt))
    return out


def draft_report(shape, pull, min_draft=1.0, nu=10, nv=10):
    """Per-face draft summary.

    Returns one dict per face of ``shape`` in face order: ``index`` (1-based),
    ``min`` and ``max`` (draft angle over the samples), ``cls`` and ``samples``.
    ``cls`` is ``positive`` when every sample is at least ``min_draft``,
    ``negative`` when every sample is at most ``-min_draft``, ``vertical`` when
    every sample lies strictly between and ``mixed`` otherwise.
    """
    p = _check(shape, pull)
    out = []
    for i, face in enumerate(shape.Faces, start=1):
        angles = [SA.draft_angle(face, u, v, p) for u, v, _n, _pt in _samples(face, nu, nv)]
        if not angles:
            out.append({"index": i, "min": math.nan, "max": math.nan,
                        "cls": "mixed", "samples": 0})
            continue
        lo, hi = min(angles), max(angles)
        if lo >= min_draft - _EPS:
            cls = "positive"
        elif hi <= -min_draft + _EPS:
            cls = "negative"
        elif lo > -min_draft + _EPS and hi < min_draft - _EPS:
            cls = "vertical"
        else:
            cls = "mixed"
        out.append({"index": i, "min": lo, "max": hi, "cls": cls, "samples": len(angles)})
    return out


def _blocked(shape, start, direction, length):
    seg = Part.LineSegment(start, start + direction * length).toShape()
    sec = shape.section(seg)
    for v in sec.Vertexes:
        if (v.Point - start).Length > _RAY_HIT_TOL:
            return True
    for e in sec.Edges:
        if e.distToShape(Part.Vertex(start))[0] > _RAY_HIT_TOL:
            return True
    return False


def undercut_faces(shape, pull, nu=5, nv=5):
    """Undercut test by ray casting along and against the pull.

    Returns ``{"faces": [...], "undercut": [...]}``. Each entry of ``faces``
    has ``index``, ``blocked_plus`` and ``blocked_minus``: the fractions of
    samples whose ray along +pull, respectively -pull, from the sample point
    offset 1e-4 mm along the outward normal meets the solid again.
    ``undercut`` is the sorted list of face indices with at least one sample
    blocked in both directions.
    """
    p = _check(shape, pull)
    length = _RAY_LENGTH_FACTOR * shape.BoundBox.DiagonalLength
    faces, undercut = [], []
    for i, face in enumerate(shape.Faces, start=1):
        plus = minus = both = 0
        samples = _samples(face, nu, nv)
        for _u, _v, n, pt in samples:
            start = pt + n * _RAY_OFFSET
            bp = _blocked(shape, start, p, length)
            bm = _blocked(shape, start, p * -1.0, length)
            plus += bp
            minus += bm
            both += bp and bm
        count = max(len(samples), 1)
        faces.append({"index": i, "blocked_plus": plus / count,
                      "blocked_minus": minus / count, "samples": len(samples)})
        if both:
            undercut.append(i)
    return {"faces": faces, "undercut": sorted(undercut)}


def _edge_faces(shape, edge):
    """Distinct faces of ``shape`` adjacent to ``edge``, in face order."""
    found = shape.ancestorsOfType(edge, Part.Face)
    distinct = []
    for f in found:
        if not any(f.isSame(g) for g in distinct):
            distinct.append(f)
    return distinct


def _edge_drafts(face, edge, p, fractions=(0.25, 0.5, 0.75)):
    a, b = edge.FirstParameter, edge.LastParameter
    out = []
    for t in fractions:
        pt = edge.valueAt(a + t * (b - a))
        u, v = face.Surface.parameter(pt)
        out.append(SA.draft_angle(face, u, v, p))
    return out


def parting_edges(shape, pull, min_draft=1.0):
    """Sorted indices of edges where the draft changes sign.

    An edge qualifies when it has two distinct adjacent faces and, at each of
    3 points (1/4, 1/2, 3/4 of the edge, each face evaluated at the point on
    its surface closest to the edge point), one face reads at least
    ``min_draft`` and the other at most ``-min_draft``.
    """
    p = _check(shape, pull)
    out = []
    for i, edge in enumerate(shape.Edges, start=1):
        fs = _edge_faces(shape, edge)
        if len(fs) != 2:
            continue
        try:
            d0 = _edge_drafts(fs[0], edge, p)
            d1 = _edge_drafts(fs[1], edge, p)
        except Exception:
            continue
        lim = min_draft - _EPS
        if all((a >= lim and b <= -lim) or (a <= -lim and b >= lim) for a, b in zip(d0, d1)):
            out.append(i)
    return sorted(out)


def _components(edges):
    """Group edges into connected chains by shared vertices (input order kept)."""
    parent = list(range(len(edges)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    owner = {}
    for k, e in enumerate(edges):
        for v in e.Vertexes:
            bucket = owner.setdefault(v.hashCode(), [])
            for other_k, other_v in bucket:
                if v.isSame(other_v):
                    parent[find(k)] = find(other_k)
            bucket.append((k, v))
    groups = {}
    for k in range(len(edges)):
        groups.setdefault(find(k), []).append(k)
    return sorted(groups.values(), key=lambda g: g[0])


def _is_planar(wire):
    pts = [v.Point for v in wire.Vertexes]
    for e in wire.Edges:
        a, b = e.FirstParameter, e.LastParameter
        pts += [e.valueAt(a + t * (b - a)) for t in (0.25, 0.5, 0.75)]
    p0 = pts[0]
    p1 = max(pts, key=lambda q: (q - p0).Length)
    best, normal = 0.0, None
    for q in pts:
        c = (p1 - p0).cross(q - p0)
        if c.Length > best:
            best, normal = c.Length, c
    if normal is None or best < 1e-9:
        return True
    normal = normal * (1.0 / normal.Length)
    return all(abs((q - p0).dot(normal)) <= _PLANAR_TOL for q in pts)


def parting_line(shape, pull, min_draft=1.0):
    """Parting edges chained into wires.

    Returns ``edges`` (as ``parting_edges``), ``wires`` (``Part.Wire`` per
    connected chain, ordered by lowest edge index), ``closed`` (bool per wire),
    ``planar`` (bool per wire: every vertex, and 3 points per edge, within
    1e-6 mm of one plane) and ``length`` (float per wire).
    """
    idx = parting_edges(shape, pull, min_draft)
    all_edges = shape.Edges
    edges = [all_edges[i - 1] for i in idx]
    wires, closed, planar, length = [], [], [], []
    for group in _components(edges):
        chain = [edges[k] for k in group]
        try:
            wire = Part.Wire(Part.__sortEdges__(chain))
        except Exception:
            wire = Part.Wire(chain)
        wires.append(wire)
        closed.append(bool(wire.isClosed()))
        planar.append(_is_planar(wire))
        length.append(float(wire.Length))
    return {"edges": idx, "wires": wires, "closed": closed, "planar": planar, "length": length}
