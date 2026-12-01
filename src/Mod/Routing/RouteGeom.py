# SPDX-License-Identifier: LGPL-2.1-or-later
"""Plan and build a pipe or tube route from points (cad-fork G17 slice 5a).

Public sources: plane geometry of a bend (tangent length R * tan(theta / 2), arc length R * theta),
the dihedral angle between consecutive bend planes (the rotation of a bend table), and the
centreline convention of tube bending (see ``RouteSpec``). The spine is rounded with
``DraftGeomUtils.filletWire`` and the tube is the annulus face swept once along it. No bend
allowance, springback or clash check. Clean room: no piping workbench code was opened.

Conventions

- R is the centreline radius. Vertices are P0..Pn, u_i the unit directions, L_i the segment
  lengths, theta_i the turning angle at P_(i+1), t_i = R * tan(theta_i / 2) the tangent length.
- Cut length = sum L_i - sum 2 t_i + sum R theta_i (centreline length).
- Straights run between tangent points: s_i = L_i - t_(i-1) - t_i.
- Rotation of bend i+1 against bend i is atan2((n_i x n_(i+1)).u_(i+1), n_i.n_(i+1)) in
  (-180, 180], n_i = u_i x u_(i+1) normalised; 0 is a U, 180 an S.
"""

import math

import FreeCAD
import Part

from RouteSpec import RADIUS_MARGIN, RoutingError, _finite, spec_from_dict

V = FreeCAD.Vector

# Two consecutive points closer than this are a duplicate.
DUPLICATE_TOL = 1e-9
# An interior point turning less than this (degrees) is collinear and is merged.
COLLINEAR_DEG = 1e-7
# A turn above this (degrees) is a hairpin.
HAIRPIN_DEG = 179.9
# Relative volume tolerance of the swept tube against its closed form.
VOLUME_TOL = 1e-6


def _vector(p, i):
    try:
        c = (p[0], p[1], p[2])
    except Exception:
        try:
            c = (p.x, p.y, p.z)
        except Exception:
            raise RoutingError("point %d is not a 3D point: %r" % (i + 1, p))
    for x in c:
        if isinstance(x, bool):
            raise RoutingError("point %d coordinate must be a number, not a boolean" % (i + 1))
    try:
        v = V(float(c[0]), float(c[1]), float(c[2]))
    except Exception:
        raise RoutingError("point %d is not a 3D point: %r" % (i + 1, p))
    if not all(math.isfinite(k) for k in (v.x, v.y, v.z)):
        raise RoutingError("point %d has non-finite coordinates" % (i + 1))
    return v


def _turn_deg(a, b, c):
    """Turning angle in degrees at b between a->b and b->c."""
    u = b - a
    w = c - b
    u.normalize()
    w.normalize()
    dot = max(-1.0, min(1.0, u.dot(w)))
    # atan2 of the cross and dot is accurate for the tiny angles the collinear test needs
    return math.degrees(math.atan2(u.cross(w).Length, dot))


def _merge_collinear(pts):
    pts = list(pts)
    changed = True
    while changed and len(pts) > 2:
        changed = False
        for i in range(1, len(pts) - 1):
            if _turn_deg(pts[i - 1], pts[i], pts[i + 1]) < COLLINEAR_DEG:
                del pts[i]
                changed = True
                break
    return pts


def clean_points(pts):
    """Refuse duplicates and a closed path, merge collinear interior points, need two points (``plan_route`` rules)."""
    for i in range(len(pts) - 1):
        if (pts[i + 1] - pts[i]).Length < DUPLICATE_TOL:
            raise RoutingError("points %d and %d are the same point (duplicate)" % (i + 1, i + 2))
    if len(pts) > 2 and (pts[-1] - pts[0]).Length < DUPLICATE_TOL:
        raise RoutingError("the route is closed (first point equals the last); a route is an open path")
    pts = _merge_collinear(pts)
    if len(pts) < 2:
        raise RoutingError("a route needs at least two points")
    return pts


def check_hairpins(thetas):
    """Refuse a turn (radians, one per interior point) above the hairpin limit."""
    for i, th in enumerate(thetas):
        if math.degrees(th) > HAIRPIN_DEG:
            raise RoutingError(
                "the turn at point %d is %.4f degrees, above %.1f (a hairpin)" % (i + 2, math.degrees(th), HAIRPIN_DEG)
            )


def plan_route(points, radius, min_straight=1e-3):
    """Closed-form plan of a route: merged points, angles, tangents, straights, rotations, cut length.

    Checks geometry only (the tube size is not known here). Raises ``RoutingError``."""
    pts = [_vector(p, i) for i, p in enumerate(points)]
    radius = _finite(radius, "radius")
    min_straight = _finite(min_straight, "min_straight")
    if radius <= 0.0:
        raise RoutingError("radius must be positive, got %.6g mm" % radius)
    if min_straight < 0.0:
        raise RoutingError("min_straight must not be negative, got %.6g mm" % min_straight)
    pts = clean_points(pts)
    n_seg = len(pts) - 1
    seg = [pts[i + 1] - pts[i] for i in range(n_seg)]
    lengths = [s.Length for s in seg]
    units = [V(s).normalize() for s in seg]
    thetas = []
    for i in range(n_seg - 1):
        dot = max(-1.0, min(1.0, units[i].dot(units[i + 1])))
        thetas.append(math.atan2(units[i].cross(units[i + 1]).Length, dot))
    check_hairpins(thetas)
    tangents = [radius * math.tan(th / 2.0) for th in thetas]
    straights = []
    for i in range(n_seg):
        before = tangents[i - 1] if i > 0 else 0.0
        after = tangents[i] if i < n_seg - 1 else 0.0
        s = lengths[i] - before - after
        if s < min_straight:
            raise RoutingError(
                "segment %d is %.6g mm long but radius %.6g mm needs at least %.6g mm (straight %.6g mm is below "
                "the %.6g mm minimum)" % (i + 1, lengths[i], radius, before + after + min_straight, s, min_straight)
            )
        straights.append(s)
    normals = []
    for i in range(n_seg - 1):
        n = units[i].cross(units[i + 1])
        normals.append(V(n).normalize())
    rotations = [None] if thetas else []
    for i in range(len(normals) - 1):
        a, b = normals[i], normals[i + 1]
        rho = math.degrees(math.atan2(a.cross(b).dot(units[i + 1]), a.dot(b)))
        if rho <= -180.0 + 1e-9:
            rho = 180.0
        rotations.append(rho)
    cut = sum(lengths) - sum(2.0 * t for t in tangents) + sum(radius * th for th in thetas)
    return {
        "points": pts,
        "radius": radius,
        "thetas_deg": [math.degrees(th) for th in thetas],
        "tangents": tangents,
        "straights": straights,
        "rotations_deg": rotations,
        "cut_length": cut,
        "bend_count": len(thetas),
    }


def build_route(points, spec, radius, min_straight=1e-3):
    """The tube as one ``Part.Solid``: ``filletWire`` spine, annulus face swept once with ``makePipe``.

    Refuses ``radius <= od/2 + 0.01`` and every error of ``plan_route``; checks that every bend
    got its arc, that the solid is valid and single, and that its volume matches the closed form."""
    spec = spec_from_dict(spec)
    radius = _finite(radius, "radius")
    od, wall = spec["od"], spec["wall"]
    ro, ri = od / 2.0, od / 2.0 - wall
    if radius <= 0.0:
        raise RoutingError("radius must be positive, got %.6g mm" % radius)
    if radius <= ro + RADIUS_MARGIN:
        raise RoutingError(
            "radius %.6g mm must be above the tube radius plus %.2g mm = %.6g mm" % (radius, RADIUS_MARGIN, ro + RADIUS_MARGIN)
        )
    plan = plan_route(points, radius, min_straight)
    try:
        return _sweep(plan, radius, ro, ri)
    except RoutingError:
        raise
    except Exception as e:  # run 145 verifier M3: a kernel failure on a near-straight turn must not leak raw
        raise RoutingError("the route could not be built by the geometry kernel: %s" % (e,)) from e


def _sweep(plan, radius, ro, ri):
    pts = plan["points"]
    nbend = plan["bend_count"]
    wire = Part.Wire([Part.makeLine(pts[i], pts[i + 1]) for i in range(len(pts) - 1)])
    if nbend:
        import DraftGeomUtils

        wire = DraftGeomUtils.filletWire(wire, radius)
        arcs = sum(1 for e in wire.Edges if isinstance(e.Curve, Part.Circle))
        if arcs != nbend:
            raise RoutingError(
                "the bend radius %.6g mm did not fit: %d of %d bends were rounded (a bend was skipped)"
                % (radius, arcs, nbend)
            )
    start = wire.OrderedEdges[0]
    if (start.Vertexes[0].Point - pts[0]).Length > 1e-6 and (start.Vertexes[-1].Point - pts[0]).Length <= 1e-6:
        start_dir = start.tangentAt(start.LastParameter) * -1.0
    else:
        start_dir = start.tangentAt(start.FirstParameter)
    outer = Part.Wire(Part.Circle(pts[0], start_dir, ro).toShape())
    inner = Part.Wire(Part.Circle(pts[0], start_dir, ri).toShape())
    face = Part.makeFace([outer, inner], "Part::FaceMakerBullseye")
    swept = wire.makePipe(face)
    solids = swept.Solids
    if len(solids) != 1:
        raise RoutingError("the sweep gave %d solids, expected one" % len(solids))
    solid = solids[0]
    if not solid.isValid():
        raise RoutingError("the swept tube is not a valid solid")
    expected = math.pi * (ro * ro - ri * ri) * plan["cut_length"]
    if abs(abs(solid.Volume) - expected) > VOLUME_TOL * expected:
        raise RoutingError(
            "the swept tube volume %.6g mm^3 differs from the expected %.6g mm^3" % (abs(solid.Volume), expected)
        )
    return solid
