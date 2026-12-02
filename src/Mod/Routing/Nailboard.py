# SPDX-License-Identifier: LGPL-2.1-or-later
"""Flattening of a wire harness and its nailboard drawing, headless (cad-fork G17 slice 6b).

``flatten`` lays a harness tree out in the plane with every segment a straight line of its cut length (bends are flattened
out). The rule is the wedge layout: the root connector sits at the origin with the open wedge (-89, +89) degrees about +X;
at each node the child segments are taken largest subtree first (leaf count, ties in model order), each child gets a
share of the node's wedge in proportion to its leaf count, its segment leaves at the middle of that share, and the child's
own wedge is that share. Sibling wedges are disjoint and nest in their parent's wedge, which is under 180 degrees, so
straight segments cannot cross whatever their lengths.

``nailboard_shape`` turns a layout into lines and node circles, ``makeNailboard`` adds the flat feature, a TechDraw page
with a full-scale view, one distance dimension per segment, one label per node and the wire list, and
``export_nailboard_dxf`` writes the page as DXF. TechDraw and Spreadsheet are imported inside the functions that use them.

In a GUI process TechDraw computes a view's geometry on a worker thread whose result reaches the view only when Qt events
are pumped, so every read of the view's edges waits for it (``VIEW_WAIT_S``, ``FreeCADGui.updateGui``); headless it is one
try. ``export_nailboard_svg`` and ``export_nailboard_pdf`` write a page through the TechDraw GUI module and so need the GUI.

Honest limits: dimensions and labels are made once and do not follow later harness edits (the flat feature and the view
do); bundle widths are not drawn (centrelines only); labels may overlap a dimension on short segments; page SVG and PDF
need the GUI.
"""

import json
import math
import os
import time

import FreeCAD
import Part

import Harness
import RouteSpec
from RouteSpec import RoutingError

NODE_RADIUS = 3.0
MARGIN = 20.0
SHEETS = ("A4", "A3", "A2", "A1", "A0")
SCALES = (0.5, 0.2, 0.1, 0.05, 0.02, 0.01)
ROOT_WEDGE = (-89.0, 89.0)
POINT_TOL = 1e-6
VIEW_WAIT_S = 10.0
WAIT_STEP_S = 0.01

V = FreeCAD.Vector


# ---------------------------------------------------------------- layout


def _model_of(model):
    if isinstance(model, str):
        try:
            model = json.loads(model)
        except ValueError as e:
            raise RoutingError("the model is not valid JSON: %s" % (e,)) from e
    return model


def flatten(model, root=None):
    """Flat layout of a harness model (dict or JSON string): node points, segment lines and the extent (see the module text)."""
    norm = Harness.check_harness(_model_of(model))
    plan = Harness.plan_harness(norm)
    lengths = {s["name"]: s["cut_length"] for s in plan["segments"]}
    ods = {s["name"]: s["bundle_od"] for s in plan["segments"]}
    connectors = [n["name"] for n in norm["nodes"] if n["kind"] == "connector"]
    if root is None:
        root = connectors[0]
    elif root not in connectors:
        raise RoutingError("root %r is not a connector of the harness" % (root,))
    adj = {n["name"]: [] for n in norm["nodes"]}
    for s in norm["segments"]:
        adj[s["a"]].append((s["name"], s["b"]))
        adj[s["b"]].append((s["name"], s["a"]))
    kids = {}
    stack = [(root, None)]
    while stack:
        node, via = stack.pop()
        kids[node] = [(seg, other) for seg, other in adj[node] if seg != via]
        stack.extend((other, seg) for seg, other in kids[node])
    leaves = {}

    def count(node):
        if node not in leaves:
            leaves[node] = sum(count(c) for _, c in kids[node]) if kids[node] else 1
        return leaves[node]

    points = {root: (0.0, 0.0)}
    placed = {}
    work = [(root, ROOT_WEDGE)]
    while work:
        node, (lo, hi) = work.pop()
        children = sorted(kids[node], key=lambda t: -count(t[1]))
        total = sum(count(c) for _, c in children)
        a = lo
        for seg, child in children:
            span = (hi - lo) * count(child) / total
            angle = a + span / 2.0
            x0, y0 = points[node]
            rad = math.radians(angle)
            points[child] = (x0 + lengths[seg] * math.cos(rad), y0 + lengths[seg] * math.sin(rad))
            placed[seg] = (node, child, angle)
            work.append((child, (a, a + span)))
            a += span
    segments = []
    for s in norm["segments"]:
        frm, to, angle = placed[s["name"]]
        segments.append(
            {
                "name": s["name"],
                "from": frm,
                "to": to,
                "length": lengths[s["name"]],
                "angle_deg": angle,
                "bundle_od": ods[s["name"]],
                "start": points[frm],
                "end": points[to],
            }
        )
    nodes = {n["name"]: points[n["name"]] for n in norm["nodes"]}
    xs = [p[0] for p in nodes.values()]
    ys = [p[1] for p in nodes.values()]
    return {"root": root, "nodes": nodes, "segments": segments, "extent": (min(xs), min(ys), max(xs), max(ys))}


def nailboard_shape(layout):
    """A ``Part.Compound``: one line per segment (model order, start to end, z 0), then one circle per node (model order)."""
    edges = [Part.makeLine(V(s["start"][0], s["start"][1], 0), V(s["end"][0], s["end"][1], 0)) for s in layout["segments"]]
    for p in layout["nodes"].values():
        edges.append(Part.Circle(V(p[0], p[1], 0), V(0, 0, 1), NODE_RADIUS).toShape())
    return Part.Compound(edges)


# ---------------------------------------------------------------- page choice


def _template_dir():
    return os.path.join(FreeCAD.getResourceDir(), "Mod", "TechDraw", "Templates")


def _template_file(sheet):
    """The blank landscape template of an A-series sheet, found under any folder of the template library in either file layout."""
    base = _template_dir()
    for sub in sorted(os.listdir(base)):
        for path in (
            os.path.join(base, sub, "%s_Landscape_blank.svg" % sheet),
            os.path.join(base, sub, sheet, "landscape", "%s_blank_landscape.svg" % sheet),
        ):
            if os.path.isfile(path):
                return path
    raise RoutingError("no blank landscape template for sheet %s" % sheet)


def _sheet_size(doc, tpl, sheet):
    tpl.Template = _template_file(sheet)
    doc.recompute([tpl])
    return float(tpl.Width.Value), float(tpl.Height.Value)


def _choose(doc, tpl, w, h):
    """The first sheet that holds a ``w`` by ``h`` mm content plus the margin at scale 1, else A0 at the largest listed scale."""
    size = None
    for sheet in SHEETS:
        size = _sheet_size(doc, tpl, sheet)
        if w + 2 * MARGIN <= size[0] and h + 2 * MARGIN <= size[1]:
            return sheet, 1.0, size
    for scale in SCALES:
        if w * scale + 2 * MARGIN <= size[0] and h * scale + 2 * MARGIN <= size[1]:
            return "A0", scale, size
    raise RoutingError("the drawing does not fit an A0 sheet even at scale %g" % SCALES[-1])


def _symbol_extent(symbol):
    """Width and height of the drawn rectangles of a table symbol, in mm."""
    import re

    w = h = 0.0
    for m in re.finditer(r"<rect\s[^>]*>", symbol):
        v = {k: float(x) for k, x in re.findall(r'\b(x|y|width|height)="([-0-9.eE]+)"', m.group(0))}
        w = max(w, v.get("x", 0.0) + v.get("width", 0.0))
        h = max(h, v.get("y", 0.0) + v.get("height", 0.0))
    return w, h


# ---------------------------------------------------------------- view geometry


def _close(p, q, tol=POINT_TOL):
    return abs(p[0] - q[0]) <= tol and abs(p[1] - q[1]) <= tol


def _waiting(read, *args):
    """``read(*args)``; in a GUI process, a ``RoutingError`` pumps Qt events and tries again every 10 ms for ``VIEW_WAIT_S``.

    TechDraw's hidden-line removal runs on a worker thread in a process with a ``QApplication`` and its result reaches the
    view only when events are delivered; until then the view has no edges. Headless the result is there at once, so one try."""
    start = time.monotonic()
    while True:
        try:
            return read(*args)
        except RoutingError:
            if not FreeCAD.GuiUp or time.monotonic() - start >= VIEW_WAIT_S:
                raise
            import FreeCADGui

            FreeCADGui.updateGui()
            time.sleep(WAIT_STEP_S)


def _view_frame(view, layout, scale):
    """Map layout points to the view's own geometry: ``(sy, tx, ty)`` with ``x' = scale x + tx`` and ``y' = sy scale y + ty``.

    The view scales the shape and centres it, and its edge coordinates may be flipped in Y; the transform is found from the
    node circles the view itself returns, trying both signs, and checked against every node."""
    centres = [(e.Curve.Center.x, e.Curve.Center.y) for e in view.getVisibleEdges() if type(e.Curve).__name__ == "Circle"]
    pts = list(layout["nodes"].values())
    for sy in (-1.0, 1.0):
        tx = None
        for cx, cy in centres:
            tx, ty = cx - scale * pts[0][0], cy - sy * scale * pts[0][1]
            ok = all(any(_close((cx2, cy2), (scale * p[0] + tx, sy * scale * p[1] + ty)) for cx2, cy2 in centres) for p in pts)
            if ok:
                return sy, tx, ty
    raise RoutingError("the view geometry does not match the layout")


def _map(frame, scale, p):
    sy, tx, ty = frame
    return scale * p[0] + tx, sy * scale * p[1] + ty


DIMENSION_OFFSET = 6.0


def _dimension_xy(frame, scale, seg):
    """The dimension's own ``X``, ``Y``: the segment's midpoint as the view draws it, 6 mm along the segment's left normal.

    Page millimetres relative to the view's position, Y up (the view's edge coordinates are Y down, hence the sign)."""
    (ax, ay), (bx, by) = _map(frame, scale, seg["start"]), _map(frame, scale, seg["end"])
    mx, my = (ax + bx) / 2.0, -(ay + by) / 2.0
    dx, dy = seg["end"][0] - seg["start"][0], seg["end"][1] - seg["start"][1]
    n = math.hypot(dx, dy)
    return mx - DIMENSION_OFFSET * dy / n, my + DIMENSION_OFFSET * dx / n


def _edge_for(view, a, b):
    """Index of the view edge (a line) whose two end points are ``a`` and ``b`` in either order."""
    for i, e in enumerate(view.getVisibleEdges()):
        if type(e.Curve).__name__ != "Line" or len(e.Vertexes) < 2:
            continue
        p, q = e.Vertexes[0].Point, e.Vertexes[-1].Point
        if (_close(p, a) and _close(q, b)) or (_close(p, b) and _close(q, a)):
            return i
    raise RoutingError("no view edge found for a segment")


# ---------------------------------------------------------------- feature


class Nailboard:
    def __init__(self, obj):
        obj.Proxy = self
        obj.addProperty("App::PropertyLink", "Harness", "Nailboard", "The harness feature that is flattened")
        obj.addProperty("App::PropertyString", "Root", "Nailboard", "Root connector name")
        obj.addProperty("App::PropertyString", "Layout", "Result", "Flat layout as JSON")
        self._read_only(obj)

    @staticmethod
    def _read_only(obj):
        obj.setEditorMode("Layout", 1)

    def onDocumentRestored(self, obj):
        self._read_only(obj)

    def execute(self, obj):
        if obj.Harness is None:
            raise RoutingError("the nailboard has no harness")
        layout = flatten(Harness._load(obj.Harness.Model), obj.Root or None)
        obj.Layout = json.dumps(layout)
        obj.Shape = nailboard_shape(layout)

    def __getstate__(self):
        return None

    def __setstate__(self, state):
        return None


def _valid_harness(harness):
    if not Harness.is_harness(harness):
        raise RoutingError("%s is not a harness feature" % getattr(harness, "Label", harness))
    if "Invalid" in harness.State or "Error" in harness.State:
        raise RoutingError("harness %s is in an error state" % harness.Label)
    return Harness._checked_harness(harness)


def _wire_rows(harness):
    rows = [["Wire", "From", "To", "Size", "OD (mm)", "Length (mm)", "Segments"]]
    for w in Harness.wire_list(harness):
        rows.append([w["name"], w["from"], w["to"], w["size"], "%.3f" % w["od"], "%.3f" % w["length"], w["segments"]])
    return rows


def makeNailboard(harness, doc=None, root=None, name="Nailboard"):
    """Add the flat feature, page, view, dimensions, labels and wire list for a harness feature; return them in a dict."""
    _valid_harness(harness)
    if doc is None:
        doc = harness.Document
    elif doc != harness.Document:
        raise RoutingError("the harness belongs to another document than doc")
    RouteSpec.check_target(doc, name, None)
    model = Harness._load(harness.Model)
    layout = flatten(model, root)
    import TechDraw  # noqa: F401  (inside the function: a light import of Routing)
    import Spreadsheet  # noqa: F401  (registers the sheet type)

    before = {o.Name for o in doc.Objects}
    try:
        return _make(doc, harness, layout, name)
    except Exception:
        for obj in [o for o in doc.Objects if o.Name not in before][::-1]:
            try:
                doc.removeObject(obj.Name)
            except Exception:
                pass
        raise


COLUMN_WIDTHS = (30, 30, 30, 25, 20, 25, 60)
ROW_HEIGHT = 8
TABLE_TEXT_SIZE = 4
PIXELS_PER_MM = 96.0 / 25.4


def _make(doc, harness, layout, name):
    flat = doc.addObject("Part::FeaturePython", name)
    Nailboard(flat)
    RouteSpec.attach_view_provider(flat)
    if FreeCAD.GuiUp:
        flat.ViewObject.Visibility = False  # a drawing source lying at z 0 through the 3D harness; its TechDraw view still draws it
    name = flat.Name  # FreeCAD may have suffixed it; every other object follows the actual name so the pages are found from it
    flat.Harness = harness
    flat.Root = layout["root"]
    doc.recompute([flat])

    page = doc.addObject("TechDraw::DrawPage", name + "Page")
    tpl = doc.addObject("TechDraw::DrawSVGTemplate", name + "Template")
    ext = layout["extent"]
    sheet, scale, (width, height) = _choose(doc, tpl, ext[2] - ext[0] + 2 * NODE_RADIUS, ext[3] - ext[1] + 2 * NODE_RADIUS)
    page.Template = tpl
    view = doc.addObject("TechDraw::DrawViewPart", name + "View")
    page.addView(view)
    view.Source = [flat]
    view.Direction = V(0, 0, 1)
    view.XDirection = V(1, 0, 0)
    view.ScaleType = "Custom"
    view.Scale = scale
    view.X = width / 2.0
    view.Y = height / 2.0
    doc.recompute([page, view])
    frame = _waiting(_view_frame, view, layout, scale)

    dims = []
    for s in layout["segments"]:
        idx = _waiting(_edge_for, view, _map(frame, scale, s["start"]), _map(frame, scale, s["end"]))
        dim = doc.addObject("TechDraw::DrawViewDimension", "%sDim_%s" % (name, s["name"]))
        dim.Type = "Distance"
        dim.References2D = [(view, "Edge%d" % idx)]
        page.addView(dim)
        dim.X, dim.Y = _dimension_xy(frame, scale, s)
        dims.append(dim)

    labels = []
    for node, p in layout["nodes"].items():
        vx, vy = _map(frame, scale, p)
        lab = doc.addObject("TechDraw::DrawViewAnnotation", "%sLabel_%s" % (name, node))
        lab.Text = [node]
        lab.TextSize = 5
        page.addView(lab)
        lab.X = view.X.Value + vx
        lab.Y = view.Y.Value - vy
        labels.append(lab)

    rows = _wire_rows(harness)
    sheet_obj = doc.addObject("Spreadsheet::Sheet", name + "WireList")
    for r, row in enumerate(rows, 1):
        for c, text in enumerate(row):
            sheet_obj.set("%s%d" % (chr(ord("A") + c), r), "'" + text)
    for c, width_mm in enumerate(COLUMN_WIDTHS):
        sheet_obj.setColumnWidth(chr(ord("A") + c), width_mm)
    for r in range(1, len(rows) + 1):
        sheet_obj.setRowHeight(str(r), ROW_HEIGHT)
    doc.recompute([sheet_obj])
    table_page = doc.addObject("TechDraw::DrawPage", name + "WireListPage")
    table_tpl = doc.addObject("TechDraw::DrawSVGTemplate", name + "WireListTemplate")
    _sheet_size(doc, table_tpl, SHEETS[0])
    table_page.Template = table_tpl
    table = doc.addObject("TechDraw::DrawViewSpreadsheet", name + "Table")
    table.Source = sheet_obj
    table.CellStart = "A1"
    table.CellEnd = "%s%d" % (chr(ord("A") + len(rows[0]) - 1), len(rows))
    table.TextSize = TABLE_TEXT_SIZE
    table_page.addView(table)
    doc.recompute([sheet_obj, table_page, table])
    tw, th = _symbol_extent(table.Symbol)
    _, table_scale, (pw, ph) = _choose(doc, table_tpl, tw, th)
    table.ScaleType = "Custom"
    table.Scale = table_scale * PIXELS_PER_MM  # the spreadsheet symbol is in pixels at 96 per inch
    table.X = pw / 2.0
    table.Y = ph / 2.0
    doc.recompute()
    for dim, s in zip(dims, layout["segments"]):
        if abs(dim.getRawValue() - s["length"]) > 1e-6:
            raise RoutingError("dimension %s does not measure segment %s" % (dim.Name, s["name"]))
    return {"flat": flat, "page": page, "template": tpl, "view": view, "dimensions": dims, "labels": labels, "sheet": sheet_obj, "table": table, "table_page": table_page, "table_template": table_tpl}


def export_nailboard_dxf(page, path):
    """Write a nailboard page as DXF (headless)."""
    if not (hasattr(page, "isDerivedFrom") and page.isDerivedFrom("TechDraw::DrawPage")):
        raise RoutingError("%s is not a drawing page" % getattr(page, "Label", page))
    if not isinstance(path, str) or not path:
        raise RoutingError("path must be a non-empty string")
    folder = os.path.dirname(os.path.abspath(path))
    if not os.path.isdir(folder):
        raise RoutingError("the folder %s does not exist" % folder)
    if os.path.isdir(path):
        raise RoutingError("the path %s is a folder" % path)
    import time

    import TechDraw

    start = time.time()
    try:
        TechDraw.writeDXFPage(page, path)
    except Exception as e:
        raise RoutingError("the DXF export failed for %s: %s" % (path, e)) from e
    if not os.path.isfile(path) or os.path.getsize(path) == 0 or os.path.getmtime(path) < start:
        raise RoutingError("the DXF export did not write a file at %s" % path)


GUI_MESSAGE = "page exports need the FreeCAD GUI"


def check_export_path(path):
    """Refuse a path an export cannot write to: not a non-empty string, in a missing folder, or a folder itself."""
    if not isinstance(path, str) or not path:
        raise RoutingError("path must be a non-empty string")
    folder = os.path.dirname(os.path.abspath(path))
    if not os.path.isdir(folder):
        raise RoutingError("the folder %s does not exist" % folder)
    if os.path.isdir(path):
        raise RoutingError("the path %s is a folder" % path)


def _check_page_export(page, path):
    """The refusals the SVG and PDF exports share; the GUI check comes last so the message names the cause."""
    if not (hasattr(page, "isDerivedFrom") and page.isDerivedFrom("TechDraw::DrawPage")):
        raise RoutingError("%s is not a drawing page" % getattr(page, "Label", page))
    check_export_path(path)
    if not FreeCAD.GuiUp:
        raise RoutingError(GUI_MESSAGE)


def _page_views(page):
    """The open MDI views of the page's own document that show ``page`` (empty when its view was never opened)."""
    import FreeCADGui

    gdoc = FreeCADGui.getDocument(page.Document.Name)
    return [v for v in gdoc.mdiViewsOfType("Gui::MDIView") if _shows(v, page)]


def _shows(view, page):
    try:
        return view.getPage().Name == page.Name
    except Exception:
        return False


def _export_page(page, path, kind):
    """Open the page's view when none is open (PDF export hangs without it, SVG draws less), write the file through
    ``TechDrawGui``, check that this call wrote it, and close a view this call opened."""
    _check_page_export(page, path)
    import FreeCADGui
    import TechDrawGui

    opened = False
    existed = os.path.exists(path)
    begin = time.time()
    try:
        if not _page_views(page):
            page.ViewObject.doubleClicked()
            opened = True
            start = time.monotonic()
            while not _page_views(page):
                if time.monotonic() - start >= VIEW_WAIT_S:
                    raise RoutingError("the view of page %s did not open" % page.Label)
                FreeCADGui.updateGui()
                time.sleep(WAIT_STEP_S)
            FreeCADGui.updateGui()
        write = TechDrawGui.exportPageAsSvg if kind == "SVG" else TechDrawGui.exportPageAsPdf
        try:
            write(page, path)
        except Exception as e:
            raise RoutingError("the %s export failed for %s: %s" % (kind, path, e)) from e
        if not os.path.isfile(path) or os.path.getsize(path) == 0 or os.path.getmtime(path) < begin:
            raise RoutingError("the %s export did not write a file at %s" % (kind, path))
    except RoutingError:
        if not existed and os.path.isfile(path):
            os.remove(path)  # a refused export leaves no file behind
        raise
    finally:
        if opened:
            page.ViewObject.hide()  # the page provider's hide() removes its MDI view
            FreeCADGui.updateGui()


def export_nailboard_svg(page, path):
    """Write a nailboard page as SVG (GUI process)."""
    _export_page(page, path, "SVG")


def export_nailboard_pdf(page, path):
    """Write a nailboard page as PDF (GUI process)."""
    _export_page(page, path, "PDF")


def is_nailboard(obj):
    return getattr(obj, "Proxy", None).__class__.__name__ == "Nailboard"
