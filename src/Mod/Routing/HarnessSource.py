# SPDX-License-Identifier: LGPL-2.1-or-later
"""The node and segment skeleton of a wire harness, read from selected sketches or Draft wires (cad-fork G17 slice 6c-2).

Headless: nothing here imports PySide or FreeCADGui, and nothing is added to a document. Each path object is one segment;
the ends of the paths are clustered into nodes (single linkage: two ends within the merge tolerance are one node, and so
are chains of such ends), a node with one end is a connector and one with two or more is a breakout. The model returned has
no wires: the caller adds them and passes the model to ``check_harness``.

Rules (from the frozen slice 6c-2 text): the node point is the mean of its end points; an end that lies on the middle of
another path (at one of its interior points, or on the inside of one of its edges) is refused, since it would otherwise be
missed silently; connectors are numbered ``C1``, ``C2`` and breakouts ``B1``, ``B2`` in order of first appearance, paths in
the given order and each path's start before its end; a segment is named after its object's label. Point to segment distance
is the standard closest point on a line segment. Clean room: written from the FreeCAD Python API.
"""

import math

import FreeCAD

import RouteSource
from RouteSpec import RoutingError

V = FreeCAD.Vector

#: default merge tolerance (mm) and its upper limit; it must also be above 0
DEFAULT_TOL = 0.05
MAX_TOL = 1.0


def _key(obj):
    return (obj.Document.Name, obj.Name)


def harness_container(objects):
    """The container ``harness_from_paths`` takes with ``"auto"``: the shared ``target_container`` of every object, else
    ``None`` (the document root, also for no objects)."""
    found = {}
    for obj in objects:
        c = RouteSource.target_container(obj)
        found[None if c is None else _key(c)] = c
    return next(iter(found.values())) if len(found) == 1 else None


def _check_tol(tol):
    ok = isinstance(tol, (int, float)) and not isinstance(tol, bool) and math.isfinite(tol)
    if not ok or tol <= 0.0 or tol > MAX_TOL:
        shown = "%.6g" % tol if isinstance(tol, (int, float)) and not isinstance(tol, bool) else repr(tol)
        raise RoutingError("merge tolerance must be above 0 and at most %g mm, got %s" % (MAX_TOL, shown))
    return float(tol)


def _distance_to_segment(p, a, b):
    ab = b - a
    n = ab.dot(ab)
    t = 0.0 if n == 0.0 else max(0.0, min(1.0, (p - a).dot(ab) / n))
    return (p - (a + ab * t)).Length


def _end_on_middle(paths, labels, tol):
    """Refuse the first path end that lies on the middle of another path."""
    for i, pts in enumerate(paths):
        for end in (pts[0], pts[-1]):
            for j, other in enumerate(paths):
                if j == i:
                    continue
                if any((end - q).Length <= tol for q in other[1:-1]):
                    raise RoutingError("%s ends on the middle of %s; split that path where they meet" % (labels[i], labels[j]))
                for a, b in zip(other, other[1:]):
                    if (end - a).Length > tol and (end - b).Length > tol and _distance_to_segment(end, a, b) <= tol:
                        raise RoutingError("%s ends on the middle of %s; split that path where they meet" % (labels[i], labels[j]))


def harness_from_paths(objects, tol=DEFAULT_TOL, container="auto"):
    """The model skeleton ``{"nodes": [...], "segments": [...], "wires": []}`` of a harness along ``objects`` (sketches or
    Draft wires, in the given order). Points are in the frame of ``container`` (``"auto"``: ``harness_container(objects)``;
    ``None``: the document root, global points). Refusals are ``RoutingError``; nothing is added to any document."""
    objects = list(objects)
    if not objects:
        raise RoutingError("select at least one sketch or Draft wire")
    tol = _check_tol(tol)
    paths = [RouteSource.path_from_object(o) for o in objects]
    labels = [o.Label for o in objects]
    if isinstance(container, str) and container == "auto":
        container = harness_container(objects)
    _end_on_middle(paths, labels, tol)
    ends = []  # (path index, 0 for start or 1 for end, global point), paths in order and each start before its end
    for i, pts in enumerate(paths):
        ends.append((i, 0, pts[0]))
        ends.append((i, 1, pts[-1]))
    parent = list(range(len(ends)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for x in range(len(ends)):
        for y in range(x + 1, len(ends)):
            if (ends[x][2] - ends[y][2]).Length <= tol:
                parent[find(y)] = find(x)
    clusters, order = {}, []  # root -> end indices; roots in order of first appearance
    for x in range(len(ends)):
        r = find(x)
        if r not in clusters:
            clusters[r] = []
            order.append(r)
        clusters[r].append(x)
    node_of = {}
    for r in order:
        for x in clusters[r]:
            node_of[(ends[x][0], ends[x][1])] = r
    for i in range(len(paths)):
        if node_of[(i, 0)] == node_of[(i, 1)]:
            raise RoutingError("%s starts and ends at the same node" % labels[i])
    names, nc, nb = {}, 0, 0
    nodes = []
    for r in order:
        members = clusters[r]
        mean = V(0, 0, 0)
        for x in members:
            mean = mean + ends[x][2]
        mean = mean * (1.0 / len(members))
        p = RouteSource.to_container_frame([mean], container)[0]
        if len(members) == 1:
            nc += 1
            names[r], kind = "C%d" % nc, "connector"
        else:
            nb += 1
            names[r], kind = "B%d" % nb, "breakout"
        nodes.append({"name": names[r], "kind": kind, "point": [p.x, p.y, p.z]})
    segments = []
    for i, pts in enumerate(paths):
        via = RouteSource.to_container_frame(pts[1:-1], container)
        segments.append({
            "name": labels[i],
            "a": names[node_of[(i, 0)]],
            "b": names[node_of[(i, 1)]],
            "via": [[q.x, q.y, q.z] for q in via],
        })
    return {"nodes": nodes, "segments": segments, "wires": []}
