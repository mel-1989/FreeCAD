# SPDX-License-Identifier: LGPL-2.1-or-later
"""Nailboard tests (cad-fork G17 slice 6b): the wedge layout, the flat shape, the page, dimensions, labels, wire list and DXF."""

import copy
import json
import math
import os
import shutil
import tempfile
import time
import unittest

import FreeCAD

from RoutingTests.testHarness import random_tree, t6, y8
from Routing import (
    RoutingError,
    export_nailboard_dxf,
    export_nailboard_pdf,
    export_nailboard_svg,
    flatten,
    is_nailboard,
    makeHarness,
    makeNailboard,
    nailboard_shape,
    plan_harness,
    wire_list,
)

V = FreeCAD.Vector


def star(lengths):
    """A root connector J, a breakout B and one leaf per entry of ``lengths`` (a leaf is a wire end)."""
    nodes = [{"name": "J", "kind": "connector", "point": [0, 0, 0]}, {"name": "B", "kind": "breakout", "point": [100, 0, 0]}]
    segs = [{"name": "t", "a": "J", "b": "B"}]
    wires = []
    for i, L in enumerate(lengths):
        nodes.append({"name": "L%d" % i, "kind": "connector", "point": [100 + L, 10.0 * i, 0]})
        segs.append({"name": "b%d" % i, "a": "B", "b": "L%d" % i})
        wires.append({"name": "W%d" % i, "from": "J", "to": "L%d" % i, "od": 1.4})
    return {"nodes": nodes, "segments": segs, "wires": wires}


def seg_dist(p1, p2, q1, q2):
    def cross(a, b):
        return a[0] * b[1] - a[1] * b[0]

    def sub(a, b):
        return (a[0] - b[0], a[1] - b[1])

    def ptseg(p, a, b):
        ab = sub(b, a)
        t = max(0.0, min(1.0, ((p[0] - a[0]) * ab[0] + (p[1] - a[1]) * ab[1]) / (ab[0] ** 2 + ab[1] ** 2)))
        return math.hypot(p[0] - a[0] - t * ab[0], p[1] - a[1] - t * ab[1])

    r, s = sub(p2, p1), sub(q2, q1)
    d = cross(r, s)
    if abs(d) > 1e-9 * math.hypot(*r) * math.hypot(*s):
        t = cross(sub(q1, p1), s) / d
        u = cross(sub(q1, p1), r) / d
        if 0 <= t <= 1 and 0 <= u <= 1:
            return 0.0
    return min(ptseg(p1, q1, q2), ptseg(p2, q1, q2), ptseg(q1, p1, p2), ptseg(q2, p1, p2))


def long_trunk(length):
    m = star([100.0, 120.0])
    m["nodes"][1]["point"] = [length, 0, 0]
    m["nodes"][2]["point"] = [length + 100, 0, 0]
    m["nodes"][3]["point"] = [length + 100, 50, 0]
    return m


class DocCase(unittest.TestCase):
    def setUp(self):
        self.doc = FreeCAD.newDocument("NailTest")
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make(self, model, **kw):
        h = makeHarness(model, self.doc)
        return h, makeNailboard(h, self.doc, **kw)

    def states(self):
        return [o.Name for o in self.doc.Objects if "Invalid" in o.State or "Error" in o.State]


class TestLayout(unittest.TestCase):
    def test_star_matches_hand_computation(self):
        lay = flatten(star([100.0, 200.0, 300.0]))
        self.assertEqual(lay["root"], "J")
        self.assertEqual(lay["nodes"]["J"], (0.0, 0.0))
        t = next(s for s in lay["segments"] if s["name"] == "t")
        self.assertAlmostEqual(t["angle_deg"], 0.0, places=9)
        self.assertAlmostEqual(t["length"], 100.0, places=9)
        # three equal leaves split the trunk wedge (-89, 89) in thirds, so the branches leave at -59.33, 0 and +59.33 degrees
        angles = [s["angle_deg"] for s in lay["segments"] if s["name"] != "t"]
        third = 178.0 / 3
        for got, want in zip(angles, (-89 + third / 2, -89 + third * 1.5, -89 + third * 2.5)):
            self.assertAlmostEqual(got, want, places=9)
        b = lay["nodes"]["B"]
        l0 = lay["nodes"]["L0"]
        self.assertAlmostEqual(l0[0] - b[0], 100 * math.cos(math.radians(angles[0])), places=9)
        self.assertAlmostEqual(l0[1] - b[1], 100 * math.sin(math.radians(angles[0])), places=9)

    def test_largest_subtree_first_and_ties_stable(self):
        m = y8()
        lay = flatten(m, "J1")
        angle = {s["name"]: s["angle_deg"] for s in lay["segments"]}
        self.assertAlmostEqual(angle["s1"], 0.0, places=9)
        self.assertAlmostEqual(angle["s2"], -44.5, places=9)  # first of two equal children takes the lower half of (-89, 89)
        self.assertAlmostEqual(angle["s3"], 44.5, places=9)
        # a deeper subtree is taken first: root J on a breakout with a one-leaf branch listed before a two-leaf branch
        m = {
            "nodes": [
                {"name": "J", "kind": "connector", "point": [0, 0, 0]},
                {"name": "B", "kind": "breakout", "point": [100, 0, 0]},
                {"name": "C", "kind": "breakout", "point": [200, 50, 0]},
                {"name": "X", "kind": "connector", "point": [200, -50, 0]},
                {"name": "Y", "kind": "connector", "point": [300, 80, 0]},
                {"name": "Z", "kind": "connector", "point": [300, 20, 0]},
            ],
            "segments": [
                {"name": "a", "a": "J", "b": "B"},
                {"name": "bx", "a": "B", "b": "X"},
                {"name": "bc", "a": "B", "b": "C"},
                {"name": "cy", "a": "C", "b": "Y"},
                {"name": "cz", "a": "C", "b": "Z"},
            ],
            "wires": [{"name": "W%d" % i, "from": "J", "to": t, "od": 1.4} for i, t in enumerate("XYZ")],
        }
        angle = {s["name"]: s["angle_deg"] for s in flatten(m)["segments"]}
        self.assertAlmostEqual(angle["bc"], -89 + 178 * 2 / 3 / 2, places=9)  # two leaves: lower two thirds, taken first
        self.assertAlmostEqual(angle["bx"], -89 + 178 * 2 / 3 + 178 / 3 / 2, places=9)

    def test_roots_and_refusals(self):
        m = t6()
        before = copy.deepcopy(m)
        self.assertEqual(flatten(m)["root"], "J0")
        self.assertEqual(flatten(json.dumps(m), "L3")["root"], "L3")
        for root in ("B1", "nope"):
            with self.assertRaises(RoutingError) as cm:
                flatten(m, root)
            self.assertIn(repr(root), str(cm.exception))
        with self.assertRaises(RoutingError):
            flatten("{not json")
        self.assertEqual(m, before)

    def test_invariants_on_random_trees(self):
        checked = 0
        for seed in range(150):
            m = random_tree(seed)
            try:
                lay = flatten(m)
            except RoutingError:  # a random bend too tight for its bundle
                continue
            checked += 1
            plan = {s["name"]: s for s in plan_harness(m)["segments"]}
            segs = lay["segments"]
            for s in segs:
                d = math.hypot(s["end"][0] - s["start"][0], s["end"][1] - s["start"][1])
                self.assertAlmostEqual(d, plan[s["name"]]["cut_length"], delta=1e-9 * d)
            for i, a in enumerate(segs):
                for b in segs[i + 1 :]:
                    if {a["from"], a["to"]} & {b["from"], b["to"]}:
                        continue
                    d = seg_dist(a["start"], a["end"], b["start"], b["end"])
                    self.assertGreater(d, 0.0)
                    self.assertGreaterEqual(d, (a["bundle_od"] + b["bundle_od"]) / 2, (seed, a["name"], b["name"]))
        self.assertGreaterEqual(checked, 40)

    def test_shape(self):
        for m in (y8(), t6()):
            lay = flatten(m)
            shape = nailboard_shape(lay)
            lines = [e for e in shape.Edges if type(e.Curve).__name__ == "Line"]
            circles = [e for e in shape.Edges if type(e.Curve).__name__ == "Circle"]
            self.assertEqual(len(lines), len(lay["segments"]))
            self.assertEqual(len(circles), len(lay["nodes"]))
            for e, s in zip(lines, lay["segments"]):
                self.assertAlmostEqual(e.Vertexes[0].Point.x, s["start"][0], places=9)
                self.assertAlmostEqual(e.Vertexes[-1].Point.y, s["end"][1], places=9)
            for e, p in zip(circles, lay["nodes"].values()):
                self.assertAlmostEqual(e.Curve.Radius, 3.0, places=9)
                self.assertAlmostEqual(e.Curve.Center.x, p[0], places=9)


class TestDrawing(DocCase):
    def view_frame(self, view):
        circles = [e.Curve.Center for e in view.getVisibleEdges() if type(e.Curve).__name__ == "Circle"]
        return circles

    def test_page_choice_and_view(self):
        h, r = self.make(y8())
        sizes = {}
        tpl = r["template"]
        for sheet in ("A4", "A3", "A2", "A1", "A0"):
            from Nailboard import _sheet_size

            sizes[sheet] = _sheet_size(self.doc, tpl, sheet)
        lay = flatten(y8())
        w = lay["extent"][2] - lay["extent"][0] + 6 + 40
        hgt = lay["extent"][3] - lay["extent"][1] + 6 + 40
        want = next(s for s in ("A4", "A3", "A2", "A1", "A0") if w <= sizes[s][0] and hgt <= sizes[s][1])
        # the page's template is the frozen choice
        h2, r2 = self.make(y8(), name="Second")
        self.assertIn(want, os.path.basename(r2["template"].Template))
        self.assertEqual(r2["view"].Scale, 1.0)
        self.assertEqual(r2["view"].ScaleType, "Custom")
        self.assertAlmostEqual(r2["view"].Direction.z, 1.0)
        self.assertAlmostEqual(r2["view"].XDirection.x, 1.0)
        self.assertEqual(self.states(), [])
        self.assertEqual(len(r2["view"].getVisibleEdges()), len(lay["segments"]) + len(lay["nodes"]))
        self.assertTrue(is_nailboard(r2["flat"]))

    def test_small_and_a0_fallback(self):
        h, r = self.make(star([20.0, 30.0]))
        self.assertIn("A4", os.path.basename(r["template"].Template))
        self.assertEqual(r["view"].Scale, 1.0)
        h, r = self.make(long_trunk(3000.0), name="Wide")
        self.assertIn("A0", os.path.basename(r["template"].Template))
        self.assertEqual(r["view"].Scale, 0.2)
        self.assertEqual(self.states(), [])

    def test_dimensions_follow_the_segments(self):
        for m in (y8(), t6()):
            h, r = self.make(m, name="N%d" % len(self.doc.Objects))
            lay = flatten(m)
            self.assertEqual(len(r["dimensions"]), len(lay["segments"]))
            view = r["view"]
            for dim, s in zip(r["dimensions"], lay["segments"]):
                self.assertEqual(dim.Type, "Distance")
                self.assertAlmostEqual(dim.getRawValue(), s["length"], delta=1e-6)
                ref = dim.References2D[0]
                self.assertEqual(ref[0], view)
                e = view.getVisibleEdges()[int(ref[1][0][4:])]
                ends = sorted((round(v.Point.x, 6), round(v.Point.y, 6)) for v in e.Vertexes)
                self.assertAlmostEqual(math.hypot(ends[1][0] - ends[0][0], ends[1][1] - ends[0][1]), s["length"] * view.Scale, delta=1e-5)

    def test_labels_sit_on_the_nodes(self):
        h, r = self.make(t6())
        lay = flatten(t6())
        view = r["view"]
        centres = [(c.x, c.y) for c in self.view_frame(view)]
        for lab, (name, p) in zip(r["labels"], lay["nodes"].items()):
            self.assertEqual(list(lab.Text), [name])
            got = (lab.X.Value - view.X.Value, view.Y.Value - lab.Y.Value)
            self.assertTrue(any(abs(got[0] - c[0]) < 0.5 and abs(got[1] - c[1]) < 0.5 for c in centres), name)
        # labels differ per node: the drawn positions are distinct
        xy = {(round(l.X.Value, 3), round(l.Y.Value, 3)) for l in r["labels"]}
        self.assertEqual(len(xy), len(lay["nodes"]))

    def test_wire_list(self):
        h, r = self.make(t6())
        sheet = r["sheet"]
        self.assertEqual(sheet.Name, "NailboardWireList")
        rows = wire_list(h)
        head = ["Wire", "From", "To", "Size", "OD (mm)", "Length (mm)", "Segments"]
        for c, text in enumerate(head):
            self.assertEqual(sheet.getContents("%s1" % "ABCDEFG"[c]), "'" + text)
        for i, w in enumerate(rows, 2):
            want = [w["name"], w["from"], w["to"], w["size"], "%.3f" % w["od"], "%.3f" % w["length"], ", ".join(w["path"])]
            for c, text in enumerate(want):
                self.assertEqual(sheet.getContents("%s%d" % ("ABCDEFG"[c], i)), "'" + text)
        self.assertEqual(r["table"].Source, sheet)
        self.assertEqual(r["table"].CellEnd, "G%d" % (len(rows) + 1))
        self.assertEqual(r["table"].CellStart, "A1")

    def test_dxf_export_and_makeNailboard_time(self):
        t = time.time()
        h, r = self.make(t6())
        self.assertLess(time.time() - t, 5.0)
        path = os.path.join(self.tmp, "nb.dxf")
        export_nailboard_dxf(r["page"], path)
        with open(path) as fh:
            lines = [x.strip() for x in fh.read().split("\n")]
        self.assertIn("ENTITIES", lines)
        lens = []
        for i, x in enumerate(lines):
            if x == "LINE" and lines[i - 1] == "0":
                d = {}
                j = i + 1
                while lines[j] != "0":
                    d[lines[j]] = lines[j + 1]
                    j += 2
                lens.append(math.hypot(float(d["11"]) - float(d["10"]), float(d["21"]) - float(d["20"])))
        for s in flatten(t6())["segments"]:
            self.assertTrue(any(abs(L - s["length"]) < 1e-3 for L in lens), s["name"])

    def test_follows_a_model_edit(self):
        h, r = self.make(y8())
        m = json.loads(h.Model)
        m["segments"][0]["via"] = [[110, 120, 0]]
        h.Model = json.dumps(m)
        self.doc.recompute()
        self.assertEqual(self.states(), [])
        want = nailboard_shape(flatten(m))
        got = r["flat"].Shape
        self.assertEqual(len(got.Edges), len(want.Edges))
        for a, b in zip(got.Edges, want.Edges):
            self.assertAlmostEqual((a.CenterOfMass - b.CenterOfMass).Length, 0.0, places=7)
        self.assertEqual(json.loads(r["flat"].Layout)["root"], "J1")

    def test_save_and_reopen(self):
        h, r = self.make(t6())
        before = [d.getRawValue() for d in r["dimensions"]]
        layout = r["flat"].Layout
        flat_name, dim_names = r["flat"].Name, [d.Name for d in r["dimensions"]]
        path = os.path.join(self.tmp, "nb.FCStd")
        self.doc.saveAs(path)
        FreeCAD.closeDocument(self.doc.Name)
        self.doc = FreeCAD.openDocument(path)
        self.doc.recompute()
        self.assertEqual(self.states(), [])
        flat = self.doc.getObject(flat_name)
        self.assertTrue(is_nailboard(flat))
        self.assertEqual(flat.Layout, layout)
        after = [self.doc.getObject(n).getRawValue() for n in dim_names]
        self.assertEqual(before, after)

    def test_refusals_add_nothing(self):
        h = makeHarness(t6(), self.doc)
        n = len(self.doc.Objects)
        for kwargs in ({"root": "B1"}, {"root": "zzz"}):
            with self.assertRaises(RoutingError):
                makeNailboard(h, self.doc, **kwargs)
        with self.assertRaises(RoutingError):
            makeNailboard(self.doc.addObject("Part::Feature", "Plain"), self.doc)
        n += 1
        self.assertEqual(len(self.doc.Objects), n)
        h.Model = "{bad"
        with self.assertRaises(RoutingError):
            makeNailboard(h, self.doc)
        self.assertEqual(len(self.doc.Objects), n)
        r = None
        h2, r = self.make(y8(), name="Ok")
        with self.assertRaises(RoutingError):
            export_nailboard_dxf(r["flat"], os.path.join(self.tmp, "x.dxf"))
        with self.assertRaises(RoutingError):
            export_nailboard_dxf(r["page"], os.path.join(self.tmp, "missing", "x.dxf"))


class TestRepairR164(DocCase):
    def test_wire_list_page_and_compact_table(self):
        h, r = self.make(t6())
        sheet, table = r["sheet"], r["table"]
        for c, w in enumerate((30, 30, 30, 25, 20, 25, 60)):
            self.assertEqual(sheet.getColumnWidth("ABCDEFG"[c]), w)
        for row in range(1, len(wire_list(h)) + 2):
            self.assertEqual(sheet.getRowHeight(str(row)), 8)
        self.assertEqual(float(table.TextSize), 4)
        page2 = r["table_page"]
        self.assertEqual(page2.Name, "NailboardWireListPage")
        self.assertIn(table, page2.Views)
        self.assertNotIn(table, r["page"].Views)
        from Nailboard import _symbol_extent

        tw, th = _symbol_extent(table.Symbol)
        self.assertAlmostEqual(tw, 220.0, places=6)
        self.assertAlmostEqual(th, 8.0 * (len(wire_list(h)) + 1), places=6)
        self.assertIn("A3", os.path.basename(r["table_template"].Template))  # 32 rows x 8 mm + 40 = 296 mm high: not A4, A3 is 297
        self.assertAlmostEqual(table.Scale, 96.0 / 25.4, places=9)
        self.assertAlmostEqual(table.X.Value, r["table_template"].Width.Value / 2, places=6)
        self.assertAlmostEqual(table.Y.Value, r["table_template"].Height.Value / 2, places=6)
        self.assertEqual(self.states(), [])

    def test_table_a0_fallback_scale(self):
        m = star([100.0] * 2)
        base = m["wires"][0]
        m["wires"] = [dict(base, name="W%d" % i, to="L%d" % (i % 2)) for i in range(130)]
        h, r = self.make(m)
        self.assertIn("A0", os.path.basename(r["table_template"].Template))
        self.assertAlmostEqual(r["table"].Scale, 0.5 * 96.0 / 25.4, places=9)
        self.assertEqual(self.states(), [])

    def test_failure_after_adding_objects_cleans_up(self):
        h = makeHarness(long_trunk(200000.0), self.doc)
        names = [o.Name for o in self.doc.Objects]
        with self.assertRaises(RoutingError):
            makeNailboard(h, self.doc)
        self.assertEqual([o.Name for o in self.doc.Objects], names)

    def test_node_circles_count_in_the_extent(self):
        # a 252 mm segment fits A4 (257 mm of content width) without the node circles but not with their 6 mm
        m = {
            "nodes": [{"name": "J", "kind": "connector", "point": [0, 0, 0]}, {"name": "K", "kind": "connector", "point": [252, 0, 0]}],
            "segments": [{"name": "s", "a": "J", "b": "K"}],
            "wires": [{"name": "W", "from": "J", "to": "K", "od": 1.4}],
        }
        h, r = self.make(m)
        self.assertIn("A3", os.path.basename(r["template"].Template))
        m["nodes"][1]["point"] = [250, 0, 0]
        h2, r2 = self.make(m, name="Fits")
        self.assertIn("A4", os.path.basename(r2["template"].Template))

    def test_node_circles_height_moves_the_sheet(self):
        # two branches at +-44.5 degrees reach 168 mm in height: A4 holds that bare (208 of 210) but not with the 6 mm of circles
        length = 84.0 / math.sin(math.radians(44.5))
        m = {
            "nodes": [
                {"name": "J", "kind": "connector", "point": [0, 0, 0]},
                {"name": "B", "kind": "breakout", "point": [1, 0, 0]},
                {"name": "L0", "kind": "connector", "point": [1 + length, 0, 0]},
                {"name": "L1", "kind": "connector", "point": [1, length, 0]},
            ],
            "segments": [{"name": "t", "a": "J", "b": "B"}, {"name": "b0", "a": "B", "b": "L0"}, {"name": "b1", "a": "B", "b": "L1"}],
            "wires": [{"name": "W0", "from": "J", "to": "L0", "od": 1.4}, {"name": "W1", "from": "J", "to": "L1", "od": 1.4}],
        }
        ext = flatten(m)["extent"]
        self.assertAlmostEqual(ext[3] - ext[1], 168.0, places=6)
        self.assertLess(ext[2] - ext[0] + 6 + 40, 297.0)
        h, r = self.make(m)
        self.assertIn("A3", os.path.basename(r["template"].Template))

    def test_dimension_text_beside_its_segment(self):
        # measured convention: X, Y in page mm relative to the view's position, Y up, the centre of the text; so the text sits
        # at the midpoint of its segment as the node labels place the nodes, 6 mm along the from-to direction turned +90 degrees
        for n, m in (("Y", y8()), ("T", t6())):
            h, r = self.make(m, name=n)
            lay = flatten(m)
            view = r["view"]
            page = {lab.Text[0]: (lab.X.Value, lab.Y.Value) for lab in r["labels"]}
            for dim, s in zip(r["dimensions"], lay["segments"]):
                a, b = page[s["from"]], page[s["to"]]
                d = math.hypot(b[0] - a[0], b[1] - a[1])
                tx = (a[0] + b[0]) / 2 - 6 * (b[1] - a[1]) / d
                ty = (a[1] + b[1]) / 2 + 6 * (b[0] - a[0]) / d
                self.assertAlmostEqual(dim.X.Value, tx - view.X.Value, delta=1e-6, msg=s["name"])
                self.assertAlmostEqual(dim.Y.Value, ty - view.Y.Value, delta=1e-6, msg=s["name"])

    def test_empty_name_refused(self):
        h = makeHarness(t6(), self.doc)
        n = len(self.doc.Objects)
        with self.assertRaises(RoutingError):
            makeNailboard(h, self.doc, name="")
        self.assertEqual(len(self.doc.Objects), n)

    def test_dxf_checks_its_file(self):
        h, r = self.make(y8())
        folder = os.path.join(self.tmp, "dir")
        os.mkdir(folder)
        with self.assertRaises(RoutingError) as cm:
            export_nailboard_dxf(r["page"], folder)
        self.assertIn(folder, str(cm.exception))
        path = os.path.join(self.tmp, "ok.dxf")
        export_nailboard_dxf(r["page"], path)
        self.assertGreater(os.path.getsize(path), 0)
        # a page whose export writes nothing is refused: a stale file from before the call does not count
        import TechDraw

        real = TechDraw.writeDXFPage
        try:
            TechDraw.writeDXFPage = lambda page, p: None
            with self.assertRaises(RoutingError) as cm:
                export_nailboard_dxf(r["page"], path)
            self.assertIn(path, str(cm.exception))
            empty = os.path.join(self.tmp, "empty.dxf")
            TechDraw.writeDXFPage = lambda page, p: open(p, "w").close()
            with self.assertRaises(RoutingError):
                export_nailboard_dxf(r["page"], empty)
        finally:
            TechDraw.writeDXFPage = real


class TestPageExports(DocCase):
    """Slice 6c-1: the SVG and PDF exports refuse what they cannot do; the writing itself is tested in the GUI suite."""

    EXPORTS = (export_nailboard_svg, export_nailboard_pdf)

    def test_refusals(self):
        h, r = self.make(y8())
        folder = os.path.join(self.tmp, "dir")
        os.mkdir(folder)
        for export in self.EXPORTS:
            for page in (h, r["flat"], None, "page"):
                with self.assertRaises(RoutingError):
                    export(page, os.path.join(self.tmp, "x.out"))
            for bad in (None, "", 5):
                with self.assertRaises(RoutingError):
                    export(r["page"], bad)
            with self.assertRaises(RoutingError) as cm:
                export(r["page"], os.path.join(self.tmp, "missing", "x.out"))
            self.assertIn("does not exist", str(cm.exception))
            with self.assertRaises(RoutingError) as cm:
                export(r["page"], folder)
            self.assertIn("is a folder", str(cm.exception))
        self.assertEqual(os.listdir(self.tmp), ["dir"])

    @unittest.skipIf(FreeCAD.GuiUp, "the headless message")
    def test_headless_message(self):
        h, r = self.make(y8())
        path = os.path.join(self.tmp, "x.svg")
        for export in self.EXPORTS:
            with self.assertRaises(RoutingError) as cm:
                export(r["page"], path)
            self.assertEqual(str(cm.exception), "page exports need the FreeCAD GUI")
            self.assertFalse(os.path.exists(path))

    def test_headless_wait_is_one_try(self):
        import Nailboard

        calls = []

        def read():
            calls.append(1)
            raise RoutingError("empty")

        if FreeCAD.GuiUp:
            self.skipTest("the wait retries in a GUI process")
        with self.assertRaises(RoutingError):
            Nailboard._waiting(read)
        self.assertEqual(len(calls), 1)

    @unittest.skipIf(FreeCAD.GuiUp, "the process may hold GUI modules")
    def test_no_gui_module_after_headless_nailboard(self):
        import sys

        self.make(y8())
        for name in ("RoutingCommands", "RoutingPanels", "RoutingSelection", "RoutingViewProviders"):
            self.assertNotIn(name, sys.modules)


class TestNailboardHygiene(unittest.TestCase):
    def test_source_rules(self):
        import ast

        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "Nailboard.py")) as fh:
            src = fh.read()
        self.assertNotIn("PySide", src)
        self.assertNotIn("/Users/", src)
        self.assertTrue(src.startswith("# SPDX-License-Identifier: LGPL-2.1-or-later"))
        tree = ast.parse(src)
        for node in tree.body:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [a.name for a in node.names] + [getattr(node, "module", None) or ""]
                for n in names:
                    self.assertNotIn(n.split(".")[0], ("TechDraw", "TechDrawGui", "Spreadsheet"))
