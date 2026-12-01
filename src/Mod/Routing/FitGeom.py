# SPDX-License-Identifier: LGPL-2.1-or-later
"""Fitting solids in their local frames (cad-fork G17 slice 5b); sources and limits are in ``FitSpec``.

Local frames (all dimensions in mm):

- Elbow: vertex at the origin, arriving along +x and turning towards +y. The 90 degree elbow is the annulus swept along
  the arc alone (centre to end A = R); the 45 degree elbow adds a straight stub s = B - R tan 22.5 degrees at each end.
  The centreline radius is the long radius of the nominal size.
- Tee: run on x from -C to +C, branch on +y from the origin to M = C; outer cylinders fused minus inner cylinders fused.
- Reducer: concentric, outside and bore are both linear cones between the two ends, large end at the origin on +x.
- Weld-neck flange: revolved about z; raised face z 0 to 1.6, disc above it, hub tapering linearly from the disc to the
  pipe outside diameter at the weld end, bore the pipe inside diameter; holes straddle the axes (phase 180/N degrees).

Every solid is checked: valid, exactly one solid, volume within 1e-9 relative of its closed form.
Clean room: no piping workbench code was opened.
"""

import math

import FreeCAD
import Part

import FitSpec
from RouteSpec import RoutingError

V = FreeCAD.Vector

# Relative volume tolerance of a built fitting against its closed form.
VOLUME_TOL = 1e-9
# Fuzzy tolerance (mm) of the tee's fuse: the plain fuse of equal cylinders measures up to 1.2e-9 relative off its closed
# form at DN100 (the volume integral over the ellipse edges), the fuzzy one 3e-11 at every size.
TEE_FUZZ = 1e-5
# A stub shorter than this is none.
STUB_TOL = 1e-9


def _ring(centre, normal, ro, ri):
    return Part.makeFace(
        [Part.Wire(Part.Circle(centre, normal, ro).toShape()), Part.Wire(Part.Circle(centre, normal, ri).toShape())],
        "Part::FaceMakerBullseye",
    )


def elbow_stub(spec):
    """Length of the straight stub at each end of an elbow (0 for the 90 degree elbow)."""
    if spec["variant"] == "elbow90":
        return 0.0
    s = FitSpec.ELBOW_B45[spec["dn"]] - FitSpec.ELBOW_A90[spec["dn"]] * math.tan(math.radians(22.5))
    return s if s > STUB_TOL else 0.0


def _elbow(spec):
    ro = spec["od"] / 2.0
    ri = ro - spec["wall"]
    r = FitSpec.ELBOW_A90[spec["dn"]]
    deg = 90.0 if spec["variant"] == "elbow90" else 45.0
    th = math.radians(deg)
    a = FitSpec.ELBOW_A90[spec["dn"]] if deg == 90.0 else FitSpec.ELBOW_B45[spec["dn"]]
    s = elbow_stub(spec)
    t = r * math.tan(th / 2.0)
    u2 = V(math.cos(th), math.sin(th), 0)
    p1, t1, t2, p2 = V(-a, 0, 0), V(-t, 0, 0), u2 * t, u2 * a
    centre = V(-t, r, 0)
    mid_angle = -math.pi / 2.0 + th / 2.0
    mid = centre + V(math.cos(mid_angle), math.sin(mid_angle), 0) * r
    edges = []
    if s > 0.0:
        edges.append(Part.makeLine(p1, t1))
    edges.append(Part.Arc(t1, mid, t2).toShape())
    if s > 0.0:
        edges.append(Part.makeLine(t2, p2))
    return Part.Wire(edges).makePipe(_ring(p1, V(1, 0, 0), ro, ri))


def _tee(spec):
    ro = spec["od"] / 2.0
    ri = ro - spec["wall"]
    c = FitSpec.TEE_C[spec["dn"]]

    def body(r):
        run = Part.makeCylinder(r, 2.0 * c, V(-c, 0, 0), V(1, 0, 0))
        branch = Part.makeCylinder(r, c, V(0, 0, 0), V(0, 1, 0))
        return run.fuse(branch, TEE_FUZZ)

    return body(ro).cut(body(ri)).removeSplitter()


def _reducer(spec):
    big, small = FitSpec.pipe_keys_of(spec)
    rl, il = big["od"] / 2.0, big["od"] / 2.0 - big["wall"]
    rs, is_ = small["od"] / 2.0, small["od"] / 2.0 - small["wall"]
    h = FitSpec.REDUCER_L[(spec["dn"], spec["dn2"])]
    pts = [V(0, il, 0), V(0, rl, 0), V(h, rs, 0), V(h, is_, 0), V(0, il, 0)]
    return Part.Face(Part.makePolygon(pts)).revolve(V(0, 0, 0), V(1, 0, 0), 360)


def _flange(spec):
    o, t, rf, x, l2, bc, nh, dh = FitSpec.FLANGE_150[spec["dn"]]
    h = FitSpec.RF_HEIGHT
    ro = spec["od"] / 2.0
    ri = ro - spec["wall"]
    z1, z2 = h + t, h + l2
    pts = [
        V(ri, 0, 0), V(rf / 2.0, 0, 0), V(rf / 2.0, 0, h), V(o / 2.0, 0, h), V(o / 2.0, 0, z1),
        V(x / 2.0, 0, z1), V(ro, 0, z2), V(ri, 0, z2), V(ri, 0, 0),
    ]
    solid = Part.Face(Part.makePolygon(pts)).revolve(V(0, 0, 0), V(0, 0, 1), 360)
    for k in range(nh):
        a = math.radians(180.0 / nh + 360.0 * k / nh)
        hole = Part.makeCylinder(dh / 2.0, t + 2.0, V(bc / 2.0 * math.cos(a), bc / 2.0 * math.sin(a), h - 1.0), V(0, 0, 1))
        solid = solid.cut(hole)
    return solid


def fitting_volume(spec):
    """Closed-form volume of the fitting, mm^3."""
    spec = FitSpec.spec_from_dict(spec)
    ro = spec["od"] / 2.0
    ri = ro - spec["wall"]
    variant = spec["variant"]
    if variant in ("elbow90", "elbow45"):
        r = FitSpec.ELBOW_A90[spec["dn"]]
        th = math.radians(90.0 if variant == "elbow90" else 45.0)
        return math.pi * (ro * ro - ri * ri) * (2.0 * elbow_stub(spec) + r * th)
    if variant == "tee":
        c = FitSpec.TEE_C[spec["dn"]]

        def body(r):
            return math.pi * r * r * (3.0 * c) - 8.0 / 3.0 * r ** 3

        return body(ro) - body(ri)
    if variant == "reducer":
        big, small = FitSpec.pipe_keys_of(spec)
        h = FitSpec.REDUCER_L[(spec["dn"], spec["dn2"])]
        rl, il = big["od"] / 2.0, big["od"] / 2.0 - big["wall"]
        rs, is_ = small["od"] / 2.0, small["od"] / 2.0 - small["wall"]

        def frustum(a, b):
            return math.pi * h / 3.0 * (a * a + a * b + b * b)

        return frustum(rl, rs) - frustum(il, is_)
    o, t, rf, x, l2, bc, nh, dh = FitSpec.FLANGE_150[spec["dn"]]
    h = FitSpec.RF_HEIGHT
    hub = l2 - t
    return (
        math.pi * ((o / 2.0) ** 2 - ri * ri) * t
        + math.pi * ((rf / 2.0) ** 2 - ri * ri) * h
        + math.pi * hub / 3.0 * ((x / 2.0) ** 2 + x / 2.0 * ro + ro * ro)
        - math.pi * ri * ri * hub
        - nh * math.pi * (dh / 2.0) ** 2 * t
    )


def build_fitting(spec):
    """The fitting as one local ``Part.Solid`` (see the module docstring for the frames).

    Raises ``RoutingError`` for a bad spec or a solid that is not valid, not single or off its closed form."""
    spec = FitSpec.spec_from_dict(spec)
    builder = {"elbow90": _elbow, "elbow45": _elbow, "tee": _tee, "reducer": _reducer, "flange": _flange}[spec["variant"]]
    try:
        shape = builder(spec)
        solids = shape.Solids
        if len(solids) != 1:
            raise RoutingError("the %s gave %d solids, expected one" % (spec["family"], len(solids)))
        solid = solids[0]
        if not solid.isValid():
            raise RoutingError("the %s is not a valid solid" % spec["family"])
        expected = fitting_volume(spec)
        if abs(abs(solid.Volume) - expected) > VOLUME_TOL * expected:
            raise RoutingError(
                "the %s volume %.9g mm^3 differs from the expected %.9g mm^3" % (spec["family"], abs(solid.Volume), expected)
            )
        return solid
    except RoutingError:
        raise
    except Exception as e:
        raise RoutingError("the %s could not be built by the geometry kernel: %s" % (spec["family"], e)) from e
