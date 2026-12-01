# SPDX-License-Identifier: LGPL-2.1-or-later

# G04 slice 7: layered DXF export of a page (DxfExport.write, DxfExport.export_page), headless.
# Run with: FreeCADCmd -t TestTechDrawApp.DxfExportTest   (part of TestTechDrawApp)
#
# Public sources: the AutoCAD DXF Reference (group codes, DIMENSION types, MTEXT codes), the documentation of ezdxf, the line-type
# CSV files in Mod/TechDraw/LineGroup (read again here by this test's own small parser) and FreeCAD's stock writer
# (TechDraw.writeDXFPage).  The truth for edges is each view's own getVisibleEdges(True) and getHiddenEdges(True).
# The GUI routes (TechDrawGui.export, the menu command) are exercised by the GUI script in harness/g04.

import hashlib
import math
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

import FreeCAD as App
import Part
import TechDraw
from FreeCAD import Vector as V

import DxfExport as DX

from .TechDrawTestUtilities import createPageWithSVGTemplate

LG = os.path.join(App.getResourceDir(), "Mod", "TechDraw", "LineGroup")
FILES = {"ISO": "ISO.128.20.1996", "ANSI": "ANSI.Y14.2M.1992", "ASME": "ASME.Y14.2.2008"}


def csv(path):
    rows = []
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line and line[0] not in "#;":
            rows.append([c.strip() for c in line.split(",")])
    return rows


def expected_pattern(std, number, width):
    """The oracle of this test: dash pattern of line ``number`` from the CSV files, element by element."""
    el = {r[0]: float(r[1]) for r in csv(os.path.join(LG, FILES[std] + ".ElementDef.csv"))}
    for r in csv(os.path.join(LG, FILES[std] + ".LineDef.csv")):
        if int(r[0]) == number:
            if r[2] == "n/a":
                return None
            out = []
            for n in r[2:]:
                ln = el[n] * (1.0 if std == "ANSI" else width)
                out.append(0.0 if n == "Dot" else (-ln if n in ("Gap", "Space") else ln))
            return [sum(abs(v) for v in out)] + out


def close(a, b, tol=1e-6):
    return abs(a - b) <= tol


class DxfExportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import ezdxf

        cls.ezdxf = ezdxf
        cls.tmp = tempfile.mkdtemp()
        doc = App.newDocument("DxfExportTest")
        cls.doc = doc
        part = doc.addObject("Part::Feature", "Plate")
        part.Shape = Part.makeBox(60, 40, 25).cut(Part.makeCylinder(8, 25, V(30, 20, 0)))
        doc.recompute()
        cls.page = page = createPageWithSVGTemplate(doc)

        def view(name, rot, x, y, scale):
            v = doc.addObject("TechDraw::DrawViewPart", name)
            page.addView(v)
            v.Source = [part]
            v.Direction = V(0, 0, 1)
            v.XDirection = V(1, 0, 0)
            v.ScaleType = "Custom"
            v.Scale = scale
            v.Rotation = rot
            v.X = x
            v.Y = y
            v.HardHidden = True
            return v

        cls.v0 = view("V0", 0, 100, 150, 0.5)
        cls.v30 = view("V30", 30, 300, 150, 0.5)
        g = doc.addObject("TechDraw::DrawProjGroup", "G")
        page.addView(g)
        g.Source = [part]
        g.ScaleType = "Custom"
        g.Scale = 0.5
        g.addProjection("Front")
        g.addProjection("Top")
        g.X = 200
        g.Y = 60
        cls.group = g
        doc.recompute()
        for it in g.Views:
            it.HardHidden = True
        doc.recompute()
        cls.cos = {}
        for v in (cls.v0, cls.v30):
            v.makeCosmeticLine(V(-10, 5, 0), V(70, 12, 0))
            t2 = v.makeCosmeticLine(V(5, -5, 0), V(15, 45, 0))
            v.getCosmeticEdge(t2).Format = {"style": 1, "weight": 0.7, "color": (1.0, 0.0, 0.0, 1.0), "visible": True, "lineNumber": 4}
            v.makeCenterLine(["Edge0", "Edge2"], 1)
        doc.recompute()
        sec = doc.addObject("TechDraw::DrawViewSection", "Section")
        page.addView(sec)
        sec.BaseView = cls.v0
        sec.Source = [part]
        sec.SectionNormal = V(0, -1, 0)
        sec.SectionDirection = "Down"
        sec.SectionOrigin = V(30, 20, 12)
        sec.Scale = 1.0
        sec.X = 100
        sec.Y = 60
        det = doc.addObject("TechDraw::DrawViewDetail", "Detail")
        page.addView(det)
        det.BaseView = cls.v0
        det.Source = [part]
        det.AnchorPoint = V(30, 20, 0)
        det.Radius = 8
        det.Scale = 2.0
        det.X = 340
        det.Y = 60
        doc.recompute()
        hatch = doc.addObject("TechDraw::DrawHatch", "Hatch")
        hatch.Source = (sec, ["Face0"])
        hatch.HatchPattern = os.path.join(App.getResourceDir(), "Mod", "TechDraw", "Patterns", "general_steel.svg")
        edges = []
        for i in range(60):
            try:
                e = cls.v0.getEdgeByIndex(i)
            except Exception:
                break
            edges.append((i, type(e.Curve).__name__))
        lines = [i for i, c in edges if c == "Line"]
        circ = [i for i, c in edges if c == "Circle"][0]

        def dim(name, typ, refs, x, y, **props):
            d = doc.addObject("TechDraw::DrawViewDimension", name)
            page.addView(d)
            d.Type = typ
            d.References2D = refs
            d.X = x
            d.Y = y
            for k, val in props.items():
                setattr(d, k, val)
            return d

        e = lambda i: (cls.v0, "Edge%d" % i)  # noqa: E731
        cls.dims = {
            "Distance": dim("DimDist", "Distance", [e(lines[0])], -45, 0),
            "DistanceX": dim("DimX", "DistanceX", [e(lines[1])], 0, -35),
            "DistanceY": dim("DimY", "DistanceY", [e(lines[0])], 45, 0),
            "Radius": dim("DimRad", "Radius", [e(circ)], 20, 15),
            "Diameter": dim("DimDia", "Diameter", [e(circ)], -10, 20),
            "Angle": dim("DimAng", "Angle", [e(lines[0]), e(lines[1])], 35, 30),
            "Angle3Pt": dim("DimAng3", "Angle3Pt", [(cls.v0, "Vertex0"), (cls.v0, "Vertex1"), (cls.v0, "Vertex2")], -35, 30),
            "Equal": dim("DimEq", "DistanceX", [e(lines[1])], 0, -45, EqualTolerance=True, OverTolerance=0.1),
            "Unequal": dim("DimUn", "DistanceX", [e(lines[1])], 0, -55, EqualTolerance=False, OverTolerance=0.2, UnderTolerance=-0.1),
            "Arbitrary": dim("DimArb", "DistanceX", [e(lines[1])], 0, -65, Arbitrary=True, FormatSpec="ARB 25 H7"),
            "Exact": dim("DimExact", "DistanceX", [e(lines[1])], 0, -75, TheoreticalExact=True),
        }
        an = doc.addObject("TechDraw::DrawViewAnnotation", "Anno")
        page.addView(an)
        an.Text = ["MATERIAL: S235 ⌀ 16 ± 0.1", "SCALE 1:2 90° m²"]
        an.TextSize = 5
        an.X = 60
        an.Y = 30
        an.Rotation = 30
        cls.anno = an
        ra = doc.addObject("TechDraw::DrawRichAnno", "Note")
        page.addView(ra)
        ra.AnnoText = (
            "<html><head><style>p{margin:0}</style></head><body><p>NOTE:  <b>deburr</b>\n all edges<br />± 0.1 mm</p>"
            "<p>second &lt;para&gt; &amp; Ø</p></body></html>"
        )
        ra.X = 300
        ra.Y = 30
        cls.rich = ra
        b = doc.addObject("TechDraw::DrawViewBalloon", "Balloon")
        page.addView(b)
        b.SourceView = cls.v0
        b.Text = "7"
        b.X = 190
        b.Y = 230
        doc.recompute()
        cls.report = DX.write(page, os.path.join(cls.tmp, "iso.dxf"), "ISO")
        cls.dxf = ezdxf.readfile(os.path.join(cls.tmp, "iso.dxf"))

    @classmethod
    def tearDownClass(cls):
        App.closeDocument(cls.doc.Name)

    # -- helpers -------------------------------------------------------------------------------------------------------

    def msp(self, layer=None, kind=None):
        q = "*" if kind is None else kind
        out = list(self.dxf.modelspace().query(q))
        return [e for e in out if layer is None or e.dxf.layer == layer]

    def off(self, v):
        x, y = v.X.Value, v.Y.Value
        if v.Name in [i.Name for i in self.group.Views]:
            x += self.group.X.Value
            y += self.group.Y.Value
        return x, y

    def truth(self, view, hidden):
        """Line and circle geometry of a view's own edges, in page mm."""
        ox, oy = self.off(view)
        edges = list(view.getHiddenEdges(True)) if hidden else list(view.getVisibleEdges(True))
        if not hidden:
            tail = len(view.CosmeticEdges) + len(view.CenterLines)
            edges = edges[: len(edges) - tail]
        out = []
        for e in edges:
            c = e.Curve
            if type(c).__name__ == "Line":
                a, b = e.Vertexes[0].Point, e.Vertexes[-1].Point
                out.append(("L", frozenset({(round(a.x + ox, 4), round(a.y + oy, 4)), (round(b.x + ox, 4), round(b.y + oy, 4))})))
            elif type(c).__name__ == "Circle" and e.isClosed():
                out.append(("C", (round(c.Center.x + ox, 4), round(c.Center.y + oy, 4), round(c.Radius, 4))))
        return out

    def present(self, layer):
        out = []
        for e in self.msp(layer):
            if e.dxftype() == "LINE":
                out.append(("L", frozenset({(round(e.dxf.start.x, 4), round(e.dxf.start.y, 4)), (round(e.dxf.end.x, 4), round(e.dxf.end.y, 4))})))
            elif e.dxftype() == "CIRCLE":
                out.append(("C", (round(e.dxf.center.x, 4), round(e.dxf.center.y, 4), round(e.dxf.radius, 4))))
        return out

    # -- ruling 75: entry points ---------------------------------------------------------------------------------------

    def test_report_shape(self):
        self.assertEqual(self.report["standard"], "ISO")
        self.assertIsInstance(self.report["skipped"], list)
        for s in self.report["skipped"]:
            self.assertIn("name", s)
            self.assertIn("reason", s)
            self.assertTrue(s["reason"])

    def test_export_page_follows_the_preference_and_ezdxf_availability(self):
        warnings = []
        out = os.path.join(self.tmp, "ep.dxf")
        prefs = "User parameter:BaseApp/Preferences/Mod/TechDraw/"
        fake = mock.Mock()
        fake.GetBool = lambda key, default: False if key == "LayeredDxf" else default
        with mock.patch.object(DX, "_warn", warnings.append):
            DX.export_page(self.page, out)  # default: layered, one warning naming the objects not written
            self.assertIn(b"AC1027", open(out, "rb").read())
            self.assertEqual(len(warnings), 1)
            with mock.patch.object(DX, "_group", lambda name: fake if name == "General" else DX.App.ParamGet(prefs + name)):
                DX.export_page(self.page, out)
            self.assertIn(b"AC1014", open(out, "rb").read())  # stock writer: R14
            self.assertEqual(len(warnings), 2)
            self.assertIn("LayeredDxf", warnings[1])
            with mock.patch.dict(sys.modules, {"ezdxf": None}):
                DX.export_page(self.page, out)
            self.assertIn(b"AC1014", open(out, "rb").read())
            self.assertEqual(len(warnings), 3)
            self.assertIn("ezdxf", warnings[2])
        self.assertEqual(DX._group("General").GetBool("LayeredDxf", True), DX.layered_enabled())

    def test_stock_writer_is_unchanged(self):
        a, b = os.path.join(self.tmp, "s1.dxf"), os.path.join(self.tmp, "s2.dxf")
        TechDraw.writeDXFPage(self.page, a)
        time.sleep(1.1)
        TechDraw.writeDXFPage(self.page, b)
        self.assertEqual(open(a, "rb").read(), open(b, "rb").read())
        head = open(a, "rb").read()
        self.assertIn(b"AC1014", head)
        self.assertEqual(self.report["path"], os.path.join(self.tmp, "iso.dxf"))

    # -- ruling 76: format ---------------------------------------------------------------------------------------------

    def test_header_and_extents(self):
        h = self.dxf.header
        self.assertEqual(h["$ACADVER"], "AC1027")
        self.assertEqual(h["$INSUNITS"], 4)
        self.assertEqual(h["$MEASUREMENT"], 1)
        self.assertEqual(h["$LTSCALE"], 1.0)
        self.assertEqual(h["$CELTSCALE"], 1.0)
        lo, hi = h["$EXTMIN"], h["$EXTMAX"]
        self.assertLess(abs(lo[0]), 1e6)
        self.assertLess(abs(hi[0]), 1e6)
        xs, ys = [], []
        for e in self.msp(kind="LINE"):
            for p in (e.dxf.start, e.dxf.end):
                xs.append(p.x)
                ys.append(p.y)
        self.assertLessEqual(lo[0], min(xs) + 1e-6)
        self.assertLessEqual(lo[1], min(ys) + 1e-6)
        self.assertGreaterEqual(hi[0], max(xs) - 1e-6)
        self.assertGreaterEqual(hi[1], max(ys) - 1e-6)
        self.assertLessEqual(lo[0], min(xs) - 1.0 + 1e-6)  # the 1 mm margin beyond the drawing (LibreOffice clips at the extents)
        self.assertGreaterEqual(hi[0], max(xs) + 1.0 - 1e-6)
        self.assertLess(hi[0] - lo[0], 1000)  # the page's size, not ezdxf's +-1e20
        self.assertLess(hi[1] - lo[1], 1000)

    def test_file_is_a_function_of_the_page(self):
        import ezdxf

        ezdxf.options.write_fixed_meta_data_for_testing = False
        before = False
        a, b = os.path.join(self.tmp, "d1.dxf"), os.path.join(self.tmp, "d2.dxf")
        DX.write(self.page, a, "ISO")
        time.sleep(1.2)
        DX.write(self.page, b, "ISO")
        self.assertEqual(hashlib.sha256(open(a, "rb").read()).hexdigest(), hashlib.sha256(open(b, "rb").read()).hexdigest())
        self.assertEqual(ezdxf.options.write_fixed_meta_data_for_testing, before)  # no global left changed
        self.assertEqual(open(a, "rb").read(), open(os.path.join(self.tmp, "iso.dxf"), "rb").read())

    def test_utf8_symbols_are_intact(self):
        raw = open(os.path.join(self.tmp, "iso.dxf"), "rb").read()
        text = raw.decode("utf-8")
        for ch in ("⌀", "°", "±", "²"):
            self.assertIn(ch, text)
        self.assertNotIn("âŒ€", text)  # no mojibake of the diameter sign
        dia = [e for e in self.msp(kind="DIMENSION") if e.dxf.dimtype & 7 == 3][0]
        self.assertTrue(dia.dxf.text.startswith("⌀"))

    # -- ruling 77: layers and line types ------------------------------------------------------------------------------

    def test_layers(self):
        names = {l.dxf.name: l for l in self.dxf.layers}
        for n in ("VISIBLE", "HIDDEN", "CENTER", "COSMETIC", "DIMENSIONS", "TEXT"):
            self.assertIn(n, names)
            self.assertEqual(names[n].dxf.color, 7)
        self.assertEqual(names["VISIBLE"].dxf.linetype.upper(), "CONTINUOUS")
        self.assertEqual(names["VISIBLE"].dxf.lineweight, 70)  # thick of the default group FC 0.70mm
        self.assertEqual(names["HIDDEN"].dxf.lineweight, 35)
        self.assertEqual(names["CENTER"].dxf.lineweight, 35)
        for layer in ("VISIBLE", "HIDDEN", "CENTER", "COSMETIC", "DIMENSIONS", "TEXT"):
            self.assertGreater(len(self.msp(layer)), 0, layer)

    def pattern(self, doc, name):
        """[total length, element, ...] of an LTYPE as written (group codes 40 and 49)."""
        tags = doc.linetypes.get(name).pattern_tags.tags
        return [t.value for t in tags if t.code == 40] + [t.value for t in tags if t.code == 49]

    def test_iso_hidden_and_center_line_types_from_the_csv(self):
        layers = {l.dxf.name: l.dxf.linetype for l in self.dxf.layers}
        w = 0.35
        for layer, number in (("HIDDEN", 2), ("CENTER", 5)):  # centre line LineStyleCenter + 1 = 5
            got = self.pattern(self.dxf, layers[layer])
            want = expected_pattern("ISO", number, w)
            self.assertEqual(len(got), len(want), layer)
            for a, b in zip(got, want):
                self.assertTrue(close(a, b), (layer, got, want))

    def test_widths_scale_iso_lengths_but_not_ansi_and_asme(self):
        out = {}
        for std in ("ISO", "ANSI", "ASME"):
            p = os.path.join(self.tmp, "std_%s.dxf" % std)
            DX.write(self.page, p, std)
            d = self.ezdxf.readfile(p)
            layers = {l.dxf.name: l.dxf.linetype for l in d.layers}
            out[std] = d
            for layer, number in (("HIDDEN", DX.HIDDEN_LINE), ("CENTER", 5 if std != "ANSI" else None)):
                if number is None:  # ANSI has no line 5: TechDraw draws the centre line continuous
                    self.assertEqual(layers[layer].upper(), "CONTINUOUS")
                    continue
                got = self.pattern(d, layers[layer])
                want = expected_pattern(std, number, 0.35)
                self.assertEqual(len(got), len(want), (std, layer))
                for a, b in zip(got, want):
                    self.assertTrue(close(a, b), (std, layer, got, want))
        iso = self.pattern(out["ISO"], {l.dxf.name: l.dxf.linetype for l in out["ISO"].layers}["HIDDEN"])
        ansi = self.pattern(out["ANSI"], {l.dxf.name: l.dxf.linetype for l in out["ANSI"].layers}["HIDDEN"])
        asme = self.pattern(out["ASME"], {l.dxf.name: l.dxf.linetype for l in out["ASME"].layers}["HIDDEN"])
        self.assertTrue(close(max(abs(v) for v in iso[1:]), 12 * 0.35))  # dash 12 pen widths of the thin line, not 12 mm
        self.assertTrue(close(max(abs(v) for v in asme[1:]), 12 * 0.35))  # ASME numbers are pen widths too (ruling 85)
        self.assertTrue(close(max(abs(v) for v in ansi[1:]), 3.0))  # ANSI dash 3 mm

    # -- ruling 78: edges ----------------------------------------------------------------------------------------------

    def test_every_edge_once_on_the_right_layer_with_scale_offset_and_rotation(self):
        for view in [self.v0, self.v30] + list(self.group.Views):
            for hidden, layer in ((False, "VISIBLE"), (True, "HIDDEN")):
                present = self.present(layer)
                for t in self.truth(view, hidden):
                    self.assertEqual(present.count(t), 1, (view.Name, layer, t))

    def test_rotated_view_is_not_rotated_twice(self):
        t = self.truth(self.v30, False)
        lines = [g for k, g in t if k == "L"]
        self.assertTrue(lines)
        # the unrotated 60 x 40 corner (-15, -10) rotated 30 degrees about the view centre lies at (-7.99, -16.16) from X, Y
        ox, oy = self.off(self.v30)
        self.assertTrue(any((round(ox - 7.9904, 2), round(oy - 16.1603, 2)) in {(round(a, 2), round(b, 2)) for a, b in g} for g in lines))

    def test_each_geometric_edge_once_duplicates_dropped(self):
        for layer in ("VISIBLE", "HIDDEN"):
            seen = self.present(layer)
            self.assertEqual(len(seen), len(set(seen)), layer)
        d = DX._Dedup()
        self.assertTrue(d.add(("L", (0.0, 0.0), (10.0, 0.0))))
        self.assertFalse(d.add(("L", (10.0, 0.0), (0.0, 1e-7))))  # reversed and within 1e-6
        self.assertTrue(d.add(("L", (10.0, 0.0), (0.0, 1e-4))))
        self.assertTrue(d.add(("C", (0.0, 0.0), 5.0)))
        self.assertFalse(d.add(("C", (0.0, 5e-7), 5.0)))
        self.assertEqual(d.dropped, 2)

    def test_hidden_edges_are_not_on_visible(self):
        visible = self.present("VISIBLE")
        hidden = self.present("HIDDEN")
        found = 0
        for view in [self.v0, self.v30] + list(self.group.Views):
            vis = self.truth(view, False)
            for h in self.truth(view, True):
                if h not in vis:  # a hidden edge that is not also a visible one
                    found += 1
                    self.assertIn(h, hidden)
                    self.assertNotIn(h, visible)
        self.assertGreater(found, 0)

    def test_curve_conversion(self):
        for shape, kinds in (
            (Part.makeCircle(5, V(1, 2, 0), V(0, 0, 1), 10, 100), {"ARC"}),
            (Part.makeCircle(5, V(1, 2, 0), V(0, 0, -1), 10, 100), {"ARC"}),
            (Part.makeCircle(5, V(1, 2, 0)), {"CIRCLE"}),
            (Part.Ellipse(V(0, 0, 0), 6, 3).toShape(), {"ELLIPSE"}),
            (Part.Ellipse(V(0, 0, 0), 6, 3).toShape(0.5, 2.5), {"ELLIPSE"}),
            (Part.BSplineCurve([V(0, 0, 0), V(3, 4, 0), V(6, -2, 0), V(9, 3, 0), V(12, 0, 0)], None, None, False, 3, None, False).toShape(), {"SPLINE"}),
            (Part.makeLine(V(0, 0, 0), V(3, 4, 0)), {"LINE"}),
        ):
            g = DX.edge_to_geom(shape, (10.0, 20.0))
            ez = self.ezdxf.new("R2013")
            e = DX._add_geom(ez.modelspace(), g, {})
            self.assertIn(e.dxftype(), kinds)
            # every sampled point of the FreeCAD edge lies on the written entity (offset 10, 20)
            if e.dxftype() == "ARC":
                self.assertTrue(close(e.dxf.radius, 5.0))
                start, end = e.start_point, e.end_point
                a, b = shape.valueAt(shape.FirstParameter), shape.valueAt(shape.LastParameter)
                pts = {(round(a.x + 10, 4), round(a.y + 20, 4)), (round(b.x + 10, 4), round(b.y + 20, 4))}
                self.assertEqual({(round(start.x, 4), round(start.y, 4)), (round(end.x, 4), round(end.y, 4))}, pts)
            elif e.dxftype() == "ELLIPSE":
                ends = {(round(e.start_point.x, 3), round(e.start_point.y, 3)), (round(e.end_point.x, 3), round(e.end_point.y, 3))}
                a, b = shape.valueAt(shape.FirstParameter), shape.valueAt(shape.LastParameter)
                self.assertEqual(ends, {(round(a.x + 10, 3), round(a.y + 20, 3)), (round(b.x + 10, 3), round(b.y + 20, 3))})
            elif e.dxftype() == "SPLINE":
                pts = list(e.construction_tool().approximate(3000))
                for t in (0.0, 0.25, 0.5, 0.75, 1.0):
                    p = shape.valueAt(shape.FirstParameter + t * (shape.LastParameter - shape.FirstParameter))
                    dmin = min(((q.x - p.x - 10) ** 2 + (q.y - p.y - 20) ** 2) ** 0.5 for q in pts)
                    self.assertLess(dmin, 0.01)

    # -- ruling 79: cosmetic edges and centre lines --------------------------------------------------------------------

    def test_cosmetic_and_center_lines(self):
        cos = self.msp("COSMETIC")
        self.assertEqual(len(cos), 4)  # two cosmetic lines on each of V0 and V30
        by_type = {}
        for e in cos:
            by_type.setdefault((e.dxf.linetype, e.dxf.lineweight, e.dxf.get("true_color", None)), []).append(e)
        # default cosmetic: ISO 1 (continuous), weight 0.5, black -> layer colour
        self.assertIn(("CONTINUOUS", 50, None), {(k[0].upper(), k[1], k[2]) for k in by_type})
        # the red one: ISO line 4 at weight 0.7 gets its own LTYPE, true colour red, lineweight 70
        red = [e for e in cos if e.dxf.get("true_color", None) == 0xFF0000]
        self.assertEqual(len(red), 2)
        for e in red:
            self.assertEqual(e.dxf.lineweight, 70)
            name = e.dxf.linetype
            want = expected_pattern("ISO", 4, 0.7)
            got = self.pattern(self.dxf, name)
            self.assertEqual(len(got), len(want))
            for a, b in zip(got, want):
                self.assertTrue(close(a, b))
            self.assertNotIn("ltscale", e.dxf.all_existing_dxf_attribs())  # never an entity line-type scale
        cen = self.msp("CENTER")
        self.assertEqual(len(cen), 2)
        for e in cen:
            self.assertEqual(e.dxf.lineweight, 50)  # Format.weight of the centre line

    def test_cosmetic_edges_are_placed_with_the_view_transform(self):
        for view in (self.v0, self.v30):
            ox, oy = self.off(view)
            for ce in view.CosmeticEdges:
                sx, sy, ex, ey = ce.Start.x * 0.5, ce.Start.y * 0.5, ce.End.x * 0.5, ce.End.y * 0.5
                r = -0.0 + view.Rotation.Value if hasattr(view.Rotation, "Value") else view.Rotation
                import math

                c, s = math.cos(math.radians(r)), math.sin(math.radians(r))
                a = (round(ox + c * sx - s * sy, 3), round(oy + s * sx + c * sy, 3))
                b = (round(ox + c * ex - s * ey, 3), round(oy + s * ex + c * ey, 3))
                found = [e for e in self.msp("COSMETIC", "LINE") if {(round(e.dxf.start.x, 3), round(e.dxf.start.y, 3)), (round(e.dxf.end.x, 3), round(e.dxf.end.y, 3))} == {a, b}]
                self.assertEqual(len(found), 1, (view.Name, a, b))

    # -- ruling 80: dimensions -----------------------------------------------------------------------------------------

    def dimension_of(self, name):
        d = self.dims[name]
        want = d.getText()
        out = [e for e in self.msp("DIMENSIONS", "DIMENSION") if e.dxf.text.startswith(want) or e.dxf.text.startswith(want.split(" ")[0])]
        return d, out

    def test_seven_types_are_dimension_entities_of_the_matching_type(self):
        want = {"Distance": 1, "DistanceX": 0, "DistanceY": 0, "Radius": 4, "Diameter": 3, "Angle": 2, "Angle3Pt": 5}
        dims = self.msp("DIMENSIONS", "DIMENSION")
        by_text = {}
        for e in dims:
            by_text.setdefault(e.dxf.text, []).append(e)
        for name, t in want.items():
            d = self.dims[name]
            hits = [e for e in by_text.get(d.getText(), []) if e.dxf.dimtype & 7 == t]
            self.assertTrue(hits, (name, d.getText(), sorted(by_text)))
            for e in hits:
                self.assertIsNotNone(e.dxf.get("geometry"))
                self.assertIn(e.dxf.geometry, self.dxf.blocks)
                self.assertGreater(len(self.dxf.blocks.get(e.dxf.geometry)), 0)
        self.assertEqual(len(dims), len(self.dims))

    def test_dimension_definition_points_in_page_mm(self):
        ox, oy = self.off(self.v0)
        d = self.dims["Distance"]
        p = d.getLinearPoints()
        a, b = (round(p[0].x + ox, 2), round(-p[0].y + oy, 2)), (round(p[1].x + ox, 2), round(-p[1].y + oy, 2))
        got = [(round(e.dxf.defpoint2.x, 2), round(e.dxf.defpoint2.y, 2), round(e.dxf.defpoint3.x, 2), round(e.dxf.defpoint3.y, 2)) for e in self.msp("DIMENSIONS", "DIMENSION") if e.dxf.dimtype & 7 == 1]
        self.assertEqual(got, [a + b])
        # radius and diameter: the centre of the arc in page mm
        ap = self.dims["Diameter"].getArcPoints()
        c = (round(ap[0].x + ox, 2), round(-ap[0].y + oy, 2))
        dia = [e for e in self.msp("DIMENSIONS", "DIMENSION") if e.dxf.dimtype & 7 == 3][0]
        mid = ((dia.dxf.defpoint.x + dia.dxf.defpoint4.x) / 2, (dia.dxf.defpoint.y + dia.dxf.defpoint4.y) / 2)
        self.assertEqual((round(mid[0], 2), round(mid[1], 2)), c)
        # angle: apex and both leg ends
        an = self.dims["Angle"].getAnglePoints()
        legs = {(round(q.x + ox, 2), round(-q.y + oy, 2)) for q in an}
        ang = [e for e in self.msp("DIMENSIONS", "DIMENSION") if e.dxf.dimtype & 7 == 2][0]
        got = {(round(ang.dxf.get(k).x, 2), round(ang.dxf.get(k).y, 2)) for k in ("defpoint", "defpoint2", "defpoint3", "defpoint4", "defpoint5")}
        self.assertTrue(legs <= got, (legs, got))
        # the text sits at the dimension's own position on the page
        tx, ty = self.dims["Distance"].X.Value + ox, self.dims["Distance"].Y.Value + oy
        e = [e for e in self.msp("DIMENSIONS", "DIMENSION") if e.dxf.dimtype & 7 == 1][0]
        self.assertLess(abs(e.dxf.text_midpoint.x - tx), 0.01)
        self.assertLess(abs(e.dxf.text_midpoint.y - ty), 0.01)

    def test_one_sided_tolerance_zero_side_has_no_sign(self):
        d = self.dims["Unequal"]
        try:
            for over, under, want in ((0.3, 0.0, "\\S+0.3^ 0;"), (0.0, -0.25, "\\S 0^-0.25;")):
                d.OverTolerance, d.UnderTolerance = over, under
                self.doc.recompute()
                self.assertEqual(DX.dimension_text(d)[0], d.getText() + want)
        finally:
            d.OverTolerance, d.UnderTolerance = 0.2, -0.1
            self.doc.recompute()

    def test_text_is_get_text_and_tolerances_follow_the_gui(self):
        texts = [e.dxf.text for e in self.msp("DIMENSIONS", "DIMENSION")]
        for n in ("Distance", "Radius", "Diameter", "Angle", "Angle3Pt", "Arbitrary", "Equal", "Exact"):
            self.assertIn(self.dims[n].getText(), texts, n)
        self.assertEqual(self.dims["Arbitrary"].getText(), "ARB 25 H7")
        self.assertIn("±", self.dims["Equal"].getText())  # equal tolerance already in getText()
        self.assertEqual(self.dims["Unequal"].getText() + "\\S+0.2^-0.1;", [t for t in texts if "\\S" in t][0])
        self.assertEqual(len([t for t in texts if "\\S" in t]), 1)
        self.assertEqual(DX._tolerance_value("%+.2w", 0.2), "+0.2")
        self.assertEqual(DX._tolerance_value("%+.2w", -0.1), "-0.1")
        self.assertEqual(DX._tolerance_value("%+.3f", 0.25), "+0.250")
        self.assertEqual(DX._tolerance_value("pre %.1r post", 0.26), "pre 0.3 post")

    def test_exact_dimension_is_written_and_its_frame_named(self):
        names = [s["name"] for s in self.report["skipped"]]
        self.assertIn("DimExact", names)
        self.assertTrue(any("DimExact" == s["name"] and "frame" in s["reason"] for s in self.report["skipped"]))

    def test_other_dimension_types_are_named_not_written(self):
        d = self.doc.addObject("TechDraw::DrawViewDimension", "DimArea")
        self.page.addView(d)
        d.Type = "Area"
        d.References2D = [(self.v0, "Face0")]
        self.doc.recompute()
        rep = DX.write(self.page, os.path.join(self.tmp, "area.dxf"), "ISO")
        self.assertIn("DimArea", [s["name"] for s in rep["skipped"]])
        self.page.removeView(d)
        self.doc.removeObject("DimArea")

    # -- ruling 81: text -----------------------------------------------------------------------------------------------

    def mtexts(self):
        return self.msp("TEXT", "MTEXT")

    def test_annotation_all_lines_one_mtext(self):
        mt = [m for m in self.mtexts() if "MATERIAL" in m.text][0]
        self.assertEqual(mt.plain_text().split("\n"), ["MATERIAL: S235 ⌀ 16 ± 0.1", "SCALE 1:2 90° m²"])
        self.assertIn("\\P", mt.text)  # lines joined by the MTEXT paragraph code
        self.assertEqual(mt.dxf.attachment_point, 5)  # middle centre
        self.assertTrue(close(mt.dxf.insert.x, 60.0) and close(mt.dxf.insert.y, 30.0))
        self.assertTrue(close(mt.dxf.char_height, 5.0))
        self.assertTrue(close(mt.get_rotation(), 30.0))
        self.assertFalse(mt.dxf.hasattr("rotation"))  # direction vector (group 11), not group 50
        self.assertIn("\\pxql;", mt.text)  # left-aligned paragraphs

    def test_annotation_second_line_and_escapes(self):
        self.assertEqual(DX.mtext_escape("a{b}\\c"), "a\\{b\\}\\\\c")
        self.assertEqual(DX.annotation_lines(self.anno), list(self.anno.Text))

    def test_rich_annotation_body_rules(self):
        mt = [m for m in self.mtexts() if "NOTE" in m.text][0]
        self.assertEqual(mt.text, "\\pxql;NOTE: deburr all edges\\P± 0.1 mm\\Psecond <para> & Ø")
        self.assertEqual(mt.dxf.attachment_point, 1)  # top left, OriginCentered is false
        self.assertTrue(close(mt.dxf.insert.x, 300.0) and close(mt.dxf.insert.y, 30.0))
        self.assertNotIn("p{margin", mt.text)  # head and style are dropped
        self.assertEqual(DX.rich_text_to_mtext("<p>a</p>"), "a")
        self.assertEqual(DX.rich_text_to_mtext("<body><p> a  \n b </p><p>c<br/>d</p></body>"), "a b\\Pc\\Pd")
        self.assertEqual(DX.rich_text_to_mtext("<p>x&nbsp;y z <b>bold</b> &lt;&amp;&gt;</p>"), "x y z bold <&>")

    def test_rich_annotation_qt_html_makes_no_empty_paragraphs(self):
        qt = (
            '<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.0//EN" "http://www.w3.org/TR/REC-html40/strict.dtd">\n<html><head>'
            '<meta name="qrichtext" content="1" /><meta charset="utf-8" /><style type="text/css">\np, li { white-space: pre-wrap; }\n'
            'hr { height: 1px; border-width: 0; }\n</style></head><body style=" font-family:\'.AppleSystemUIFont\'; font-size:13pt;">\n'
            '<p style="margin:0px;">First paragraph \u2300 16 \u00b1 0.1 \u00b0</p>\n'
            '<p style="margin:0px;">Second paragraph<br />after a break &lt;tag&gt; &amp; more</p>\n</body></html>'
        )
        self.assertEqual(DX.rich_text_to_mtext(qt), "First paragraph \u2300 16 \u00b1 0.1 \u00b0\\PSecond paragraph\\Pafter a break <tag> & more")
        self.assertEqual(DX.rich_text_to_mtext("hand written <b>bold</b> &amp; text"), "hand written bold & text")
        tbl = '<table border="1"><tr><td><span style="font-family:\'Y14.5-FreeCAD\';">&#184;</span></td><td><span>0.05</span></td></tr></table>'
        self.assertEqual(DX.rich_text_to_mtext(tbl), "\u00b80.05")

    def test_pmi_frames_are_named_and_the_text_still_written(self):
        ra = self.doc.addObject("TechDraw::DrawRichAnno", "PmiFrame")
        self.page.addView(ra)
        ra.addProperty("App::PropertyString", "PmiRole", "Pmi", "role")
        ra.PmiRole = "frame"
        ra.AnnoText = "<p>0.05</p>"
        ta = self.doc.addObject("TechDraw::DrawRichAnno", "PmiTable")
        self.page.addView(ta)
        ta.AnnoText = '<table border="1"><tr><td>A</td><td>0.05</td></tr></table>'
        self.doc.recompute()
        try:
            rep = DX.write(self.page, os.path.join(self.tmp, "pmi.dxf"), "ISO")
            for n in ("PmiFrame", "PmiTable"):
                self.assertIn((n, "PMI frame not drawn (its text is written)"), [(s["name"], s["reason"]) for s in rep["skipped"]])
        finally:
            self.page.removeView(ra)
            self.page.removeView(ta)
            self.doc.removeObject("PmiFrame")
            self.doc.removeObject("PmiTable")
            self.doc.recompute()

    def test_rich_annotation_centred_and_parent_offsets(self):
        self.rich.OriginCentered = True
        self.doc.recompute()
        try:
            rep = DX.write(self.page, os.path.join(self.tmp, "ctr.dxf"), "ISO")
            d = self.ezdxf.readfile(os.path.join(self.tmp, "ctr.dxf"))
            mt = [m for m in d.modelspace().query("MTEXT") if "NOTE" in m.text][0]
            self.assertEqual(mt.dxf.attachment_point, 5)
            self.assertEqual(len(d.modelspace().query('MTEXT[layer=="TEXT"]')), 2)
            self.rich.OriginCentered = False
            self.rich.AnnoParent = self.v0
            self.rich.X = 20
            self.rich.Y = 10
            self.doc.recompute()
            DX.write(self.page, os.path.join(self.tmp, "par.dxf"), "ISO")
            d = self.ezdxf.readfile(os.path.join(self.tmp, "par.dxf"))
            mt = [m for m in d.modelspace().query("MTEXT") if "NOTE" in m.text][0]
            self.assertTrue(close(mt.dxf.insert.x, 120.0) and close(mt.dxf.insert.y, 160.0))
        finally:
            self.rich.AnnoParent = None
            self.rich.OriginCentered = False
            self.rich.X = 300
            self.rich.Y = 30
            self.doc.recompute()

    # -- ruling 82: never silent ---------------------------------------------------------------------------------------

    def test_skipped_objects_are_named_in_report_and_one_warning(self):
        names = {s["name"] for s in self.report["skipped"]}
        for n in ("Hatch", "Section", "Detail", "Note", "DimExact"):
            self.assertIn(n, names)
        for n in ("Template", "Balloon"):  # written since slice 7b
            self.assertNotIn(n, names)
        self.assertTrue(any("smooth" in n for n in self.report["notes"]))
        warnings = []
        with mock.patch.object(DX, "_warn", warnings.append):
            DX.write(self.page, os.path.join(self.tmp, "w.dxf"), "ISO")
        self.assertEqual(len(warnings), 1)
        for n in ("Hatch", "Section", "Detail", "Note"):
            self.assertIn(n, warnings[0])

    def test_every_object_is_written_or_named(self):
        written_types = ("TechDraw::DrawViewPart", "TechDraw::DrawViewSection", "TechDraw::DrawViewDetail", "TechDraw::DrawProjGroupItem", "TechDraw::DrawProjGroup")
        names = {s["name"] for s in self.report["skipped"]}
        for o in self.doc.Objects:
            if o.TypeId.startswith("TechDraw::") and o.TypeId not in written_types and o.TypeId not in ("TechDraw::DrawPage",):
                if o.TypeId in ("TechDraw::DrawViewDimension", "TechDraw::DrawViewAnnotation", "TechDraw::DrawRichAnno", "TechDraw::DrawViewBalloon", "TechDraw::DrawLeaderLine", "TechDraw::DrawSVGTemplate"):
                    continue  # written (a dimension frame or annotation frame is named in addition)
                self.assertIn(o.Name, names, o.TypeId)

    def test_empty_page_writes_a_valid_file(self):
        doc = App.newDocument("DxfEmpty")
        try:
            page = createPageWithSVGTemplate(doc)
            rep = DX.write(page, os.path.join(self.tmp, "empty.dxf"), "ISO")
            d = self.ezdxf.readfile(os.path.join(self.tmp, "empty.dxf"))
            self.assertEqual({e.dxf.layer for e in d.modelspace()} - {"FRAME", "TITLE"}, set())  # only the template is on it
            self.assertEqual(len(d.audit().errors), 0)
            self.assertLess(abs(d.header["$EXTMAX"][0]), 1e6)
            self.assertEqual(rep["skipped"], [])
        finally:
            App.closeDocument(doc.Name)

    # -- readers -------------------------------------------------------------------------------------------------------

    def test_audit_is_clean(self):
        a = self.dxf.audit()
        self.assertEqual(len(a.errors), 0)
        self.assertEqual(len(a.fixes), 0)

    def test_standard_argument_validated(self):
        with self.assertRaises(ValueError):
            DX.write(self.page, os.path.join(self.tmp, "bad.dxf"), "DIN")
        with self.assertRaises(ValueError):  # not a string either (run 095 verifier: was AttributeError)
            DX.write(self.page, os.path.join(self.tmp, "bad.dxf"), 5)

    def test_dimension_block_mtext_has_no_group_50(self):
        # libredwg's dxf2dwg rejects group 50 on MTEXT; rotation goes in the text direction (run 095 verifier)
        for e in self.msp("DIMENSIONS", "DIMENSION"):
            for x in self.dxf.blocks.get(e.dxf.geometry):
                if x.dxftype() == "MTEXT":
                    self.assertFalse(x.dxf.hasattr("rotation"), e.dxf.text)
        for x in self.msp(kind="MTEXT"):
            self.assertFalse(x.dxf.hasattr("rotation"))
        for e in self.msp("DIMENSIONS", "DIMENSION"):
            if e.dxf.dimtype & 7 == 5:  # 3-point angular: no group 16 (2-line angular only)
                self.assertFalse(e.dxf.hasattr("defpoint5"))

    def test_view_without_shape_is_named(self):
        doc = App.newDocument("DxfNoShape")
        try:
            page = createPageWithSVGTemplate(doc)
            v = doc.addObject("TechDraw::DrawViewPart", "Empty")
            page.addView(v)
            doc.recompute()
            rep = DX.write(page, os.path.join(self.tmp, "noshape.dxf"), "ISO")
            self.assertIn("Empty", [s["name"] for s in rep["skipped"]])
        finally:
            App.closeDocument(doc.Name)

    def test_page_without_template_writes(self):
        doc = App.newDocument("DxfNoTemplate")
        try:
            page = doc.addObject("TechDraw::DrawPage", "Page")
            doc.recompute()
            path = os.path.join(self.tmp, "notemplate.dxf")
            DX.write(page, path, "ISO")
            d = self.ezdxf.readfile(path)
            self.assertEqual(len(d.audit().errors), 0)
        finally:
            App.closeDocument(doc.Name)

    def test_default_standard_follows_the_preference(self):
        fake = mock.Mock()
        prefs = "User parameter:BaseApp/Preferences/Mod/TechDraw/"
        for index, want in ((0, "ANSI"), (1, "ASME"), (2, "ISO"), (None, "ASME"), (-1, "ASME"), (3, "ASME"), (99, "ASME")):
            fake.GetInt = lambda key, default, index=index: (default if index is None else index) if key == "LineStandard" else default
            with mock.patch.object(DX, "_group", lambda name: fake if name == "Standards" else DX.App.ParamGet(prefs + name)):
                rep = DX.write(self.page, os.path.join(self.tmp, "std.dxf"))
            self.assertEqual(rep["standard"], want, index)
            d = self.ezdxf.readfile(os.path.join(self.tmp, "std.dxf"))
            hidden = {l.dxf.name: l.dxf.linetype for l in d.layers}["HIDDEN"]
            self.assertTrue(close(self.pattern(d, hidden)[0], expected_pattern(want, 2, 0.35)[0]), index)

    def test_standard_index_follows_the_sorted_line_def_files(self):
        stems = sorted(f[: -len(".LineDef.csv")] for f in os.listdir(LG) if f.endswith(".LineDef.csv"))
        self.assertEqual(DX.standard_files(), stems)
        self.assertEqual([DX.standard_body(s) for s in stems], ["ANSI", "ASME", "ISO"])

    # -- ruling 92: bad targets ----------------------------------------------------------------------------------------

    def test_bad_targets_raise_oserror_naming_the_target_and_leave_no_tmp(self):
        import stat

        folder = os.path.join(self.tmp, "ro_folder")
        os.makedirs(folder, exist_ok=True)
        target = os.path.join(self.tmp, "ro_target.dxf")
        DX.write(self.page, target, "ISO")
        before = open(target, "rb").read()
        os.chmod(target, stat.S_IRUSR)
        os.chmod(folder, stat.S_IRUSR | stat.S_IXUSR)
        try:
            cases = (
                (os.path.join(folder, "a.dxf"), PermissionError),
                (os.path.join(self.tmp, "no_such_folder", "a.dxf"), FileNotFoundError),
                (target, PermissionError),
                (self.tmp, OSError),
            )
            for path, kind in cases:
                with self.assertRaises(kind) as cm:
                    DX.write(self.page, path, "ISO")
                self.assertEqual(cm.exception.filename, path)
                self.assertNotIn(".tmp", str(cm.exception))
                self.assertFalse(os.path.exists(path + ".tmp"), path)
            self.assertEqual(open(target, "rb").read(), before)  # the read-only file is unchanged
        finally:
            os.chmod(target, stat.S_IRUSR | stat.S_IWUSR)
            os.chmod(folder, stat.S_IRWXU)

    def test_failed_save_leaves_no_tmp_and_names_the_target(self):
        path = os.path.join(self.tmp, "fail.dxf")

        def boom(self_, name, *a, **k):
            open(name, "w").write("partial")
            raise OSError(28, "No space left on device", name)

        with mock.patch.object(self.ezdxf.document.Drawing, "saveas", boom):
            with self.assertRaises(OSError) as cm:
                DX.write(self.page, path, "ISO")
        self.assertEqual(cm.exception.filename, path)
        self.assertFalse(os.path.exists(path + ".tmp"))
        self.assertFalse(os.path.exists(path))

    def test_export_page_shows_one_error_line_and_returns_false(self):
        errors = []
        with mock.patch.object(DX.App.Console, "PrintError", errors.append):
            ok = DX.export_page(self.page, os.path.join(self.tmp, "no_such_folder", "a.dxf"))
        self.assertIs(ok, False)
        self.assertEqual(len(errors), 1)
        self.assertIn("no_such_folder", errors[0])
        self.assertNotIn(".tmp", errors[0])
        self.assertNotIn("Traceback", errors[0])

    # -- ruling 93: %% codes (fallback: named, written as typed) -----------------------------------------------------

    def test_percent_codes_are_named_and_written_as_typed(self):
        doc = App.newDocument("DxfPct")
        try:
            page = createPageWithSVGTemplate(doc)
            an = doc.addObject("TechDraw::DrawViewAnnotation", "Pct")
            page.addView(an)
            an.Text = ["Dia %%c16 %%d %%p", "plain 50%"]
            an.X, an.Y = 50, 50
            doc.recompute()
            path = os.path.join(self.tmp, "pct.dxf")
            rep = DX.write(page, path, "ISO")
            self.assertEqual(rep["percent_codes"], [{"name": "Pct", "label": an.Label, "codes": ["%%c", "%%d", "%%p"]}])
            # neither ezdxf's plain_text (which shows ⌀ ° ±) nor FreeCAD's importer reads `\\U+0025` back as a percent sign
            # (run 096 probe), so ruling 93's fallback applies: the file keeps the text as typed
            texts = [e.text for e in self.ezdxf.readfile(path).modelspace() if e.dxftype() == "MTEXT"]
            self.assertEqual(texts, ["\\pxql;Dia %%c16 %%d %%p\\Pplain 50%"])
        finally:
            App.closeDocument(doc.Name)
        self.assertEqual(DX.percent_codes("a%%c %%1 100%% done"), ["%%c", "%%1"])

    def test_center_line_follows_line_style_center(self):
        fake = mock.Mock()
        fake.GetInt = lambda key, default: 2 if key == "LineStyleCenter" else default
        prefs = "User parameter:BaseApp/Preferences/Mod/TechDraw/"
        with mock.patch.object(DX, "_group", lambda name: fake if name == "Decorations" else DX.App.ParamGet(prefs + name)):
            DX.write(self.page, os.path.join(self.tmp, "cl.dxf"), "ISO")
        d = self.ezdxf.readfile(os.path.join(self.tmp, "cl.dxf"))
        center = {l.dxf.name: l.dxf.linetype for l in d.layers}["CENTER"]
        got = self.pattern(d, center)
        want = expected_pattern("ISO", 3, 0.35)
        self.assertEqual(len(got), len(want))
        self.assertTrue(all(close(a, b) for a, b in zip(got, want)))


TEMPLATE_SVG = """<svg xmlns="http://www.w3.org/2000/svg" xmlns:freecad="http://www.freecad.org/wiki/index.php?title=Svg_Namespace" width="200mm" height="100mm" viewBox="0 0 400 200">
 <g transform="translate(20,10) scale(2)" style="font-size:4px;font-family:osifont;text-anchor:start">
  <rect x="5" y="5" width="30" height="10" style="fill:none;stroke:#000"/>
  <path d="m 5,50 h 10 v 10 l 5,5 z" style="fill:none;stroke:#000"/>
  <path d="M 50 50 C 50 70, 70 70, 70 50" style="fill:none;stroke:#000"/>
  <circle cx="100" cy="30" r="5" style="fill:none;stroke:#000"/>
  <text freecad:editable="title"><tspan x="10" y="90">Default</tspan></text>
  <text style="text-anchor:middle"><tspan x="50" y="90">Mid</tspan></text>
  <text transform="scale(0.5 1)"><tspan x="100" y="40">Narrow</tspan></text>
 </g>
</svg>
"""


def seg_distance(p, a, b):
    vx, vy = b[0] - a[0], b[1] - a[1]
    n = vx * vx + vy * vy
    t = 0 if n == 0 else max(0, min(1, ((p[0] - a[0]) * vx + (p[1] - a[1]) * vy) / n))
    return math.hypot(p[0] - a[0] - t * vx, p[1] - a[1] - t * vy)


def dist_to_poly(p, pts):
    return min(seg_distance(p, a, b) for a, b in zip(pts, pts[1:]))


class DxfFrameTest(unittest.TestCase):
    """Slice 7b: template frame and title block, balloons, leaders (rulings 87 to 91)."""

    @classmethod
    def setUpClass(cls):
        import ezdxf

        cls.ezdxf = ezdxf
        cls.tmp = tempfile.mkdtemp()
        cls.svg = os.path.join(cls.tmp, "tpl.svg")
        with open(cls.svg, "w", encoding="utf-8") as f:
            f.write(TEMPLATE_SVG)

    def test_template_flattening_applies_transforms_viewbox_and_relative_commands(self):
        import DxfTemplate as DT

        fl = DT.flatten_template(self.svg)
        self.assertEqual((fl.width, fl.height), (200.0, 100.0))
        polys = [s for s in fl.shapes if s[0] == "poly"]
        rect = [p for p in polys if len(p[1]) == 4 and p[2]][0][1]
        for want in ((15, 90), (45, 90), (45, 80), (15, 80)):  # viewBox 0.5 x translate(20,10) x scale(2), page y up
            self.assertTrue(any(math.hypot(p[0] - want[0], p[1] - want[1]) < 1e-9 for p in rect), want)
        rel = [p for p in polys if len(p[1]) == 4 and p[2] and p is not [q for q in polys if q[1] is rect][0]][0][1]
        for got, want in zip(rel, ((15, 45), (25, 45), (25, 35), (30, 30))):  # relative m, h, v, l, z
            self.assertAlmostEqual(got[0], want[0], 9)
            self.assertAlmostEqual(got[1], want[1], 9)
        curve = [p for p in polys if not p[2]][0][1]
        self.assertGreater(len(curve), 8)
        self.assertEqual((round(curve[0][0], 9), round(curve[0][1], 9)), (60, 45))
        self.assertEqual((round(curve[-1][0], 9), round(curve[-1][1], 9)), (80, 45))
        self.assertLess(dist_to_poly((70, 30), curve), 0.002)  # the curve's midpoint (t = 0.5) is (60, 65) in user units
        circ = [s for s in fl.shapes if s[0] == "circle"][0]
        self.assertAlmostEqual(circ[2], 5.0, 9)
        self.assertAlmostEqual(circ[1][0], 110.0, 9)
        self.assertAlmostEqual(circ[1][1], 65.0, 9)

    def test_template_text_anchor_height_scale_and_editable_fields(self):
        import DxfTemplate as DT

        fl = DT.flatten_template(self.svg, {"title": "EDITED"})
        by = {t["text"]: t for t in fl.texts}
        self.assertEqual(sorted(by), ["EDITED", "Mid", "Narrow"])  # the editable field takes its EditableTexts string
        self.assertAlmostEqual(by["EDITED"]["x"], 20.0, 9)
        self.assertAlmostEqual(by["EDITED"]["y"], 5.0, 9)
        self.assertAlmostEqual(by["EDITED"]["height"], 4.0, 9)
        self.assertEqual(by["Mid"]["anchor"], "middle")
        self.assertAlmostEqual(by["Mid"]["x"], 60.0, 9)
        self.assertAlmostEqual(by["Narrow"]["width_factor"], 0.5, 9)  # non-uniform scale: height by the y scale, width factor the ratio
        self.assertAlmostEqual(by["Narrow"]["height"], 4.0, 9)
        self.assertEqual(DT.flatten_template(self.svg).texts[0]["text"], "Default")

    def test_filled_and_invisible_shapes(self):
        import DxfTemplate as DT

        p = os.path.join(self.tmp, "fill.svg")
        with open(p, "w") as f:
            f.write('<svg xmlns="http://www.w3.org/2000/svg" width="10mm" height="10mm"><rect x="1" y="1" width="2" height="2" style="fill:#000;stroke:none"/>'
                    '<rect x="4" y="4" width="2" height="2" style="fill:none;stroke:none"/><text x="1" y="9">   </text></svg>')
        fl = DT.flatten_template(p)
        self.assertEqual((len(fl.shapes), fl.filled, len(fl.texts)), (1, 1, 0))  # fill-only shape as its outline; blank text dropped

    def test_path_data_error_renders_up_to_the_last_correct_segment(self):
        """SVG 1.1 F.2: a path with an error is drawn up to the last correct segment (the Catalan A0 and A1 templates' "m 1179,670..5 h 5")."""
        import DxfTemplate as DT
        self.assertEqual(DT.path_polylines("m 1179,670..5 h 5"), [])
        self.assertEqual(DT.path_polylines("M 0,0 L 10,0 L 10,"), [([(0.0, 0.0), (10.0, 0.0)], False)])
        self.assertEqual(DT.path_polylines("M 0,0 L 10,0 L 10,5"), [([(0.0, 0.0), (10.0, 0.0), (10.0, 5.0)], False)])

    def test_zero_length_template_strokes_are_not_written(self):
        import DxfTemplate as DT

        p = os.path.join(self.tmp, "zero.svg")
        with open(p, "w") as f:
            f.write('<svg xmlns="http://www.w3.org/2000/svg" width="50mm" height="50mm"><path d="m 5,5 h 0"/><path d="m 5,5 v 0 m 10,10 h 5"/>'
                    '<polyline points="1,1 1,1 4,4"/><line x1="2" y1="2" x2="2" y2="2"/></svg>')
        polys = [s for s in DT.flatten_template(p).shapes if s[0] == "poly"]
        self.assertEqual(sorted(len(s[1]) for s in polys), [2, 2])  # the h 5 piece and the polyline with its repeated point removed

    def test_editable_value_fills_only_the_first_child_element(self):
        import DxfTemplate as DT

        p = os.path.join(self.tmp, "two.svg")
        with open(p, "w") as f:
            f.write('<svg xmlns="http://www.w3.org/2000/svg" xmlns:freecad="http://www.freecadweb.org/wiki/index.php?title=Svg_Namespace" width="100mm" height="50mm">'
                    '<text x="1" y="10" freecad:editable="Weight"><tspan x="1" y="10">Weight</tspan> <tspan x="1" y="14"/></text></svg>')
        fl = DT.flatten_template(p, {"Weight": "12 kg"})
        self.assertEqual([t["text"] for t in fl.texts], ["12 kg"])  # XMLQuery.cpp processElements: firstChildElement() only

    def make_template_page(self, name):
        doc = App.newDocument(name)
        page = doc.addObject("TechDraw::DrawPage", "Page")
        tpl = doc.addObject("TechDraw::DrawSVGTemplate", "Template")
        tpl.Template = self.svg
        page.Template = tpl
        doc.recompute()
        return doc, page, tpl

    def test_frame_and_title_in_the_dxf(self):
        doc, page, tpl = self.make_template_page("DxfTplPage")
        try:
            tpl.setEditFieldContent("title", "EDITED 16")
            path = os.path.join(self.tmp, "tpl.dxf")
            rep = DX.write(page, path, "ISO")
            d = self.ezdxf.readfile(path)
            self.assertEqual(len(d.audit().errors), 0)
            frame = [e for e in d.modelspace() if e.dxf.layer == "FRAME"]
            self.assertEqual(sorted(e.dxftype() for e in frame), ["CIRCLE", "LWPOLYLINE", "LWPOLYLINE", "LWPOLYLINE"])
            texts = {e.dxf.text: e for e in d.modelspace() if e.dxf.layer == "TITLE"}
            self.assertEqual(sorted(texts), ["EDITED 16", "Mid", "Narrow"])
            self.assertAlmostEqual(texts["EDITED 16"].dxf.insert.x, 20.0, 6)
            self.assertAlmostEqual(texts["EDITED 16"].dxf.insert.y, 5.0, 6)
            self.assertEqual(texts["Mid"].dxf.halign, 1)
            self.assertAlmostEqual(texts["Mid"].dxf.align_point.x, 60.0, 6)
            self.assertAlmostEqual(texts["Narrow"].dxf.width, 0.5, 6)
            self.assertEqual(rep["template"], {"file": "tpl.svg", "shapes": 4, "texts": 3})
            self.assertEqual(rep["skipped"], [])
            self.assertIn("FRAME", rep["layers"])
        finally:
            App.closeDocument(doc.Name)

    def test_unparseable_template_is_named_and_the_page_still_written(self):
        doc, page, tpl = self.make_template_page("DxfTplBad")
        try:
            bad = os.path.join(self.tmp, "bad.svg")
            with open(bad, "w") as f:
                f.write("<svg><g></svg>")
            tpl.Template = bad
            rep = DX.write(page, os.path.join(self.tmp, "bad.dxf"), "ISO")
            self.assertEqual([s["name"] for s in rep["skipped"]], ["Template"])
            self.assertIn("ParseError", rep["skipped"][0]["reason"])
            self.assertTrue(os.path.isfile(os.path.join(self.tmp, "bad.dxf")))
        finally:
            App.closeDocument(doc.Name)

    def test_default_template_writes_nothing_and_says_so(self):
        doc = App.newDocument("DxfTplDefault")
        try:
            page = doc.addObject("TechDraw::DrawPage", "Page")
            tpl = doc.addObject("TechDraw::DrawSVGTemplate", "Template")
            tpl.Template = os.path.join(App.getResourceDir(), "Mod", "TechDraw", "Templates", "Blank", "A4", "landscape", "A4_blank_landscape.svg")
            page.Template = tpl
            doc.recompute()
            rep = DX.write(page, os.path.join(self.tmp, "def.dxf"), "ISO")
            self.assertEqual(rep["template"]["shapes"] + rep["template"]["texts"], 0)
            self.assertTrue(any("is empty" in n for n in rep["notes"]))
            self.assertEqual(rep["skipped"], [])
        finally:
            App.closeDocument(doc.Name)

    # -- balloons and leaders ------------------------------------------------------------------------------------------

    def make_view_doc(self, name):
        doc = App.newDocument(name)
        part = doc.addObject("Part::Feature", "Box")
        part.Shape = Part.makeBox(30, 20, 10)
        page = createPageWithSVGTemplate(doc)
        v = doc.addObject("TechDraw::DrawViewPart", "View")
        page.addView(v)
        v.Source = [part]
        v.Direction = V(0, 0, 1)
        v.ScaleType = "Custom"
        v.Scale = 2.0
        v.X, v.Y = 100.0, 100.0
        doc.recompute()
        return doc, page, v

    def test_balloon_geometry_follows_the_view_scale_and_the_font_metrics(self):
        import DxfAnnotations as DA

        doc, page, v = self.make_view_doc("DxfBalloon")
        try:
            b = doc.addObject("TechDraw::DrawViewBalloon", "Bal")
            page.addView(b)
            b.SourceView = v
            b.BubbleShape = "Circular"
            b.Text = "12"
            b.X, b.Y, b.OriginX, b.OriginY = 10.0, -5.0, 3.0, 4.0
            b.KinkLength = 5.0
            b.EndType = "Open arrow"
            doc.recompute()
            path = os.path.join(self.tmp, "bal.dxf")
            rep = DX.write(page, path, "ISO")
            d = self.ezdxf.readfile(path)
            ents = [e for e in d.modelspace() if e.dxf.layer == "BALLOONS"]
            circle = [e for e in ents if e.dxftype() == "CIRCLE"][0]
            self.assertAlmostEqual(circle.dxf.center.x, 120.0, 6)  # view position + (X, Y) times the view scale
            self.assertAlmostEqual(circle.dxf.center.y, 90.0, 6)
            W, H, approx = DA.text_box("12", "osifont", DA.default_format(0.35)["Fontsize"])
            self.assertFalse(approx)
            self.assertAlmostEqual(circle.dxf.radius, math.hypot(H / 2, W / 2) * 0.1, 6)
            line = [e for e in ents if e.dxftype() == "LWPOLYLINE"][0]
            pts = [tuple(p[:2]) for p in line.get_points()]
            self.assertAlmostEqual(pts[-1][0], 106.0, 6)  # arrow tip: view position + (OriginX, OriginY) times the scale
            self.assertAlmostEqual(pts[-1][1], 108.0, 6)
            self.assertEqual(len(pts), 3)  # bubble side, kink, tip
            self.assertAlmostEqual(abs(pts[1][0] - pts[0][0]), 5.0, 6)
            mt = [e for e in ents if e.dxftype() == "MTEXT"][0]
            self.assertEqual((mt.text, mt.dxf.attachment_point), ("12", 5))
            self.assertEqual(rep["approximate"], [])
            self.assertEqual(rep["skipped"], [])
            self.assertEqual(open(path, "rb").read(), open(self.rewrite(page, "bal2.dxf"), "rb").read())  # deterministic
        finally:
            App.closeDocument(doc.Name)

    def rewrite(self, page, name):
        path = os.path.join(self.tmp, name)
        DX.write(page, path, "ISO")
        return path

    def test_font_not_bundled_is_approximate(self):
        import DxfAnnotations as DA

        self.assertFalse(DA.text_box("1", "osifont", 5.0)[2])
        self.assertTrue(DA.text_box("1", "Arial", 5.0)[2])
        w1, h1, _ = DA.text_box("1", "osifont", 5.0)
        w2, h2, _ = DA.text_box("1", "osifont", 10.0)
        self.assertGreater(w2, w1)
        self.assertGreater(h2, h1)

    def test_balloon_without_a_source_view_and_leader_without_a_parent_are_named(self):
        doc, page, v = self.make_view_doc("DxfOrphans")
        try:
            b = doc.addObject("TechDraw::DrawViewBalloon", "Orphan")
            page.addView(b)
            l = doc.addObject("TechDraw::DrawLeaderLine", "Lone")
            page.addView(l)
            l.WayPoints = [V(0, 0, 0), V(10, 5, 0)]
            doc.recompute()
            rep = DX.write(page, os.path.join(self.tmp, "orph.dxf"), "ISO")
            self.assertEqual(sorted(s["name"] for s in rep["skipped"]), ["Lone", "Orphan"])
        finally:
            App.closeDocument(doc.Name)

    def make_leader(self, doc, page, v, **kw):
        l = doc.addObject("TechDraw::DrawLeaderLine", "Leader%d" % len(doc.Objects))
        page.addView(l)
        l.LeaderParent = v
        l.WayPoints = [V(0, 0, 0), V(10, 5, 0)]
        l.X, l.Y = 0.0, 0.0
        l.StartSymbol = "None"
        l.EndSymbol = "None"
        for k, val in kw.items():
            setattr(l, k, val)
        doc.recompute()
        return l

    def leader_points(self, page, name):
        path = os.path.join(self.tmp, name + ".dxf")
        rep = DX.write(page, path, "ISO")
        d = self.ezdxf.readfile(path)
        lines = [e for e in d.modelspace() if e.dxf.layer == "LEADERS"]
        return rep, d, lines

    def test_leader_waypoints_y_down_scale_and_auto_horizontal(self):
        doc, page, v = self.make_view_doc("DxfLeader")
        try:
            self.make_leader(doc, page, v, AutoHorizontal=False, Scalable=True)
            rep, d, lines = self.leader_points(page, "l1")
            pts = [tuple(p[:2]) for p in lines[0].get_points()] if lines[0].dxftype() == "LWPOLYLINE" else [tuple(lines[0].dxf.start)[:2], tuple(lines[0].dxf.end)[:2]]
            self.assertEqual([(round(x, 6), round(y, 6)) for x, y in pts], [(100.0, 100.0), (120.0, 90.0)])  # +Y of a waypoint is down; Scalable: times 2
            self.assertEqual(rep["skipped"], [])
            doc2, page2, v2 = self.make_view_doc("DxfLeader2")
            try:
                self.make_leader(doc2, page2, v2, AutoHorizontal=True, Scalable=False)
                _r, _d, ls = self.leader_points(page2, "l2")
                pts = [tuple(ls[0].dxf.start)[:2], tuple(ls[0].dxf.end)[:2]] if ls[0].dxftype() == "LINE" else [tuple(p[:2]) for p in ls[0].get_points()]
                self.assertAlmostEqual(pts[1][1], pts[0][1], 6)  # the last segment is horizontal, with the same length
                self.assertAlmostEqual(pts[1][0] - pts[0][0], math.hypot(10, 5), 6)
            finally:
                App.closeDocument(doc2.Name)
        finally:
            App.closeDocument(doc.Name)

    def test_leader_start_symbol_trims_the_line_and_writes_a_solid_arrow(self):
        doc, page, v = self.make_view_doc("DxfLeaderArrow")
        try:
            self.make_leader(doc, page, v, AutoHorizontal=False, Scalable=True, StartSymbol="Filled arrow")
            rep, d, ents = self.leader_points(page, "l3")
            line = [e for e in ents if e.dxftype() in ("LWPOLYLINE", "LINE")][0]
            first = tuple(line.dxf.start)[:2] if line.dxftype() == "LINE" else tuple(line.get_points()[0][:2])
            self.assertAlmostEqual(math.hypot(first[0] - 100.0, first[1] - 100.0), 0.175, 4)  # 0.5 x 3.5 scene units
            solid = [e for e in ents if e.dxftype() == "SOLID"]
            self.assertEqual(len(solid), 1)
            tip = tuple(solid[0].dxf.vtx0)[:2]
            self.assertAlmostEqual(tip[0], 100.0, 6)
            self.assertAlmostEqual(tip[1], 100.0, 6)
        finally:
            App.closeDocument(doc.Name)
