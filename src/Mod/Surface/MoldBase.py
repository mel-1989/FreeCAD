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

"""Mould-base components: standard pins, guide pillars and bushes, and a plate stack around a core and cavity.

A pure-Python layer over the OCCT and FreeCAD Part API (solids, booleans). It
builds the plates and parts of a conventional two-plate mould base around the
two solids of a core and cavity split (``MoldTooling.split_block``): clamp
plates, A and B plates, support plate, rails, ejector retainer and base plate,
four guide pillars (three equal, one smaller so the halves only close one way
round), their bushes, four return pins and the ejector pins. Distances are in
mm. Nothing here modifies its inputs.

Sources of the tables (values only, nothing else taken from them):

* Ejector and return pin shank, head diameter and head thickness, and the
  stock lengths: the public catalogue page of a mould-component vendor,
  https://uk.misumi-ec.com/pdf/mold/0401_P005-P006.pdf (a pin of the
  DIN 1530 type; DIN 1530 / ISO 6751 give the same shank and head series for
  shanks 2 to 20).
* Guide pillar diameters, guide bush outside diameters and the limit
  deviations: the public catalogue page
  https://uk.misumi-ec.com/pdf/mold/Mold-din_en_202407_024-025.pdf; the bush
  outside series (14 20 26 30 42 54) is also listed by the plate configurator at
  https://www.meusburger.com/en-gb/mould-making/mould-bases/f-p-lengthwise-mould-bases
* Fits: ISO 286-1 and ISO 286-2 fundamental deviations and IT grades for g6
  and H7 in the size ranges over 10 up to 18, over 18 up to 30 and over 30
  up to 50.
* The odd pillar rule (one pillar one size smaller) and the plate stack are
  generic mould-base construction practice.

Conventions
-----------
Frame
    Everything is built in the pull frame of ``MoldTooling._frame(pull)`` (Z is
    the pull, X is global X projected, Y is Z cross X), with the origin at the
    centre of the inserts' footprint and, in Z, the parting plane (the lowest
    point of the cavity along the pull), then placed back.
Pin length
    The overall length, head included, from the head's outer face to the tip.
Nominal geometry
    Press fits are holes of equal radius; sliding holes are 0.05 mm (ejector
    pins) and 0.5 mm (return pins) larger in radius. Fits are data only
    (``guide_fit``).
"""

import functools
import json
import math
import os

import FreeCAD
import Part

import MoldTooling as MT

__all__ = [
    "MoldBaseError",
    "EJECTOR_PIN",
    "PIN_LENGTHS",
    "PILLAR_DIAMETERS",
    "BUSH_OUTSIDE",
    "ODD_PILLAR",
    "PLATE_SIZES",
    "standard_pin",
    "guide_pillar",
    "guide_bush",
    "guide_fit",
    "stock_length",
    "mould_base",
    "makeMouldBase",
    "bom_rows",
]

V = FreeCAD.Vector

# shank diameter D1 -> (head diameter D2, head thickness H); source A, see the module docstring
EJECTOR_PIN = {
    2: (4, 2),
    2.5: (5, 2),
    3: (6, 3),
    3.5: (7, 3),
    4: (8, 3),
    5: (10, 3),
    6: (12, 5),
    8: (14, 5),
    10: (16, 5),
    12: (18, 7),
    16: (22, 7),
    20: (26, 8),
}
PIN_LENGTHS = (100, 125, 160, 200, 250, 315, 400, 500, 630, 800, 1000)
# source C: guide pillar series (16 has no bush row and is left out)
PILLAR_DIAMETERS = (14, 15, 18, 20, 22, 24, 30, 32, 40)
# guide bush bore -> outside diameter; source C, outside series confirmed by a second source
BUSH_OUTSIDE = {14: 20, 15: 20, 18: 26, 20: 26, 22: 30, 24: 30, 30: 42, 32: 42, 40: 54}
# main pillar diameter -> the odd pillar: the next smaller diameter in the series
ODD_PILLAR = {15: 14, 18: 15, 20: 18, 22: 20, 24: 22, 30: 24, 32: 30, 40: 32}
PLATE_SIZES = (156, 196, 246, 296, 346, 396)

_PLATE_ORDER = (
    "clamp_top",
    "a_plate",
    "b_plate",
    "support",
    "rail_neg_x",
    "rail_pos_x",
    "retainer",
    "ejector_base",
    "clamp_bottom",
)
_DENSITY = 7.85e-6  # kg per mm^3, steel
_EJECTOR_SLIDE = 0.05  # radial clearance of an ejector pin hole
_RETURN_SLIDE = 0.5  # radial clearance of a return pin hole
_WALL = 2.0  # least wall between holes, pockets and edges
_FOOT_TOL = 1e-6
_RETURN_INSET = 2.0  # return pins sit this much inside the retainer-tangent position, so the counterbore keeps a 2 mm wall
_HEAD_GAP = 0.2  # least wall between two pin head counterbores
_COS_1DEG = math.cos(math.radians(1.0))
# keys of WeldBOM.KEYS, copied so that no Weldment import is needed (a test compares them)
_BOM_KEYS = (
    "item", "kind", "description", "family", "size", "length_mm", "total_length_mm", "quantity",
    "mass_each_kg", "mass_kg", "material", "start_angle_deg", "end_angle_deg", "document",
)


class MoldBaseError(ValueError):
    """A guard of the mould base fired; the message names the cause."""


def _boundary(fn):
    """Wrap kernel failures of a public function in ``MoldBaseError``."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except ValueError:
            raise
        except Exception as exc:
            raise MoldBaseError(f"{fn.__name__}: {type(exc).__name__}: {exc}") from exc

    return wrapper


# ---------------------------------------------------------------------------
# checks
# ---------------------------------------------------------------------------


def _num(value, what):
    try:
        x = float(value)
    except (TypeError, ValueError):
        raise MoldBaseError(f"{what}: must be a number, got {value!r}") from None
    if not math.isfinite(x):
        raise MoldBaseError(f"{what}: must be finite, got {value!r}")
    return x


def _positive(value, what):
    x = _num(value, what)
    if x <= 0.0:
        raise MoldBaseError(f"{what}: must be greater than 0, got {value!r}")
    return x


def _pin_row(d1, what):
    x = _num(d1, what)
    if x not in EJECTOR_PIN:
        raise MoldBaseError(f"{what}: {d1!r} is not in the pin series {sorted(EJECTOR_PIN)}")
    return x


def _series(d, what):
    x = _num(d, what)
    if x not in BUSH_OUTSIDE:
        raise MoldBaseError(f"{what}: {d!r} is not in the guide series {list(PILLAR_DIAMETERS)}")
    return x


def _solid(shape, what):
    if shape.isNull() or len(shape.Solids) != 1:
        raise MoldBaseError(f"{what}: the result is not one solid")
    return shape.Solids[0]


# ---------------------------------------------------------------------------
# components
# ---------------------------------------------------------------------------


def stock_length(length):
    """The smallest stock pin length at least ``length``; ``MoldBaseError`` above the longest."""
    x = _num(length, "length")
    for stock in PIN_LENGTHS:
        if x <= stock + 1e-9:
            return stock
    raise MoldBaseError(f"length: {length!r} is above the longest stock pin ({PIN_LENGTHS[-1]})")


@_boundary
def standard_pin(d1, length, cut=False):
    """A stepped pin along +Z: head z 0 to H (diameter D2), shank z H to ``length`` (diameter ``d1``).

    ``length`` is a stock length, or with ``cut=True`` any value from H + 5 to
    1000. The head corner radius is not modelled."""
    d1 = _pin_row(d1, "d1")
    d2, h = EJECTOR_PIN[d1]
    ln = _num(length, "length")
    if cut:
        if not (h + 5 <= ln <= PIN_LENGTHS[-1]):
            raise MoldBaseError(f"length: a cut pin needs {h + 5} to {PIN_LENGTHS[-1]}, got {length!r}")
    elif ln not in PIN_LENGTHS:
        raise MoldBaseError(f"length: {length!r} is not a stock length {list(PIN_LENGTHS)}")
    head = Part.makeCylinder(d2 / 2.0, h, V(0, 0, 0), V(0, 0, 1))
    shank = Part.makeCylinder(d1 / 2.0, ln - h, V(0, 0, h), V(0, 0, 1))
    return _solid(head.fuse(shank).removeSplitter(), "standard_pin")


@_boundary
def guide_pillar(d, length):
    """A plain cylinder of diameter ``d`` (from the guide series), z 0 to ``length``, along +Z."""
    d = _series(d, "d")
    ln = _positive(length, "length")
    return Part.makeCylinder(d / 2.0, ln, V(0, 0, 0), V(0, 0, 1)).Solids[0]


@_boundary
def guide_bush(bore, length):
    """A tube along +Z from z 0 to ``length``: the series outside diameter, ``bore`` inside."""
    bore = _series(bore, "bore")
    ln = _positive(length, "length")
    outer = Part.makeCylinder(BUSH_OUTSIDE[bore] / 2.0, ln, V(0, 0, 0), V(0, 0, 1))
    inner = Part.makeCylinder(bore / 2.0, ln, V(0, 0, 0), V(0, 0, 1))
    return _solid(outer.cut(inner), "guide_bush")


def guide_fit(d):
    """Limit deviations and clearances of a g6 pillar in an H7 bore (ISO 286), micrometres.

    Size ranges: over 10 up to and including 18, over 18 up to and including
    30, over 30 up to and including 50."""
    d = _series(d, "d")
    if d <= 18:
        es, ei, hi = -6, -17, 18
    elif d <= 30:
        es, ei, hi = -7, -20, 21
    else:
        es, ei, hi = -9, -25, 25
    return {
        "pillar_um": (es, ei),
        "bore_um": (hi, 0),
        "min_clearance_um": 0 - es,
        "max_clearance_um": hi - ei,
    }


# ---------------------------------------------------------------------------
# build helpers (pull frame)
# ---------------------------------------------------------------------------


def _box(x0, x1, y0, y1, z0, z1):
    return Part.makeBox(x1 - x0, y1 - y0, z1 - z0, V(x0, y0, z0))


def _cyl(r, z0, z1, x, y):
    return Part.makeCylinder(r, z1 - z0, V(x, y, z0), V(0, 0, 1))


def _drill(shape, tools):
    return shape.cut(Part.makeCompound(tools)) if tools else shape


def _circle_rect_gap(x, y, r, x0, x1, y0, y1):
    """Distance from a circle to a rectangle (0 when they overlap)."""
    dx = max(x0 - x, 0.0, x - x1)
    dy = max(y0 - y, 0.0, y - y1)
    return max(math.hypot(dx, dy) - r, 0.0) if (dx or dy) else 0.0


def _frame_matrix(pull, origin):
    """Pull-frame coordinates (origin shifted to ``origin`` in the frame) to global ones."""
    m = MT._frame(pull)
    out = FreeCAD.Matrix(m)
    out.move(m.multiply(origin))
    return out


class _Ext:
    """Exact extents of a shape along the axes (a plain record)."""

    def __init__(self, lo, hi):
        self.XMin, self.YMin, self.ZMin = lo
        self.XMax, self.YMax, self.ZMax = hi


def _exact_extent(shape):
    """Exact extremes of ``shape`` along X, Y and Z.

    The vertices' extremes, refined for non-planar faces: the distance from the shape to a plane
    placed beyond its bounding box gives the true extreme (a domed top is not underestimated).
    ``BoundBox`` is not used: OCCT pads it by about 1e-7 mm."""
    pts = [v.Point for v in shape.Vertexes]
    if not pts:
        raise MoldBaseError("insert: the shape has no vertices")
    lo = [min(p[i] for p in pts) for i in range(3)]
    hi = [max(p[i] for p in pts) for i in range(3)]
    if any(f.Surface.TypeId != "Part::GeomPlane" for f in shape.Faces):
        bb = shape.BoundBox
        span = 4.0 * (bb.DiagonalLength + 1.0)
        c = bb.Center
        for i in range(3):
            for sign in (1.0, -1.0):
                bound = (bb.XMax, bb.YMax, bb.ZMax)[i] if sign > 0 else (bb.XMin, bb.YMin, bb.ZMin)[i]
                at = bound + sign * 1.0
                j, k = [n for n in range(3) if n != i]
                corners = []
                for sj, sk in ((-1, -1), (1, -1), (1, 1), (-1, 1), (-1, -1)):
                    pt = [c.x, c.y, c.z]
                    pt[i] = at
                    pt[j] += sj * span
                    pt[k] += sk * span
                    corners.append(V(*pt))
                plane = Part.Face(Part.makePolygon(corners))
                d = shape.distToShape(plane)[0]
                ext = at - sign * d
                if sign > 0 and ext > hi[i] + 1e-7:
                    hi[i] = ext
                elif sign < 0 and ext < lo[i] - 1e-7:
                    lo[i] = ext
    return _Ext(lo, hi)


def _insert_box(shape, what):
    one = shape.Solids if hasattr(shape, "Solids") else []
    if not isinstance(shape, Part.Shape) or shape.isNull() or len(one) != 1:
        raise MoldBaseError(f"{what}: must hold exactly one solid")
    return one[0]


def _check_walls(label, circles, rects, edge):
    """``circles`` are (x, y, r, name); every circle keeps ``_WALL`` to the others, the rectangles and the
    plate edge. A refusal names the plate and the parts (``guide pillar 1``, ``return pin 3``)."""
    for i, (x, y, r, name) in enumerate(circles):
        if edge - abs(x) - r < _WALL or edge - abs(y) - r < _WALL:
            raise MoldBaseError(f"{label}: {name} hole is closer than {_WALL:g} mm to the plate edge (plate too small)")
        for (x0, x1, y0, y1) in rects:
            if _circle_rect_gap(x, y, r, x0, x1, y0, y1) < _WALL:
                raise MoldBaseError(f"{label}: {name} hole is closer than {_WALL:g} mm to the pocket (plate too small)")
        for (x2, y2, r2, name2) in circles[i + 1:]:
            if math.hypot(x - x2, y - y2) - r - r2 < _WALL:
                raise MoldBaseError(f"{label}: {name} and {name2} holes are closer than {_WALL:g} mm wall to wall")


def _accepts_point(core_local, p):
    """The point lies on a core face (1e-6 mm) whose normal there is within 1 degree of +Z."""
    vtx = Part.Vertex(p)
    for f in core_local.Faces:
        bb = f.BoundBox
        if not (bb.XMin - 1e-6 <= p.x <= bb.XMax + 1e-6 and bb.YMin - 1e-6 <= p.y <= bb.YMax + 1e-6
                and bb.ZMin - 1e-6 <= p.z <= bb.ZMax + 1e-6):
            continue
        if f.distToShape(vtx)[0] > 1e-6:
            continue
        u, v = f.Surface.parameter(p)
        n = f.normalAt(u, v)
        if n.z >= _COS_1DEG * n.Length:
            return True
    return False


# ---------------------------------------------------------------------------
# the stack
# ---------------------------------------------------------------------------


@_boundary
def mould_base(core, cavity, pull, plate_size=None, a_thickness=46, b_thickness=36, clamp_thickness=26,
               support_thickness=26, rail_width=28, ejector_plate_thickness=16, stroke=None, pillar_d=20,
               ejector_points=(), ejector_d=4.0, return_d=10.0):
    """The mould base around ``core`` and ``cavity`` (one solid each) for the pull direction ``pull``.

    Returns a dict: ``plates`` (name to solid, in ``_PLATE_ORDER``), ``core`` (with the ejector pin
    holes), ``cavity``, ``pillars``, ``bushes``, ``return_pins``, ``ejector_pins`` (lists of solids),
    ``stroke``, ``rail_height``, ``plate_size``, ``pillar_length``, ``ejector_lengths``,
    ``ejector_stock``, ``return_length``, ``return_stock`` and ``frame``. All solids are in global
    coordinates; the inputs are not modified."""
    # ---- parameters
    a = _positive(a_thickness, "a_thickness")
    b = _positive(b_thickness, "b_thickness")
    cl = _positive(clamp_thickness, "clamp_thickness")
    sp = _positive(support_thickness, "support_thickness")
    rw = _positive(rail_width, "rail_width")
    et = _positive(ejector_plate_thickness, "ejector_plate_thickness")
    pillar_d = _series(pillar_d, "pillar_d")
    if pillar_d not in ODD_PILLAR:
        raise MoldBaseError(f"pillar_d: {pillar_d:g} has no smaller odd pillar and cannot be a main diameter")
    odd_d = ODD_PILLAR[pillar_d]
    ej_d = _pin_row(ejector_d, "ejector_d")
    rt_d = _pin_row(return_d, "return_d")
    ej_d2, ej_h = EJECTOR_PIN[ej_d]
    rt_d2, rt_h = EJECTOR_PIN[rt_d]
    if et < max(ej_h, rt_h) + 1.0:
        raise MoldBaseError("ejector_plate_thickness: too thin for the pin heads")
    if stroke is not None:
        stroke = _positive(stroke, "stroke")
    if plate_size is not None:
        plate_size = _num(plate_size, "plate_size")
        if plate_size not in PLATE_SIZES:
            raise MoldBaseError(f"plate_size: {plate_size:g} is not in the plate sizes {list(PLATE_SIZES)}")
    pv = V(pull)
    if not all(math.isfinite(c) for c in (pv.x, pv.y, pv.z)) or pv.Length == 0.0:
        raise MoldBaseError("pull: must be a finite, non-zero vector")
    pts = [V(p) for p in ejector_points]

    # ---- inputs, in the frame
    core_g = _insert_box(core, "core")
    cav_g = _insert_box(cavity, "cavity")
    m0 = MT._frame(pv)
    inv0 = m0.inverse()
    cb = _exact_extent(core_g.transformed(inv0))
    vb = _exact_extent(cav_g.transformed(inv0))
    if (abs(cb.XMin - vb.XMin) > _FOOT_TOL or abs(cb.XMax - vb.XMax) > _FOOT_TOL
            or abs(cb.YMin - vb.YMin) > _FOOT_TOL or abs(cb.YMax - vb.YMax) > _FOOT_TOL):
        raise MoldBaseError("core and cavity: the footprints differ in the pull frame")
    cx = 0.5 * (cb.XMin + cb.XMax)
    cy = 0.5 * (cb.YMin + cb.YMax)
    zp = vb.ZMin
    fx = cb.XMax - cb.XMin
    fy = cb.YMax - cb.YMin
    hx, hy = 0.5 * fx, 0.5 * fy
    core_top = max(0.0, cb.ZMax - zp)
    core_bottom = cb.ZMin - zp  # negative: depth of the B pocket
    cav_top = vb.ZMax - zp
    if core_bottom >= 0.0:
        raise MoldBaseError("core: lies above the parting plane")
    if cav_top <= 0.0:
        raise MoldBaseError("cavity: has no height above the parting plane")
    if cav_top > a - 10.0:
        raise MoldBaseError("a_thickness: the cavity pocket is deeper than the plate thickness minus 10 mm")
    if -core_bottom > b - 10.0:
        raise MoldBaseError("b_thickness: the core pocket is deeper than the plate thickness minus 10 mm")
    if stroke is None:
        stroke = core_top + 5.0
    elif stroke < core_top - 1e-9:
        raise MoldBaseError("stroke: below the core's height above the parting plane")
    if plate_size is None:
        need = max(fx, fy) + 100.0
        sizes = [s for s in PLATE_SIZES if s >= need]
        if not sizes:
            raise MoldBaseError("plate_size: the inserts need a plate above the largest plate size")
        plate_size = sizes[0]
    W = float(plate_size)
    hw = W / 2.0

    # ---- levels
    rail_h = stroke + 2.0 * et
    z_sup0 = -b - sp  # bottom of the support plate
    z_rail0 = z_sup0 - rail_h
    z_ret0 = z_rail0 + et  # bottom of the retainer, where the pin heads sit
    z_ret1 = z_ret0 + et
    if z_ret0 - z_rail0 != et:  # keep the arithmetic explicit
        raise MoldBaseError("internal: ejector plate levels")

    # ---- layout of guide and return parts
    bush_od = BUSH_OUTSIDE[pillar_d]
    e = hw - (bush_od / 2.0 + 7.0)
    corners = ((e, e), (-e, e), (-e, -e), (e, -e))
    pil_d = [pillar_d, pillar_d, odd_d, pillar_d]
    pil_od = [BUSH_OUTSIDE[d] for d in pil_d]
    q = hw - rw - 2.0 - rt_d2 / 2.0 - _RETURN_INSET
    if q <= 0.0:
        raise MoldBaseError("plate_size: too small for the rails and the return pins")
    rcorners = ((q, q), (-q, q), (-q, -q), (q, -q))
    ret_x = hw - rw - 2.0  # half span of the retainer in X
    if ret_x <= 0.0:
        raise MoldBaseError("rail_width: the rails leave no room for the ejector plates")

    pocket_a = (-hx, hx, -hy, hy)
    pocket_b = (-hx, hx, -hy, hy)
    ret_r = rt_d / 2.0 + _RETURN_SLIDE
    pillar_names = [f"guide pillar {i}" for i in range(1, 5)]
    bush_names = [f"guide bush {i}" for i in range(1, 5)]
    return_names = [f"return pin {i}" for i in range(1, 5)]
    _check_walls(
        "a_plate", [(x, y, od / 2.0, n) for (x, y), od, n in zip(corners, pil_od, bush_names)], [pocket_a], hw
    )
    _check_walls(
        "b_plate",
        [(x, y, d / 2.0, n) for (x, y), d, n in zip(corners, pil_d, pillar_names)]
        + [(x, y, ret_r, n) for (x, y), n in zip(rcorners, return_names)],
        [pocket_b],
        hw,
    )
    _check_walls("support", [(x, y, ret_r, n) for (x, y), n in zip(rcorners, return_names)], [], hw)

    # ---- ejector points
    core_local = core_g.transformed(inv0)
    shift = V(cx, cy, zp)
    core_local = core_local.translated(V(-cx, -cy, -zp))
    ejectors = []  # (x, y, z_tip)
    for p in pts:
        lp = inv0.multiply(p) - shift
        if not all(math.isfinite(c) for c in (lp.x, lp.y, lp.z)):
            raise MoldBaseError("ejector_points: a point is not finite")
        hole_r = ej_d / 2.0 + _EJECTOR_SLIDE
        if (hx - abs(lp.x) - hole_r < 1.0) or (hy - abs(lp.y) - hole_r < 1.0):
            raise MoldBaseError("ejector_points: a hole would lie closer than 1 mm to the core's edge")
        if not _accepts_point(core_local, lp):
            raise MoldBaseError("ejector_points: a point is not on a core face that faces the pull")
        if abs(lp.x) + ej_d2 / 2.0 + 1.0 > ret_x:
            raise MoldBaseError("ejector_points: a pin head would not fit in the retainer")
        ejectors.append((lp.x, lp.y, lp.z))
    for i, (x, y, _) in enumerate(ejectors):
        for (x2, y2, _) in ejectors[i + 1:]:
            if math.hypot(x - x2, y - y2) - ej_d2 < _HEAD_GAP:
                raise MoldBaseError("ejector_points: two pin heads would overlap")
        for (rx, ry) in rcorners:
            if math.hypot(x - rx, y - ry) - ej_d2 / 2.0 - rt_d2 / 2.0 < _HEAD_GAP:
                raise MoldBaseError("ejector_points: a pin head would meet a return pin head")

    ej_len = [z - z_ret0 for (_, _, z) in ejectors]
    for ln in ej_len:
        if ln < ej_h + 5.0:
            raise MoldBaseError("ejector_points: a pin would be shorter than its head plus 5 mm")
    ej_stock = [stock_length(ln) for ln in ej_len]
    ret_len = 0.0 - z_ret0
    ret_stock = stock_length(ret_len)
    if ret_len < rt_h + 5.0:
        raise MoldBaseError("stroke: the return pins would be shorter than their head plus 5 mm")
    pillar_len = b + a - 10.0

    # ---- solids in the local frame
    parts = {}
    parts["clamp_top"] = _box(-hw, hw, -hw, hw, a, a + cl)
    A = _box(-hw, hw, -hw, hw, 0.0, a).cut(_box(-hx, hx, -hy, hy, -1.0, cav_top))
    A = _drill(A, [_cyl(od / 2.0, -1.0, a + 1.0, x, y) for (x, y), od in zip(corners, pil_od)])
    parts["a_plate"] = A
    B = _box(-hw, hw, -hw, hw, -b, 0.0).cut(_box(-hx, hx, -hy, hy, core_bottom, 1.0))
    tools = [_cyl(d / 2.0, -b - 1.0, 1.0, x, y) for (x, y), d in zip(corners, pil_d)]
    tools += [_cyl(ret_r, -b - 1.0, 1.0, x, y) for (x, y) in rcorners]
    ej_r = ej_d / 2.0 + _EJECTOR_SLIDE
    tools += [_cyl(ej_r, -b - 1.0, 1.0, x, y) for (x, y, _) in ejectors]
    parts["b_plate"] = _drill(B, tools)
    S = _box(-hw, hw, -hw, hw, z_sup0, -b)
    tools = [_cyl(ret_r, z_sup0 - 1.0, -b + 1.0, x, y) for (x, y) in rcorners]
    tools += [_cyl(ej_r, z_sup0 - 1.0, -b + 1.0, x, y) for (x, y, _) in ejectors]
    parts["support"] = _drill(S, tools)
    parts["rail_neg_x"] = _box(-hw, -hw + rw, -hw, hw, z_rail0, z_sup0)
    parts["rail_pos_x"] = _box(hw - rw, hw, -hw, hw, z_rail0, z_sup0)
    R = _box(-ret_x, ret_x, -hw, hw, z_ret0, z_ret1)
    tools = []
    for (x, y) in rcorners:
        tools.append(_cyl(rt_d / 2.0, z_ret0 - 1.0, z_ret1 + 1.0, x, y))
        tools.append(_cyl(rt_d2 / 2.0, z_ret0 - 1.0, z_ret0 + rt_h, x, y))
    for (x, y, _) in ejectors:
        tools.append(_cyl(ej_d / 2.0, z_ret0 - 1.0, z_ret1 + 1.0, x, y))
        tools.append(_cyl(ej_d2 / 2.0, z_ret0 - 1.0, z_ret0 + ej_h, x, y))
    parts["retainer"] = _drill(R, tools)
    parts["ejector_base"] = _box(-ret_x, ret_x, -hw, hw, z_rail0, z_ret0)
    parts["clamp_bottom"] = _box(-hw, hw, -hw, hw, z_rail0 - cl, z_rail0)

    pillars = [guide_pillar(d, pillar_len).translated(V(x, y, -b)) for (x, y), d in zip(corners, pil_d)]
    bushes = [guide_bush(d, a).translated(V(x, y, 0.0)) for (x, y), d in zip(corners, pil_d)]
    rets = [standard_pin(rt_d, ret_len, cut=True).translated(V(x, y, z_ret0)) for (x, y) in rcorners]
    ejs = [standard_pin(ej_d, ln, cut=True).translated(V(x, y, z_ret0)) for (x, y, _), ln in zip(ejectors, ej_len)]

    # ---- back to global
    mt = _frame_matrix(pv, shift)

    def place(s):
        return s.transformed(mt)

    core_out = core_g.copy()
    if ejectors:
        holes = [place(_cyl(ej_r, core_bottom - 1.0, z + 1.0, x, y)) for (x, y, z) in ejectors]
        core_out = _solid(core_g.cut(Part.makeCompound(holes)), "core")
    plates = {k: _solid(place(parts[k]), k) for k in _PLATE_ORDER}
    for k, s in plates.items():
        if not s.isValid():
            raise MoldBaseError(f"{k}: the plate is not a valid solid")
    return {
        "plates": plates,
        "core": core_out,
        "cavity": cav_g.copy(),
        "pillars": [place(s) for s in pillars],
        "bushes": [place(s) for s in bushes],
        "return_pins": [place(s) for s in rets],
        "ejector_pins": [place(s) for s in ejs],
        "stroke": stroke,
        "rail_height": rail_h,
        "plate_size": W,
        "pillar_length": pillar_len,
        "ejector_lengths": ej_len,
        "ejector_stock": ej_stock,
        "return_length": ret_len,
        "return_stock": ret_stock,
        "frame": {
            "origin": [mt.A14, mt.A24, mt.A34],
            "x": [mt.A11, mt.A21, mt.A31],
            "y": [mt.A12, mt.A22, mt.A32],
            "z": [mt.A13, mt.A23, mt.A33],
            "matrix": list(mt.A),
        },
    }


# ---------------------------------------------------------------------------
# document object
# ---------------------------------------------------------------------------

# parameter -> (property, kind, default) ; kind L = length, V = vector list
_PARAMS = (
    ("plate_size", "PlateSize", "L", 0.0),
    ("a_thickness", "AThickness", "L", 46.0),
    ("b_thickness", "BThickness", "L", 36.0),
    ("clamp_thickness", "ClampThickness", "L", 26.0),
    ("support_thickness", "SupportThickness", "L", 26.0),
    ("rail_width", "RailWidth", "L", 28.0),
    ("ejector_plate_thickness", "EjectorPlateThickness", "L", 16.0),
    ("stroke", "Stroke", "L", 0.0),
    ("pillar_d", "PillarD", "L", 20.0),
    ("ejector_points", "EjectorPoints", "V", None),
    ("ejector_d", "EjectorD", "L", 4.0),
    ("return_d", "ReturnD", "L", 10.0),
)
_AUTO = ("plate_size", "stroke")  # a property value of 0 means automatic


@_boundary
def project_to_core(core, pull, point):
    """The point where the line through ``point`` parallel to ``pull`` meets ``core`` furthest along
    ``pull``: the core's top surface under the point, seen from the +pull side, exactly on the surface.
    Everything is in one frame (the caller's). Raises ``MoldBaseError`` when the line misses the core."""
    pv = V(pull)
    if not all(math.isfinite(c) for c in (pv.x, pv.y, pv.z)) or pv.Length == 0.0:
        raise MoldBaseError("pull: must be a finite, non-zero vector")
    pv.normalize()
    p = V(point)
    if not all(math.isfinite(c) for c in (p.x, p.y, p.z)):
        raise MoldBaseError("point: must be finite")
    if not isinstance(core, Part.Shape) or core.isNull() or not core.Solids:
        raise MoldBaseError("core: must hold a solid")
    bb = core.BoundBox
    length = 2.0 * (bb.DiagonalLength + (p - bb.Center).Length) + 1.0
    line = Part.LineSegment(p + pv * length, p - pv * length).toShape()
    common = core.common(line)
    best = None
    for v in common.Vertexes:
        t = v.Point.dot(pv)
        if best is None or t > best[0]:
            best = (t, v.Point)
    if best is None:
        raise MoldBaseError("point: the line along the pull misses the core")
    return V(best[1])


@_boundary
def fitting_pillar_sizes(core, cavity, pull, **params):
    """Every main guide pillar diameter (ascending) for which ``mould_base`` with ``params`` raises no
    ``MoldBaseError``. ``pillar_d`` is not a parameter here."""
    if "pillar_d" in params:
        raise MoldBaseError("pillar_d: not a parameter of fitting_pillar_sizes, it is what it returns")
    out = []
    for d in PILLAR_DIAMETERS:
        if d not in ODD_PILLAR:
            continue
        try:
            mould_base(core, cavity, pull, pillar_d=d, **params)
        except MoldBaseError:
            continue
        out.append(d)
    return out


def _flat(res):
    """The ``Shape`` solids of a ``mould_base`` result in the feature's order."""
    out = [res["plates"][k] for k in _PLATE_ORDER]
    out += [res["core"], res["cavity"]]
    out += res["pillars"] + res["bushes"] + res["return_pins"] + res["ejector_pins"]
    return out


def _report(res):
    keys = ("stroke", "rail_height", "plate_size", "pillar_length", "ejector_lengths", "ejector_stock",
            "return_length", "return_stock", "frame")
    return {k: res[k] for k in keys}


def _source_solids(obj):
    src = obj.Source
    if src is None or not hasattr(src, "Shape") or src.Shape.isNull():
        raise MoldBaseError("source: the source object has no shape")
    solids = src.Shape.Solids
    if len(solids) != 2:
        raise MoldBaseError("source: the shape must hold exactly two solids, core first and cavity second")
    return solids[0], solids[1]


class MouldBase:
    """Proxy of the mould base feature: the stack as one compound plus a JSON ``Report``."""

    def __init__(self, obj):
        obj.Proxy = self
        obj.addProperty("App::PropertyLink", "Source", "Mold", "Object whose shape holds the core and then the cavity")
        obj.addProperty("App::PropertyVector", "Pull", "Mold", "Pull direction of the mould")
        docs = {
            "PlateSize": "Plate width and length (0 picks the smallest standard size that fits)",
            "AThickness": "Thickness of the cavity plate",
            "BThickness": "Thickness of the core plate",
            "ClampThickness": "Thickness of each clamp plate",
            "SupportThickness": "Thickness of the support plate",
            "RailWidth": "Width of each rail",
            "EjectorPlateThickness": "Thickness of the retainer and of the ejector base",
            "Stroke": "Ejector stroke (0 means the core height above the parting plane plus 5)",
            "PillarD": "Main guide pillar diameter",
            "EjectorPoints": "Tip positions of the ejector pins, global coordinates",
            "EjectorD": "Ejector pin shank diameter",
            "ReturnD": "Return pin shank diameter",
        }
        for _, prop, kind, default in _PARAMS:
            if kind == "V":
                obj.addProperty("App::PropertyVectorList", prop, "Mold", docs[prop])
            else:
                obj.addProperty("App::PropertyLength", prop, "Mold", docs[prop])
                setattr(obj, prop, default)
        obj.addProperty("App::PropertyString", "Report", "Mold", "Mould base report as JSON")
        obj.Pull = V(0, 0, 1)
        obj.setEditorMode("Report", 1)

    def _params(self, obj):
        kw = {}
        for name, prop, kind, _ in _PARAMS:
            if kind == "V":
                kw[name] = [V(p) for p in getattr(obj, prop)]
            else:
                val = float(getattr(obj, prop).Value)
                kw[name] = None if (name in _AUTO and val == 0.0) else val
        return kw

    def execute(self, obj):
        core, cavity = _source_solids(obj)
        res = mould_base(core, cavity, V(obj.Pull), **self._params(obj))
        obj.Report = json.dumps(_report(res))
        obj.Shape = Part.makeCompound(_flat(res))

    def onDocumentRestored(self, obj):
        obj.Proxy = self

    def dumps(self):
        return None

    def loads(self, state):
        return None


def makeMouldBase(source, pull=None, doc=None, **params):
    """Add a mould base feature for ``source`` and return it (not yet recomputed).

    ``source`` is an object whose ``Shape`` holds exactly two solids, the core
    first and the cavity second (the core and cavity feature of ``MoldTooling``).
    ``pull`` defaults to the source's ``Pull``. ``params`` are the keyword
    parameters of ``mould_base``. The feature is added to the source's
    container, if any, and built in that container's frame."""
    if pull is None:
        if not hasattr(source, "Pull"):
            raise MoldBaseError("pull: the source has no Pull property, give one")
        pull = source.Pull
    pv = V(pull)
    if not all(math.isfinite(c) for c in (pv.x, pv.y, pv.z)) or pv.Length == 0.0:
        raise MoldBaseError("pull: must be a finite, non-zero vector")
    names = {n for n, _, _, _ in _PARAMS}
    bad = sorted(set(params) - names)
    if bad:
        raise MoldBaseError(f"unknown parameter {bad[0]!r}")
    if doc is None:
        doc = getattr(source, "Document", None) or FreeCAD.ActiveDocument
    obj = doc.addObject("Part::FeaturePython", "MouldBase")
    MouldBase(obj)
    obj.Source = source
    obj.Pull = pv
    for name, prop, kind, _ in _PARAMS:
        if name not in params or params[name] is None:
            continue
        if kind == "V":
            obj.EjectorPoints = [V(p) for p in params[name]]
        else:
            setattr(obj, prop, float(params[name]))
    container = source.getParentGeoFeatureGroup() if hasattr(source, "getParentGeoFeatureGroup") else None
    if container is not None:
        container.addObject(obj)
    if FreeCAD.GuiUp:
        try:
            import MoldGui

            MoldGui.ViewProviderMouldBase(obj.ViewObject)
        except Exception as exc:
            FreeCAD.Console.PrintWarning(f"MoldBase: no view provider attached to {obj.Name}: {exc}\n")
    return obj


# ---------------------------------------------------------------------------
# bill of materials
# ---------------------------------------------------------------------------


def _is_base(obj):
    return getattr(obj, "Proxy", None).__class__.__name__ == "MouldBase"


def _fmt(x):
    return f"{x:.6g}"


def _doc_name(doc):
    fn = (doc.FileName or "").rstrip("/\\")
    if fn:
        base = os.path.basename(fn)
        for suffix in (".FCStd.d", ".FCStd"):
            if base.endswith(suffix):
                return base[: -len(suffix)]
        return base
    return doc.Label


def _feature_parts(obj):
    """(solid, kind, description, family, size, length) for each solid of a mould base feature."""
    rep = json.loads(obj.Report)
    solids = list(obj.Shape.Solids)
    W = rep["plate_size"]
    rw = float(obj.RailWidth.Value)
    et = float(obj.EjectorPlateThickness.Value)
    rail_h = rep["rail_height"]
    ret_w = W - 2.0 * rw - 4.0
    clamp = float(obj.ClampThickness.Value)
    dims = {
        "clamp_top": ("clamp plate", W, W, clamp),
        "a_plate": ("A plate", W, W, float(obj.AThickness.Value)),
        "b_plate": ("B plate", W, W, float(obj.BThickness.Value)),
        "support": ("support plate", W, W, float(obj.SupportThickness.Value)),
        "rail_neg_x": ("rail", rw, W, rail_h),
        "rail_pos_x": ("rail", rw, W, rail_h),
        "retainer": ("ejector retainer plate", ret_w, W, et),
        "ejector_base": ("ejector base plate", ret_w, W, et),
        "clamp_bottom": ("clamp plate", W, W, clamp),
    }
    out = []
    for name, s in zip(_PLATE_ORDER, solids[:9]):
        fam, d1, d2, d3 = dims[name]
        out.append((s, "plate", fam, fam, " x ".join(_fmt(v) for v in (d1, d2, d3)), max(d1, d2, d3)))
    inv = _matrix(rep["frame"]["matrix"]).inverse()
    for fam, s in (("core", solids[9]), ("cavity", solids[10])):
        bb = _exact_extent(s.transformed(inv))
        ext = (bb.XMax - bb.XMin, bb.YMax - bb.YMin, bb.ZMax - bb.ZMin)
        out.append((s, "insert", fam, fam, " x ".join(_fmt(v) for v in ext), max(ext)))
    pd = float(obj.PillarD.Value)
    odd = ODD_PILLAR[pd]
    a = float(obj.AThickness.Value)
    pl = rep["pillar_length"]
    pil_d = [pd, pd, odd, pd]
    for s, d in zip(solids[11:15], pil_d):
        out.append((s, "pillar", "guide pillar", "guide pillar", _fmt(d), pl))
    for s, d in zip(solids[15:19], pil_d):
        out.append((s, "bush", "guide bush", "guide bush", f"{_fmt(d)} x {_fmt(BUSH_OUTSIDE[d])}", a))
    rd = float(obj.ReturnD.Value)
    for s in solids[19:23]:
        out.append((s, "pin", "return pin", "return pin", _fmt(rd), rep["return_length"]))
    ed = float(obj.EjectorD.Value)
    for s, ln in zip(solids[23:], rep["ejector_lengths"]):
        out.append((s, "pin", "ejector pin", "ejector pin", _fmt(ed), ln))
    return out


def _matrix(vals):
    return FreeCAD.Matrix(*vals)


def bom_rows(doc):
    """Bill of materials rows for every mould base feature of ``doc`` (keys of the weldment BOM)."""
    groups = []  # [kind, family, size, length, desc, mass_each, quantity]
    for obj in doc.Objects:
        if not _is_base(obj) or obj.Shape.isNull():
            continue
        for solid, kind, desc, fam, size, length in _feature_parts(obj):
            for g in groups:
                if g[0] == kind and g[1] == fam and g[2] == size and abs(g[3] - length) <= 1e-9:
                    g[6] += 1
                    break
            else:
                groups.append([kind, fam, size, length, desc, solid.Volume * _DENSITY, 1])
    name = _doc_name(doc)
    rows = []
    for n, (kind, fam, size, length, desc, mass, qty) in enumerate(groups, 1):
        row = {
            "item": n,
            "kind": kind,
            "description": desc,
            "family": fam,
            "size": size,
            "length_mm": length,
            "total_length_mm": length * qty,
            "quantity": qty,
            "mass_each_kg": mass,
            "mass_kg": mass * qty,
            "material": "Steel",
            "start_angle_deg": None,
            "end_angle_deg": None,
            "document": name,
        }
        rows.append({k: row[k] for k in _BOM_KEYS})
    return rows
