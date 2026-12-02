# SPDX-License-Identifier: LGPL-2.1-or-later
"""Wire harness model: bundles, segment solids, wire lengths and wire rows (cad-fork G17 slice 6a).

A harness is a tree. Its nodes are connectors (the leaves, where wires end) and breakouts (where bundles split); its
segments are the bundles between two nodes, each a path of 3D points; its wires run from a connector to a connector along
the tree path. A segment's bundle is the set of wires whose path contains it. Everything is closed form on the bundle
centreline plus one solid rod swept per segment.

Public sources (values and rules only, no standard text and no software were read):

- Bundle diameter: the sum-of-squares packing form ``D = k * sqrt(sum d_i^2)`` with k about 1.15 to 1.25 for mixed wire
  bundles, ``D = d`` for one wire and ``D = d1 + d2`` for two (the sum of the two, exact), as in the wire bundle diameter
  literature, e.g. https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/5680330 and the plain area form with
  a gap coefficient in https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/7480594. The factor 1.1547 is
  2 / sqrt(3). Optimal equal-circle packings in a circle, which k = 1.25 never under-estimates for 3 to 19 equal wires,
  are tabulated at https://en.wikipedia.org/wiki/Circle_packing_in_a_circle.
- Default wire outside diameters, thin-wall automotive wire, maximum overall diameter by conductor area (mm2 to mm): the
  public manufacturer datasheet https://na.prysmian.com/sites/na.prysmian.com/files/media/documents/DB-F-049V2000%20FLRY-B%20ISO%20Chrysler%20Ford%20GMW%20LV.pdf
  (values only; wire makers differ, so the outside diameter is a per-wire input).
- Conductor diameter by gauge number, ``d = 0.127 mm * 92^((36 - n) / 39)``: https://en.wikipedia.org/wiki/American_wire_gauge
- Minimum bend radius of a wire harness, ten times the diameter of the cable (here the bundle):
  https://lectromec.com/minimum-bend-radius-applied-wire-system-degradation/
- Plane geometry of a bend, as in ``RouteGeom``: cut length = sum L - sum 2 R tan(theta / 2) + sum R theta.

Conventions and honest limits: a wire's length is measured on the bundle centreline (lay offsets in bends are ignored);
breakouts are a compound of one rod per segment, never fused, so rods overlap at a breakout and leave small notches; no
connector parts, coverings or clips; no wire mass. Clean room: no harness or cable workbench code was opened.
"""

import copy
import json
import math

import FreeCAD
import Part

import Route
import RouteGeom
import RouteSpec
from RouteSpec import RoutingError

V = FreeCAD.Vector

# Largest outside diameter of one wire, mm.
WIRE_OD_MAX = 50.0
K_RANGE = (1.0, 2.0)
BEND_MULTIPLE_RANGE = (1.0, 50.0)
# Relative volume tolerance of a swept segment against its closed form.
VOLUME_TOL = RouteGeom.VOLUME_TOL

# Conductor area (mm2) -> maximum overall diameter (mm) of thin-wall automotive wire (public datasheet, see above).
WIRE_OD_THIN = {0.35: 1.4, 0.5: 1.6, 0.75: 1.9, 1: 2.1, 1.5: 2.4, 2.5: 3.0, 4: 3.7, 6: 4.3}

DEFAULTS = {"k": 1.25, "bend_multiple": 10.0, "allowance": 0.0, "min_straight": 1e-3}


def _is_number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _finite_number(x, what):
    if not _is_number(x):
        raise RoutingError("%s must be a number, got %r" % (what, x))
    try:
        v = float(x)
    except OverflowError:
        raise RoutingError("%s must be finite, got %r" % (what, x))
    if not math.isfinite(v):
        raise RoutingError("%s must be finite, got %r" % (what, x))
    return v


def wire_sizes():
    """The sizes ``wire_od`` knows, ``"0.35 mm2"`` ... ``"6 mm2"``, smallest first."""
    return ["%g mm2" % a for a in sorted(WIRE_OD_THIN)]


def wire_od(size):
    """Maximum outside diameter (mm) of thin-wall wire of conductor area ``size`` such as ``"0.5 mm2"``."""
    for area, od in WIRE_OD_THIN.items():
        if size == "%g mm2" % area:
            return od
    raise RoutingError("unknown wire size %r; valid sizes: %s" % (size, ", ".join(wire_sizes())))


def awg_diameter(n):
    """Bare conductor diameter (mm) of gauge number ``n`` (integer, -3 to 40; -3 to 0 are 0000 to 0), for information only."""
    if isinstance(n, bool) or not isinstance(n, int):
        raise RoutingError("gauge number must be an integer from -3 to 40, got %r" % (n,))
    if n < -3 or n > 40:
        raise RoutingError("gauge number must be from -3 to 40, got %d" % n)
    return 0.127 * 92.0 ** ((36 - n) / 39.0)


def bundle_od(ods, k=1.25):
    """Outside diameter of a bundle of wires of outside diameters ``ods``: 0 for none, d for one, d1 + d2 for two and
    ``k * sqrt(sum d^2)`` for three or more; ``k`` from 1 to 2 (default 1.25)."""
    k = _finite_number(k, "k")
    if k < K_RANGE[0] or k > K_RANGE[1]:
        raise RoutingError("k must be between %g and %g, got %.6g" % (K_RANGE[0], K_RANGE[1], k))
    try:
        items = list(ods)
    except TypeError:
        raise RoutingError("ods must be a sequence of wire diameters, got %r" % (ods,))
    ds = []
    for i, d in enumerate(items):
        d = _finite_number(d, "wire diameter %d" % (i + 1))
        if d <= 0.0:
            raise RoutingError("wire diameter %d must be above 0, got %.6g" % (i + 1, d))
        ds.append(d)
    if not ds:
        return 0.0
    if len(ds) == 1:
        return ds[0]
    if len(ds) == 2:
        return ds[0] + ds[1]
    return k * math.sqrt(sum(d * d for d in ds))


# ---------------------------------------------------------------- the model


def _model_error():
    return RoutingError("the model must be a dict with the lists 'nodes', 'segments' and 'wires'")


def _entries(model, key, fields):
    items = model.get(key)
    if not isinstance(items, list):
        raise _model_error()
    what = {"nodes": "node", "segments": "segment", "wires": "wire"}[key]
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            raise RoutingError("the model must be a dict with lists of dicts: %s %d is not a dict" % (key, i + 1))
        name = it.get("name")
        for f in fields:
            if f not in it:
                if isinstance(name, str) and name:
                    raise RoutingError("%s '%s' has no '%s'" % (what, name, f))
                raise RoutingError("%s entry %d has no '%s'" % (what, i + 1, f))
    return items


def _check_names(items, what):
    seen = set()
    for i, it in enumerate(items):
        name = it["name"]
        if not isinstance(name, str) or not name:
            raise RoutingError("%s %d needs a non-empty string name, got %r" % (what, i + 1, name))
        if name in seen:
            raise RoutingError("duplicate %s name '%s'" % (what, name))
        seen.add(name)
    return seen


def _point(p, what):
    try:
        c = (p.x, p.y, p.z) if isinstance(p, FreeCAD.Vector) else tuple(p)
    except TypeError:
        c = None
    if c is None or len(c) != 3 or not all(_is_number(x) for x in c):
        raise RoutingError("%s must be three finite numbers, got %r" % (what, p))
    out = []
    for x in c:
        try:
            v = float(x)
        except OverflowError:
            v = math.inf
        if not math.isfinite(v):
            raise RoutingError("%s must be three finite numbers, got %r" % (what, p))
        out.append(v)
    return out


def _params(model):
    out = {}
    for key, default in DEFAULTS.items():
        if key not in model:
            out[key] = default
            continue
        v = model[key]
        if not _is_number(v) or not math.isfinite(float(v) if abs(v) < 1e308 else math.inf):
            raise RoutingError("%s must be a finite number, got %r" % (key, v))
        out[key] = float(v)
    if out["k"] < K_RANGE[0] or out["k"] > K_RANGE[1]:
        raise RoutingError("k must be between %g and %g, got %.6g" % (K_RANGE[0], K_RANGE[1], out["k"]))
    lo, hi = BEND_MULTIPLE_RANGE
    if out["bend_multiple"] < lo or out["bend_multiple"] > hi:
        raise RoutingError("bend_multiple must be between %g and %g, got %.6g" % (lo, hi, out["bend_multiple"]))
    if out["allowance"] < 0.0:
        raise RoutingError("allowance must not be negative, got %.6g mm" % out["allowance"])
    if out["min_straight"] < 0.0:
        raise RoutingError("min_straight must not be negative, got %.6g mm" % out["min_straight"])
    return out


def _tree_path(adj, a, b):
    """Segment names on the tree path from node ``a`` to node ``b`` (breadth first)."""
    prev = {a: None}
    queue = [a]
    while queue:
        x = queue.pop(0)
        for y, seg in adj[x]:
            if y not in prev:
                prev[y] = (x, seg)
                queue.append(y)
    out = []
    x = b
    while prev[x] is not None:
        x, seg = prev[x]
        out.append(seg)
    return out[::-1]


def _check(model):
    if not isinstance(model, dict):
        raise _model_error()
    nodes = _entries(model, "nodes", ("name", "kind", "point"))
    segments = _entries(model, "segments", ("name", "a", "b"))
    wires = _entries(model, "wires", ("name", "from", "to", "od"))
    node_names = _check_names(nodes, "node")
    _check_names(segments, "segment")
    _check_names(wires, "wire")
    for n in nodes:
        if n["kind"] not in ("connector", "breakout"):
            raise RoutingError("node '%s' has kind %r, expected 'connector' or 'breakout'" % (n["name"], n["kind"]))
    pts = {n["name"]: _point(n["point"], "node '%s' point" % n["name"]) for n in nodes}
    vias = {}
    for s in segments:
        via = s.get("via")
        if via is None:
            via = []
        if not isinstance(via, (list, tuple)):
            raise RoutingError("segment '%s' via must be a list of points, got %r" % (s["name"], via))
        vias[s["name"]] = [_point(p, "segment '%s' via point %d" % (s["name"], i + 1)) for i, p in enumerate(via)]
    for s in segments:
        for end in ("a", "b"):
            if s[end] not in node_names:
                raise RoutingError("segment '%s' ends at unknown node %r" % (s["name"], s[end]))
        if s["a"] == s["b"]:
            raise RoutingError("segment '%s' starts and ends at the same node '%s'" % (s["name"], s["a"]))
    used = {s[e] for s in segments for e in ("a", "b")}
    for n in nodes:
        if n["name"] not in used:
            raise RoutingError("node '%s' is in no segment" % n["name"])
    # one tree: connected and without a cycle
    parent = {n["name"]: n["name"] for n in nodes}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    closing = None
    for s in segments:
        ra, rb = find(s["a"]), find(s["b"])
        if ra == rb:
            if closing is None:
                closing = s["name"]
        else:
            parent[ra] = rb
    parts = len({find(n["name"]) for n in nodes})
    if parts != 1:
        raise RoutingError("the segments must form one tree: %d nodes, %d segments, %d separate parts" % (len(nodes), len(segments), parts))
    if closing is not None:
        raise RoutingError("the segments must form one tree: segment '%s' closes a cycle" % closing)
    adj = {n["name"]: [] for n in nodes}
    for s in segments:
        adj[s["a"]].append((s["b"], s["name"]))
        adj[s["b"]].append((s["a"], s["name"]))
    for n in nodes:
        deg = len(adj[n["name"]])
        if n["kind"] == "connector" and deg > 1:
            raise RoutingError("connector '%s' is in %d segments, a connector ends one segment" % (n["name"], deg))
        if n["kind"] == "breakout" and deg < 2:
            raise RoutingError("breakout '%s' is in %d segment, a breakout joins at least two" % (n["name"], deg))
    kinds = {n["name"]: n["kind"] for n in nodes}
    for w in wires:
        for end in ("from", "to"):
            if w[end] not in node_names:
                raise RoutingError("wire '%s' %s unknown node %r" % (w["name"], "starts at" if end == "from" else "ends at", w[end]))
            if kinds[w[end]] != "connector":
                raise RoutingError("wire '%s' %s '%s', which is not a connector" % (w["name"], "starts at" if end == "from" else "ends at", w[end]))
        if w["from"] == w["to"]:
            raise RoutingError("wire '%s' runs from connector '%s' to itself" % (w["name"], w["from"]))
    for w in wires:
        od = _finite_number(w["od"], "wire '%s' od" % w["name"])
        if od <= 0.0 or od > WIRE_OD_MAX:
            raise RoutingError("wire '%s' od must be above 0 and at most %g mm, got %.6g" % (w["name"], WIRE_OD_MAX, od))
        size = w.get("size", "")
        if size is None:
            size = ""
        if not isinstance(size, str):
            raise RoutingError("wire '%s' size must be a string, got %r" % (w["name"], size))
    paths = {w["name"]: _tree_path(adj, w["from"], w["to"]) for w in wires}
    for s in segments:
        if not any(s["name"] in paths[w["name"]] for w in wires):
            raise RoutingError("segment '%s' carries no wire" % s["name"])
    params = _params(model)
    norm = {
        "nodes": [{"name": n["name"], "kind": n["kind"], "point": pts[n["name"]]} for n in nodes],
        "segments": [{"name": s["name"], "a": s["a"], "b": s["b"], "via": vias[s["name"]]} for s in segments],
        "wires": [
            {"name": w["name"], "from": w["from"], "to": w["to"], "od": float(w["od"]), "size": w.get("size") or ""}
            for w in wires
        ],
    }
    norm.update(params)
    _plan(norm, paths)  # plan_route's refusals on every segment path, prefixed with the segment
    return norm


def _segment_points(norm):
    pts = {n["name"]: n["point"] for n in norm["nodes"]}
    out = {}
    for s in norm["segments"]:
        out[s["name"]] = [V(*pts[s["a"]])] + [V(*p) for p in s["via"]] + [V(*pts[s["b"]])]
    return out


def _plan(norm, paths=None):
    """Plan of a normalised model; ``paths`` (wire name -> segment names) is recomputed when not given."""
    if paths is None:
        adj = {n["name"]: [] for n in norm["nodes"]}
        for s in norm["segments"]:
            adj[s["a"]].append((s["b"], s["name"]))
            adj[s["b"]].append((s["a"], s["name"]))
        paths = {w["name"]: _tree_path(adj, w["from"], w["to"]) for w in norm["wires"]}
    seg_pts = _segment_points(norm)
    segs = []
    cuts = {}
    for s in norm["segments"]:
        on = [w for w in norm["wires"] if s["name"] in paths[w["name"]]]
        d = bundle_od([w["od"] for w in on], norm["k"])
        radius = norm["bend_multiple"] * d
        try:
            p = RouteGeom.plan_route(seg_pts[s["name"]], radius, norm["min_straight"])
        except RoutingError as e:
            raise RoutingError("segment '%s': %s" % (s["name"], e)) from e
        cuts[s["name"]] = p["cut_length"]
        segs.append({
            "name": s["name"], "a": s["a"], "b": s["b"], "wires": [w["name"] for w in on], "bundle_od": d,
            "radius": radius, "cut_length": p["cut_length"], "bend_count": p["bend_count"],
        })
    wires = []
    for w in norm["wires"]:
        path = paths[w["name"]]
        wires.append({
            "name": w["name"], "from": w["from"], "to": w["to"], "size": w["size"], "od": w["od"], "path": list(path),
            "length": sum(cuts[n] for n in path) + 2.0 * norm["allowance"],
        })
    return {"segments": segs, "wires": wires, "_points": seg_pts}


def check_harness(model):
    """The normalised model (a new dict with every default filled) or the first ``RoutingError``; the input is not changed."""
    snapshot = copy.deepcopy(model)
    try:
        return _check(snapshot)
    except RoutingError:
        raise
    except Exception as e:
        raise RoutingError("the model could not be read: %s" % (e,)) from e


def _public(plan):
    return {"segments": plan["segments"], "wires": plan["wires"]}


def plan_harness(model):
    """Closed-form plan of a harness: per segment its wires, bundle diameter, bend radius, cut length and bend count; per
    wire its tree path and length (the cut lengths of its segments plus ``allowance`` at each end)."""
    norm = check_harness(model)
    return _public(_plan(norm))


# ---------------------------------------------------------------- solids


def _rod(points, radius, od):
    """One solid rod of diameter ``od`` swept along ``points`` filleted at ``radius`` (the plan's merged points)."""
    wire = Part.Wire([Part.makeLine(points[i], points[i + 1]) for i in range(len(points) - 1)])
    nbend = len(points) - 2
    if nbend:
        import DraftGeomUtils

        wire = DraftGeomUtils.filletWire(wire, radius)
        arcs = sum(1 for e in wire.Edges if isinstance(e.Curve, Part.Circle))
        if arcs != nbend:
            raise RoutingError(
                "the bend radius %.6g mm did not fit: %d of %d bends were rounded (a bend was skipped)" % (radius, arcs, nbend)
            )
    start = wire.OrderedEdges[0]
    if (start.Vertexes[0].Point - points[0]).Length > 1e-6 and (start.Vertexes[-1].Point - points[0]).Length <= 1e-6:
        start_dir = start.tangentAt(start.LastParameter) * -1.0
    else:
        start_dir = start.tangentAt(start.FirstParameter)
    face = Part.Face(Part.Wire(Part.Circle(points[0], start_dir, od / 2.0).toShape()))
    solids = wire.makePipe(face).Solids
    if len(solids) != 1:
        raise RoutingError("the sweep gave %d solids, expected one" % len(solids))
    return solids[0]


def build_harness(model):
    """A ``Part.Compound`` of one solid rod per segment, in model order (never fused).

    Each rod has the bundle's diameter and is swept along the segment path filleted at the segment's radius; it must be a
    valid solid whose volume is within 1e-6 relative of pi (D / 2)^2 times the cut length."""
    norm = check_harness(model)
    plan = _plan(norm)
    solids = []
    for s in plan["segments"]:
        p = RouteGeom.plan_route(plan["_points"][s["name"]], s["radius"], norm["min_straight"])
        try:
            solid = _rod(p["points"], s["radius"], s["bundle_od"])
            expected = math.pi * (s["bundle_od"] / 2.0) ** 2 * s["cut_length"]
            if not solid.isValid():
                raise RoutingError("the rod is not a valid solid")
            if abs(abs(solid.Volume) - expected) > VOLUME_TOL * expected:
                raise RoutingError(
                    "the rod volume %.6g mm^3 differs from the expected %.6g mm^3" % (abs(solid.Volume), expected)
                )
        except RoutingError as e:
            raise RoutingError("segment '%s': %s" % (s["name"], e)) from e
        except Exception as e:
            raise RoutingError("segment '%s': the rod could not be built by the geometry kernel: %s" % (s["name"], e)) from e
        solids.append(solid)
    return Part.Compound(solids)


# ---------------------------------------------------------------- feature


def _load(text):
    try:
        return json.loads(text)
    except (TypeError, ValueError) as e:
        raise RoutingError("the Model property is not valid JSON: %s" % (e,)) from e


class Harness:
    def __init__(self, obj):
        obj.Proxy = self
        obj.addProperty("App::PropertyString", "Model", "Harness", "Harness model as JSON: nodes, segments, wires and settings")
        obj.addProperty("App::PropertyString", "Report", "Result", "Plan of the harness as JSON")
        self._read_only(obj)

    @staticmethod
    def _read_only(obj):
        obj.setEditorMode("Report", 1)

    def onDocumentRestored(self, obj):
        self._read_only(obj)

    def execute(self, obj):
        model = _load(obj.Model)
        norm = check_harness(model)
        shape = build_harness(norm)
        obj.Report = json.dumps(plan_harness(norm))
        obj.Shape = shape

    def __getstate__(self):
        return None

    def __setstate__(self, state):
        return None


def makeHarness(model, doc=None, name="Harness", container=None):
    """Add a harness feature, recompute it and return it.

    The model is checked and built once before anything is added, so a refused model leaves the document unchanged.
    ``container`` (an ``App::Part`` or similar; a Body is refused) receives the feature; the points are then in its frame."""
    doc = RouteSpec.check_target(doc, name, container)
    norm = check_harness(model)
    build_harness(norm)
    obj = doc.addObject("Part::FeaturePython", name)
    Harness(obj)
    obj.Model = json.dumps(norm)
    if container is not None:
        container.addObject(obj)
    RouteSpec.attach_view_provider(obj)
    obj.recompute()
    return obj


def is_harness(obj):
    return getattr(obj, "Proxy", None).__class__.__name__ == "Harness"


def _require_harness(obj):
    if not is_harness(obj):
        raise RoutingError("%s is not a harness feature" % getattr(obj, "Label", obj))


def wire_list(feature):
    """The wires of a harness feature as ``plan_harness`` lists them, each with ``"segments"``, its path joined by ``", "``."""
    _require_harness(feature)
    rows = []
    for w in plan_harness(_load(feature.Model))["wires"]:
        w = dict(w)
        w["segments"] = ", ".join(w["path"])
        rows.append(w)
    return rows


def _checked_harness(obj):
    """The plan of a harness from its current Model; refuses a shape that does not match it (stale)."""
    vol = Route._shape_volume(obj, "harness")
    plan = plan_harness(_load(obj.Model))
    expected = sum(math.pi * (s["bundle_od"] / 2.0) ** 2 * s["cut_length"] for s in plan["segments"])
    if abs(vol - expected) > Route.STALE_TOL * expected:
        raise RoutingError("harness %s is stale: recompute the document" % obj.Label)
    return plan


def harness_rows(doc):
    """BOM lines (keys ``Route.KEYS``) for the wires of every harness in ``doc``, items 1..n.

    Wires of the same size label, outside diameter and cut length (within ``Route.CUT_TOL``) are one row, in order of first
    appearance over the harnesses in object order. A harness in an error state or with a stale shape refuses."""
    if doc is None:
        raise RoutingError("no document")
    feats = [o for o in doc.Objects if is_harness(o)]
    bad = [o.Name for o in feats if "Invalid" in o.State or "Error" in o.State]
    if bad:
        raise RoutingError("BOM refused: failed harness feature(s) %s" % ", ".join(bad))
    groups = []
    for obj in feats:
        for w in _checked_harness(obj)["wires"]:
            for g in groups:
                if g["size"] == w["size"] and abs(g["od"] - w["od"]) <= 1e-9 and abs(g["cut"] - w["length"]) <= Route.CUT_TOL:
                    g["quantity"] += 1
                    break
            else:
                groups.append({"size": w["size"], "od": w["od"], "cut": w["length"], "quantity": 1})
    name = Route._doc_name(doc)
    rows = []
    for n, g in enumerate(groups, 1):
        label = g["size"] or "%.6g mm OD" % g["od"]
        row = {
            "item": n,
            "kind": "wire",
            "description": "Wire %s, cut %.3f mm" % (label, g["cut"]),
            "family": "Wire",
            "size": label,
            "length_mm": g["cut"],
            "total_length_mm": g["cut"] * g["quantity"],
            "quantity": g["quantity"],
            "mass_each_kg": None,
            "mass_kg": None,
            "material": None,
            "start_angle_deg": None,
            "end_angle_deg": None,
            "document": name,
        }
        rows.append({k: row[k] for k in Route.KEYS})
    return rows
