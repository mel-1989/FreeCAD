# SPDX-License-Identifier: LGPL-2.1-or-later
"""Tests for configurations and CSV design tables (cad-fork G15 slice 7a). Truth is the closed form: the plate
len x wid x thk, less the hole (a cylinder and the Pappus ring of the rim fillet), plus the boss sqr x sqr x hgt.
A second leg is a twin: the same body built fresh with plain values by the same builder."""

import math
import os
import shutil
import tempfile
import time
import unittest

import FreeCAD
import Part
import Sketcher

import PartDesignConfigurations as PC

V = FreeCAD.Vector
LIMIT = 30.0
KEYS = ("len", "wid", "thk", "dia", "fil", "sqr", "hgt")
HEADER = KEYS + ("SuppressHole", "SuppressBoss")
ROWS = {
    "S": (40, 30, 10, 10, 1, 10, 5, 0, 0),
    "M": (60, 40, 12, 14, 2, 15, 6, 0, 0),
    "B": (80, 50, 15, 20, 3, 20, 8, 0, 1),
    "N": (50, 35, 10, 10, 1, 10, 5, 1, 0),
}
VOLUME = {"S": 11707.558735514, "M": 28262.579308260, "B": 55158.124530021, "N": 18000.000000000}


def ring(R, r):
    xb = r * (10 - 3 * math.pi) / (3 * (4 - math.pi))
    return 2 * math.pi * (R + xb) * r * r * (1 - math.pi / 4)


def closed(row):
    ln, wd, th, dia, fil, sq, hg, sh, sb = row
    v = ln * wd * th
    if not sh:
        v -= math.pi * (dia / 2) ** 2 * th + ring(dia / 2, fil)
    if not sb:
        v += sq * sq * hg
    return v


def make_sheet(doc, rows=ROWS, lengths=False, name="Table"):
    sh = doc.addObject("Spreadsheet::Sheet", name)
    for j, h in enumerate(HEADER):
        sh.set(chr(66 + j) + "1", h)
    for i, (n, row) in enumerate(rows.items(), 2):
        sh.set("A%d" % i, n)
        for j, v in enumerate(row):
            sh.set(chr(66 + j) + str(i), "%s mm" % v if lengths and j in (0, 1, 2, 3, 4, 5, 6) else str(v))
    doc.recompute()
    return sh


def rect(body, name, w, h, plane="XY_Plane"):
    sk = body.newObject("Sketcher::SketchObject", name)
    roles = [o.Role for o in body.Origin.OriginFeatures]
    sk.AttachmentSupport = [(body.Origin.OriginFeatures[roles.index(plane)], "")]
    sk.MapMode = "FlatFace"
    pts = [V(0, 0, 0), V(w, 0, 0), V(w, h, 0), V(0, h, 0)]
    for i in range(4):
        sk.addGeometry(Part.LineSegment(pts[i], pts[(i + 1) % 4]))
    for i in range(4):
        sk.addConstraint(Sketcher.Constraint("Coincident", i, 2, (i + 1) % 4, 1))
    sk.addConstraint(Sketcher.Constraint("Horizontal", 0))
    sk.addConstraint(Sketcher.Constraint("Horizontal", 2))
    sk.addConstraint(Sketcher.Constraint("Vertical", 1))
    sk.addConstraint(Sketcher.Constraint("Vertical", 3))
    sk.addConstraint(Sketcher.Constraint("Coincident", 0, 1, -1, 1))
    sk.renameConstraint(sk.addConstraint(Sketcher.Constraint("DistanceX", 0, 1, 0, 2, w)), "c_w")
    sk.renameConstraint(sk.addConstraint(Sketcher.Constraint("DistanceY", 1, 1, 1, 2, h)), "c_h")
    return sk


def build(doc, name, row, cfg=None, skip=(), prefix=""):
    """The model body. ``cfg`` is the manager (bound) or None (plain values, the twin). ``skip`` lists bindings left out."""
    ln, wd, th, dia, fil, sq, hg = row[:7]
    body = doc.addObject("PartDesign::Body", name)
    name = prefix
    sk1 = rect(body, name + "Sk1", ln, wd)
    pad1 = body.newObject("PartDesign::Pad", name + "Pad1")
    pad1.Profile = sk1
    pad1.Length = th
    doc.recompute()
    top = None
    for i, f in enumerate(pad1.Shape.Faces, 1):
        if type(f.Surface).__name__ == "Plane" and abs(f.CenterOfMass.z - th) < 1e-6 and f.normalAt(0, 0).z > 0.9:
            top = "Face%d" % i
    sk2 = body.newObject("Sketcher::SketchObject", name + "Sk2")
    sk2.AttachmentSupport = [(pad1, [top])]
    sk2.MapMode = "FlatFace"
    sk2.addGeometry(Part.Circle(V(ln / 2, wd / 2, 0), V(0, 0, 1), dia / 2))
    sk2.renameConstraint(sk2.addConstraint(Sketcher.Constraint("Diameter", 0, dia)), "c_dia")
    sk2.renameConstraint(sk2.addConstraint(Sketcher.Constraint("DistanceX", -1, 1, 0, 3, ln / 2)), "c_cx")
    sk2.renameConstraint(sk2.addConstraint(Sketcher.Constraint("DistanceY", -1, 1, 0, 3, wd / 2)), "c_cy")
    pocket = body.newObject("PartDesign::Pocket", name + "Pocket")
    pocket.Profile = sk2
    pocket.Type = 1
    doc.recompute()
    edge = None
    for i, e in enumerate(pocket.Shape.Edges, 1):
        c = e.Curve
        if type(c).__name__ == "Circle" and abs(c.Radius - dia / 2) < 1e-6 and abs(e.CenterOfMass.z - th) < 1e-6:
            edge = "Edge%d" % i
    fillet = body.newObject("PartDesign::Fillet", name + "Fillet")
    fillet.Base = (pocket, [edge])
    fillet.Radius = fil
    doc.recompute()
    sk3 = rect(body, name + "Sk3", sq, sq)
    sk3.AttachmentOffset = FreeCAD.Placement(V(0, 0, th), FreeCAD.Rotation())
    pad2 = body.newObject("PartDesign::Pad", name + "Pad2")
    pad2.Profile = sk3
    pad2.Length = hg
    doc.recompute()
    suppressed = []
    if row[7]:
        suppressed += [pocket, fillet]
    if row[8]:
        suppressed.append(pad2)
    feats = {"Sk1": sk1, "Pad1": pad1, "Sk2": sk2, "Pocket": pocket, "Fillet": fillet, "Sk3": sk3, "Pad2": pad2}
    if cfg is None:
        for f in suppressed:
            f.Suppressed = True
        doc.recompute()
    if cfg is not None:
        plan = [(sk1, "Constraints.c_w", "len"), (sk1, "Constraints.c_h", "wid"), (pad1, "Length", "thk"),
                (sk2, "Constraints.c_dia", "dia"), (fillet, "Radius", "fil"), (sk3, "Constraints.c_w", "sqr"),
                (sk3, "Constraints.c_h", "sqr"), (sk3, "AttachmentOffset.Base.z", "thk"), (pad2, "Length", "hgt")]
        for obj, prop, col in plan:
            if "%s.%s" % (obj.Name, prop) not in skip:
                PC.bind(cfg, obj, prop, col)
        for prop, col in (("c_cx", "len"), ("c_cy", "wid")):
            if "%s.Constraints.%s" % (sk2.Name, prop) not in skip:
                sk2.setExpression("Constraints." + prop, "%s.%s / 2" % (cfg.Name, col))
        PC.bindSuppression(cfg, [pocket, fillet], "SuppressHole")
        PC.bindSuppression(cfg, [pad2], "SuppressBoss")
    return body, feats


def sig(body):
    shape = body.Shape
    assert len(shape.Solids) == 1 and shape.isValid()
    s = shape.Solids[0]
    bb = s.optimalBoundingBox(False, False)
    return (s.Volume, (bb.XMin, bb.YMin, bb.ZMin, bb.XMax, bb.YMax, bb.ZMax), tuple(s.CenterOfMass), len(s.Faces), len(s.Edges))


def same(a, b, tol=1e-9):
    flat = lambda t: [t[0], *t[1], *t[2]]
    return max(abs(x - y) / max(1.0, abs(x)) for x, y in zip(flat(a), flat(b))) <= tol and a[3:] == b[3:]


def two_solid_model(doc):
    """A bound body that really holds two solids: a sketch of two separate 10 x 10 squares, the first one's width
    bound to column ``w`` (10 mm in row A, 14 mm in row B), padded 5 mm. Returns (manager, body)."""
    sheet = doc.addObject("Spreadsheet::Sheet", "TwoTable")
    sheet.set("B1", "w")
    for i, (n, v) in enumerate((("A", "10"), ("B", "14")), 2):
        sheet.set("A%d" % i, n)
        sheet.set("B%d" % i, v)
    doc.recompute()
    cfg = PC.makeConfigurations(doc, sheet)
    body = doc.addObject("PartDesign::Body", "TwoBody")
    sk = rect(body, "TwoSk", 10, 10)
    n = sk.GeometryCount
    pts = [V(30, 0, 0), V(40, 0, 0), V(40, 10, 0), V(30, 10, 0)]
    for k in range(4):
        sk.addGeometry(Part.LineSegment(pts[k], pts[(k + 1) % 4]))
    for k in range(4):
        sk.addConstraint(Sketcher.Constraint("Coincident", n + k, 2, n + (k + 1) % 4, 1))
    pad = body.newObject("PartDesign::Pad", "TwoPad")
    pad.Profile = sk
    pad.Length = 5
    doc.recompute()
    PC.bind(cfg, sk, "Constraints.c_w", "w")
    doc.recompute()
    return cfg, body


class TestConfigurations(unittest.TestCase):
    def setUp(self):
        self.t0 = time.time()
        self.doc = FreeCAD.newDocument("TestConfigurations")
        self.dir = tempfile.mkdtemp(prefix="cfgtest")
        self.twins = {}

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)
        shutil.rmtree(self.dir, ignore_errors=True)
        self.assertLess(time.time() - self.t0, LIMIT)

    # -- helpers ----------------------------------------------------------------------------
    def model(self, lengths=False, **kw):
        self.sheet = make_sheet(self.doc, lengths=lengths)
        self.cfg = PC.makeConfigurations(self.doc, self.sheet)
        self.body, self.f = build(self.doc, "Body", ROWS["S"], self.cfg, **kw)
        self.doc.recompute()
        return self.cfg, self.body

    def twin(self, row):
        if row not in self.twins:
            b, _f = build(self.doc, "Twin" + row, ROWS[row], prefix="Tw" + row)
            self.twins[row] = sig(b)
            self.doc.removeObject(b.Name)
        return self.twins[row]

    def snapshot(self):
        cfg = self.cfg
        return (dict((o.Name, round(o.Shape.Volume, 9)) for o in self.doc.Objects if o.isDerivedFrom("PartDesign::Body")),
                cfg.Active, list(cfg.Names), tuple(getattr(cfg, c) for c in cfg.Columns), self.doc.UndoCount, self.cfg.Table.getContents("B2"))

    def refused(self, text, fn, *args):
        with self.assertRaises(ValueError) as cm:
            fn(*args)
        self.assertIn(text, str(cm.exception))
        return str(cm.exception)

    def grid(self):
        return PC._read_grid(self.sheet)

    # -- K1 ---------------------------------------------------------------------------------
    def switching(self, lengths):
        cfg, body = self.model(lengths)
        first = {}
        for n in ["S", "M", "B", "N", "S", "N", "B", "M", "S"]:
            out = PC.activate(cfg, n)
            self.assertEqual(out["active"], n)
            self.assertAlmostEqual(out["bodies"]["Body"], VOLUME[n], delta=1e-6)
            s = sig(body)
            self.assertAlmostEqual(s[0], closed(ROWS[n]), delta=1e-6)
            self.assertTrue(same(s, self.twin(n)), n)
            if n in first:
                self.assertTrue(same(s, first[n]), "revisit " + n)
            first.setdefault(n, s)
            if n != "N":
                self.assertIn("Up-to-date", self.f["Fillet"].State)

    def test_switching_plain_numbers(self):
        self.switching(False)

    def test_switching_lengths(self):
        self.switching(True)

    # -- K2, K3 -----------------------------------------------------------------------------
    def test_suppression_binding_refusals(self):
        self.sheet = make_sheet(self.doc)
        cfg = self.cfg = PC.makeConfigurations(self.doc, self.sheet)
        body, f = build(self.doc, "Body", ROWS["S"])
        self.refused("uses an element of", PC.bindSuppression, cfg, [f["Pocket"]], "SuppressHole")
        self.refused(PC.MSG_FIRST, PC.bindSuppression, cfg, [f["Pad1"]], "SuppressHole")
        self.refused(PC.MSG_ONLY_FEATURES, PC.bindSuppression, cfg, [f["Sk2"]], "SuppressHole")
        self.refused(PC.MSG_ONLY_FEATURES, PC.bindSuppression, cfg, [body], "SuppressHole")
        PC.bindSuppression(cfg, [f["Fillet"]], "SuppressBoss")
        msg = self.refused("uses an element of", PC.bindSuppression, cfg, [f["Pocket"]], "SuppressHole")
        self.assertIn("Fillet.Base", msg)
        self.assertEqual([p for o in self.doc.Objects for p, _e in PC._expressions(o) if p == "Suppressed"], ["Suppressed"])
        self.assertFalse(f["Pocket"].ExpressionEngine)
        self.refused("is not a suppression column", PC.bindSuppression, cfg, [f["Pad2"]], "len")

    def test_dependent_added_after_binding(self):
        cfg, body = self.model()
        fillet2 = self.doc.addObject("PartDesign::Fillet", "Fillet2")
        body.insertObject(fillet2, self.f["Fillet"], True)
        top = self.f["Fillet"].Shape
        edge = None
        for i, e in enumerate(top.Edges, 1):
            c = e.Curve
            if type(c).__name__ == "Circle" and abs(c.Radius - 5) < 1e-6 and abs(e.CenterOfMass.z) < 1e-6:
                edge = "Edge%d" % i
        fillet2.Base = (self.f["Fillet"], [edge])
        fillet2.Radius = 0.5
        self.doc.recompute()
        before = self.snapshot()
        msg = self.refused("uses an element of", PC.activate, cfg, "N")
        self.assertIn("Fillet2", msg)
        self.assertIn("Pocket", msg)
        self.assertEqual(self.snapshot(), before)
        PC.activate(cfg, "S")
        self.assertAlmostEqual(sig(body)[0], VOLUME["S"] - ring(5, 0.5), delta=1e-6)
        report = PC.checkConfigurations(cfg)
        self.assertTrue(any("Fillet2" in p for p in report["rows"]["N"]))
        self.assertEqual([r for r in ("S", "M", "B") if report["rows"][r]], [])

    # -- K4, K5, activate refusals ------------------------------------------------------------
    def test_failed_row_is_restored(self):
        cfg, body = self.model()
        PC.activate(cfg, "M")
        self.sheet.set("A6", "Bad")
        for j, v in enumerate(ROWS["S"]):
            self.sheet.set(chr(66 + j) + "6", str(v))
        self.sheet.set("F6", "30")
        PC.reloadTable(cfg)
        PC.activate(cfg, "S")
        before, shape = self.snapshot(), sig(body)
        undo = self.doc.UndoCount
        msg = self.refused("the configuration Bad failed", PC.activate, cfg, "Bad")
        self.assertIn("Fillet", msg)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.doc.UndoCount, undo)
        self.assertEqual(cfg.Active, "S")
        self.assertTrue(same(sig(body), shape))
        self.assertEqual([o.Name for o in self.doc.Objects if "Invalid" in o.State], [])

    def test_undo_and_redo_are_one_step(self):
        cfg, body = self.model()
        PC.activate(cfg, "S")
        count = self.doc.UndoCount
        PC.activate(cfg, "M")
        self.assertEqual(self.doc.UndoCount, count + 1)
        self.assertEqual(self.doc.UndoNames[0], "Activate configuration M")
        self.doc.undo()
        self.doc.recompute()
        self.assertTrue(same(sig(body), self.twin("S")))
        self.assertEqual(cfg.Active, "S")
        self.doc.redo()
        self.doc.recompute()
        self.assertTrue(same(sig(body), self.twin("M")))

    def test_activate_refusals_change_nothing(self):
        cfg, body = self.model()
        PC.activate(cfg, "S")
        before = self.snapshot()
        self.refused("the table has no configuration Z", PC.activate, cfg, "Z")
        self.doc.openTransaction("held")
        self.refused("a transaction is already open", PC.activate, cfg, "M")
        self.doc.abortTransaction()
        self.assertEqual(self.snapshot(), before)
        self.sheet.set("D3", "abc")
        self.doc.recompute()
        self.assertTrue(any("the cell D3" in p for p in PC.checkConfigurations(cfg)["rows"]["M"]))
        self.refused("the cell D3", PC.activate, cfg, "M")
        self.assertEqual(cfg.Active, "S")

    # -- K6, K7 -----------------------------------------------------------------------------
    def with_header(self, col, name):
        sheet = make_sheet(self.doc, name="T" + name)
        sheet.set(chr(66 + col) + "1", name)
        return sheet

    def test_column_name_refusals(self):
        count = len(self.doc.Objects)
        for name in ("L", "W", "2x", "Active", "d", "h"):
            sheet = self.with_header(0, name)
            self.refused("the column name %s cannot be used" % name, PC.makeConfigurations, self.doc, sheet)
            self.doc.removeObject(sheet.Name)
        self.assertEqual(len(self.doc.Objects), count)
        sheet = make_sheet(self.doc, name="Ok")
        sheet.set("B1", "len2")
        sheet.set("C1", "wid2")
        PC.makeConfigurations(self.doc, sheet, "Fine")
        self.assertEqual(len(self.doc.Objects), count + 2)

    def test_table_refusals(self):
        sheet = make_sheet(self.doc)
        n = len(self.doc.Objects)
        self.refused(PC.MSG_SHEET, PC.makeConfigurations, self.doc, self.doc.addObject("App::FeaturePython", "X"))
        empty = self.doc.addObject("Spreadsheet::Sheet", "Empty")
        self.refused(PC.MSG_EMPTY, PC.makeConfigurations, self.doc, empty)
        cases = [("C1", "len", "appears twice"), ("A3", "S", "appears twice"), ("A4", "", "the cell"), ("B2", "abc", "the cell B2"),
                 ("B3", "5 deg", "the cell B3"), ("J2", "2", "the cell J2"), ("B4", "", "the cell B4"), ("B5", "3 kg", "the cell B5"),
                 ("C2", "12 mm", "the cell C2")]
        for addr, text, expect in cases:
            was = sheet.getContents(addr)
            if text:
                sheet.set(addr, text)
            else:
                sheet.clear(addr)
            self.doc.recompute()
            self.refused(expect, PC.makeConfigurations, self.doc, sheet)
            sheet.clear(addr)
            if was:
                sheet.set(addr, was.lstrip("="))
        self.doc.recompute()
        self.assertEqual(len(self.doc.Objects), n + 2)
        self.assertTrue(PC.makeConfigurations(self.doc, sheet))

    def test_bound_column_cannot_be_removed(self):
        cfg, body = self.model()
        self.sheet.removeColumns("F", 1)
        self.doc.recompute()
        contents, before = self.grid(), self.snapshot()
        msg = self.refused("the column fil is used by", PC.reloadTable, cfg)
        self.assertIn("Fillet.Radius", msg)
        self.assertEqual(self.snapshot(), before)
        path = os.path.join(self.dir, "nofil.csv")
        lines = ["name," + ",".join(h for h in HEADER if h != "fil")]
        for n, row in ROWS.items():
            lines.append(n + "," + ",".join(str(v) for h, v in zip(HEADER, row) if h != "fil"))
        open(path, "w").write("\n".join(lines) + "\n")
        self.refused("the column fil is used by", PC.importTable, cfg, path)
        self.assertEqual(self.grid(), contents)
        self.assertEqual(self.snapshot(), before)

    def test_edits_follow_and_missing_name(self):
        cfg, body = self.model()
        PC.activate(cfg, "M")
        row = list(ROWS["M"])
        self.sheet.set("D3", "13")
        self.doc.recompute()
        row[2] = 13
        self.assertAlmostEqual(sig(body)[0], closed(tuple(row)), delta=1e-6)
        PC.activate(cfg, "S")
        self.sheet.set("A2", "S2")
        self.doc.recompute()
        self.assertIn("Invalid", cfg.State)
        self.assertIn("is not in the table", cfg.getStatusString())
        self.assertAlmostEqual(sig(body)[0], VOLUME["S"], delta=1e-6)
        PC.reloadTable(cfg)
        self.assertEqual(cfg.Active, "S2")
        self.assertAlmostEqual(sig(body)[0], VOLUME["S"], delta=1e-6)

    # -- K8 ---------------------------------------------------------------------------------
    def csv_text(self, delim, quote_name=False, lengths=False):
        lines = [delim.join(("name",) + HEADER)]
        for n, row in ROWS.items():
            cells = [n if not (quote_name and n == "S") else '"S%sx"' % delim]
            cells += ["%s mm" % v if lengths and j < 7 else str(v) for j, v in enumerate(row)]
            lines.append(delim.join(cells))
        return "\r\n".join(lines) + "\r\n"

    def test_csv_import_and_round_trip(self):
        cfg, body = self.model()
        for delim in (",", ";", "\t"):
            for lengths in (False, True):
                path = os.path.join(self.dir, "t.csv")
                open(path, "w", newline="").write(self.csv_text(delim, True, lengths))
                PC.importTable(cfg, path)
                self.assertEqual(list(cfg.Names), ["S%sx" % delim, "M", "B", "N"])
                for n, key in zip(cfg.Names, ROWS):
                    PC.activate(cfg, n)
                    self.assertAlmostEqual(sig(body)[0], VOLUME[key], delta=1e-6)
        out = os.path.join(self.dir, "out.csv")
        PC.exportTable(cfg, out)
        text = open(out, newline="").read()
        self.assertIn("40 mm", text)
        self.assertIn("\r\n", text)
        contents, props = self.grid(), [getattr(cfg, c) for c in cfg.Columns]
        PC.importTable(cfg, out)
        self.assertEqual(self.grid(), contents)
        self.assertEqual([getattr(cfg, c) for c in cfg.Columns], props)
        out2 = os.path.join(self.dir, "out2.csv")
        PC.exportTable(cfg, out2)
        self.assertEqual(open(out2, newline="").read(), text)
        direct = PC.makeConfigurations(self.doc, self.sheet, "Direct")
        self.assertEqual([list(direct.Names), list(direct.Columns)], [list(cfg.Names), list(cfg.Columns)])

    def test_csv_refusals_leave_the_table(self):
        cfg, body = self.model()
        contents, before = self.grid(), self.snapshot()
        self.refused(PC.MSG_UNREADABLE, PC.importTable, cfg, os.path.join(self.dir, "missing.csv"))
        good = os.path.join(self.dir, "good.csv")
        open(good, "w").write(self.csv_text(","))
        self.refused(PC.MSG_UNREADABLE, PC.importTable, cfg, good, "|")
        bad = os.path.join(self.dir, "bad.csv")
        for edit in (lambda t: t.replace("11,", "11,", 1).replace("40,", "abc,", 1), lambda t: t.replace("len", "W", 1),
                     lambda t: t.replace(",0,0\r\n", ",2,0\r\n", 1), lambda t: t.replace("\r\nM,", "\r\nS,", 1)):
            open(bad, "w", newline="").write(edit(self.csv_text(",")))
            self.assertRaises(ValueError, PC.importTable, cfg, bad)
            self.assertEqual(self.grid(), contents)
            self.assertEqual(self.snapshot(), before)

    # -- K9, bind -----------------------------------------------------------------------------
    def test_check_reports_unbound_constraint(self):
        cfg, body = self.model(skip=("Sk2.Constraints.c_cy",))
        report = PC.checkConfigurations(cfg)
        self.assertEqual(report["unbound"], ["Sk2.c_cy"])
        self.assertEqual(len(report["bindings"]), len(set(report["bindings"])))
        self.assertIn("Pad1.Length=thk", report["bindings"])
        self.assertIn("Pocket.Suppressed=SuppressHole", report["bindings"])
        self.assertEqual(report["rows"], {n: [] for n in ROWS})

    def test_bind_refusals(self):
        cfg, body = self.model()
        self.refused("the table has no column nope", PC.bind, cfg, self.f["Pad1"], "Length", "nope")
        self.refused("use bindSuppression", PC.bind, cfg, self.f["Pad1"], "Length", "SuppressHole")
        self.refused("already driven", PC.bind, cfg, self.f["Pad1"], "Length", "thk")
        self.refused("cannot be bound", PC.bind, cfg, cfg, "Label", "len")
        self.refused("cannot be bound", PC.bind, cfg, self.sheet, "Label", "len")

    # -- K10 ----------------------------------------------------------------------------------
    def test_persistence(self):
        cfg, body = self.model()
        PC.activate(cfg, "B")
        path = os.path.join(self.dir, "saved.FCStd")
        self.doc.saveAs(path)
        FreeCAD.closeDocument(self.doc.Name)
        self.doc = FreeCAD.openDocument(path)
        cfg = self.doc.getObject("Configurations")
        self.assertEqual(type(cfg.Proxy).__name__, "ConfigurationTable")
        self.doc.recompute()
        self.assertEqual(cfg.Active, "B")
        self.assertAlmostEqual(sig(self.doc.getObject("Body"))[0], VOLUME["B"], delta=1e-6)
        PC.activate(cfg, "S")
        self.assertAlmostEqual(sig(self.doc.getObject("Body"))[0], VOLUME["S"], delta=1e-6)

    # -- repair R1 --------------------------------------------------------------------------
    def pattern(self, body, f, after):
        lp = self.doc.addObject("PartDesign::LinearPattern", "Repeat")
        body.addObject(lp)
        xaxis = [o for o in body.Origin.OriginFeatures if o.Role == "X_Axis"][0]
        lp.Originals = [f["Pocket"]]
        lp.Direction = (xaxis, [""])
        lp.Length = 10
        lp.Occurrences = 2
        body.Tip = lp
        self.doc.recompute()
        return lp

    def test_pattern_originals_are_dependents(self):
        self.sheet = make_sheet(self.doc)
        cfg = self.cfg = PC.makeConfigurations(self.doc, self.sheet)
        body, f = build(self.doc, "Body", ROWS["S"])
        self.pattern(body, f, False)
        msg = self.refused("uses an element of", PC.bindSuppression, cfg, [f["Pocket"], f["Fillet"]], "SuppressHole")
        self.assertIn("Repeat.Originals", msg)
        self.assertFalse(f["Pocket"].ExpressionEngine)

    def test_pattern_added_after_binding_refuses_activate(self):
        cfg, body = self.model()
        self.pattern(body, self.f, True)
        before = self.snapshot()
        msg = self.refused("uses an element of", PC.activate, cfg, "N")
        self.assertIn("Repeat", msg)
        self.assertEqual(self.snapshot(), before)
        PC.activate(cfg, "M")

    def test_degenerate_rows_are_refused(self):
        cfg, body = self.model()
        for name, ln in (("Neg", -5), ("Zero", 0)):
            r = 6 if name == "Neg" else 7
            self.sheet.set("A%d" % r, name)
            for j, v in enumerate(ROWS["S"]):
                self.sheet.set(chr(66 + j) + str(r), str(ln if j == 0 else v))
        PC.reloadTable(cfg)
        PC.activate(cfg, "S")
        before, shape, undo = self.snapshot(), sig(body), self.doc.UndoCount
        for name in ("Neg", "Zero"):
            self.refused("the configuration %s failed" % name, PC.activate, cfg, name)
            self.assertEqual(self.snapshot(), before)
            self.assertEqual(self.doc.UndoCount, undo)
            self.assertTrue(same(sig(body), shape))
            self.assertEqual([o.Name for o in self.doc.Objects if "Invalid" in o.State], [])
        PC.activate(cfg, "M")

    def test_deleted_table_is_a_value_error(self):
        cfg, body = self.model()
        self.doc.removeObject(self.sheet.Name)
        for fn, args in ((PC.activate, (cfg, "M")), (PC.checkConfigurations, (cfg,)), (PC.reloadTable, (cfg,)),
                         (PC.bind, (cfg, self.f["Pad1"], "Radius", "len"))):
            self.refused(PC.MSG_SHEET, fn, *args)


# ------------------------------------------------------------------------------------------------
# slice 7b: repair R0 and the table-building calls
# ------------------------------------------------------------------------------------------------
    def unbound(self):
        self.body, self.f = build(self.doc, "Body", ROWS["S"])
        self.doc.recompute()
        return self.body, self.f

    def items(self, with_hgt=True):
        f = self.f
        out = [(f["Sk1"], "Constraints.c_w", "len"), (f["Sk1"], "Constraints.c_h", "wid"), (f["Pad1"], "Length", "thk"),
               (f["Sk2"], "Constraints.c_dia", "dia"), (f["Fillet"], "Radius", "fil"), (f["Sk3"], "Constraints.c_w", "sqr"),
               (f["Sk3"], "Constraints.c_h", "sqr"), (f["Sk3"], "AttachmentOffset.Base.z", "thk")]
        if with_hgt:
            out.append((f["Pad2"], "Length", "hgt"))
        return out

    def built(self, cfg=None):
        """The full S, M, B, N table made through the calls only; the model is S."""
        body, f = (self.body, self.f) if cfg is not None else self.unbound()
        if cfg is None:
            cfg = PC.createTable(body, self.items(False), "S")
        self.cfg = cfg
        self.sheet = cfg.Table
        PC.addDimension(cfg, f["Pad2"], "Length", "hgt")
        for prop, col in (("c_cx", "len"), ("c_cy", "wid")):
            f["Sk2"].setExpression("Constraints." + prop, "%s.%s / 2" % (cfg.Name, col))
        PC.addSuppression(cfg, [f["Pocket"], f["Fillet"]], "SuppressHole")
        PC.addSuppression(cfg, [f["Pad2"]], "SuppressBoss")
        for n in ("M", "B", "N"):
            PC.addConfiguration(cfg, n, "S")
            for col, v in zip(HEADER, ROWS[n]):
                PC.setCell(cfg, n, col, str(v))
        return cfg, body

    def test_dimensions_listing(self):
        body, f = self.unbound()
        dims = PC.dimensions(body)
        paths = [(o.Name, p, k) for o, p, k, _v in dims]
        self.assertEqual(paths[:2], [("Sk1", "Constraints.c_w", "length"), ("Sk1", "Constraints.c_h", "length")])
        self.assertIn(("Pad1", "Length", "length"), paths)
        self.assertIn(("Fillet", "Radius", "length"), paths)
        self.assertIn(("Pad2", "Length", "length"), paths)
        order = [o.Name for o, _p, _k, _v in dims]
        self.assertEqual(order, sorted(order, key=[o.Name for o in body.Group].index))
        self.assertAlmostEqual(dict(((o.Name, p), v) for o, p, _k, v in dims)[("Sk1", "Constraints.c_w")], 40.0)
        self.assertNotIn(("Pad1", "Length2", "length"), paths)
        before = (self.doc.UndoCount, len(self.doc.Objects))
        f["Pad1"].setExpression("Length", "5 mm")
        self.assertNotIn(("Pad1", "Length"), [(o.Name, p) for o, p, _k, _v in PC.dimensions(body)])
        self.assertEqual((self.doc.UndoCount, len(self.doc.Objects)), before)

    def test_full_table_from_the_model(self):
        body, f = self.unbound()
        shape = sig(body)
        cfg = self.cfg = PC.createTable(body, self.items(False), "S")
        self.assertTrue(same(sig(body), shape))
        self.assertEqual(cfg.Table.Label, "Configuration table")
        self.assertEqual(PC.managerOf(self.doc), cfg)
        self.assertEqual(list(cfg.Columns), ["len", "wid", "thk", "dia", "fil", "sqr"])
        self.assertEqual(self.doc.UndoNames[0], "Create configuration table")
        self.doc.undo()
        self.doc.recompute()
        self.assertIsNone(PC.managerOf(self.doc))
        self.assertTrue(same(sig(body), shape))
        self.doc.redo()
        self.doc.recompute()
        self.assertEqual(list(PC.managerOf(self.doc).Columns), ["len", "wid", "thk", "dia", "fil", "sqr"])
        cfg, body = self.built(cfg)
        report = PC.checkConfigurations(cfg)
        self.assertEqual(report["rows"], {n: [] for n in ROWS})
        self.assertEqual(report["invalid"], [])
        for n in ["S", "M", "B", "N", "S", "N"]:
            out = PC.activate(cfg, n)
            self.assertAlmostEqual(out["bodies"]["Body"], VOLUME[n], delta=1e-6)
            self.assertEqual(out["solids"], {"Body": 1})
            self.assertTrue(same(sig(body), self.twin(n)), n)
        self.assertEqual(self.sheet.getContents("B3"), "=60 mm")
        self.assertEqual(self.sheet.getContents("I2"), "0")

    def test_one_undo_step_each(self):
        body, f = self.unbound()
        count = self.doc.UndoCount
        cfg = self.cfg = PC.createTable(body, self.items(False), "S")
        self.sheet = cfg.Table
        steps = [lambda: PC.addDimension(cfg, f["Pad2"], "Length", "hgt"),
                 lambda: PC.addSuppression(cfg, [f["Pocket"], f["Fillet"]], "SuppressHole"),
                 lambda: PC.addConfiguration(cfg, "M"), lambda: PC.setCell(cfg, "M", "len", "60"),
                 lambda: PC.removeConfiguration(cfg, "M")]
        for fn in steps:
            n = self.doc.UndoCount
            state = (list(cfg.Columns), list(cfg.Names), cfg.Active, self.grid(), len(self.doc.Objects), sig(body),
                     [(o.Name, o.ExpressionEngine) for o in self.doc.Objects])
            fn()
            self.assertEqual(self.doc.UndoCount, n + 1)
            after = (list(cfg.Columns), list(cfg.Names), cfg.Active, self.grid())
            self.doc.undo()
            self.doc.recompute()
            self.assertEqual((list(cfg.Columns), list(cfg.Names), cfg.Active, self.grid(), len(self.doc.Objects), sig(body),
                              [(o.Name, o.ExpressionEngine) for o in self.doc.Objects]), state)
            self.assertEqual(sorted(c for c in cfg.PropertiesList if c in state[0]), sorted(state[0]))
            self.assertEqual(sorted(p for p in cfg.PropertiesList if p.startswith("Suppress")), sorted(c for c in state[0] if c.startswith("Suppress")))
            self.doc.redo()
            self.doc.recompute()
            self.assertEqual((list(cfg.Columns), list(cfg.Names), cfg.Active, self.grid()), after)
            for c in cfg.Columns:
                self.assertIn(c, cfg.PropertiesList)
        self.doc.undo()
        self.doc.recompute()
        self.assertEqual(self.doc.UndoCount, count + len(steps))

    def test_create_table_refusals(self):
        body, f = self.unbound()
        items = self.items(False)
        objs, undo = len(self.doc.Objects), self.doc.UndoCount
        self.refused(PC.MSG_EMPTY, PC.createTable, body, [])
        self.refused("the column name L cannot be used", PC.createTable, body, [(f["Pad1"], "Length", "L")])
        self.refused("the column name 2x cannot be used", PC.createTable, body, [(f["Pad1"], "Length", "2x")])
        self.refused("a configuration needs a name", PC.createTable, body, items, "")
        f["Pad1"].setExpression("Length", "7 mm")
        self.refused("already driven", PC.createTable, body, [(f["Pad1"], "Length", "thk")])
        f["Pad1"].setExpression("Length", None)
        self.doc.openTransaction("held")
        self.refused("a transaction is already open", PC.createTable, body, items)
        self.doc.abortTransaction()
        self.refused("different values", PC.createTable, body, [(f["Pad1"], "Length", "a"), (f["Pad2"], "Length", "a")])
        self.assertEqual((len(self.doc.Objects), self.doc.UndoCount), (objs, undo))
        self.assertIsNone(PC.managerOf(self.doc))
        PC.createTable(body, items, "S")
        self.refused("the document already has a configuration table", PC.createTable, body, [(f["Pad2"], "Length", "hgt")])

    def test_add_refusals_change_nothing(self):
        cfg, body = self.built()
        PC.activate(cfg, "S")
        f = self.f
        f["Sk2"].setExpression("Constraints.c_cx", None)
        f["Sk2"].setExpression("Constraints.c_cy", None)
        self.doc.recompute()
        for fn, args, text in (
            (PC.addDimension, (cfg, f["Sk2"], "Constraints.c_cx", "len"), "appears twice"),
            (PC.addDimension, (cfg, f["Pad2"], "Length", "hgt"), "already driven"),
            (PC.addDimension, (cfg, f["Sk2"], "Constraints.c_cx", "SuppressX"), "use bindSuppression"),
            (PC.addDimension, (cfg, f["Sk2"], "Constraints.c_dia", "dia"), "already driven"),
            (PC.addDimension, (cfg, f["Sk2"], "Constraints.c_cx", "W"), "cannot be used"),
            (PC.addSuppression, (cfg, [f["Pad1"]], "SuppressA"), PC.MSG_FIRST),
            (PC.addSuppression, (cfg, [f["Sk2"]], "SuppressA"), PC.MSG_ONLY_FEATURES),
            (PC.addSuppression, (cfg, [f["Pocket"]], "SuppressA"), "uses an element of"),
            (PC.addSuppression, (cfg, [f["Pad2"]], "len"), "not a suppression column"),
            (PC.addSuppression, (cfg, [f["Pad2"]], "SuppressHole"), "appears twice"),
            (PC.addConfiguration, (cfg, "M"), "appears twice"),
            (PC.addConfiguration, (cfg, ""), "a configuration needs a name"),
            (PC.addConfiguration, (cfg, "Q", "Z"), "the table has no configuration Z"),
            (PC.removeConfiguration, (cfg, "S"), "the active configuration cannot be removed"),
            (PC.removeConfiguration, (cfg, "Z"), "the table has no configuration Z"),
            (PC.setCell, (cfg, "Z", "len", "3"), "the table has no configuration Z"),
            (PC.setCell, (cfg, "M", "nope", "3"), "the table has no column nope"),
            (PC.setCell, (cfg, "M", "len", "abc"), "the cell B3"),
            (PC.setCell, (cfg, "M", "SuppressHole", "2"), "the cell"),
            (PC.setCell, (cfg, "S", "fil", "30"), "the configuration S failed"),
            (PC.setCell, (cfg, "S", "len", "0"), "the configuration S failed"),
            (PC.setCell, (cfg, "S", "len", "abc"), "the configuration S failed"),
        ):
            before = self.snapshot() + (self.grid(), list(cfg.Columns), sig(body), len(self.doc.Objects),
                                        [(o.Name, o.ExpressionEngine) for o in self.doc.Objects], sorted(cfg.PropertiesList))
            self.refused(text, fn, *args)
            self.assertEqual(self.snapshot() + (self.grid(), list(cfg.Columns), sig(body), len(self.doc.Objects),
                                                [(o.Name, o.ExpressionEngine) for o in self.doc.Objects], sorted(cfg.PropertiesList)),
                             before, "%s %r" % (fn.__name__, args[1:]))
        self.doc.openTransaction("held")
        for fn, args in ((PC.addDimension, (cfg, f["Sk2"], "Constraints.c_cx", "cx")), (PC.addSuppression, (cfg, [f["Pad2"]], "SuppressZ")),
                         (PC.addConfiguration, (cfg, "Q")), (PC.removeConfiguration, (cfg, "M")), (PC.setCell, (cfg, "M", "len", "61"))):
            self.refused("a transaction is already open", fn, *args)
        self.doc.abortTransaction()

    def test_failed_batch_is_one_refusal(self):
        cfg, body = self.built()
        f = self.f
        f["Sk2"].setExpression("Constraints.c_cx", None)
        f["Sk2"].setExpression("Constraints.c_cy", None)
        self.doc.recompute()
        self.doc.clearUndos()
        before = (list(cfg.Columns), self.grid(), self.doc.UndoCount, sorted(cfg.PropertiesList))
        self.refused("appears twice", PC.addDimensions, cfg, [(f["Sk2"], "Constraints.c_cx", "cx"), (f["Sk2"], "Constraints.c_cy", "cx")])
        self.refused("already driven", PC.addDimensions, cfg, [(f["Sk2"], "Constraints.c_cx", "dd"), (f["Pad2"], "Length", "h2")])
        self.doc.clearUndos()
        self.assertEqual((list(cfg.Columns), self.grid(), self.doc.UndoCount, sorted(cfg.PropertiesList)), before)
        PC.addDimensions(cfg, [(f["Sk2"], "Constraints.c_cx", "dd"), (f["Sk2"], "Constraints.c_cy", "cx")])
        self.assertEqual(self.doc.UndoCount, before[2] + 1)
        self.assertEqual(list(cfg.Columns)[-2:], ["dd", "cx"])

    def test_set_cell_rules(self):
        cfg, body = self.built()
        PC.activate(cfg, "M")
        self.doc.clearUndos()
        n = self.doc.UndoCount
        PC.setCell(cfg, "M", "len", "60")
        PC.setCell(cfg, "M", "len", "60 mm")
        self.assertEqual(self.doc.UndoCount, n)
        PC.setCell(cfg, "M", "len", "61")
        self.assertEqual(self.sheet.getContents("B3"), "=61 mm")
        self.assertAlmostEqual(sig(body)[0], closed((61,) + ROWS["M"][1:]), delta=1e-6)
        PC.setCell(cfg, "B", "SuppressBoss", "0")
        self.assertEqual(self.doc.UndoCount, n + 2)
        PC.setCell(cfg, "B", "fil", "30")  # another row is only checked for its kind
        self.assertEqual(self.sheet.getContents("F4"), "=30 mm")
        self.refused("the configuration B failed", PC.activate, cfg, "B")
        self.refused("the cell F4", PC.setCell, cfg, "B", "fil", "3 deg")
        PC.setCell(cfg, "B", "fil", "3")
        PC.activate(cfg, "B")
        self.assertAlmostEqual(sig(body)[0], closed(ROWS["B"][:8] + (0,)), delta=1e-6)

    def test_remove_configuration_closes_the_gap(self):
        cfg, body = self.built()
        PC.activate(cfg, "N")
        PC.removeConfiguration(cfg, "M")
        self.assertEqual(list(cfg.Names), ["S", "B", "N"])
        self.assertEqual(self.doc.UndoNames[0], "Remove configuration M")
        self.doc.undo()
        self.doc.recompute()
        self.assertEqual(list(cfg.Names), ["S", "M", "B", "N"])
        self.assertEqual(self.sheet.getContents("A6"), "")
        self.doc.redo()
        self.doc.recompute()
        self.assertEqual(PC._label(self.sheet.getContents("A3")), "B")
        self.assertEqual(self.sheet.getContents("A5"), "")
        self.assertEqual(self.sheet.getContents("B3"), "=80 mm")
        for n in ("B", "S"):
            PC.activate(cfg, n)
            self.assertAlmostEqual(sig(body)[0], VOLUME[n], delta=1e-6)
        PC.activate(cfg, "S")

    # -- R0 ---------------------------------------------------------------------------------
    def test_r0_solids_reported(self):
        cfg, body = self.model()
        out = PC.activate(cfg, "M")
        self.assertEqual(out["solids"], {"Body": 1})
        self.assertEqual(set(out), {"active", "bodies", "solids"})

    def test_r0_already_invalid_object(self):
        cfg, body = self.model()
        PC.activate(cfg, "S")
        for j, v in enumerate(ROWS["S"]):
            self.sheet.set(chr(66 + j) + "6", str(30 if j == 4 else v))
        self.sheet.set("A6", "Bad")
        PC.reloadTable(cfg)
        # break the model so that the fillet is invalid before any switch
        self.sheet.set("F2", "30")
        self.doc.recompute()
        self.assertIn("Invalid", self.f["Fillet"].State)
        report = PC.checkConfigurations(cfg)
        self.assertIn("Fillet", report["invalid"])
        msg = self.refused("the configuration Bad failed", PC.activate, cfg, "Bad")
        self.assertIn("Fillet was already invalid before the switch", msg)
        self.sheet.set("F2", "1")
        self.doc.recompute()
        PC.activate(cfg, "M")
        self.assertAlmostEqual(sig(body)[0], VOLUME["M"], delta=1e-6)
        self.assertEqual(PC.checkConfigurations(cfg)["invalid"], [])

    def test_r0_switch_from_broken_row_to_good(self):
        cfg, body = self.model()
        self.sheet.set("F2", "30")
        self.doc.recompute()
        self.assertIn("Invalid", self.f["Fillet"].State)
        out = PC.activate(cfg, "M")
        self.assertEqual(out["active"], "M")
        self.assertAlmostEqual(sig(body)[0], VOLUME["M"], delta=1e-6)

    def test_r0_csv_blank_rows_and_decimal_comma(self):
        cfg, body = self.model()
        lines = [";".join(("name",) + HEADER)]
        for n, row in ROWS.items():
            cells = ["%s mm" % str(v).replace(".", ",") if j < 7 else str(v) for j, v in enumerate(row)]
            lines.append(";".join([n] + cells))
            lines.append(";;;;;")
            lines.append("")
        path = os.path.join(self.dir, "dc.csv")
        open(path, "w", newline="").write("\r\n".join(lines) + "\r\n")
        PC.importTable(cfg, path)
        self.assertEqual(list(cfg.Names), ["S", "M", "B", "N"])
        PC.activate(cfg, "B")
        self.assertAlmostEqual(sig(body)[0], VOLUME["B"], delta=1e-6)
        raw = PC._read_csv(self.write_csv("name;a\nS;1,5\nT;-2,25 mm\nU;=1,5\n", ";"), ";")
        self.assertEqual([raw["B2"], raw["B3"], raw["B4"]], ["1.5", "-2.25 mm", "=1,5"])
        raw = PC._read_csv(self.write_csv("name\ta\nS\t1,5\n", "\t"), "\t")
        self.assertEqual(raw["B2"], "1.5")
        raw = PC._read_csv(self.write_csv('name,a\nS,"1,5"\n', ","), ",")
        self.assertEqual(raw["B2"], "1,5")
        raw = PC._read_csv(self.write_csv("name;a\n\n;\nS;1\n", ";"), None)
        self.assertEqual(sorted(raw), ["A1", "A2", "B1", "B2"])

    def write_csv(self, text, _delim):
        path = os.path.join(self.dir, "x.csv")
        open(path, "w", newline="").write(text)
        return path

    # -- 7b repair R1: App::PropertyLength clamps at zero ----------------------------------------
    def offset_column(self):
        cfg, body = self.built()
        PC.addDimension(cfg, self.f["Sk3"], "AttachmentOffset.Base.x", "offx")
        self.doc.clearUndos()
        return cfg, body

    def test_r1_set_cell_negative_retypes_the_column(self):
        cfg, body = self.offset_column()
        self.assertEqual(cfg.getTypeIdOfProperty("offx"), "App::PropertyLength")
        PC.setCell(cfg, "M", "offx", "-2.25")
        self.assertEqual(self.doc.UndoCount, 1)
        self.assertEqual(cfg.getTypeIdOfProperty("offx"), "App::PropertyDistance")
        out = PC.activate(cfg, "M")
        self.assertAlmostEqual(cfg.offx.Value, -2.25, delta=1e-12)
        self.assertAlmostEqual(self.f["Sk3"].AttachmentOffset.Base.x, -2.25, delta=1e-12)
        self.assertAlmostEqual(out["bodies"]["Body"], VOLUME["M"], delta=1e-6)
        self.assertIn(("AttachmentOffset.Base.x", "Configurations.offx"), PC._expressions(self.f["Sk3"]))
        PC.activate(cfg, "S")
        PC.setCell(cfg, "M", "offx", "0")
        self.assertEqual(cfg.getTypeIdOfProperty("offx"), "App::PropertyLength")
        self.doc.undo()
        self.doc.recompute()
        self.assertEqual(cfg.getTypeIdOfProperty("offx"), "App::PropertyDistance")
        self.assertEqual(self.sheet.getContents("K3"), "=-2.25 mm")
        # on the active row
        PC.setCell(cfg, "S", "offx", "-1")
        self.assertAlmostEqual(self.f["Sk3"].AttachmentOffset.Base.x, -1, delta=1e-12)

    def test_r1_import_negative_length(self):
        cfg, body = self.offset_column()
        path = os.path.join(self.dir, "neg.csv")
        PC.exportTable(cfg, path)
        text = open(path, newline="").read().replace("0 mm\r\n", "-2.25 mm\r\n", 1)
        open(path, "w", newline="").write(text)
        PC.importTable(cfg, path)
        self.assertEqual(cfg.getTypeIdOfProperty("offx"), "App::PropertyDistance")
        PC.activate(cfg, "M")
        PC.activate(cfg, "S")
        self.assertAlmostEqual(self.f["Sk3"].AttachmentOffset.Base.x, -2.25, delta=1e-12)

    def test_r1_hand_edit_is_refused_until_reload(self):
        cfg, body = self.offset_column()
        self.sheet.set("K4", "=-1 mm")
        self.doc.recompute()
        before = self.snapshot()
        msg = self.refused("the cell K4 is negative; reload the table", PC.activate, cfg, "B")
        self.assertEqual(self.snapshot(), before)
        self.assertTrue(any("the cell K4 is negative" in p for p in PC.checkConfigurations(cfg)["rows"]["B"]))
        PC.activate(cfg, "M")  # rows without a negative cell still switch
        PC.reloadTable(cfg)
        self.assertEqual(cfg.getTypeIdOfProperty("offx"), "App::PropertyDistance")
        PC.activate(cfg, "B")
        self.assertAlmostEqual(self.f["Sk3"].AttachmentOffset.Base.x, -1, delta=1e-12)
        self.assertAlmostEqual(sig(body)[0], VOLUME["B"], delta=1e-6)

    # -- 7b repair R2 -------------------------------------------------------------------------
    def one_pad(self):
        body = self.doc.addObject("PartDesign::Body", "Plate")
        sk = rect(body, "PSk", 40, 30)
        pad = body.newObject("PartDesign::Pad", "PPad")
        pad.Profile = sk
        pad.Length = 10
        self.doc.recompute()
        sheet = self.doc.addObject("Spreadsheet::Sheet", "PTable")
        for addr, text in (("B1", "len"), ("C1", "wid"), ("A2", "S"), ("B2", "40 mm"), ("C2", "30 mm"), ("A3", "Flat"),
                           ("B3", "40 mm"), ("C3", "30 mm")):
            sheet.set(addr, text)
        self.doc.recompute()
        cfg = PC.makeConfigurations(self.doc, sheet, "PCfg")
        PC.bind(cfg, sk, "Constraints.c_w", "len")
        PC.bind(cfg, sk, "Constraints.c_h", "wid")
        self.doc.recompute()
        self.sheet, self.cfg = sheet, cfg
        return cfg, body

    def test_r2_a_body_without_volume_is_refused(self):
        cfg, body = self.one_pad()
        PC.setCell(cfg, "Flat", "len", "1e-9")  # another row: only its kind is checked
        before = self.snapshot()
        msg = self.refused("the configuration Flat failed", PC.activate, cfg, "Flat")
        self.assertIn("the body Plate has no volume", msg)
        self.assertEqual(cfg.Active, "S")
        self.assertAlmostEqual(body.Shape.Volume, 12000, delta=1e-6)
        self.assertEqual(self.doc.UndoCount, before[4])
        msg = self.refused("the configuration S failed", PC.setCell, cfg, "S", "wid", "1e-9")
        self.assertIn("the body Plate has no volume", msg)
        self.assertEqual(self.sheet.getContents("C2"), "=30 mm")
        self.assertAlmostEqual(body.Shape.Volume, 12000, delta=1e-6)

    def test_r2_numbers_that_are_not_finite(self):
        cfg, body = self.one_pad()
        for text in ("1e400", "1e400 mm", "-1e400", "nan"):
            msg = self.refused("is not a finite number", PC.setCell, cfg, "Flat", "len", text)
            self.assertIn("the cell B3", msg)
        self.assertEqual(self.sheet.getContents("B3"), "=40 mm")
        path = os.path.join(self.dir, "inf.csv")
        open(path, "w", newline="").write("name,len,wid\r\nS,40 mm,30 mm\r\nBig,1e400 mm,30 mm\r\n")
        before = self.snapshot()
        msg = self.refused("is not a finite number", PC.importTable, cfg, path)
        self.assertIn("the cell B3", msg)
        self.assertEqual(self.snapshot(), before)


# ------------------------------------------------------------------------------------------------
# slice 9a test repair T0: the two legs the slice 7b mutant run found missing (H13, H24)
# ------------------------------------------------------------------------------------------------
    def test_t0_a_bound_body_with_several_solids_is_reported(self):
        cfg, body = two_solid_model(self.doc)
        self.assertEqual(len(body.Shape.Solids), 2)
        self.assertAlmostEqual(body.Shape.Volume, 10 * 10 * 5 + 10 * 10 * 5, delta=1e-6)
        out = PC.activate(cfg, "B")
        self.assertEqual(out["solids"], {"TwoBody": 2})
        self.assertAlmostEqual(out["bodies"]["TwoBody"], 14 * 10 * 5 + 10 * 10 * 5, delta=1e-6)
        out = PC.activate(cfg, "A")
        self.assertEqual(out["solids"], {"TwoBody": 2})
        self.assertAlmostEqual(out["bodies"]["TwoBody"], 1000.0, delta=1e-6)

    def test_t0_a_reference_constraint_is_not_a_dimension(self):
        body, f = self.unbound()
        sk = f["Sk1"]
        idx = sk.addConstraint(Sketcher.Constraint("DistanceX", 0, 1, 0, 2, 40.0))
        sk.setDriving(idx, False)
        sk.renameConstraint(idx, "ref_w")
        self.doc.recompute()
        self.assertFalse(sk.Constraints[idx].Driving)
        names = [p for o, p, _k, _v in PC.dimensions(body) if o.Name == "Sk1"]
        self.assertNotIn("Constraints.ref_w", names)
        self.assertEqual(names, ["Constraints.c_w", "Constraints.c_h"])
