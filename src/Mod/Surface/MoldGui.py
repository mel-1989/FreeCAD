# SPDX-License-Identifier: LGPL-2.1-or-later

"""Mould overlays in the 3D view and the view provider of the mould tooling features (G17 slice 3).

``show_mold`` colours every face of a part by its mould class and ``show_parting_line`` draws the parting
line. Both build on :mod:`SurfaceAnalysisGui`: one ``SoSeparator`` named ``G09_OVERLAY_<kind>`` under the
view's ``SoFCUnifiedSelection`` node, unlit and unpickable, taken out by ``SurfaceAnalysisGui.remove`` and
``clear``. Like every analysis overlay they are a snapshot, create no document object, change no view
provider property and are never saved. The input shapes are never modified.

Classes (from :mod:`MoldAnalysis` on the shape as it is shown, a part in a placed ``App::Part`` included)
    ``undercut`` when ``undercuts`` is true and the face index is in ``undercut_faces``'s list; otherwise
    the ``cls`` of ``draft_report``: ``positive``, ``negative``, ``vertical`` or ``mixed``. A face with no
    samples is drawn grey.
Colours
    positive (0, 2/3, 0), negative (0.8627, 0, 0), vertical (1, 0.7843, 0), mixed (1, 0.5, 0), undercut
    (0.6, 0, 0.8), no samples (0.5, 0.5, 0.5); parting line (0, 0.4, 1).

Sources (clean room): generic mould-design practice for draft, undercut and parting-line display; the public
Coin3D (Open Inventor) API documentation for the scene-graph nodes; FreeCAD's own view provider and
:mod:`SurfaceAnalysisGui` code.
"""

import math

import FreeCAD
import Part

import MoldAnalysis as MA
import SurfaceAnalysisGui as SG

__all__ = ["show_mold", "show_parting_line", "ViewProviderMoldTooling", "CLASS_COLOR", "PARTING_COLOR"]

CLASS_COLOR = {
    "positive": (0.0, 2.0 / 3.0, 0.0),
    "negative": (0.8627, 0.0, 0.0),
    "vertical": (1.0, 0.7843, 0.0),
    "mixed": (1.0, 0.5, 0.0),
    "undercut": (0.6, 0.0, 0.8),
}
PARTING_COLOR = (0.0, 0.4, 1.0)
_LEGEND_ROWS = (
    ("Positive", "positive"),
    ("Negative", "negative"),
    ("Vertical", "vertical"),
    ("Straddle", "mixed"),
    ("Undercut", "undercut"),
)


def _min_draft(value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        raise ValueError("min_draft must be a number") from None
    if math.isnan(value):
        raise ValueError("min_draft must be a number")
    return value


def _solid_shape(target):
    shape = SG._shape_of(target)
    if not shape.Solids:
        raise ValueError("target must hold at least one solid")
    return shape


def show_mold(target, pull, min_draft=1.0, undercuts=True, nu=5, nv=5, view=None, deflection=None, legend=True):
    """Colour every face of ``target`` with its mould class (see the module text).

    ``target`` is a document object (its shape where it is shown, ``pull`` in global coordinates) or a
    shape. Returns a :class:`SurfaceAnalysisGui.Overlay` of kind ``mold`` with ``classes`` (1-based face
    index to class) and, unless ``legend`` is false, ``legend``. Raises ``ValueError`` and adds nothing for
    a zero pull, a NaN ``min_draft`` or a target without a solid."""
    SG._unit_vector(pull, "pull")  # zero or malformed pull raises before anything is built
    min_draft = _min_draft(min_draft)
    deflection = SG._check_deflection(deflection)
    shape = _solid_shape(target)
    view = SG._active_view(view)
    SG._find_selection_node(view)

    report = MA.draft_report(shape, FreeCAD.Vector(pull), min_draft)
    undercut = set(MA.undercut_faces(shape, FreeCAD.Vector(pull), nu, nv)["undercut"]) if undercuts else set()
    classes, colours = {}, {}
    for row in report:
        i = row["index"]
        if i in undercut:
            cls, colour = "undercut", CLASS_COLOR["undercut"]
        else:
            cls = row["cls"]
            colour = SG._GREY if row["samples"] == 0 else CLASS_COLOR[cls]
        classes[i] = cls
        colours[i] = colour

    per_face, records = [], []
    for fi, _face, verts, tris in SG._tessellate(shape, deflection):
        for pt in verts:
            records.append({"point": pt, "face": fi, "color": colours[fi]})
        per_face.append(([SG._f32(q) for q in verts], tris))
    info = None
    if legend:
        rows = [(label, CLASS_COLOR[cls]) for label, cls in _LEGEND_ROWS if undercuts or cls != "undercut"]
        info = {"min_draft": min_draft, "rows": rows}
    handle = SG._finish("mold", per_face, records, [r["color"] for r in records], None, view, legend=info)
    handle.classes = classes
    return handle


def _polyline(wire, deflection):
    """The wire as one point list, edge after edge in wire order, a closed wire ending at its first point."""
    pts = []
    for edge in wire.OrderedEdges:
        q = list(edge.discretize(Deflection=deflection))
        if pts and (pts[-1] - q[0]).Length > (pts[-1] - q[-1]).Length:
            q.reverse()
        elif not pts and len(wire.OrderedEdges) > 1:
            nxt = wire.OrderedEdges[1]
            ends = [v.Point for v in nxt.Vertexes]
            if ends and min((q[0] - e).Length for e in ends) < min((q[-1] - e).Length for e in ends):
                q.reverse()
        pts.extend(q if not pts else q[1:])
    if wire.isClosed() and pts and (pts[0] - pts[-1]).Length > 1e-12:
        pts.append(pts[0])
    return pts


def _partingline_node(polylines, width):
    coin = SG._coin()
    sep = coin.SoSeparator()
    sep.setName(SG._PREFIX + "partingline")
    ps = coin.SoPickStyle()
    ps.style = coin.SoPickStyle.UNPICKABLE
    sep.addChild(ps)
    lm = coin.SoLightModel()
    lm.model = coin.SoLightModel.BASE_COLOR
    sep.addChild(lm)
    st = coin.SoDrawStyle()
    st.style = coin.SoDrawStyle.LINES
    st.lineWidth = float(width)
    sep.addChild(st)
    po = coin.SoPolygonOffset()  # as G09's line overlays: lines lying on faces stay visible
    po.factor = -2.0
    po.units = -8.0
    po.styles = coin.SoPolygonOffset.LINES
    sep.addChild(po)
    mat = coin.SoMaterial()
    mat.diffuseColor = PARTING_COLOR
    sep.addChild(mat)
    pts = [(q.x, q.y, q.z) for line in polylines for q in line]
    cd = coin.SoCoordinate3()
    cd.point.setValues(0, len(pts), pts)
    sep.addChild(cd)
    ls = coin.SoLineSet()
    counts = [len(line) for line in polylines]
    ls.numVertices.setValues(0, len(counts), counts)
    sep.addChild(ls)
    return sep


def show_parting_line(target, pull, min_draft=1.0, view=None, width=3.0):
    """Draw every wire of ``MoldAnalysis.parting_line`` of ``target`` (where it is shown) as a polyline.

    Each edge is discretised with ``Edge.discretize(Deflection=d)``, ``d`` the overlay's effective
    deflection. Returns an :class:`SurfaceAnalysisGui.Overlay` of kind ``partingline`` with ``vertices``
    (the points), ``wires`` (their count), ``length`` (the API's total length) and ``legend`` None. Raises
    ``ValueError("no parting line ...")`` and adds nothing when there are no parting edges."""
    SG._unit_vector(pull, "pull")  # zero or malformed pull raises before anything is built
    min_draft = _min_draft(min_draft)
    try:
        width = float(width)
    except (TypeError, ValueError):
        raise ValueError("width must be a positive number") from None
    if not (width > 0.0) or math.isinf(width):
        raise ValueError("width must be a positive number")
    shape = _solid_shape(target)
    view = SG._active_view(view)
    SG._find_selection_node(view)

    res = MA.parting_line(shape, FreeCAD.Vector(pull), min_draft)
    if not res["wires"]:
        raise ValueError("no parting line: the part has no parting edges for this pull and minimum draft")
    d = SG._effective_deflection(shape, None)
    lines = [_polyline(w, d) for w in res["wires"]]
    node = _partingline_node(lines, width)
    handle = SG._attach("partingline", node, view, {"wires": len(lines), "length": float(sum(res["length"]))})
    handle.vertices = [q for line in lines for q in line]
    return handle


# ------------------------------------------------------------- view provider

_ICONS = {
    "PartingSurface": ":/icons/Surface_PartingSurface.svg",
    "Shutoffs": ":/icons/Surface_Shutoffs.svg",
    "CoreCavity": ":/icons/Surface_CoreCavity.svg",
    "SideActions": ":/icons/Surface_SideActions.svg",
    "MouldBase": ":/icons/Surface_MouldBase.svg",
}


class ViewProviderMoldTooling:
    """View provider proxy of the parting surface, shut-off and core and cavity features.

    A ``Part::FeaturePython`` without a Python view provider draws nothing, so ``MoldTooling.make*``
    attach this one in the GUI. The core and cavity feature is made 50 % transparent so the part inside
    shows. The document opens without it (headless)."""

    def __init__(self, vobj):
        vobj.Proxy = self
        self.Object = vobj.Object
        if hasattr(vobj.Object, "AllowUndercuts"):
            vobj.Transparency = 50

    def attach(self, vobj):
        self.Object = vobj.Object

    def getIcon(self):
        proxy = getattr(self.Object, "Proxy", None)
        return _ICONS.get(type(proxy).__name__, _ICONS["CoreCavity"])

    def updateData(self, obj, prop):
        return

    def onChanged(self, vobj, prop):
        return

    def dumps(self):
        return None

    def loads(self, state):
        return None


class ViewProviderMoldSideActions(ViewProviderMoldTooling):
    """View provider proxy of the side actions feature: the slide volumes are drawn 50 % transparent, so the
    part they leave shows through. ``MoldSideAction.makeSideActions`` attaches it in the GUI."""

    def __init__(self, vobj):
        super().__init__(vobj)
        vobj.Transparency = 50


class ViewProviderMouldBase(ViewProviderMoldTooling):
    """View provider proxy of the mould base feature, drawn opaque (the source stays visible beside it).
    ``MoldBase.makeMouldBase`` attaches it in the GUI."""

    def __init__(self, vobj):
        super().__init__(vobj)
        vobj.Transparency = 0
