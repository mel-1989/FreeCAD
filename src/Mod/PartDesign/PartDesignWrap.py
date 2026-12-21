# SPDX-License-Identifier: LGPL-2.1-or-later
"""Wrap a sketch on a cylindrical face of a body (cad-fork G15 slice 9a).

``makeWrap(body, sketch, face_ref, type, depth, reverse, name)`` adds a Python feature that lays the closed
regions of a sketch on a cylinder face of the body and then raises them (material added), engraves them (material
removed) or imprints them (the face is split along their boundary, nothing moves).

The mapping is the isometry of a developable surface. Let the cylinder have radius R, axis direction a and a
point c on the axis; the sketch plane is parallel to a with global normal n. The contact direction is
d = n (-n with ``Reverse``) and tau = a x d. A sketch point p has z = (p - c).a and s = (p - c).tau and goes to
c + z a + r (cos(s / R) d + sin(s / R) tau) at radius r. Arc lengths are true at R. In the parameters of the
cylinder (u = s / R, v = z) the map is affine, so every sketch curve (line, arc, circle, ellipse, B-spline, also
periodic or rational) maps to an exact 2D B-spline of the same degree, knots and weights, and the tool is built
from OCCT faces on the cylinders of radius r0 and r1, joined by ruled side faces and sewn into a solid.

Public sources (no software read): the isometry between a plane and a cylinder, the OCCT and FreeCAD API
documentation (``Geom2d_BSplineCurve``, ``BRepBuilderAPI_MakeFace`` on a surface, general fuse).
"""

import math

import FreeCAD
import Part
from FreeCAD import Base

from PartDesignFeatures import ViewProviderFeature, _attach_view, _base_solid, _fail, _finish, _new_feature
from PartDesignMultibody import _to_local

V = FreeCAD.Vector

TYPES = ("Raise", "Engrave", "Imprint")
TYPE_IDS = {
    "Raise": "PartDesign::FeatureAdditivePython",
    "Engrave": "PartDesign::FeatureSubtractivePython",
    "Imprint": "PartDesign::FeaturePython",
}

TOL_PARALLEL = 1.0e-6  # rad: the sketch plane against the cylinder axis
TOL_LINEAR = 1.0e-7  # mm: cylinders that are the same surface
TOL_COVER = 1.0e-6  # relative area of the region allowed off the cylinder faces
TOL_WIDTH = 1.0e-9  # mm: a region this close to one circumference counts as one circumference

MSG_NOT_CYLINDER = "the face is not cylindrical"
MSG_NOT_PARALLEL = "the sketch plane is not parallel to the cylinder axis"
MSG_NO_REGION = "the sketch has no closed region"
MSG_DEPTH = "depth must be positive"
MSG_DEPTH_RADIUS = "depth exceeds the cylinder radius"
MSG_AROUND = "the sketch wraps around more than once"
MSG_OFF_FACE = "the sketch does not lie on the face"
MSG_SPLITS = "the wrap splits the body"
MSG_TYPE = "Type cannot be changed after the feature is made: make a new wrap"
MSG_BUILD = "the wrapped tool could not be built"


def _fail_build(detail):
    raise ValueError("%s: %s" % (MSG_BUILD, detail))


# ----------------------------------------------------------------------------------------------
# Cylinder and sketch
# ----------------------------------------------------------------------------------------------


def _side(face, c, a):
    """+1 when the face's outward normal points away from the axis (a shaft), -1 toward it (a hole)."""
    u0, u1, v0, v1 = face.ParameterRange
    u, v = (u0 + u1) / 2.0, (v0 + v1) / 2.0
    p = face.valueAt(u, v)
    n = face.normalAt(u, v)
    r = (p - c) - a * ((p - c).dot(a))
    return 1 if n.dot(r) > 0 else -1


def _same_cylinder(face, c, a, radius, side):
    surf = face.Surface
    if type(surf).__name__ != "Cylinder":
        return False
    if abs(surf.Radius - radius) > TOL_LINEAR * max(1.0, radius):
        return False
    if surf.Axis.cross(a).Length > TOL_LINEAR:
        return False
    off = surf.Center - c
    if (off - a * off.dot(a)).Length > TOL_LINEAR * max(1.0, radius):
        return False
    return _side(face, c, a) == side


def _picked_face(fp):
    link = fp.Face
    if not link or link[0] is None or not link[1]:
        raise ValueError("the wrap has no face")
    try:
        face = link[0].Shape.getElement(link[1][0])
    except Exception:
        raise ValueError("the face %s of %s does not exist" % (link[1][0] if link[1] else "", link[0].Name))
    if face.ShapeType != "Face":
        raise ValueError("%s is not a face" % link[1][0])
    return face


def _sketch_frame(fp, body):
    sketch = fp.Profile
    if sketch is None or not sketch.isDerivedFrom("Sketcher::SketchObject"):
        raise ValueError("the wrap has no sketch")
    to_local = _to_local(sketch, body)
    normal = to_local.Rotation.multVec(sketch.Placement.Rotation.multVec(V(0, 0, 1)))
    return sketch, to_local, normal


# ----------------------------------------------------------------------------------------------
# The region: closed wires of the sketch as faces of the (s, z) plane
# ----------------------------------------------------------------------------------------------


def _flat_edges(sketch, to_local, c, a, tau):
    """The sketch's edges (construction geometry is not in ``Shape``) as exact B-splines of the (s, z) plane."""
    out = []
    for e in sketch.Shape.Edges:
        try:
            curve = e.Curve.toBSpline(e.FirstParameter, e.LastParameter)
        except Exception as ex:
            raise ValueError("%s (%s)" % (MSG_NO_REGION, ex))
        poles = []
        for p in curve.getPoles():
            q = to_local.multVec(p) - c
            poles.append(V(q.dot(tau), q.dot(a), 0.0))
        flat = Part.BSplineCurve()
        flat.buildFromPolesMultsKnots(poles, curve.getMultiplicities(), curve.getKnots(), curve.isPeriodic(), curve.Degree, curve.getWeights())
        out.append(flat.toShape())
    return out


def _region_faces(edges):
    """The planar faces of the closed wires (holes and islands by nesting). An open chain, a self-crossing
    wire and wires that cross or touch each other are refused."""
    if not edges:
        raise ValueError(MSG_NO_REGION)
    chains = Part.sortEdges(edges)
    wires = []
    for chain in chains:
        w = Part.Wire(chain)
        if not w.isClosed():
            raise ValueError(MSG_NO_REGION)
        wires.append(w)
    # wires that touch or cross: a region is closed wires nested in each other, never overlapping
    for i, w in enumerate(wires):
        for x in wires[i + 1 :]:
            if w.distToShape(x)[0] < 1.0e-7:
                raise ValueError(MSG_NO_REGION)
    for w in wires:  # a self-crossing wire is not a boundary
        try:
            f = Part.Face(w)
            ok = f.isValid() and abs(f.Area) > 1.0e-12 and _simple_wire(w)
        except Exception:
            ok = False
        if not ok:
            raise ValueError(MSG_NO_REGION)
    try:
        made = Part.makeFace(wires, "Part::FaceMakerBullseye")
    except Exception:
        raise ValueError(MSG_NO_REGION)
    faces = list(made.Faces)
    if not faces or any(not f.isValid() for f in faces):
        raise ValueError(MSG_NO_REGION)
    return faces


def _simple_wire(wire):
    """No two edges of the wire meet except at the vertices they share: neighbours in one point, the others not at all."""
    edges = wire.OrderedEdges
    n = len(edges)
    for i in range(n):
        for j in range(i + 1, n):
            adjacent = j == i + 1 or (i == 0 and j == n - 1)
            allowed = (2 if n == 2 else 1) if adjacent else 0
            sec = edges[i].section(edges[j])
            if sec.Edges or len(sec.Vertexes) > allowed:
                return False
    return True


# ----------------------------------------------------------------------------------------------
# The tool
# ----------------------------------------------------------------------------------------------


def _ccw_wires(face):
    """The wires of the flat region ``face`` (outer wire first) as chains of B-spline curves, each chain run
    counter-clockwise in the (s, z) plane with its curves joined end to start."""
    wires = [face.OuterWire] + [w for w in face.Wires if not w.isSame(face.OuterWire)]
    out = []
    for w in wires:
        chain = []
        for e in w.OrderedEdges:
            c = e.Curve.toBSpline(e.FirstParameter, e.LastParameter)
            if e.Orientation == "Reversed":
                c.reverse()
            chain.append(c)
        pts = []
        for c in chain:
            lo, hi = c.FirstParameter, c.LastParameter
            pts += [c.value(lo + (hi - lo) * k / 16.0) for k in range(16)]
        twice = sum(p.x * q.y - q.x * p.y for p, q in zip(pts, pts[1:] + pts[:1]))
        if twice < 0:
            chain = chain[::-1]
            for c in chain:
                c.reverse()
        for c, nxt in zip(chain, chain[1:] + chain[:1]):
            if (c.value(c.LastParameter) - nxt.value(nxt.FirstParameter)).Length > 1.0e-7:
                _fail_build("the wire of the region is not continuous")
        out.append(chain)
    return out


def _wrap_wires(face, radius, scale, shift):
    """For each wire of the flat ``face`` (outer wire first, all counter-clockwise) the edges laid on the cylinder
    of ``radius`` about +Z (u = x / scale + shift, v = y), and the cylinder."""
    cyl = Part.Cylinder()
    cyl.Radius = radius
    out = []
    for chain in _ccw_wires(face):
        edges = []
        for c in chain:
            poles = [Base.Vector2d(p.x / scale + shift, p.y) for p in c.getPoles()]
            b = Part.Geom2d.BSplineCurve2d()
            b.buildFromPolesMultsKnots(poles, c.getMultiplicities(), c.getKnots(), c.isPeriodic(), c.Degree, c.getWeights())
            edges.append(b.toShape(cyl))
        out.append(edges)
    return cyl, out


def _cylinder_face(face, radius, scale, shift):
    """(wrapped face, its wires' edges) of a flat region ``face`` on the cylinder of ``radius``."""
    cyl, wires = _wrap_wires(face, radius, scale, shift)
    built = [Part.Wire(es) for es in wires]
    f = Part.Face(cyl, built[0])
    for hole in built[1:]:
        f = f.cut(Part.Face(cyl, hole))
        if len(f.Faces) != 1:
            _fail_build("a hole of the region")
        f = f.Faces[0]
    f.validate()
    return f, wires


def _region_solid(face, r0, r1, scale, shift):
    """The solid between the wrapped region at radius r0 and at r1 (r0 < r1), in the frame about +Z."""
    f0, w0 = _cylinder_face(face, r0, scale, shift)
    f1, w1 = _cylinder_face(face, r1, scale, shift)
    faces = [f0, f1]
    for ea, eb in zip(w0, w1):
        for x, y in zip(ea, eb):
            faces.append(Part.makeRuledSurface(x, y))
    shell = Part.Shell([g for f in faces for g in f.Faces])
    shell.sewShape()
    solid = Part.Solid(shell)
    if solid.Volume < 0:
        solid.reverse()
    if not solid.isValid():
        _fail_build("the tool is not a valid solid")
    return solid


def _placement(c, x, a):
    """The placement of the frame with origin ``c``, Z = ``a`` and X = ``x``."""
    y = a.cross(x)
    m = FreeCAD.Matrix(x.x, y.x, a.x, c.x, x.y, y.y, a.y, c.y, x.z, y.z, a.z, c.z, 0, 0, 0, 1)
    return FreeCAD.Placement(m)


def _frame(radius, c, a, d, tau, s_mid):
    """(shift, placement): the region is built in the middle of the cylinder's own u range (0, 2 pi), with
    u = s / radius + shift. The cylinder's X axis sits at the angle -shift from d about a."""
    shift = math.pi - s_mid / radius
    x = d * math.cos(shift) - tau * math.sin(shift)
    return shift, _placement(c, x, a)


def wrap_surface(faces, radius, c, a, d, tau, s_mid):
    """The flat region ``faces`` laid on the cylinder of ``radius`` about the axis (c, a), as one compound."""
    shift, place = _frame(radius, c, a, d, tau, s_mid)
    out = []
    for f in faces:
        g, _w = _cylinder_face(f, radius, radius, shift)
        g.Placement = place
        out.append(g)
    return Part.makeCompound(out)


def wrap_tool(faces, radius, r0, r1, c, a, d, tau, s_mid):
    """The solids of the flat region ``faces`` between the cylinders r0 < r1 about the axis (c, a), one compound;
    ``s_mid`` is the middle of the region along s."""
    shift, place = _frame(radius, c, a, d, tau, s_mid)
    out = []
    for f in faces:
        s = _region_solid(f, r0, r1, radius, shift)
        s.Placement = place
        out.append(s)
    return Part.makeCompound(out)


# ----------------------------------------------------------------------------------------------
# The feature
# ----------------------------------------------------------------------------------------------


class Wrap:
    """Proxy of a ``Wrap``: additive (Raise), subtractive (Engrave) or a plain PartDesign feature (Imprint)."""

    def __init__(self, fp):
        fp.addProperty("App::PropertyLink", "Profile", "Wrap", "A sketch of the body (or of another body) in a plane parallel to the cylinder axis")
        fp.addProperty("App::PropertyLinkSub", "Face", "Wrap", "A cylindrical face of a feature of the body")
        fp.addProperty("App::PropertyEnumeration", "Type", "Wrap", "Raise adds material, Engrave removes it, Imprint splits the face (fixed when the feature is made)")
        fp.addProperty("App::PropertyLength", "Depth", "Wrap", "Height of the raised region or depth of the engraved one (ignored by Imprint)")
        fp.addProperty("App::PropertyBool", "Reverse", "Wrap", "Wrap on the other side of the cylinder: the contact direction is the sketch normal, or its opposite")
        fp.Type = list(TYPES)
        fp.Depth = 1
        fp.Proxy = self

    def execute(self, fp):
        try:
            self._execute(fp)
        except ValueError as e:
            _fail(fp, str(e))
        except Exception as e:  # an OCCT failure is a refusal, never a stale result
            _fail(fp, "%s: %s" % (MSG_BUILD, e))

    def _execute(self, fp):
        kind = fp.Type
        if TYPE_IDS.get(kind) != fp.TypeId:
            raise ValueError(MSG_TYPE)
        base = _base_solid(fp)
        body = fp.getParentGeoFeatureGroup()
        picked = _picked_face(fp)
        if type(picked.Surface).__name__ != "Cylinder":
            raise ValueError(MSG_NOT_CYLINDER)
        surf = picked.Surface
        radius = surf.Radius
        c = V(surf.Center)
        a = V(surf.Axis)
        a.normalize()
        side = _side(picked, c, a)
        sketch, to_local, normal = _sketch_frame(fp, body)
        if abs(normal.dot(a)) > math.sin(TOL_PARALLEL):
            raise ValueError(MSG_NOT_PARALLEL)
        d = V(normal) * (-1.0 if fp.Reverse else 1.0)
        d = d - a * d.dot(a)
        d.normalize()
        tau = a.cross(d)
        faces = _region_faces(_flat_edges(sketch, to_local, c, a, tau))
        depth = fp.Depth.Value
        if kind != "Imprint":
            if not depth > 0:
                raise ValueError(MSG_DEPTH)
            if (kind == "Raise") != (side > 0) and depth >= radius:
                raise ValueError(MSG_DEPTH_RADIUS)
        box = Part.makeCompound(faces).optimalBoundingBox(False, False)
        if box.XMax - box.XMin >= 2.0 * math.pi * radius - TOL_WIDTH:
            raise ValueError(MSG_AROUND)
        s_mid = (box.XMin + box.XMax) / 2.0
        if kind == "Raise":
            lo, hi = (radius, radius + depth) if side > 0 else (radius - depth, radius)
        elif kind == "Engrave":
            over = min(1.0, radius / 2.0)
            lo, hi = (radius - depth, radius + over) if side > 0 else (radius - over, radius + depth)
        else:
            lo = hi = radius  # only the face at the radius is used
        surface = wrap_surface(faces, radius, c, a, d, tau, s_mid)
        tool = None if kind == "Imprint" else wrap_tool(faces, radius, lo, hi, c, a, d, tau, s_mid)
        self._check_cover(base, surface, c, a, radius, side)
        if kind == "Raise":
            result = base.fuse(tool)
        elif kind == "Engrave":
            result = base.cut(tool)
        else:
            result = self._split(base, surface)
        if len(base.Solids) == 1 and len(result.Solids) != 1:
            raise ValueError(MSG_SPLITS)
        if tool is not None:
            fp.AddSubShape = tool
            _finish(fp, result)
        else:
            fp.Shape = result

    @staticmethod
    def _check_cover(base, surface, c, a, radius, side):
        """Every part of the wrapped region (more than 1e-6 of its area) must lie on a face of the same cylinder."""
        same = [f for f in base.Faces if _same_cylinder(f, c, a, radius, side)]
        if not same:
            raise ValueError(MSG_OFF_FACE)
        area = surface.Area
        left = surface.cut(Part.makeCompound(same))
        if left.Area > TOL_COVER * area:
            raise ValueError(MSG_OFF_FACE)

    @staticmethod
    def _split(base, surface):
        fused, _map = base.generalFuse(list(surface.Faces))
        solids = fused.Solids
        if len(solids) == 1:
            return solids[0]
        return Part.makeCompound(solids)


class ViewProviderWrap(ViewProviderFeature):
    icon = "PartDesign_Wrap"
    fallback = ":/icons/PartDesign_AdditiveCylinder.svg"

    def setEdit(self, vobj, mode=0):
        if mode != 0:
            return False
        import PartDesignWrapGui

        return PartDesignWrapGui.edit_feature(vobj.Object)


class ViewProviderEngrave(ViewProviderWrap):
    fallback = ":/icons/PartDesign_SubtractiveCylinder.svg"


def makeWrap(body, sketch, face_ref, type="Raise", depth=1.0, reverse=False, name="Wrap"):
    """Wrap the closed regions of ``sketch`` on the cylindrical face ``face_ref`` (``(feature, "FaceN")``) of
    ``body`` and return the feature, which is the body's new tip.

    ``type`` is Raise (add ``depth`` of material along the face's outward normal), Engrave (remove ``depth``
    of material) or Imprint (split the face along the region's boundary; ``depth`` is ignored). ``reverse``
    wraps with the contact direction -n instead of n, n being the sketch normal.
    """
    if type not in TYPES:
        raise ValueError("the wrap type must be one of %s" % ", ".join(TYPES))
    fp = _new_feature(body, TYPE_IDS[type], name)
    Wrap(fp)
    _attach_view(fp, ViewProviderEngrave if type == "Engrave" else ViewProviderWrap)
    fp.Type = type
    fp.setPropertyStatus("Type", "ReadOnly")  # the type fixes the feature's class
    fp.Profile = sketch
    obj, sub = face_ref
    fp.Face = (obj, [sub] if isinstance(sub, str) else list(sub))
    fp.Depth = depth
    fp.Reverse = bool(reverse)
    body.Document.recompute()
    return fp
