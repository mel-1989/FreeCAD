# SPDX-License-Identifier: LGPL-2.1-or-later
"""Dome, rib, indent and twisted sweep for PartDesign (cad-fork G15 slices 3a and 4a).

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

``makeTwistSweep`` (slice 4a): a closed profile swept along a line or an arc while it turns about the
spine (right-hand twist) and scales linearly (Cavalieri's principle gives V = A L (1 + s + s^2) / 3 on a straight
spine whatever the twist). It is built with OCCT ``BRepOffsetAPI_MakePipeShell`` on the spine with one auxiliary
spine that carries the rotation (a helix, or a B-spline wound around an arc) and exactly two sections.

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
MSG_PROFILE = "the profile must be one closed planar wire"
MSG_SPINE = "the spine must be one line or arc"
MSG_SPINE_START = "the spine must start on the profile plane"
MSG_PERP = "the profile must be perpendicular to the spine"
MSG_SCALE = "end scale must be positive, from 0.01 to 100"
MSG_TWIST = "twist must be within 1440 degrees"
MSG_AXIS = "the profile reaches the spine's axis"
MSG_GUIDE_SCALE = "a guide sets the scale: leave the end scale at 1"
MSG_GUIDE_LINE = "the guide must be a straight line beside a straight spine"
MSG_GUIDE_PLANE = "the guide must lie in a plane with the spine, reach from the profile plane to the end plane and not touch the spine"
MSG_SWEEP = "the sweep failed"
MSG_SWEEP_CONNECTED = "the sweep is not connected to the body"
MSG_SWEEP_UNTOUCHED = "the sweep does not touch the body"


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


# ----------------------------------------------------------------------------------------------
# Twisted and scaled sweep
# ----------------------------------------------------------------------------------------------

TOL_PLANE = 1.0e-7
MIN_SCALE = 0.01
MAX_SCALE = 100.0
MAX_TWIST = 1440.0  # more turns than this can take OCCT minutes
AUX_RADIUS = 8.0  # radius of the auxiliary spine around the spine: it only carries the rotation, any radius works


def _bop_clean(shape):
    """False when OCCT's BOPCheck reports a self-intersection (``Shape.check(True)`` raises with
    ``SelfIntersect`` in its text); other codes, such as InvalidCurveOnSurface on a valid multi-turn
    twist, do not refuse."""
    try:
        shape.check(True)
    except Exception as e:
        return "SelfIntersect" not in str(e)
    return True


def _combine(base, tool, subtractive):
    """The one place a sweep meets its base: the result-level guards in ``TwistSweep._execute`` run after it,
    and tests patch it to reach them."""
    return base.cut(tool) if subtractive else base.fuse(tool)


class ViewProviderTwistSweep(ViewProviderFeature):
    """Draws a twisted sweep; editing (double click, ``setEdit``) opens its task panel."""

    icon = "PartDesign_TwistSweep"
    fallback = ":/icons/PartDesign_AdditivePipe.svg"


class ViewProviderTwistCut(ViewProviderTwistSweep):
    icon = "PartDesign_SubtractiveTwistSweep"
    fallback = ":/icons/PartDesign_SubtractivePipe.svg"


def _link_edges(link, what):
    """(object, [edges of the link]) of a LinkSub value: the named edge, or every edge when none is named."""
    if not link or link[0] is None:
        raise ValueError(what)
    obj, subs = link[0], list(link[1] or [])
    shape = getattr(obj, "Shape", None)
    if shape is None or shape.isNull():
        raise ValueError(what)
    if not subs:
        return obj, list(shape.Edges)
    edges = []
    for sub in subs:
        try:
            e = shape.getElement(sub)
        except Exception:
            raise ValueError(what)
        if e.ShapeType != "Edge":
            raise ValueError(what)
        edges.append(e)
    return obj, edges


def _edge_in_body(edge, obj, body):
    return _bake(edge, _to_local(obj, body).multiply(edge.Placement))


def _edge_geometry(edge):
    """(kind, P0, P1, t0, centre) of a baked line or arc edge in the edge's own direction; kind is
    ``"line"`` or ``"arc"``, anything else (and a full circle) is refused by the caller."""
    kind = type(edge.Curve).__name__
    if kind in ("Line", "LineSegment"):
        kind = "line"
    elif kind == "Circle" and not edge.isClosed():
        kind = "arc"
    else:
        return None
    first, last = edge.FirstParameter, edge.LastParameter
    p0, p1 = edge.valueAt(first), edge.valueAt(last)
    t0 = edge.tangentAt(first)
    if edge.Orientation == "Reversed":
        p0, p1, t0 = p1, p0, edge.tangentAt(last) * -1
    if t0.Length < 1e-12:
        return None
    t0 = t0 * (1.0 / t0.Length)
    return kind, p0, p1, t0, (edge.Curve.Center if kind == "arc" else None)


class TwistSweep:
    """Proxy of a ``TwistSweep`` (PartDesign::FeatureAdditivePython, or FeatureSubtractivePython)."""

    def __init__(self, fp):
        fp.addProperty("App::PropertyLink", "Profile", "TwistSweep", "A sketch of the body holding one closed wire, in a plane through the spine's start and perpendicular to it")
        fp.addProperty("App::PropertyLinkSub", "Spine", "TwistSweep", "A sketch (its only edge) or an edge of a feature of the body: one line or arc")
        # not PropertyAngle: it silently clamps at 360 degrees, and a twist may run to several turns
        fp.addProperty("App::PropertyQuantity", "Twist", "TwistSweep", "Total turn of the profile about the spine in degrees, right-handed about the spine's direction")
        fp.addProperty("App::PropertyFloat", "EndScale", "TwistSweep", "Scale of the profile at the spine's end about the spine point (linear in between)")
        fp.addProperty("App::PropertyLinkSub", "Guide", "TwistSweep", "Optional straight line beside a straight spine that sets the scale as a radius law")
        fp.addProperty("App::PropertyBool", "Subtractive", "TwistSweep", "Cut instead of add (fixed when the feature is made)", 0, True)
        fp.addProperty("App::PropertyBool", "Reverse", "TwistSweep", "Take the spine edge in the opposite direction: the profile sits at its other end")
        fp.EndScale = 1.0
        fp.Proxy = self

    def onDocumentRestored(self, fp):
        """A file saved before ``Reverse`` existed gets it, False."""
        if "Reverse" not in fp.PropertiesList:
            fp.addProperty("App::PropertyBool", "Reverse", "TwistSweep", "Take the spine edge in the opposite direction: the profile sits at its other end")

    def execute(self, fp):
        try:
            self._execute(fp)
        except ValueError as e:
            _fail(fp, str(e))

    # -- inputs ------------------------------------------------------------------------------
    def _profile(self, fp, body):
        sk = fp.Profile
        if sk is None or not sk.isDerivedFrom("Sketcher::SketchObject"):
            raise ValueError(MSG_PROFILE)
        shape = sk.Shape
        if shape.isNull() or len(shape.Wires) != 1 or len(shape.Edges) != len(shape.Wires[0].Edges):
            raise ValueError(MSG_PROFILE)
        wire = _bake(shape.Wires[0], _to_local(sk, body).multiply(shape.Wires[0].Placement))
        if not wire.isClosed():
            raise ValueError(MSG_PROFILE)
        try:
            face = Part.Face(wire)
            plane = face.Surface
            if type(plane).__name__ != "Plane" or not face.isValid():
                raise ValueError(MSG_PROFILE)
        except Part.OCCError:
            raise ValueError(MSG_PROFILE)
        n = plane.Axis
        return wire, plane.Position, n * (1.0 / n.Length)

    def _spine(self, fp, body):
        try:
            obj, edges = _link_edges(fp.Spine, MSG_SPINE)
        except ValueError:
            raise ValueError(MSG_SPINE)
        if len(edges) != 1:
            raise ValueError(MSG_SPINE)
        edge = _edge_in_body(edges[0], obj, body)
        if getattr(fp, "Reverse", False):
            edge = edge.copy()
            edge.reverse()
        geo = _edge_geometry(edge)
        if geo is None:
            raise ValueError(MSG_SPINE)
        return edge, geo

    def _guide(self, fp, body, kind, p0, p1, t0):
        """The scale a guide implies: |G(L) - P1| / |G(0) - P0|."""
        if kind != "line":
            raise ValueError(MSG_GUIDE_LINE)
        try:
            obj, edges = _link_edges(fp.Guide, MSG_GUIDE_LINE)
        except ValueError:
            raise ValueError(MSG_GUIDE_LINE)
        if len(edges) != 1:
            raise ValueError(MSG_GUIDE_LINE)
        ge = _edge_in_body(edges[0], obj, body)
        if type(ge.Curve).__name__ not in ("Line", "LineSegment"):
            raise ValueError(MSG_GUIDE_LINE)
        a, b = ge.valueAt(ge.FirstParameter), ge.valueAt(ge.LastParameter)
        if abs((a - p0).dot(t0)) > TOL_PLANE or abs((b - p1).dot(t0)) > TOL_PLANE:
            a, b = b, a  # either end may come first
            if abs((a - p0).dot(t0)) > TOL_PLANE or abs((b - p1).dot(t0)) > TOL_PLANE:
                raise ValueError(MSG_GUIDE_PLANE)
        gdir = b - a
        if gdir.Length < 1e-9:
            raise ValueError(MSG_GUIDE_PLANE)
        # coplanar with the spine: the triple product of the spine direction, the guide direction and a
        # vector between them vanishes
        if abs((a - p0).dot(t0.cross(gdir * (1.0 / gdir.Length)))) > TOL_PLANE:
            raise ValueError(MSG_GUIDE_PLANE)
        d0, d1 = (a - p0).Length, (b - p1).Length
        if d0 < TOL_PLANE or d1 < TOL_PLANE or (a - p0).dot(b - p1) <= 0:
            raise ValueError(MSG_GUIDE_PLANE)
        return d1 / d0

    # -- the sweep ---------------------------------------------------------------------------
    @staticmethod
    def _scaled(wire, scale):
        out = wire.copy()
        if abs(scale - 1.0) > 1e-15:
            m = FreeCAD.Matrix()
            m.scale(scale, scale, scale)
            out = out.transformShape(m, True)
        return out

    def _tool(self, wire_body, kind, p0, p1, t0, centre, length, twist, scale):
        """The sweep solid in the body's coordinates. Built in a local frame whose +Z is the spine's start
        tangent and whose +X points to the arc's centre, then moved by one placement."""
        if kind == "line":
            xdir = t0.cross(V(0, 0, 1)) if abs(t0.z) < 0.9 else t0.cross(V(1, 0, 0))
            xdir = xdir * (1.0 / xdir.Length)
        else:
            xdir = centre - p0
            xdir = xdir - t0 * xdir.dot(t0)
            xdir = xdir * (1.0 / xdir.Length)
        ydir = t0.cross(xdir)
        m = FreeCAD.Matrix(xdir.x, ydir.x, t0.x, p0.x, xdir.y, ydir.y, t0.y, p0.y, xdir.z, ydir.z, t0.z, p0.z, 0, 0, 0, 1)
        pl = FreeCAD.Placement(m)
        start = _bake(wire_body, pl.inverse())
        use_aux = abs(twist) >= 1e-9
        radius = (centre - p0).Length if kind == "arc" else None
        theta = length / radius if kind == "arc" else None

        def point(b):
            return V(radius - radius * math.cos(b), 0, radius * math.sin(b))

        def section(u):
            sec = self._scaled(start, 1.0 + (scale - 1.0) * u)
            if use_aux:
                sec.rotate(V(0, 0, 0), V(0, 0, 1), twist * u)
            if kind == "line":
                sec.translate(V(0, 0, length * u))
            else:
                sec.rotate(V(0, 0, 0), V(0, 1, 0), math.degrees(theta * u))
                sec.translate(point(theta * u))
            return sec

        aux = None
        if kind == "line":
            spine = Part.Wire(Part.makeLine(V(0, 0, 0), V(0, 0, length)))
            if use_aux:
                aux = Part.makeHelix(length * 360.0 / abs(twist), length, AUX_RADIUS, 0, twist < 0)
        else:
            spine = Part.Wire(Part.Arc(point(0.0), point(theta / 2), point(theta)).toShape())
            if use_aux:
                r = min(AUX_RADIUS, 0.25 * radius)
                n = 41 + int(abs(twist) / 5.0)
                pts = []
                for i in range(n):
                    u = i / (n - 1.0)
                    b, th = u * theta, math.radians(twist) * u
                    inward = V(math.cos(b), 0, -math.sin(b))
                    pts.append(point(b) + inward * (r * math.cos(th)) + V(0, 1, 0) * (r * math.sin(th)))
                bs = Part.BSplineCurve()
                bs.interpolate(pts)
                aux = Part.Wire(bs.toShape())
        try:
            mk = Part.BRepOffsetAPI.MakePipeShell(spine)
            mk.setTolerance(1e-6, 1e-6, 1e-4)  # the default tolerances cost up to 0.03 mm^3 and an invalid solid at twist 720, scale 3
            if aux is not None:
                mk.setAuxiliarySpine(aux, False, 0)  # CurvilinearEquivalence True is 80 to 340 mm^3 wrong
            mk.add(start)
            mk.add(section(1.0))
            mk.build()
            mk.makeSolid()
            piece = mk.shape()
        except Exception:
            raise ValueError(MSG_SWEEP)
        if piece.isNull() or not piece.Solids or not piece.isValid() or abs(piece.Volume) < 1e-9:
            raise ValueError(MSG_SWEEP)
        if piece.Volume < 0:
            piece.reverse()
        if not _bop_clean(piece) or not piece.Volume > 0:
            raise ValueError(MSG_SWEEP)
        return _bake(piece, pl)

    def _execute(self, fp):
        cut = fp.TypeId == "PartDesign::FeatureSubtractivePython"
        body = _body_of(fp)
        base = None
        if fp.BaseFeature is not None and not fp.BaseFeature.Shape.isNull() and fp.BaseFeature.Shape.Solids:
            base = fp.BaseFeature.Shape
        elif cut:
            _base_solid(fp)
        twist = fp.Twist.Value
        if not (math.isfinite(twist) and abs(twist) <= MAX_TWIST):
            raise ValueError(MSG_TWIST)
        wire, centre, normal = self._profile(fp, body)
        edge, (kind, p0, p1, t0, arc_centre) = self._spine(fp, body)
        if abs((p0 - centre).dot(normal)) > TOL_PLANE:
            raise ValueError(MSG_SPINE_START)
        if normal.cross(t0).Length > TOL_PLANE:
            raise ValueError(MSG_PERP)
        scale = fp.EndScale
        if not (math.isfinite(scale) and MIN_SCALE <= scale <= MAX_SCALE):
            raise ValueError(MSG_SCALE)
        has_guide = bool(fp.Guide) and fp.Guide[0] is not None
        if has_guide:
            if abs(scale - 1.0) > 1e-12:
                raise ValueError(MSG_GUIDE_SCALE)
            scale = self._guide(fp, body, kind, p0, p1, t0)
        if kind == "arc":
            rho = max((q - p0).Length for q in wire.discretize(Number=400))
            if rho * max(1.0, scale) >= (arc_centre - p0).Length - TOL_PLANE:
                raise ValueError(MSG_AXIS)
        tool = self._tool(wire, kind, p0, p1, t0, arc_centre, edge.Length, twist, scale)
        fp.AddSubShape = tool
        if base is None:
            result = tool
        elif cut:
            result = _combine(base, tool, True)
            if result.Volume > base.Volume * (1 + 1e-9):
                raise ValueError(MSG_SWEEP)
            if base.Volume - result.Volume < 1e-9 * base.Volume:
                raise ValueError(MSG_SWEEP_UNTOUCHED)
        else:
            result = _combine(base, tool, False)
            if result.Volume < base.Volume * (1 - 1e-9):
                raise ValueError(MSG_SWEEP)
        if not result.Volume > 0:
            raise ValueError(MSG_SWEEP)
        if base is not None and len(base.Solids) == 1 and len(result.Solids) != 1:
            raise ValueError(MSG_SWEEP_CONNECTED)
        _finish(fp, result)


def makeTwistSweep(body, profile, spine, twist=0.0, end_scale=1.0, guide=None, subtractive=False, name="TwistSweep", reverse=False):
    """Sweep the closed wire of sketch ``profile`` along ``spine`` while it turns by ``twist`` degrees about the
    spine (right-handed about the spine's direction) and scales linearly to ``end_scale`` about the spine point;
    add it to ``body`` (cut it out when ``subtractive``) and return the feature.

    ``spine`` is a sketch with one edge, or ``(feature, "EdgeN")``: one line or one circular arc, starting on the
    profile's plane and perpendicular to it. ``guide`` (same forms) is a straight line beside a straight spine
    that sets the scale as a radius law (then ``end_scale`` stays 1). ``reverse`` takes the spine in the opposite
    direction: the profile then sits at the edge's other end and the twist is right-handed about the reversed tangent.
    """
    typeid = "PartDesign::FeatureSubtractivePython" if subtractive else "PartDesign::FeatureAdditivePython"
    fp = _new_feature(body, typeid, name)
    TwistSweep(fp)
    _attach_view(fp, ViewProviderTwistCut if subtractive else ViewProviderTwistSweep)

    def link(ref):
        if ref is None:
            return None
        if isinstance(ref, (tuple, list)):
            obj, sub = ref
            return (obj, [sub] if isinstance(sub, str) else list(sub))
        return (ref, [])

    fp.Profile = profile
    fp.Spine = link(spine)
    fp.Twist = twist
    fp.EndScale = end_scale
    if guide is not None:
        fp.Guide = link(guide)
    fp.Subtractive = bool(subtractive)
    fp.Reverse = bool(reverse)
    body.Document.recompute()
    return fp


# ----------------------------------------------------------------------------------------------
# Boundary (slice 5a)
# ----------------------------------------------------------------------------------------------

TOL_GORDON = 1.0e-4  # fixed: the probe measured no effect on an exact network
TOL_HIT = 1.0e-6  # a guide meets a profile, and the patches sew, within this

MSG_B_PROFILES = "a boundary needs at least two profiles"
MSG_B_GUIDES = "a boundary needs at least two guides"
MSG_B_WIRE = "each profile must be one closed planar wire"
MSG_B_RUN = "each guide must run from the first profile to the last"
MSG_B_CROSS = "each guide must cross every profile in order"
MSG_B_NETWORK = "the profiles and guides do not form a network"
MSG_B_SURFACE = "the boundary surface failed"
MSG_B_FAILED = "the boundary failed"
MSG_B_CONNECTED = "the boundary is not connected to the body"
MSG_B_UNTOUCHED = "the boundary does not touch the body"
MSG_B_NO_BASE = "a boundary cut needs a base solid"
MSG_B_NO_SURFACE = "the Surface module is not available"


def _load_surface():
    """The optional ``Surface`` module (built with ``BUILD_SURFACE``); tests patch this to raise ``ImportError``."""
    import Surface

    return Surface


class ViewProviderBoundary(ViewProviderFeature):
    """Draws a boundary boss; 5a has no task panel yet (editing is by property)."""

    icon = "PartDesign_Boundary"
    fallback = ":/icons/PartDesign_AdditiveLoft.svg"


class ViewProviderBoundaryCut(ViewProviderBoundary):
    icon = "PartDesign_SubtractiveBoundary"
    fallback = ":/icons/PartDesign_SubtractiveLoft.svg"


def _vkey_index(points, p, tol=1e-5):
    for i, q in enumerate(points):
        if (q - p).Length <= tol:
            return i
    return None


def _split_profile(wire, hits, axis):
    """Cut the closed ``wire`` at the points ``hits`` (one per guide, in guide order); returns
    ``[(guide_from, guide_to, Wire)]``, one wire per stretch between neighbouring hits, in loop order."""
    pts = [hits[i] for i in range(len(hits))]
    for i in range(len(pts)):
        for j in range(i):
            if (pts[i] - pts[j]).Length <= 1e-6:
                raise ValueError(MSG_B_NETWORK)
    fused = wire.generalFuse([Part.Vertex(p) for p in pts], 1e-7)[0]
    edges = list(fused.Edges)
    nodes = []  # distinct end points of the pieces
    ends = []
    for e in edges:
        pair = []
        for p in (e.valueAt(e.FirstParameter), e.valueAt(e.LastParameter)):
            k = _vkey_index(nodes, p)
            if k is None:
                nodes.append(p)
                k = len(nodes) - 1
            pair.append(k)
        ends.append(pair)
    hit_node = {}
    for g, p in enumerate(pts):
        k = _vkey_index(nodes, p)
        if k is None:
            raise ValueError(MSG_B_NETWORK)
        hit_node[k] = g
    adj = {}
    for i, (a, b) in enumerate(ends):
        adj.setdefault(a, []).append((i, b))
        adj.setdefault(b, []).append((i, a))
    start = _vkey_index(nodes, pts[0])
    cur, gfrom = start, 0
    used, chain, out = set(), [], []
    centre = Part.Face(wire).CenterOfMass

    def counter_clockwise(i):
        e = edges[i]
        mid = e.valueAt((e.FirstParameter + e.LastParameter) / 2.0)
        return (nodes[cur] - centre).cross(mid - centre).dot(axis) > 0

    for step in range(len(edges) + 1):
        cand = [t for t in adj.get(cur, []) if t[0] not in used]
        if not cand:
            break
        if step == 0 and len(cand) > 1:  # one fixed sense around the loop in every profile
            cand.sort(key=lambda t: not counter_clockwise(t[0]))
        i, other = cand[0]
        used.add(i)
        chain.append(edges[i])
        cur = other
        if cur in hit_node:
            try:
                piece = Part.Wire(Part.sortEdges(chain)[0])
            except Exception:
                raise ValueError(MSG_B_NETWORK)
            if (piece.OrderedVertexes[0].Point - nodes[_vkey_index(nodes, pts[gfrom])]).Length > 1e-5:
                piece.reverse()  # every piece runs from its first guide to its second
            out.append((gfrom, hit_node[cur], piece))
            gfrom, chain = hit_node[cur], []
    if len(used) != len(edges) or chain or len(out) != len(pts):
        raise ValueError(MSG_B_NETWORK)
    return out


TURN_MAX = 90.0  # degrees: no patch piece turns its tangent by more than this
CUT_SAMPLES = 64
VIRTUAL_SAMPLES = 13


def _match_pieces(splits, count):
    """[(guide_a, guide_b, [piece on every profile])], the pieces of one pair of neighbouring guides matched across profiles."""
    groups = []
    used = [set() for _ in range(count)]
    for (ga, gb, w0) in splits[0]:
        pieces = [w0]
        for k in range(1, count):
            cands = [i for i, (a, b, _w) in enumerate(splits[k]) if {a, b} == {ga, gb} and i not in used[k]]
            if not cands:
                raise ValueError(MSG_B_NETWORK)
            if len(cands) > 1:
                cands.sort(key=lambda i: (splits[k][i][2].CenterOfMass - w0.CenterOfMass).Length)
            used[k].add(cands[0])
            pieces.append(splits[k][cands[0]][2])
        groups.append((ga, gb, pieces))
    return groups


def _is_line(edge):
    return type(edge.Curve).__name__ == "Line"


def _turning_fractions(edge):
    """Length fractions of ``edge`` that cut it into ``ceil(turning / TURN_MAX)`` parts of equal tangent turning."""
    length = edge.Length
    tangents = []
    for i in range(CUT_SAMPLES + 1):
        t = edge.tangentAt(edge.getParameterByLength(length * i / CUT_SAMPLES))
        t.normalize()
        tangents.append(t)
    cum = [0.0]
    for i in range(CUT_SAMPLES):
        cum.append(cum[-1] + math.degrees(math.acos(max(-1.0, min(1.0, tangents[i].dot(tangents[i + 1]))))))
    total = cum[-1]
    parts = max(1, int(math.ceil(total / TURN_MAX - 1e-9)))
    out = []
    for j in range(1, parts):
        target = total * j / parts
        for i in range(CUT_SAMPLES):
            if cum[i] <= target <= cum[i + 1]:
                step = 0.0 if cum[i + 1] == cum[i] else (target - cum[i]) / (cum[i + 1] - cum[i])
                out.append((i + step) / CUT_SAMPLES)
                break
    return out


def _piece_cut_fractions(piece, any_curved):
    """Arc-length fractions of ``piece`` (a wire running from its first guide to its second) at which it is cut."""
    edges = piece.OrderedEdges
    total = sum(e.Length for e in edges)
    out = []
    run = 0.0
    for i, e in enumerate(edges):
        if not _is_line(e):
            out += [(run + e.Length * f) / total for f in _turning_fractions(e)]
        run += e.Length
        if i < len(edges) - 1 and any_curved:
            out.append(run / total)  # the junction of two edges
    return out


def _cut_fractions(pieces):
    """The union over the profiles' matched pieces of the fractions where the group is cut; none for all-line pieces."""
    any_curved = any(not _is_line(e) for p in pieces for e in p.Edges)
    if not any_curved:
        return []
    fractions = []
    for p in pieces:
        fractions += _piece_cut_fractions(p, any_curved)
    out = []
    for f in sorted(fractions):
        if 1e-6 < f < 1 - 1e-6 and (not out or f - out[-1] > 1e-6):
            out.append(f)
    return out


def _point_at_fraction(wire, fraction):
    """The point at arc-length ``fraction`` along ``wire`` in its vertex order."""
    edges = wire.OrderedEdges
    target = fraction * sum(e.Length for e in edges)
    run = 0.0
    cur = wire.OrderedVertexes[0].Point
    for e in edges:
        a, b = e.valueAt(e.FirstParameter), e.valueAt(e.LastParameter)
        forward = (a - cur).Length <= (b - cur).Length
        if run + e.Length >= target - 1e-12:
            d = target - run
            d = max(0.0, min(e.Length, d if forward else e.Length - d))
            return e.valueAt(e.getParameterByLength(d))
        run += e.Length
        cur = b if forward else a
    return wire.OrderedVertexes[-1].Point


def _edge_fraction_point(edge, f):
    return edge.valueAt(edge.getParameterByLength(max(0.0, min(1.0, f)) * edge.Length))


def _edge_fraction_of(edge, p):
    if edge.Length <= 0:
        return 0.0
    return edge.Curve.length(edge.FirstParameter, edge.Curve.parameter(p)) / edge.Length


def _virtual_guide(ga, gb, hit_a, hit_b, qs, s):
    """A guide through the profile points ``qs``: the blend (1 - s) ga + s gb of the two real guides at equal
    arc-length fraction plus the offset from that blend to ``qs`` at the profiles (interpolated linearly between)."""
    count = len(qs)
    at = []
    offsets = []
    for k in range(count):
        fa, fb = _edge_fraction_of(ga, hit_a[k]), _edge_fraction_of(gb, hit_b[k])
        at.append(0.0 if k == 0 else (1.0 if k == count - 1 else 0.5 * (fa + fb)))
        offsets.append(qs[k] - (hit_a[k] * (1 - s) + hit_b[k] * s))
    samples = sorted(set([i / (VIRTUAL_SAMPLES - 1.0) for i in range(VIRTUAL_SAMPLES)] + at))

    def offset(f):
        for i in range(count - 1):
            if at[i] - 1e-12 <= f <= at[i + 1] + 1e-12:
                t = 0.0 if at[i + 1] == at[i] else (f - at[i]) / (at[i + 1] - at[i])
                return offsets[i] * (1 - t) + offsets[i + 1] * t
        return offsets[-1]

    pts = [_edge_fraction_point(ga, f) * (1 - s) + _edge_fraction_point(gb, f) * s + offset(f) for f in samples]
    bs = Part.BSplineCurve()
    bs.interpolate(pts)
    return bs.toShape()


def _mixed(pieces):
    """Some pieces all straight and some holding a curve."""
    line = any(all(_is_line(e) for e in p.Edges) for p in pieces)
    curve = any(any(not _is_line(e) for e in p.Edges) for p in pieces)
    return line and curve


def _to_bspline_wire(wire):
    edges = []
    for e in wire.OrderedEdges:
        if type(e.Curve).__name__ == "BSplineCurve":
            edges.append(e)
        else:
            edges.append(e.Curve.toBSpline(e.FirstParameter, e.LastParameter).toShape())
    return Part.Wire(edges)


class Boundary:
    """Proxy of a ``Boundary`` (PartDesign::FeatureAdditivePython, or FeatureSubtractivePython): the solid
    bounded by closed profiles and guide curves, one Gordon surface per pair of neighbouring guides."""

    def __init__(self, fp):
        fp.addProperty("App::PropertyLinkList", "Profiles", "Boundary", "Sketches of the body, one closed planar wire each: the first and last are the ends, middle ones follow in order along the guides")
        fp.addProperty("App::PropertyLinkSubList", "Guides", "Boundary", "Guide edges, each running from the first profile to the last")
        fp.addProperty("App::PropertyBool", "Subtractive", "Boundary", "Cut instead of add (fixed when the feature is made)", 0, True)
        fp.Proxy = self

    def execute(self, fp):
        try:
            self._execute(fp)
        except ValueError as e:
            _fail(fp, str(e))
        except Exception as e:  # OCCT and the Surface module raise their own types
            _fail(fp, "%s: %s" % (MSG_B_FAILED, str(e)[:120]))

    # -- inputs ------------------------------------------------------------------------------
    @staticmethod
    def _profile(sk, body):
        shape = getattr(sk, "Shape", None)
        if shape is None or shape.isNull() or len(shape.Wires) != 1 or len(shape.Edges) != len(shape.Wires[0].Edges):
            raise ValueError(MSG_B_WIRE)
        wire = _bake(shape.Wires[0], _to_local(sk, body).multiply(shape.Wires[0].Placement))
        if not wire.isClosed():
            raise ValueError(MSG_B_WIRE)
        try:
            face = Part.Face(wire)
            if type(face.Surface).__name__ != "Plane" or not face.isValid():
                raise ValueError(MSG_B_WIRE)
        except Part.OCCError:
            raise ValueError(MSG_B_WIRE)
        return wire

    @staticmethod
    def _guides(fp, body):
        out = []
        for link in fp.Guides:
            if not link or link[0] is None:
                raise ValueError(MSG_B_RUN)
            try:
                obj, edges = _link_edges(link, MSG_B_RUN)
            except ValueError:
                raise ValueError(MSG_B_RUN)
            for e in edges:
                out.append(_edge_in_body(e, obj, body))
        return out

    def _orient(self, guides, wires):
        """[(edge running from the first profile to the last, parameter of the hit on every profile)]."""
        first, last = wires[0], wires[-1]
        out = []
        for g in guides:
            if g.ShapeType != "Edge" or g.isClosed():
                raise ValueError(MSG_B_RUN)
            a, b = g.valueAt(g.FirstParameter), g.valueAt(g.LastParameter)
            if (a - b).Length <= TOL_HIT:
                raise ValueError(MSG_B_RUN)
            hit = {}
            ok = False
            for flip in (False, True):
                p, q = (b, a) if flip else (a, b)
                d0 = first.distToShape(Part.Vertex(p))
                d1 = last.distToShape(Part.Vertex(q))
                if d0[0] <= TOL_HIT and d1[0] <= TOL_HIT:
                    ok = True
                    hit = {0: d0[1][0][0], len(wires) - 1: d1[1][0][0]}  # the points on the profiles
                    break
            if not ok:
                raise ValueError(MSG_B_RUN)
            edge = g
            if flip:
                # a really reversed curve: makeGordon reads the curve's own direction, not the edge orientation
                bs = g.Curve.toBSpline(g.FirstParameter, g.LastParameter)
                bs.reverse()
                edge = bs.toShape()
            # where the guide meets each middle profile, and in which order along the guide
            curve = g.Curve
            sign = -1.0 if flip else 1.0
            ts = [sign * curve.parameter(a if not flip else b)]
            for k in range(1, len(wires) - 1):
                d = wires[k].distToShape(g)
                if d[0] > TOL_HIT:
                    raise ValueError(MSG_B_CROSS)
                hit[k] = d[1][0][0]
                ts.append(sign * curve.parameter(d[1][0][1]))
            ts.append(sign * curve.parameter(b if not flip else a))
            if any(ts[i + 1] <= ts[i] + 1e-9 for i in range(len(ts) - 1)):
                raise ValueError(MSG_B_CROSS)
            out.append((edge, hit))
        return out

    # -- the tool ------------------------------------------------------------------------------
    def _tool(self, wires, oriented, surface):
        n = len(oriented)
        axis = V(0, 0, 0)
        for edge, hit in oriented:
            axis = axis + (hit[len(wires) - 1] - hit[0])
        if axis.Length < 1e-9:
            raise ValueError(MSG_B_NETWORK)
        axis = axis * (1.0 / axis.Length)
        hits = [{i: oriented[i][1][k] for i in range(n)} for k in range(len(wires))]
        splits = [_split_profile(w, hits[k], axis) for k, w in enumerate(wires)]
        groups = _match_pieces(splits, len(wires))
        # where a long or joined curve piece is cut: virtual guides, so that no patch holds a face that
        # OCCT's mass properties get wrong (a piece turning more than 90 degrees, or a curve joined to a line)
        fractions = [_cut_fractions(pieces) for (_a, _b, pieces) in groups]
        guide_edges = {i: oriented[i][0] for i in range(n)}
        if any(fractions):
            vid = n
            virtual = []
            for (ga, gb, pieces), fr in zip(groups, fractions):
                for s in fr:
                    qs = [_point_at_fraction(p, s) for p in pieces]
                    for k in range(len(wires)):
                        hits[k][vid] = qs[k]
                    ha = [oriented[ga][1][k] for k in range(len(wires))]
                    hb = [oriented[gb][1][k] for k in range(len(wires))]
                    guide_edges[vid] = _virtual_guide(guide_edges[ga], guide_edges[gb], ha, hb, qs, s)
                    virtual.append(vid)
                    vid += 1
            splits = [_split_profile(w, hits[k], axis) for k, w in enumerate(wires)]
            groups = _match_pieces(splits, len(wires))
        patches = []
        for (ga, gb, pieces) in groups:
            if _mixed(pieces):  # OCCT's Gordon refuses a line piece beside an analytic arc piece
                pieces = [_to_bspline_wire(p) for p in pieces]
            try:
                res = surface.makeGordon(pieces, [guide_edges[ga], guide_edges[gb]], tolerance=TOL_GORDON)
            except Exception as e:
                status = str(e).split(":")[0].strip().split(" ")[0]
                raise ValueError("%s: %s" % (MSG_B_SURFACE, status))
            patches.append(res["surface"])
        try:
            faces = [Part.Face(s) for s in patches]
            caps = [Part.Face(wires[0]), Part.Face(wires[-1])]
            comp = Part.Compound(faces + caps)
            comp.sewShape(TOL_HIT)
            if not comp.Shells or len(comp.Shells) != 1 or not comp.Shells[0].isClosed():
                raise ValueError(MSG_B_FAILED)
            tool = Part.Solid(comp.Shells[0])
            if tool.Volume < 0:
                tool.reverse()
        except Part.OCCError:
            raise ValueError(MSG_B_FAILED)
        if tool.isNull() or not tool.isValid() or not tool.Volume > 0 or not _bop_clean(tool):
            raise ValueError(MSG_B_FAILED)
        return tool

    def _execute(self, fp):
        cut = fp.TypeId == "PartDesign::FeatureSubtractivePython"
        body = _body_of(fp)
        profiles = [p for p in fp.Profiles if p is not None]
        if len(profiles) < 2:
            raise ValueError(MSG_B_PROFILES)
        base = None
        if fp.BaseFeature is not None and not fp.BaseFeature.Shape.isNull() and fp.BaseFeature.Shape.Solids:
            base = fp.BaseFeature.Shape
        elif cut:
            raise ValueError(MSG_B_NO_BASE)
        wires = [self._profile(p, body) for p in profiles]
        guides = self._guides(fp, body)
        if len(guides) < 2:
            raise ValueError(MSG_B_GUIDES)
        try:
            surface = _load_surface()
        except ImportError:
            raise ValueError(MSG_B_NO_SURFACE)
        oriented = self._orient(guides, wires)
        tool = self._tool(wires, oriented, surface)
        fp.AddSubShape = tool
        if base is None:
            result = tool
        elif cut:
            result = _combine(base, tool, True)
            if result.isNull() or result.Volume > base.Volume * (1 + 1e-9):
                raise ValueError(MSG_B_FAILED)
            if base.Volume - result.Volume < 1e-9 * base.Volume:
                raise ValueError(MSG_B_UNTOUCHED)
        else:
            result = _combine(base, tool, False)
            if result.isNull() or result.Volume < base.Volume * (1 - 1e-9):
                raise ValueError(MSG_B_FAILED)
        if not result.Volume > 0:
            raise ValueError(MSG_B_FAILED)
        if base is not None and len(base.Solids) == 1 and len(result.Solids) != 1:
            raise ValueError(MSG_B_CONNECTED if not cut else MSG_B_FAILED)
        _finish(fp, result)


def makeBoundary(body, profiles, guides, subtractive=False, name="Boundary"):
    """Add to ``body`` (cut out of it when ``subtractive``) the solid bounded by ``profiles`` and ``guides``;
    return the feature.

    ``profiles`` are two or more objects holding one closed planar wire each (sketches of the body): the first
    and last are the ends, middle ones follow in order along the guides. ``guides`` are curves that run from the
    first profile to the last, each given as an object (every one of its edges is a guide), as
    ``(object, "EdgeN")`` or as ``(object, ["EdgeN", ...])``. Between two neighbouring guides the side is the
    Gordon surface of the two guides and the profile pieces between them (a ruled side where those are
    straight); the ends are the planar faces of the first and last profile. Needs the ``Surface`` module.
    """
    for item in profiles:
        if not isinstance(item, FreeCAD.DocumentObject):
            raise ValueError(MSG_B_WIRE)
    for item in profiles:  # an object that is not one wire at all (a solid, a compound) is refused before anything is created
        shape = getattr(item, "Shape", None)
        if item.isDerivedFrom("Sketcher::SketchObject"):
            continue  # a bad sketch still gives the Invalid feature of slice 5a
        if shape is None or shape.isNull() or len(shape.Wires) != 1 or len(shape.Edges) != len(shape.Wires[0].Edges):
            raise ValueError(MSG_B_WIRE)
    typeid = "PartDesign::FeatureSubtractivePython" if subtractive else "PartDesign::FeatureAdditivePython"
    fp = _new_feature(body, typeid, name)
    Boundary(fp)
    _attach_view(fp, ViewProviderBoundaryCut if subtractive else ViewProviderBoundary)

    links = []
    for item in guides:
        if isinstance(item, (tuple, list)):
            obj, sub = item
            subs = [sub] if isinstance(sub, str) else list(sub)
        else:
            obj, subs = item, []
        if not subs:
            shape = getattr(obj, "Shape", None)
            subs = ["Edge%d" % (i + 1) for i in range(len(shape.Edges))] if shape is not None and not shape.isNull() else []
        if subs:
            links.append((obj, subs))
    fp.Profiles = list(profiles)
    fp.Guides = links
    fp.Subtractive = bool(subtractive)
    body.Document.recompute()
    return fp
