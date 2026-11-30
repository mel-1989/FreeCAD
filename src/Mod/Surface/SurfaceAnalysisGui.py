# SPDX-License-Identifier: LGPL-2.1-or-later

"""Analysis overlays in the 3D view: curvature colour map, draft map and zebra stripes.

An overlay is one ``SoSeparator`` named ``G09_OVERLAY_<kind>`` appended under the
view's ``SoFCUnifiedSelection`` node. It is unlit, unpickable and drawn with a
polygon offset, so it sits over the shape without taking part in selection. It
never creates a document object, never touches a view provider property and is
never saved with the document. The input shapes are never modified.

An overlay is a snapshot: it is computed once from the shape as it is when shown
and does not follow later recomputes; show it again to refresh. ``clear()``
without a view acts on the active view only. The default tessellation deflection
is 0.2% of the shape's bounding-box diagonal, never below 0.01 mm.

Values are computed at exactly the rendered vertices: each face is tessellated, the
(u, v) of every vertex is found from the surface (B-spline faces match
``getUVNodes()`` by position, which is much cheaper than projecting), and the
curvature, draft angle or face normal is evaluated there with the sign and
orientation conventions of :mod:`SurfaceAnalysis` (outward positive, face
orientation and location honoured).

Conventions
-----------
Ramp
    Five stops at s = 0, 0.25, 0.5, 0.75, 1: blue, cyan, green, yellow, red, linear
    in RGB between stops.
Range
    Without a user range, ``lo = -m`` and ``hi = +m`` with ``m`` the 95th
    percentile (linear interpolation) of the absolute finite values of all vertices
    of the overlay, floored at 1e-9. ``s = clamp((value - lo) / (hi - lo), 0, 1)``.
NaN
    A vertex whose value is not finite (a pole, an apex) is coloured (0.5, 0.5, 0.5).
Draft
    Slice 1's classes at ``min_draft``: positive (0, 2/3, 0), negative
    (0.8627, 0, 0), insufficient (1, 0.7843, 0).
Zebra
    ``t = acos(clamp(n . d, -1, 1)) / pi`` with ``n`` the orientation-aware face
    normal and ``d`` the unit direction, stored as the texture coordinate. The
    texture is 256 x 1; band ``k`` (0-based, at increasing ``t``) is black for even
    ``k`` and white for odd ``k``. Stripe edges lie where ``n . d = cos(k pi / N)``.

Isophotes
    ``theta = acos(clamp(n . d, -1, 1))`` in degrees at the rendered vertices, with ``n`` the
    orientation-aware face normal. Levels are ``angles`` or ``k 180 / count`` for
    ``k = 1 ... count - 1``. In each tessellation triangle a segment joins the points on the
    triangle's edges where the linear interpolation of ``theta`` equals the level; a vertex exactly
    at a level counts as not above it, and a segment of zero length is dropped.
Curvature combs
    On each edge, ``samples`` parameters ``first + i (last - first) / (samples - 1)``; at each, the
    tooth runs from the point ``P`` to ``P + scale kappa u``, ``u`` the unit vector from the centre
    of curvature to ``P``. The automatic scale makes the longest tooth ``0.2 D``, ``D`` the diagonal
    of the edges' bounding box.

Sources (clean room): the published reflection-line and zebra technique, Klass,
"Correction of local surface irregularities using reflection lines",
Computer-Aided Design 12(2), 1980; Poeschl, "Detecting surface irregularities using isophotes",
Computer Aided Geometric Design 1(2), 1984; Farin, Curves and Surfaces for CAGD, on curvature
plots; the public Coin3D (Open Inventor) API
documentation for the scene-graph nodes; FreeCAD's own ``Part`` bindings and
:mod:`SurfaceAnalysis`.
"""

import math
import struct

import FreeCAD
import Part

import SurfaceAnalysis as SA

__all__ = [
    "show_curvature",
    "show_draft",
    "show_zebra",
    "show_isophotes",
    "show_combs",
    "remove",
    "clear",
    "Overlay",
    "placed_shape",
]

_PREFIX = "G09_OVERLAY_"
_LEGEND_PREFIX = "G09_LEGEND_"
_KIND_TITLES = {
    "gauss": "Gaussian curvature",
    "mean": "Mean curvature",
    "kmax": "Max principal curvature",
    "kmin": "Min principal curvature",
}
# screen-space layout of the legend, as fractions of the view (x to the right, y up)
_LEGEND_X0, _LEGEND_X1 = 0.90, 0.96
_LEGEND_Y0, _LEGEND_Y1 = 0.10, 0.90
_LEGEND_FONT_PX = 12
_NAN = float("nan")
_GREY = (0.5, 0.5, 0.5)
_RAMP = [
    (0.0, (0.0, 0.0, 1.0)),
    (0.25, (0.0, 1.0, 1.0)),
    (0.5, (0.0, 1.0, 0.0)),
    (0.75, (1.0, 1.0, 0.0)),
    (1.0, (1.0, 0.0, 0.0)),
]
_DRAFT_COLOR = {
    "positive": (0.0, 2.0 / 3.0, 0.0),
    "negative": (0.8627, 0.0, 0.0),
    "insufficient": (1.0, 0.7843, 0.0),
}
_KINDS = ("gauss", "mean", "kmax", "kmin")
_TEX_W = 256
_RANGE_FLOOR = 1e-9
_DEFAULT_DEFLECTION_FRACTION = 2e-3
# absolute floor of the default (mm): tessellation cost grows with 1/deflection^2 whatever the
# part's size (a sphere at 0.002 mm takes about 10 s, at 0.01 mm about 0.1 s), so small parts
# would otherwise hang the GUI
_DEFAULT_DEFLECTION_FLOOR = 0.01


class Overlay:
    """Handle of one overlay: ``node``, ``kind``, ``range`` and ``vertices``."""

    def __init__(self, node, kind, range_, vertices, view, legend=None):
        self.node = node
        self.kind = kind
        self.range = range_
        self.vertices = vertices
        self.legend = legend
        self._view = view

    def __repr__(self):
        return "<Overlay %s, %d vertices>" % (self.kind, len(self.vertices))


# ---------------------------------------------------------------- helpers


def _coin():
    from pivy import coin

    return coin


def _f32(p):
    """The vertex as the scene graph stores it: Coin coordinates are single-precision floats."""
    x, y, z = struct.unpack("<3f", struct.pack("<3f", p.x, p.y, p.z))
    return FreeCAD.Vector(x, y, z)


def _isnan(x):
    return x != x


def ramp_color(s):
    """Colour of the five-stop ramp at s in [0, 1]."""
    s = max(0.0, min(1.0, s))
    for i in range(len(_RAMP) - 1):
        s0, c0 = _RAMP[i]
        s1, c1 = _RAMP[i + 1]
        if s <= s1:
            f = (s - s0) / (s1 - s0)
            return tuple(c0[k] + f * (c1[k] - c0[k]) for k in range(3))
    return _RAMP[-1][1]


def _percentile(values, q):
    """numpy.percentile's default linear interpolation, ``q`` in [0, 100]."""
    vals = sorted(values)
    n = len(vals)
    if n == 0:
        return 0.0
    pos = (n - 1) * q / 100.0
    lo = int(math.floor(pos))
    hi = min(lo + 1, n - 1)
    return vals[lo] + (pos - lo) * (vals[hi] - vals[lo])


def parent_placement(obj):
    """The product of the placements of the containers (``App::Part``, ``PartDesign::Body`` and other
    geometry feature groups) that hold ``obj``, outermost first, or ``None`` when it has no container.
    Only ancestors count: a feature's own ``Shape`` already carries its own placement, and a Body's
    placement is counted once, as the Body's own ancestors are walked from the Body upwards."""
    chain = None
    cur = obj
    for _ in range(64):  # containers cannot nest forever; the bound only guards a corrupt document
        try:
            parent = cur.getParentGeoFeatureGroup()
        except Exception:
            return chain
        if parent is None:
            return chain
        pl = parent.Placement
        chain = pl if chain is None else pl.multiply(chain)
        cur = parent
    return chain


def placed_shape(obj):
    """The shape of a document object where it is shown: its own ``Shape`` (own placement and link
    transform included) with the placements of all its containers applied. An object with no container
    gives its ``Shape`` untouched. Source: FreeCAD's ``GeoFeature.getParentGeoFeatureGroup`` and
    ``Part.getShape`` bindings."""
    shape = getattr(obj, "Shape", None)
    if not isinstance(shape, Part.Shape) or shape.isNull():
        return shape
    chain = parent_placement(obj)
    if chain is None:
        return shape
    placed = shape.copy()
    placed.Placement = chain.multiply(shape.Placement)
    return placed


def _shape_of(target):
    if isinstance(target, Part.Shape):
        shape = target
    else:
        shape = placed_shape(target)
        if not isinstance(shape, Part.Shape):
            raise ValueError("target must be a document object with a Shape, a Part.Shape or a Part.Face")
    if shape.isNull():
        raise ValueError("target has a null shape")
    if not shape.Faces:
        raise ValueError("target has no faces")
    return shape


def _check_deflection(deflection):
    if deflection is None:
        return None
    try:
        d = float(deflection)
    except (TypeError, ValueError):
        raise ValueError("deflection must be a positive number") from None
    if not (d > 0.0) or math.isinf(d):
        raise ValueError("deflection must be a positive number")
    return d


def _unit_vector(v, name):
    try:
        vec = FreeCAD.Vector(v)
    except Exception:
        raise ValueError("%s must be a vector" % name) from None
    if not (vec.Length > 0.0) or math.isinf(vec.Length):
        raise ValueError("%s must not be zero" % name)
    return vec * (1.0 / vec.Length)


def _find_selection_node(view):
    """The ``SoFCUnifiedSelection`` child of the view's scene graph."""
    _coin()  # getSceneGraph needs pivy's SWIG library loaded
    try:
        root = view.getSceneGraph()
    except Exception:
        root = None
    if root is None:
        raise RuntimeError("no 3D view available")
    for i in range(root.getNumChildren()):
        ch = root.getChild(i)
        if ch.getTypeId().getName().getString() == "SoFCUnifiedSelection":
            return ch
    raise RuntimeError("the view has no SoFCUnifiedSelection node")


def _active_view(view):
    if view is not None:
        return view
    try:
        import FreeCADGui as Gui

        doc = Gui.ActiveDocument
        v = doc.ActiveView if doc is not None else None
    except Exception:
        v = None
    if v is None:
        raise RuntimeError("no active 3D view")
    return v


def _effective_deflection(shape, deflection):
    if deflection is None:
        bb = shape.BoundBox
        deflection = max(bb.DiagonalLength * _DEFAULT_DEFLECTION_FRACTION, _DEFAULT_DEFLECTION_FLOOR)
    return deflection


def _tessellate(shape, deflection):
    """Per face: (index, face, vertices, triangles) with the tessellation of ``deflection``."""
    # tessellating a copy keeps the triangulation off the caller's shared TShapes (it would otherwise
    # show up in their BREP export)
    shape = shape.copy()
    faces = shape.Faces
    deflection = _effective_deflection(shape, deflection)
    out = []
    for i, f in enumerate(faces):
        verts, tris = f.tessellate(deflection)
        out.append((i + 1, f, verts, tris))
    return out


def _is_spline(face):
    return face.Surface.TypeId in ("Part::GeomBSplineSurface", "Part::GeomBezierSurface")


def _uv_for(face, verts):
    """(u, v) of each vertex: getUVNodes matched by position on splines, else parameter()."""
    surf = face.Surface
    uvs = [None] * len(verts)
    if _is_spline(face):
        table = {}
        try:
            nodes = face.getUVNodes()
        except Exception:
            nodes = []
        for u, v in nodes:
            p = face.valueAt(u, v)
            table.setdefault((round(p.x, 5), round(p.y, 5), round(p.z, 5)), (u, v))
        for i, p in enumerate(verts):
            uvs[i] = table.get((round(p.x, 5), round(p.y, 5), round(p.z, 5)))
    for i, p in enumerate(verts):
        if uvs[i] is None:
            uvs[i] = surf.parameter(p)
    return uvs


def _curv_value(ctx, kind, u, v):
    """Outward-positive curvature of ``kind`` at (u, v), NaN where undefined (as SurfaceAnalysis)."""
    if ctx.degenerate(u, v):
        return _NAN
    surf = ctx.surf
    try:
        if kind == "gauss":
            return surf.curvature(u, v, "Gauss")
        if kind == "mean":
            return ctx.sign * surf.curvature(u, v, "Mean") + 0.0
        # kmax/kmin: the flip of a forward face swaps and negates the bare values
        if ctx.sign < 0:
            return 0.0 - surf.curvature(u, v, "Min" if kind == "kmax" else "Max")
        return surf.curvature(u, v, "Max" if kind == "kmax" else "Min")
    except Exception:
        return _NAN


# ------------------------------------------------------------ scene graph


def _build_node(kind, per_face, colors, texcoords):
    """The overlay separator. ``per_face`` is a list of (vertices, triangles)."""
    coin = _coin()
    sep = coin.SoSeparator()
    sep.setName(_PREFIX + kind)

    ps = coin.SoPickStyle()
    ps.style = coin.SoPickStyle.UNPICKABLE
    sep.addChild(ps)
    lm = coin.SoLightModel()
    lm.model = coin.SoLightModel.BASE_COLOR
    sep.addChild(lm)
    po = coin.SoPolygonOffset()
    po.factor = -1.0
    po.units = -1.0
    po.styles = coin.SoPolygonOffset.FILLED
    sep.addChild(po)

    pts = []
    idx = []
    base = 0
    for verts, tris in per_face:
        pts.extend((p.x, p.y, p.z) for p in verts)
        for a, b, c in tris:
            idx.extend((base + a, base + b, base + c, -1))
        base += len(verts)

    if colors is not None:
        mat = coin.SoMaterial()
        mat.diffuseColor.setValues(0, len(colors), colors)
        sep.addChild(mat)
        mb = coin.SoMaterialBinding()
        mb.value = coin.SoMaterialBinding.PER_VERTEX_INDEXED
        sep.addChild(mb)
    else:
        mat = coin.SoMaterial()
        mat.diffuseColor = (1.0, 1.0, 1.0)
        sep.addChild(mat)

    if texcoords is not None:
        tx = coin.SoTexture2()
        tx.image.setValue(coin.SbVec2s(_TEX_W, 1), 3, texcoords["image"])
        tx.model = coin.SoTexture2.REPLACE
        tx.wrapS = coin.SoTexture2.CLAMP
        tx.wrapT = coin.SoTexture2.CLAMP
        sep.addChild(tx)
        tc = coin.SoTextureCoordinate2()
        tc.point.setValues(0, len(texcoords["t"]), [(t, 0.5) for t in texcoords["t"]])
        sep.addChild(tc)

    cd = coin.SoCoordinate3()
    cd.point.setValues(0, len(pts), pts)
    sep.addChild(cd)
    fs = coin.SoIndexedFaceSet()
    fs.coordIndex.setValues(0, len(idx), idx)
    if texcoords is not None:
        fs.textureCoordIndex.setValues(0, len(idx), idx)
    sep.addChild(fs)
    return sep


def _legend_group(coin):
    """A group that the bounding-box action skips (``Gui::SoSkipBoundingGroup``), so the legend's
    screen-space geometry does not enter "fit all"; a plain group when that class is unavailable."""
    for name in ("SoSkipBoundingGroup", "Gui::SoSkipBoundingGroup"):
        try:
            inp = coin.SoInput()
            inp.setBuffer("#Inventor V2.1 ascii\n%s { mode EXCLUDE_BBOX }\n" % name)
            grp = coin.SoDB.readAll(inp)
            if grp is not None and grp.getNumChildren() == 1:
                return grp.getChild(0)
        except Exception:
            pass
    return coin.SoGroup()


def _legend_text(coin, text, x, y, justification):
    sep = coin.SoSeparator()
    tr = coin.SoTranslation()
    tr.translation = (x, y, 0.0)
    sep.addChild(tr)
    t = coin.SoText2()
    t.string = text
    t.justification = justification
    sep.addChild(t)
    return sep


def _legend_swatch(coin, color, y0, y1):
    sep = coin.SoSeparator()
    mat = coin.SoMaterial()
    mat.diffuseColor = color
    sep.addChild(mat)
    cd = coin.SoCoordinate3()
    cd.point.setValues(
        0, 4, [(_LEGEND_X0, y0, 0.0), (_LEGEND_X1, y0, 0.0), (_LEGEND_X1, y1, 0.0), (_LEGEND_X0, y1, 0.0)]
    )
    sep.addChild(cd)
    fs = coin.SoFaceSet()
    fs.numVertices.setValue(4)
    sep.addChild(fs)
    return sep


def _build_legend(kind, info):
    """Screen-space legend ``G09_LEGEND_<kind>`` with its own orthographic camera.

    The camera maps the view to the unit square (``LEAVE_ALONE``), so positions are fractions of
    the view width and height and the legend stays put when the scene camera turns. It is unlit,
    unpickable and drawn on top of the scene (depth test and write off).
    """
    coin = _coin()
    sep = coin.SoSeparator()
    sep.setName(_LEGEND_PREFIX + kind)
    grp = _legend_group(coin)
    sep.addChild(grp)

    ps = coin.SoPickStyle()
    ps.style = coin.SoPickStyle.UNPICKABLE
    grp.addChild(ps)
    lm = coin.SoLightModel()
    lm.model = coin.SoLightModel.BASE_COLOR
    grp.addChild(lm)
    db = coin.SoDepthBuffer()
    db.test = False
    db.write = False
    grp.addChild(db)
    cam = coin.SoOrthographicCamera()
    cam.viewportMapping = coin.SoCamera.LEAVE_ALONE
    cam.position = (0.5, 0.5, 5.0)
    cam.orientation = coin.SbRotation(coin.SbVec3f(0, 0, 1), 0.0)
    cam.aspectRatio = 1.0
    cam.height = 1.0
    cam.nearDistance = 1.0
    cam.farDistance = 10.0
    grp.addChild(cam)
    font = coin.SoFont()
    font.size = _LEGEND_FONT_PX
    grp.addChild(font)
    grp.addChild(coin.SoTexture2())  # no texture: the scene's own state never leaks in (own separator, belt and braces)

    ink = coin.SoMaterial()
    ink.diffuseColor = (0.0, 0.0, 0.0)
    left = _LEGEND_X0 - 0.01
    if kind == "curvature":
        lo, hi = info["range"]
        pts, cols, idx = [], [], []
        for i, (s, c) in enumerate(_RAMP):
            y = _LEGEND_Y0 + (_LEGEND_Y1 - _LEGEND_Y0) * s
            pts += [(_LEGEND_X0, y, 0.0), (_LEGEND_X1, y, 0.0)]
            cols += [c, c]
            if i:
                idx += [2 * (i - 1), 2 * (i - 1) + 1, 2 * i + 1, 2 * i, -1]
        strip = coin.SoSeparator()
        strip.setName("G09_LEGEND_STRIP")
        mat = coin.SoMaterial()
        mat.diffuseColor.setValues(0, len(cols), cols)
        strip.addChild(mat)
        mb = coin.SoMaterialBinding()
        mb.value = coin.SoMaterialBinding.PER_VERTEX_INDEXED
        strip.addChild(mb)
        cd = coin.SoCoordinate3()
        cd.point.setValues(0, len(pts), pts)
        strip.addChild(cd)
        fs = coin.SoIndexedFaceSet()
        fs.coordIndex.setValues(0, len(idx), idx)
        strip.addChild(fs)
        grp.addChild(strip)
        grp.addChild(ink)
        right = coin.SoText2.RIGHT
        for text, y in (
            ("%.3g" % lo, _LEGEND_Y0),
            ("%.3g" % ((lo + hi) / 2.0), 0.5 * (_LEGEND_Y0 + _LEGEND_Y1)),
            ("%.3g" % hi, _LEGEND_Y1),
        ):
            grp.addChild(_legend_text(coin, text, left, y, right))
        grp.addChild(_legend_text(coin, _KIND_TITLES[info["kind"]], _LEGEND_X1, _LEGEND_Y1 + 0.05, right))
    elif kind == "mold":
        # G17 slice 3a: the mould colouring's legend, rows and layout as the draft legend's
        grp.addChild(ink)
        right = coin.SoText2.RIGHT
        rows = [(label, color) for label, color in info["rows"]]
        h, gap = 0.08, 0.02
        for i, (label, color) in enumerate(rows):
            y1 = _LEGEND_Y1 - i * (h + gap)
            grp.addChild(_legend_swatch(coin, color, y1 - h, y1))
            grp.addChild(ink)
            grp.addChild(_legend_text(coin, label, left, y1 - h / 2.0, right))
        y = _LEGEND_Y1 - len(rows) * (h + gap) - 0.02
        grp.addChild(_legend_text(coin, "Minimum draft %.3g deg" % info["min_draft"], _LEGEND_X1, y, right))
        grp.addChild(_legend_text(coin, "Mould", _LEGEND_X1, _LEGEND_Y1 + 0.05, right))
    else:
        grp.addChild(ink)
        right = coin.SoText2.RIGHT
        rows = [("Positive", "positive"), ("Negative", "negative"), ("Insufficient", "insufficient")]
        h, gap = 0.08, 0.02
        for i, (label, cls) in enumerate(rows):
            y1 = _LEGEND_Y1 - i * (h + gap)
            grp.addChild(_legend_swatch(coin, _DRAFT_COLOR[cls], y1 - h, y1))
            grp.addChild(ink)
            grp.addChild(_legend_text(coin, label, left, y1 - h / 2.0, right))
        y = _LEGEND_Y1 - 3 * (h + gap) - 0.02
        grp.addChild(_legend_text(coin, "Minimum draft %.3g deg" % info["min_draft"], _LEGEND_X1, y, right))
        grp.addChild(_legend_text(coin, "Draft", _LEGEND_X1, _LEGEND_Y1 + 0.05, right))
    return sep


def _finish(kind, per_face, records, colors, range_, view, texcoords=None, legend=None):
    view = _active_view(view)
    ufs = _find_selection_node(view)  # fail before building when there is no view
    node = _build_node(kind, per_face, colors, texcoords)
    lg = _build_legend(kind, legend) if legend is not None else None
    ufs.addChild(node)
    if lg is not None:
        ufs.addChild(lg)
    return Overlay(node, kind, range_, records, view, lg)


def _band_image(bands):
    texels = _TEX_W // bands
    data = bytearray()
    for i in range(_TEX_W):
        k = i // texels
        val = 255 if k % 2 else 0
        data += bytes((val, val, val))
    return bytes(data)


# ------------------------------------------------------------------- API


def show_curvature(target, kind="mean", range=None, view=None, deflection=None, legend=True):
    """Colour the target by curvature (``gauss``, ``mean``, ``kmax`` or ``kmin``).

    Returns an :class:`Overlay`. ``range=(lo, hi)`` replaces the automatic symmetric
    range; the range used is in ``handle.range``. With ``legend=True`` (the default) a
    screen-space colour legend is added and returned as ``handle.legend``.
    """
    if not isinstance(kind, str) or kind.lower() not in _KINDS:
        raise ValueError("kind must be one of %s" % ", ".join(_KINDS))
    kind = kind.lower()
    user = None
    if range is not None:
        try:
            lo, hi = float(range[0]), float(range[1])
        except Exception:
            raise ValueError("range must be (lo, hi)") from None
        if not (lo < hi) or math.isinf(lo) or math.isinf(hi):
            raise ValueError("range needs lo < hi")
        user = (lo, hi)
    deflection = _check_deflection(deflection)
    shape = _shape_of(target)
    view = _active_view(view)
    _find_selection_node(view)

    per_face, records = [], []
    for fi, face, verts, tris in _tessellate(shape, deflection):
        ctx = SA._FaceCtx(face)
        uvs = _uv_for(face, verts)
        for p, (u, v) in zip(verts, uvs):
            records.append(
                {"point": p, "face": fi, "u": u, "v": v, "value": _curv_value(ctx, kind, u, v)}
            )
        per_face.append(([_f32(p) for p in verts], tris))

    if user is None:
        finite = [abs(r["value"]) for r in records if not _isnan(r["value"]) and not math.isinf(r["value"])]
        m = max(_percentile(finite, 95.0), _RANGE_FLOOR)
        lo, hi = -m, m
    else:
        lo, hi = user
    for r in records:
        val = r["value"]
        if _isnan(val):
            r["color"] = _GREY
        else:
            r["color"] = ramp_color((val - lo) / (hi - lo))
    colors = [r["color"] for r in records]
    return _finish(
        "curvature", per_face, records, colors, (lo, hi), view,
        legend={"kind": kind, "range": (lo, hi)} if legend else None,
    )


def show_draft(target, pull, min_draft=1.0, view=None, deflection=None, legend=True):
    """Colour the target by draft class (positive, negative, insufficient) about ``pull``.

    With ``legend=True`` (the default) a three-swatch legend is returned as ``handle.legend``.
    """
    p = _unit_vector(pull, "pull")
    try:
        min_draft = float(min_draft)
    except (TypeError, ValueError):
        raise ValueError("min_draft must be a number") from None
    if _isnan(min_draft):
        raise ValueError("min_draft must be a number")
    deflection = _check_deflection(deflection)
    shape = _shape_of(target)
    view = _active_view(view)
    _find_selection_node(view)

    per_face, records = [], []
    for fi, face, verts, tris in _tessellate(shape, deflection):
        uvs = _uv_for(face, verts)
        for pt, (u, v) in zip(verts, uvs):
            try:
                angle = SA._draft_from_normal(face.normalAt(u, v), p)
            except Exception:
                angle = _NAN
            if _isnan(angle):
                color = _GREY
            else:
                color = _DRAFT_COLOR[SA._classify(angle, min_draft)]
            records.append(
                {"point": pt, "face": fi, "u": u, "v": v, "value": angle, "color": color}
            )
        per_face.append(([_f32(p) for p in verts], tris))
    colors = [r["color"] for r in records]
    return _finish(
        "draft", per_face, records, colors, None, view,
        legend={"min_draft": min_draft} if legend else None,
    )


def show_zebra(target, direction=(1, 0, 0), bands=16, view=None, deflection=None):
    """Draw zebra stripes: ``bands`` bands of the angle between the face normal and ``direction``."""
    d = _unit_vector(direction, "direction")
    if isinstance(bands, bool) or not isinstance(bands, int) or bands < 2 or bands > _TEX_W or _TEX_W % bands:
        raise ValueError("bands must be at least 2 and divide %d" % _TEX_W)
    deflection = _check_deflection(deflection)
    shape = _shape_of(target)
    view = _active_view(view)
    _find_selection_node(view)

    per_face, records, ts = [], [], []
    for fi, face, verts, tris in _tessellate(shape, deflection):
        uvs = _uv_for(face, verts)
        for pt, (u, v) in zip(verts, uvs):
            try:
                n = face.normalAt(u, v)
                t = math.acos(max(-1.0, min(1.0, n.dot(d)))) / math.pi
            except Exception:
                t = _NAN
            if _isnan(t):
                color, tex = _GREY, 0.0
            else:
                k = min(bands - 1, int(math.floor(t * bands)))
                val = 1.0 if k % 2 else 0.0
                color, tex = (val, val, val), t
            ts.append(tex)
            records.append(
                {"point": pt, "face": fi, "u": u, "v": v, "value": t, "color": color}
            )
        per_face.append(([_f32(p) for p in verts], tris))
    return _finish(
        "zebra", per_face, records, None, None, view,
        texcoords={"t": ts, "image": _band_image(bands)},
    )


_ISOPHOTE_COLOR = (0.0, 0.0, 0.0)
_COMB_COLOR = (0.8, 0.0, 0.8)


# A vertex within this many degrees of a level counts as at the level (not above it), so a face whose
# angle to the direction is constant at a level (a 45 degree cone at level 45) draws no noise lines.
_ISO_LEVEL_EPS = 1e-9


def _parse_isophote_levels(angles, count):
    if angles is not None:
        if not isinstance(angles, (list, tuple)) or any(
            isinstance(a, (bool, str, bytes)) for a in angles
        ):
            raise ValueError("angles must be a list of numbers")
        try:
            levels = [float(a) for a in angles]
        except (TypeError, ValueError):
            raise ValueError("angles must be a list of numbers") from None
        if not levels:
            raise ValueError("angles must not be empty")
        for a in levels:
            if not (0.0 < a < 180.0):
                raise ValueError("every angle must lie strictly between 0 and 180 degrees")
        return levels
    if isinstance(count, bool) or not isinstance(count, int) or not (2 <= count <= 90):
        raise ValueError("count must be an integer from 2 to 90")
    return [k * 180.0 / count for k in range(1, count)]


def _line_node(kind, groups):
    """A separator of unlit, unpickable, constant-colour lines. ``groups`` is a list of
    ``(color, width, polylines, offset)`` with ``polylines`` a list of point lists."""
    coin = _coin()
    sep = coin.SoSeparator()
    sep.setName(_PREFIX + kind)
    ps = coin.SoPickStyle()
    ps.style = coin.SoPickStyle.UNPICKABLE
    sep.addChild(ps)
    lm = coin.SoLightModel()
    lm.model = coin.SoLightModel.BASE_COLOR
    sep.addChild(lm)
    for color, width, polylines, offset in groups:
        grp = coin.SoSeparator()
        if offset:
            po = coin.SoPolygonOffset()
            po.factor = -2.0
            po.units = -8.0
            po.styles = coin.SoPolygonOffset.LINES
            grp.addChild(po)
        mat = coin.SoMaterial()
        mat.diffuseColor = color
        grp.addChild(mat)
        st = coin.SoDrawStyle()
        st.style = coin.SoDrawStyle.LINES
        st.lineWidth = float(width)
        grp.addChild(st)
        pts = [q for line in polylines for q in line]
        cd = coin.SoCoordinate3()
        if pts:
            cd.point.setValues(0, len(pts), pts)
        grp.addChild(cd)
        ls = coin.SoLineSet()
        counts = [len(line) for line in polylines]
        if counts:
            ls.numVertices.setValues(0, len(counts), counts)
        grp.addChild(ls)
        sep.addChild(grp)
    return sep


def _attach(kind, node, view, extra):
    view = _active_view(view)
    ufs = _find_selection_node(view)
    ufs.addChild(node)
    handle = Overlay(node, kind, None, [], view, None)
    for k, v in extra.items():
        setattr(handle, k, v)
    return handle


def show_isophotes(target, direction=(0, 0, 1), angles=None, count=8, view=None, deflection=None):
    """Draw isophote lines: the curves where the angle between the face normal and ``direction`` is
    constant. Levels are ``angles`` (degrees, strictly between 0 and 180) or ``k 180 / count`` for
    ``k = 1 ... count - 1`` (``count`` from 2 to 90).

    Returns an :class:`Overlay` with ``kind`` ``isophote``, ``vertices`` (``value`` is the angle in
    degrees) and ``segments``, a list of dicts ``level``, ``face``, ``p0`` and ``p1``.
    """
    d = _unit_vector(direction, "direction")
    levels = _parse_isophote_levels(angles, count)
    deflection = _check_deflection(deflection)
    shape = _shape_of(target)
    view = _active_view(view)
    _find_selection_node(view)
    lift = _effective_deflection(shape, deflection)

    records, segments, drawn = [], [], []
    for fi, face, verts, tris in _tessellate(shape, deflection):
        uvs = _uv_for(face, verts)
        theta, normals = [], []
        for pt, (u, v) in zip(verts, uvs):
            try:
                n = face.normalAt(u, v)
                th = math.degrees(math.acos(max(-1.0, min(1.0, n.dot(d)))))
            except Exception:
                th, n = _NAN, None
            if th != th:
                th, n = _NAN, None
            theta.append(th)
            normals.append(n)
            records.append(
                {"point": pt, "face": fi, "u": u, "v": v, "value": th, "color": _ISOPHOTE_COLOR}
            )
        for tri in tris:
            vals = [theta[i] for i in tri]
            if any(x != x for x in vals):
                continue
            for level in levels:
                above = [x > level + _ISO_LEVEL_EPS for x in vals]
                if all(above) or not any(above):
                    continue
                ends = []
                for a, b in ((0, 1), (1, 2), (2, 0)):
                    if above[a] == above[b]:
                        continue
                    ia, ib = tri[a], tri[b]
                    t = (level - theta[ia]) / (theta[ib] - theta[ia])
                    t = max(0.0, min(1.0, t))
                    p = verts[ia] + (verts[ib] - verts[ia]) * t
                    na, nb = normals[ia], normals[ib]
                    nn = na + (nb - na) * t
                    nn = nn * (1.0 / nn.Length) if nn.Length > 1e-12 else na
                    ends.append((p, p + nn * lift))
                if len(ends) != 2 or (ends[0][0] - ends[1][0]).Length <= 1e-12:
                    continue
                segments.append(
                    {"level": level, "face": fi, "p0": ends[0][0], "p1": ends[1][0]}
                )
                drawn.append([_f32(ends[0][1]), _f32(ends[1][1])])
    node = _line_node(
        "isophote",
        [(_ISOPHOTE_COLOR, 2, [[(q.x, q.y, q.z) for q in seg] for seg in drawn], True)],
    )
    handle = _attach("isophote", node, view, {"segments": segments})
    handle.vertices = records
    return handle


def _comb_edges(target):
    """The edges of a combs target in order: a document object (placed), a shape, an edge or a list."""
    if isinstance(target, (list, tuple)):
        edges = []
        for e in target:
            if not isinstance(e, Part.Shape) or e.isNull() or e.ShapeType != "Edge":
                raise ValueError("a list target must hold only edges")
            edges.append(e)
        return edges
    shape = target if isinstance(target, Part.Shape) else placed_shape(target)
    if not isinstance(shape, Part.Shape):
        raise ValueError("target must be a document object with a Shape, a Part.Shape or edges")
    if shape.isNull():
        raise ValueError("target has a null shape")
    return list(shape.Edges)


def show_combs(target, scale=None, samples=33, view=None):
    """Draw curvature combs on edges: a tooth at each of ``samples`` points, pointing away from the
    centre of curvature with length ``scale * curvature``, and an envelope through the tips.

    ``target`` is a document object (all edges of its shape), a shape, an edge or a list of edges.
    With no ``scale`` the longest tooth is 0.2 of the diagonal of the edges' bounding box. Returns an
    :class:`Overlay` with ``kind`` ``comb``, ``scale`` and ``teeth`` (dicts ``edge``, ``t``, ``point``,
    ``curvature``, ``tip``).
    """
    if isinstance(samples, bool) or not isinstance(samples, int) or samples < 2:
        raise ValueError("samples must be an integer of at least 2")
    user = None
    if scale is not None:
        try:
            user = float(scale)
        except (TypeError, ValueError):
            raise ValueError("scale must be a positive finite number") from None
        if isinstance(scale, (bool, str, bytes)) or not (user > 0.0) or math.isinf(user):
            raise ValueError("scale must be a positive finite number")
    edges = _comb_edges(target)
    if not edges:
        raise ValueError("target has no edges")
    view = _active_view(view)
    _find_selection_node(view)

    teeth = []
    for ei, edge in enumerate(edges, 1):
        first, last = edge.FirstParameter, edge.LastParameter
        length = edge.Length
        for i in range(samples):
            t = first + i * (last - first) / (samples - 1)
            point = edge.valueAt(t)
            try:
                kappa = float(edge.curvatureAt(t))
            except Exception:
                kappa = 0.0
            direction = None
            if kappa * length > 1e-9:
                try:
                    away = point - edge.centerOfCurvatureAt(t)
                    if away.Length > 0.0:
                        direction = away * (1.0 / away.Length)
                except Exception:
                    direction = None
            if direction is None:
                kappa_used = 0.0
            else:
                kappa_used = kappa
            teeth.append(
                {"edge": ei, "t": t, "point": point, "curvature": kappa, "tip": None,
                 "_dir": direction, "_k": kappa_used}
            )
    if user is not None:
        scale_used = user
    else:
        box = Part.Compound(edges).BoundBox
        top = max((th["_k"] for th in teeth), default=0.0)
        scale_used = 0.2 * box.DiagonalLength / top if top > 0.0 else 1.0
    for th in teeth:
        if th["_dir"] is None:
            th["tip"] = FreeCAD.Vector(th["point"])
        else:
            length = scale_used * th["_k"]
            if not math.isfinite(length) or not all(math.isfinite(c) for c in th["point"] + th["_dir"] * length):
                raise ValueError("scale is too large: a tooth would have no finite tip")
            th["tip"] = th["point"] + th["_dir"] * length
        del th["_dir"], th["_k"]

    tooth_lines = [[(th["point"].x, th["point"].y, th["point"].z), (th["tip"].x, th["tip"].y, th["tip"].z)] for th in teeth]
    envelopes = []
    for ei in range(1, len(edges) + 1):
        envelopes.append([(th["tip"].x, th["tip"].y, th["tip"].z) for th in teeth if th["edge"] == ei])
    node = _line_node("comb", [(_COMB_COLOR, 1, tooth_lines, False), (_COMB_COLOR, 2, envelopes, False)])
    return _attach("comb", node, view, {"scale": scale_used, "teeth": teeth})


def remove(handle):
    """Take one overlay out of its view; a second call does nothing."""
    node = getattr(handle, "node", None)
    view = getattr(handle, "_view", None)
    if node is None or view is None:
        return
    try:
        ufs = _find_selection_node(view)
    except Exception:
        return
    for n in (node, getattr(handle, "legend", None)):
        if n is None:
            continue
        i = ufs.findChild(n)
        if i >= 0:
            ufs.removeChild(i)


def clear(view=None):
    """Take every G09 overlay and legend out of the view."""
    ufs = _find_selection_node(_active_view(view))
    for i in reversed(range(ufs.getNumChildren())):
        ch = ufs.getChild(i)
        name = ch.getName().getString()
        if name.startswith(_PREFIX) or name.startswith(_LEGEND_PREFIX):
            ufs.removeChild(i)
