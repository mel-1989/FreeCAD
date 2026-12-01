# SPDX-License-Identifier: LGPL-2.1-or-later
"""Point witness for solid interference: decides "interfering or not" from sample points, not from a Boolean.

OCCT ``BRepAlgoAPI_Common`` returns 0.0, a negative number or a wrong volume within about 0.1 mm of an axis
intersection with a toroidal face, so a real crossing can be reported as a touch. This module needs only two
placed shapes (the global frame, never ``obj.Shape``): it samples a grid on every face of each shape, keeps
the samples that lie on the face and inside the other shape's bounding box, and reports a hit when a sample
lies inside the other shape by more than ``DEPTH`` mm. Both directions run, with early exit on the first hit.

Behaviour source, public: OCCT ``BRepClass3d_SolidClassifier`` point classification, reached through
``Part.Shape.isInside`` (dev.opencascade.org documentation). The sampler follows the design of the
G17 R157 routing witness; this module imports neither Routing nor Assembly.
"""

import math

import FreeCAD as App
import Part

INSIDE_TOL = 1e-7        # mm, tolerance of Shape.isInside (boundary points are not inside)
DEPTH = 1e-4             # mm, a sample must lie deeper than this inside the other shape
BOX_PAD = 1e-6           # mm, enlargement of the other shape's bounding box
FACE_TOL = 1e-6          # mm, tolerance of Face.isInside (a sample must lie on its face)
SPACING_MAX = 2.0        # mm, cap on the grid's arc-length spacing
SPACING_MIN = 0.25       # mm, floor on the grid's arc-length spacing
BUDGET = 200000          # samples tested per pair before the witness gives up with WitnessBudgetError


class WitnessBudgetError(RuntimeError):
    """The pair needs more samples than the per-pair budget; reported, never a silent miss."""


def has_toroidal_face(shape):
    """True when any face of ``shape`` lies on a torus (where the kernel Boolean is unreliable)."""
    return any(f.Surface.__class__.__name__ == "Toroid" for f in shape.Faces)


def spacing(*shapes):
    """Grid spacing: min(SPACING_MAX, V/A) of the thinner shape, never below SPACING_MIN.

    V/A is the volume over the area; for a thin shell it is half the wall, for a solid it is large and the cap applies.
    """
    step = SPACING_MAX
    for s in shapes:
        area = s.Area
        if area > 0.0:
            step = min(step, abs(s.Volume) / area)
    return max(SPACING_MIN, step)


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
    """UV grid points of ``face`` with arc-length spacing at most ``step``, generated in cells of ``cell`` x ``cell``
    and only for cells that come within ``box``; yields ``(point, u, v)``."""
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
                    yield S.value(u0 + (u1 - u0) * i / nu, v0 + (v1 - v0) * j / nv), u0 + (u1 - u0) * i / nu, v0 + (v1 - v0) * j / nv


class _Target:
    """The shape being tested against: its solids with boxes, and its faces for the depth rule."""

    def __init__(self, shape):
        self.shape = shape
        sols = shape.Solids
        self.solids = [(s, s.BoundBox) for s in sols] if len(sols) > 1 else [(shape, shape.BoundBox)]
        self._faces = None

    def inside(self, p):
        for s, bb in self.solids:
            if bb.XMin - BOX_PAD <= p.x <= bb.XMax + BOX_PAD and bb.YMin - BOX_PAD <= p.y <= bb.YMax + BOX_PAD \
                    and bb.ZMin - BOX_PAD <= p.z <= bb.ZMax + BOX_PAD and s.isInside(p, INSIDE_TOL, False):
                return True
        return False

    def depth_exceeds(self, p, depth):
        if self._faces is None:
            self._faces = Part.Compound(self.shape.Faces)
        return self._faces.distToShape(Part.Vertex(p))[0] > depth


def _one_way(src, tgt, step, counter, budget, depth):
    sb, tb = src.BoundBox, tgt.shape.BoundBox
    lo = App.BoundBox(max(sb.XMin, tb.XMin) - BOX_PAD, max(sb.YMin, tb.YMin) - BOX_PAD, max(sb.ZMin, tb.ZMin) - BOX_PAD,
                      min(sb.XMax, tb.XMax) + BOX_PAD, min(sb.YMax, tb.YMax) + BOX_PAD, min(sb.ZMax, tb.ZMax) + BOX_PAD)
    if lo.XMin > lo.XMax or lo.YMin > lo.YMax or lo.ZMin > lo.ZMax:
        return False
    for f in src.Faces:
        fb = f.BoundBox
        if fb.XMax < lo.XMin or fb.XMin > lo.XMax or fb.YMax < lo.YMin or fb.YMin > lo.YMax \
                or fb.ZMax < lo.ZMin or fb.ZMin > lo.ZMax:
            continue
        for p, _u, _v in _grid(f, lo, step):
            if not (lo.XMin <= p.x <= lo.XMax and lo.YMin <= p.y <= lo.YMax and lo.ZMin <= p.z <= lo.ZMax):
                continue
            counter[0] += 1
            if counter[0] > budget:
                raise WitnessBudgetError(
                    "witness needs more than %d samples at spacing %.3g mm; raise the budget or split the shapes" % (budget, step))
            if not tgt.inside(p):
                continue
            # the grid covers a face's whole parameter rectangle: keep only points on the (trimmed) face itself
            if not f.isInside(p, FACE_TOL, True):
                continue
            if tgt.depth_exceeds(p, depth):
                return True
    return False


def witness(shape_a, shape_b, budget=None, depth=DEPTH):
    """True when a face sample of one placed shape lies deeper than ``depth`` inside the other, in either direction.

    Raises ``WitnessBudgetError`` when the pair needs more than ``budget`` samples.
    """
    budget = BUDGET if budget is None else budget
    step = spacing(shape_a, shape_b)
    counter = [0]
    ta, tb = _Target(shape_a), _Target(shape_b)
    return _one_way(shape_b, ta, step, counter, budget, depth) or _one_way(shape_a, tb, step, counter, budget, depth)
