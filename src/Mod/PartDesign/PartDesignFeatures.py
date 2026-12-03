# SPDX-License-Identifier: LGPL-2.1-or-later
"""Dome, rib and indent for PartDesign (cad-fork G15 slice 3a).

Three Python features of a body, each a ``PartDesign::FeatureAdditivePython`` or
``PartDesign::FeatureSubtractivePython`` whose proxy computes the shape itself (the C++ side only
stores ``AddSubShape``): ``AddSubShape`` is the tool solid and ``Shape`` the fused or cut base,
refined when ``Refine`` is set, with the element map of the boolean kept. A refusal raises, so the
feature is Invalid with the message in the report view and its ``Shape`` is null; the unchanged base
is never presented as a result.

``makeDome``: the cap of the sphere through a circular face (volume pi h^2 (3R - h) / 3, with
R = (r^2 + h^2) / (2 h)) or the half ellipsoid of revolution with semi-axes r and h (volume
2/3 pi r^2 h), built by revolving an arc about the face axis; ``reverse`` removes the same cap from
inside the solid. ``makeRib``: a straight line of a sketch thickened into a wall that grows until it
meets the body (generic rib practice), trimmed against the body's bounding box. ``makeIndent``: the
tool body offset outward by a clearance (OCCT ``BRepOffsetAPI_MakeOffsetShape``) removed from the
body, with an optional wrap of material outside the base.

Distances in mm, angles in degrees. Public sources (no software read): the volume formulas of the
spherical cap and the ellipsoid, the generic descriptions of dome, rib and indent in public CAD
documentation, the OCCT and FreeCAD API documentation.
"""

import math
import os

import FreeCAD
import Part

from PartDesignMultibody import _body_of, _bake, _to_local

V = FreeCAD.Vector

TOL_VOL = 1.0e-9
TOL_OFFSET = 1.0e-7  # a clearance below this uses the tool as is (OCCT's offset fails at 0)

MSG_NOT_PLANAR = "the face is not planar"
MSG_NOT_CIRCLE = "the face is not a single circle: a dome needs a circular face without holes"
MSG_OVERHANG = "spherical dome height %g exceeds the face radius %g: use an elliptical dome or a lower height"
MSG_HEIGHT = "dome height must be positive"
MSG_DENT = "the dent leaves the solid: it is deeper than the material or wider than the face"
MSG_LINE = "the profile must be a single straight line"
MSG_THICKNESS = "rib thickness must be positive"
MSG_DRAFT = "draft angle must be from 0 up to (not including) 45 degrees, and 0 for a Normal rib"
MSG_OUTSIDE = "rib is outside the body"
MSG_MEET = "rib does not meet the body: it reaches the bounding box"
MSG_CONNECTED = "rib is not connected to the body"
MSG_DOME_DETACHED = "the dome is not connected to the body"
MSG_DOME_NOTHING = "the dome adds nothing"
MSG_SPLITS = "the indent splits the target"
MSG_NO_SOLID = "tool has no solid"
MSG_NEGATIVE = "clearance and thickness must not be negative"
MSG_UNTOUCHED = "the tool does not touch the target"
MSG_CONTAINS = "the tool contains the target body"


# ----------------------------------------------------------------------------------------------
# Plumbing
# ----------------------------------------------------------------------------------------------


def _fail(fp, message):
    """Leave no shape behind: a refused feature must not look like a result."""
    for prop in ("Shape", "AddSubShape"):
        try:
            setattr(fp, prop, Part.Shape())
        except Exception:
            pass
    raise ValueError(message)


def _base_solid(fp):
    base = fp.BaseFeature
    if base is None:
        raise ValueError("the feature has no base feature: add it to a body that has a solid")
    shape = base.Shape
    if shape.isNull() or not shape.Solids:
        raise ValueError("the base feature has no solid")
    return shape


def _finish(fp, result):
    """Refine, store and return ``result``; more than one solid is the caller's business."""
    if fp.Refine:
        result = result.removeSplitter()
    fp.Shape = result
    return result


ICON_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "MultibodyIcons")


class ViewProviderFeature:
    """View provider proxy of the three features: without a ``Proxy`` they are not drawn. Editing (double
    click, ``setEdit``) opens the panel of ``PartDesignFeaturesGui``, imported on first use."""

    icon = "PartDesign_Dome"
    fallback = ":/icons/PartDesign_AdditiveSphere.svg"  # a stock icon, used when the fork's own file is not installed

    def __init__(self, vobj=None):
        if vobj is not None:
            vobj.Proxy = self

    def attach(self, vobj):
        self.Object = vobj.Object

    def getIcon(self):
        path = os.path.join(ICON_DIR, self.icon + ".svg")
        return path if os.path.isfile(path) else self.fallback

    def claimChildren(self):
        return []

    def updateData(self, obj, prop):
        pass

    def onChanged(self, vobj, prop):
        pass

    def doubleClicked(self, vobj):
        try:
            vobj.Document.setEdit(vobj.Object.Name, 0)
        except Exception as e:
            FreeCAD.Console.PrintError("%s: could not open the panel: %s\n" % (vobj.Object.Label, e))
        return True

    def setEdit(self, vobj, mode=0):
        if mode != 0:
            return False
        import PartDesignFeaturesGui

        return PartDesignFeaturesGui.edit_feature(vobj.Object)

    def unsetEdit(self, vobj, mode=0):
        return True

    def dumps(self):
        return None

    def loads(self, state):
        return None

    def __getstate__(self):
        return None

    def __setstate__(self, state):
        return None


class ViewProviderDome(ViewProviderFeature):
    icon = "PartDesign_Dome"


class ViewProviderDent(ViewProviderFeature):
    icon = "PartDesign_Dome"
    fallback = ":/icons/PartDesign_SubtractiveSphere.svg"


class ViewProviderRib(ViewProviderFeature):
    icon = "PartDesign_Rib"
    fallback = ":/icons/PartDesign_Pad.svg"


class ViewProviderIndent(ViewProviderFeature):
    icon = "PartDesign_Indent"
    fallback = ":/icons/PartDesign_SubtractiveBox.svg"


def _attach_view(fp, cls):
    """In the GUI, give ``fp`` a view provider proxy of class ``cls`` (a class of this module)."""
    if not FreeCAD.GuiUp:
        return
    vo = getattr(fp, "ViewObject", None)
    if vo is None or vo.Proxy:
        return
    vo.Proxy = cls()


def _new_feature(body, typeid, name):
    if body is None or not body.isDerivedFrom("PartDesign::Body"):
        raise ValueError("the first argument must be a PartDesign::Body")
    return body.newObject(typeid, name)


# ----------------------------------------------------------------------------------------------
# Dome
# ----------------------------------------------------------------------------------------------


def _cap_local(r, h, elliptical):
    """The dome with base circle of radius ``r`` in the plane z = 0 about +Z, height ``h``: a face of
    revolution of an arc (no BSpline), a solid."""
    c0 = V(0, 0, 0)
    if elliptical:
        if h <= r:
            el = Part.Ellipse(c0, r, h)
            el.Axis = V(0, -1, 0)
            el.XAxis = V(1, 0, 0)
        else:  # the major radius must come first
            el = Part.Ellipse(c0, h, r)
            el.Axis = V(0, 1, 0)
            el.XAxis = V(0, 0, 1)
        arc = Part.ArcOfEllipse(el, 0, math.pi / 2).toShape()
        pts = [v.Point for v in arc.Vertexes]
        top = max(pts, key=lambda p: p.z)
        rim = min(pts, key=lambda p: p.z)
    else:
        big_r = (r * r + h * h) / (2.0 * h)
        zc = h - big_r
        half = math.atan2(r, -zc) / 2.0  # half the angle of the arc seen from the sphere centre
        top = V(0, 0, h)
        rim = V(r, 0, 0)
        mid = V(big_r * math.sin(half), 0, zc + big_r * math.cos(half))
        arc = Part.Arc(rim, mid, top).toShape()
    wire = Part.Wire([arc, Part.makeLine(top, c0), Part.makeLine(c0, rim)])
    return Part.Face(wire).revolve(c0, V(0, 0, 1), 360)


def _circle_of(face):
    if type(face.Surface).__name__ != "Plane":
        raise ValueError(MSG_NOT_PLANAR)
    if len(face.Wires) != 1 or len(face.OuterWire.Edges) != 1:
        raise ValueError(MSG_NOT_CIRCLE)
    edge = face.OuterWire.Edges[0]
    if type(edge.Curve).__name__ != "Circle" or not edge.isClosed():
        raise ValueError(MSG_NOT_CIRCLE)
    return edge.Curve


class Dome:
    """Proxy of a ``Dome`` (additive) or a dent (subtractive, ``Reverse``)."""

    def __init__(self, fp):
        fp.addProperty("App::PropertyLinkSub", "Face", "Dome", "A face of a feature of the body: a plane bounded by one circle")
        fp.addProperty("App::PropertyLength", "Height", "Dome", "Height of the dome above the face (depth of the dent)")
        fp.addProperty("App::PropertyBool", "Elliptical", "Dome", "Half ellipsoid of revolution instead of a spherical cap")
        fp.addProperty("App::PropertyBool", "Reverse", "Dome", "A dent into the solid (fixed when the feature is made)")
        fp.Height = 1
        fp.Proxy = self

    def execute(self, fp):
        try:
            self._execute(fp)
        except ValueError as e:
            _fail(fp, str(e))

    def _execute(self, fp):
        dent = fp.TypeId == "PartDesign::FeatureSubtractivePython"
        if bool(fp.Reverse) != dent:
            raise ValueError("Reverse cannot be changed after the feature is made: make a new dome or dent")
        base = _base_solid(fp)
        h = fp.Height.Value
        if not h > 0:
            raise ValueError(MSG_HEIGHT)
        link = fp.Face
        if not link or link[0] is None or not link[1]:
            raise ValueError("the dome has no face")
        try:
            face = link[0].Shape.getElement(link[1][0])
        except Exception:
            raise ValueError("the face %s of %s does not exist" % (link[1][0] if link[1] else "", link[0].Name))
        if face.ShapeType != "Face":
            raise ValueError("%s is not a face" % link[1][0])
        circ = _circle_of(face)
        r = circ.Radius
        if not fp.Elliptical and h > r * (1 + 1e-12):
            raise ValueError(MSG_OVERHANG % (h, r))
        normal = face.normalAt(*face.Surface.parameter(circ.Center))
        direction = normal * -1 if dent else normal
        cap = _cap_local(r, h, fp.Elliptical)
        cap.Placement = FreeCAD.Placement(circ.Center, FreeCAD.Rotation(V(0, 0, 1), direction))
        if dent:
            inside = cap.common(base)
            if inside.isNull() or abs(inside.Volume - cap.Volume) > TOL_VOL * 100 + 1e-9 * cap.Volume:
                raise ValueError(MSG_DENT)
            result = base.cut(cap)
        else:
            result = base.fuse(cap)
        if abs(result.Volume - base.Volume) < 1e-9 * base.Volume:
            raise ValueError(MSG_DOME_NOTHING)
        if len(base.Solids) == 1 and len(result.Solids) != 1:
            raise ValueError(MSG_DOME_DETACHED)
        fp.AddSubShape = cap
        _finish(fp, result)


def makeDome(body, face_ref, height, elliptical=False, reverse=False, name="Dome"):
    """Add a dome (or, with ``reverse``, a dent) on a circular planar face of ``body``; return the feature.

    ``face_ref`` is ``(feature, "FaceN")``. A spherical dome needs ``height`` of at most the face radius.
    """
    typeid = "PartDesign::FeatureSubtractivePython" if reverse else "PartDesign::FeatureAdditivePython"
    fp = _new_feature(body, typeid, name)
    Dome(fp)
    _attach_view(fp, ViewProviderDent if reverse else ViewProviderDome)
    obj, sub = face_ref
    fp.Face = (obj, [sub] if isinstance(sub, str) else list(sub))
    fp.Height = height
    fp.Elliptical = bool(elliptical)
    fp.Reverse = bool(reverse)
    body.Document.recompute()
    return fp


# ----------------------------------------------------------------------------------------------
# Rib
# ----------------------------------------------------------------------------------------------


def _profile_line(sketch, body):
    """(start, end, normal) of the single straight segment of ``sketch`` in the body's coordinates."""
    if sketch is None or not sketch.isDerivedFrom("Sketcher::SketchObject"):
        raise ValueError(MSG_LINE)
    edges = sketch.Shape.Edges
    if len(edges) != 1 or type(edges[0].Curve).__name__ not in ("Line", "LineSegment"):
        raise ValueError(MSG_LINE)
    e = edges[0]
    to_local = _to_local(sketch, body)
    p0 = to_local.multVec(e.valueAt(e.FirstParameter))
    p1 = to_local.multVec(e.valueAt(e.LastParameter))
    if (p1 - p0).Length < 1e-9:
        raise ValueError(MSG_LINE)
    n = to_local.Rotation.multVec(sketch.Placement.Rotation.multVec(V(0, 0, 1)))
    return p0, p1, n


class Rib:
    """Proxy of a ``Rib`` (PartDesign::FeatureAdditivePython)."""

    SIDES = ("Both", "One", "Other")
    DIRECTIONS = ("Parallel", "Normal")

    def __init__(self, fp):
        fp.addProperty("App::PropertyLink", "Profile", "Rib", "A sketch of the body holding one straight line")
        fp.addProperty("App::PropertyLength", "Thickness", "Rib", "Thickness of the wall")
        fp.addProperty("App::PropertyEnumeration", "Side", "Rib", "Both: centred on the profile; One: toward the positive side; Other: the negative side")
        fp.addProperty("App::PropertyEnumeration", "Direction", "Rib", "Parallel: thickness across the sketch plane; Normal: thickness in the plane")
        fp.addProperty("App::PropertyBool", "Reverse", "Rib", "Grow the rib the other way")
        fp.addProperty("App::PropertyAngle", "Draft", "Rib", "Draft of the long faces (Parallel only)")
        fp.addProperty("App::PropertyBool", "ExtendEnds", "Rib", "Extend the line along itself until it meets the body")
        fp.Side = list(self.SIDES)
        fp.Direction = list(self.DIRECTIONS)
        fp.Thickness = 1
        fp.ExtendEnds = True
        fp.Proxy = self

    def execute(self, fp):
        try:
            self._execute(fp)
        except ValueError as e:
            _fail(fp, str(e))

    def _execute(self, fp):
        base = _base_solid(fp)
        body = _body_of(fp)
        p0, p1, n = _profile_line(fp.Profile, body)
        thick = fp.Thickness.Value
        if not thick > 0:
            raise ValueError(MSG_THICKNESS)
        draft = fp.Draft.Value
        parallel = fp.Direction == "Parallel"
        if draft < 0 or draft >= 45 or (not parallel and abs(draft) > 1e-12):
            raise ValueError(MSG_DRAFT)
        length = (p1 - p0).Length
        t = (p1 - p0) * (1.0 / length)
        n = n * (1.0 / n.Length)
        d = n.cross(t)
        if parallel:
            u, grow = n, d
        else:
            u, grow = d, n
        if fp.Reverse:
            grow = grow * -1
        lo, hi = {"Both": (-thick / 2, thick / 2), "One": (0.0, thick), "Other": (-thick, 0.0)}[fp.Side]
        slope = math.tan(math.radians(draft))
        bb = base.BoundBox
        # long enough to reach past the body from the profile, short enough to keep the booleans accurate
        far = 2.0 * (bb.DiagonalLength + (p0 - bb.Center).Length + length) + 10.0
        l0, l1 = (-far, far) if fp.ExtendEnds else (0.0, length)

        def rect(dist):
            g = slope * dist
            corners = [(l0, lo - g), (l1, lo - g), (l1, hi + g), (l0, hi + g)]
            pts = [p0 + t * a + u * b + grow * dist for a, b in corners]
            return Part.makePolygon(pts + [pts[0]])

        reach = far
        if slope > 0:
            raw = Part.makeLoft([rect(0.0), rect(reach)], True, True)
        else:
            raw = Part.Face(rect(0.0)).extrude(grow * reach)
        env = Part.makeBox(bb.XLength, bb.YLength, bb.ZLength, V(bb.XMin, bb.YMin, bb.ZMin))
        rib = raw.common(env)
        if rib.isNull() or rib.Volume < TOL_VOL:
            raise ValueError(MSG_OUTSIDE)
        air = rib.cut(base)
        if not air.isNull() and air.Volume > TOL_VOL:
            ends = [grow] + ([t, t * -1] if fp.ExtendEnds else [])
            for f in env.Faces:
                nf = f.normalAt(0, 0)
                if any(nf.dot(x) > 1e-6 for x in ends) and air.distToShape(f)[0] < 1e-6:
                    raise ValueError(MSG_MEET)
        fp.AddSubShape = rib
        result = base.fuse(rib)
        if fp.Refine:
            result = result.removeSplitter()
        if len(result.Solids) != 1:
            raise ValueError(MSG_CONNECTED)
        fp.Shape = result


def makeRib(body, sketch, thickness, side="Both", direction="Parallel", reverse=False, draft=0.0,
            extend_ends=True, name="Rib"):
    """Add a rib: the single straight line of ``sketch`` thickened into a wall that grows until it meets ``body``.

    n is the sketch's normal, t the unit vector of the line, d = n x t. ``direction`` Parallel: thickness
    ``thickness`` across the sketch plane (along n; side One is the +n side), growing along d (-d when
    ``reverse``). Normal: thickness in the plane (along d; One is the +d side), growing along n (-n when
    ``reverse``). ``draft`` (degrees, Parallel only) widens the rib away from the line.
    """
    fp = _new_feature(body, "PartDesign::FeatureAdditivePython", name)
    Rib(fp)
    _attach_view(fp, ViewProviderRib)
    fp.Profile = sketch
    fp.Thickness = thickness
    fp.Side = side
    fp.Direction = direction
    fp.Reverse = bool(reverse)
    fp.Draft = draft
    fp.ExtendEnds = bool(extend_ends)
    body.Document.recompute()
    return fp


# ----------------------------------------------------------------------------------------------
# Indent
# ----------------------------------------------------------------------------------------------

JOINS = {"Intersection": 2, "Arc": 0}


def _tool_solid(tool):
    """The solid(s) of a binder as one shape in the binder's parent coordinates (placement built in)."""
    shape = tool.Shape if tool is not None else None
    if shape is None or shape.isNull() or not shape.Solids:
        raise ValueError(MSG_NO_SOLID)
    shape = _bake(shape)
    solids = shape.Solids
    return solids[0] if len(solids) == 1 else Part.makeCompound(solids)


def _whole_sphere(shape):
    """(centre, axis, radius) when ``shape`` is one whole sphere, else None."""
    if len(shape.Solids) != 1 or len(shape.Faces) != 1 or type(shape.Faces[0].Surface).__name__ != "Sphere":
        return None
    sf = shape.Faces[0].Surface
    if abs(shape.Volume - 4.0 / 3.0 * math.pi * sf.Radius ** 3) > 1e-6 * shape.Volume:
        return None
    return sf.Center, sf.Axis, sf.Radius


def _offset(shape, dist, join):
    if dist <= TOL_OFFSET:
        return shape
    try:
        out = shape.makeOffsetShape(dist, 1e-4, False, False, 0, JOINS[join], False)
        if not out.isNull() and out.Solids:
            return out
    except Exception as e:
        err = e
    else:
        err = "no solid"
    # OCCT's offset fails on a sphere that carries a location (a sphere moved by a placement); the offset of
    # a whole sphere is the concentric sphere, for both joins
    sphere = _whole_sphere(shape)
    if sphere is not None:
        centre, axis, radius = sphere
        return Part.makeSphere(radius + dist, centre, axis, -90, 90, 360)
    raise ValueError("the tool could not be offset by %g mm: %s" % (dist, err))


class Indent:
    """Proxy of an ``Indent`` (PartDesign::FeatureSubtractivePython)."""

    def __init__(self, fp):
        fp.addProperty("App::PropertyLink", "Tool", "Indent", "A shape binder of the body that holds the tool body")
        fp.addProperty("App::PropertyDistance", "Clearance", "Indent", "Offset of the tool before it is removed")
        fp.addProperty("App::PropertyDistance", "Thickness", "Indent", "Wrap: material added outside the base around the cut")
        fp.addProperty("App::PropertyEnumeration", "Join", "Indent", "Join of the offset: Intersection keeps corners, Arc rounds them")
        fp.Join = list(JOINS)
        fp.Proxy = self

    def execute(self, fp):
        try:
            self._execute(fp)
        except ValueError as e:
            _fail(fp, str(e))

    def _execute(self, fp):
        base = _base_solid(fp)
        clear, thick = fp.Clearance.Value, fp.Thickness.Value
        if clear < 0 or thick < 0:
            raise ValueError(MSG_NEGATIVE)
        if fp.Tool is not None and fp.Tool.isDerivedFrom("PartDesign::SubShapeBinder"):
            target = _body_of(fp)
            if any(_contains(o, target) for o, _ in _binder_sources(fp.Tool)):
                raise ValueError(MSG_CONTAINS)
        tool = _tool_solid(fp.Tool)
        inner = _offset(tool, clear, fp.Join)
        fp.AddSubShape = inner
        result = base.cut(inner)
        if base.Volume - result.Volume < TOL_VOL:
            raise ValueError(MSG_UNTOUCHED)
        if thick > 0:
            shell = _offset(tool, clear + thick, fp.Join).cut(inner)
            bump = shell.cut(base)  # the part of the shell outside the original solid
            if not bump.isNull() and bump.Volume > TOL_VOL:
                result = result.fuse(bump)
        if len(base.Solids) == 1 and len(result.Solids) != 1:
            raise ValueError(MSG_SPLITS)
        _finish(fp, result)


def _binder_sources(binder):
    out = []
    for item in binder.Support or []:
        out.append((item[0], item[1]))
    return out


def _contains(obj, target, depth=0):
    """True when ``obj`` is ``target`` or a group or part (at any depth) that holds it."""
    if obj is None or depth > 32:
        return False
    if obj == target:
        return True
    return any(_contains(child, target, depth + 1) for child in (getattr(obj, "Group", None) or []))


def makeIndent(body, tool, clearance=0.0, thickness=0.0, join="Intersection", name="Indent"):
    """Cut the shape of ``tool`` (a body, or a shape binder already inside ``body``) out of ``body``.

    The removed solid is the tool offset outward by ``clearance``; with ``thickness`` the wrap between the
    offsets by ``clearance + thickness`` and ``clearance`` is added where it lies outside the base. A body is
    wrapped in a ``PartDesign::SubShapeBinder`` created inside ``body``, which follows the tool body's placement.
    """
    if join not in JOINS:
        raise ValueError("join must be one of %s" % ", ".join(JOINS))
    if body is None or not body.isDerivedFrom("PartDesign::Body"):
        raise ValueError("the first argument must be a PartDesign::Body")
    if tool is not None and (tool == body or (tool.isDerivedFrom("PartDesign::SubShapeBinder")
                                              and any(o == body for o, _ in _binder_sources(tool)))):
        raise ValueError("the tool is the target body")
    if tool is not None and not tool.isDerivedFrom("PartDesign::SubShapeBinder") and _contains(tool, body):
        raise ValueError(MSG_CONTAINS)
    if tool is not None and tool.isDerivedFrom("PartDesign::Body"):
        binder = body.newObject("PartDesign::SubShapeBinder", name + "Tool")
        binder.Support = [(tool, "")]
        body.Document.recompute()
    elif tool is not None and tool.isDerivedFrom("PartDesign::SubShapeBinder") and _body_of(tool) == body:
        binder = tool
    else:
        raise ValueError("the tool must be a body or a shape binder inside the target body")
    fp = _new_feature(body, "PartDesign::FeatureSubtractivePython", name)
    Indent(fp)
    _attach_view(fp, ViewProviderIndent)
    fp.Tool = binder
    fp.Clearance = clearance
    fp.Thickness = thickness
    fp.Join = join
    body.Document.recompute()
    return fp
