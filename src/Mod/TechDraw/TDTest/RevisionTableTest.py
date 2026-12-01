# SPDX-License-Identifier: LGPL-2.1-or-later

# G04 slice 3a: the revision table (RevisionTable.make / add / from_pdm), headless.
# Run with: FreeCADCmd -t TestTechDrawApp.RevisionTableTest   (part of TestTechDrawApp)
#
# Conventions: ASME Y14.35 catalogue listings and a public NDIA training deck on it (columns revision, description, date,
# approval, zone); ISO 7200 revision index and date of issue fields as carried by the bundled templates.

import os
import re
import shutil
import tempfile
import time
import unittest

import FreeCAD as App

import HoleTable as HT
import PartsList as PL
import RevisionTable as RT

T = os.path.join(App.getResourceDir(), "Mod", "TechDraw", "Templates")


def cells(view):
    texts = re.findall(r'<text[^>]*\sx="([-\d.]+)"\sy="([-\d.]+)"[^>]*>([^<]*)</text>', view.Symbol)
    rows = {}
    for x, y, t in texts:
        rows.setdefault(float(y), []).append((float(x), t))
    return [[t for _, t in sorted(r)] for _, r in sorted(rows.items())]


class FakeVault:
    """Anything with ``history(name)`` newest first, as PDM.vault.Vault gives it."""

    def __init__(self, recs):
        self.recs = recs

    def history(self, name):
        return list(self.recs)


class RevisionTableTest(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("RevisionTableTest")
        self.doc.UndoMode = 1

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def page(self, template):
        page = self.doc.addObject("TechDraw::DrawPage", "Page")
        t = self.doc.addObject("TechDraw::DrawSVGTemplate", "Template")
        t.Template = os.path.join(T, template)
        page.Template = t
        self.doc.recompute()
        return page

    def untouched(self):
        return [o.Name for o in self.doc.Objects if "Touched" in o.State or "Invalid" in o.State]

    def rows(self, page):
        return RT.read_rows(RT.drivers_on(page)[0].Sheet)

    def refused(self, fn, *a, **k):
        """R17: ValueError or TypeError, one sentence, nothing made, undo stack unchanged."""
        n_obj, n_undo = len(self.doc.Objects), self.doc.UndoCount
        with self.assertRaises((ValueError, TypeError)) as cm:
            fn(*a, **k)
        msg = str(cm.exception)
        self.assertTrue(msg and "Traceback" not in msg and "\n" not in msg, msg)
        self.assertEqual(len(self.doc.Objects), n_obj, msg)
        self.assertEqual(self.doc.UndoCount, n_undo, msg)
        self.assertIsNone(App.getActiveTransaction())

    def test_r17_bad_arguments_are_refused_and_a_repeat_make_adds_no_undo_step(self):
        page = self.page(os.path.join("ISO5457-minimal", "A4", "landscape", "A4_Landscape_ISO5457_minimal.svg"))
        box = self.doc.addObject("Part::Box", "Box")
        bare = self.doc.addObject("TechDraw::DrawPage", "Bare")
        self.doc.recompute()
        self.refused(RT.make, None)
        self.refused(RT.make, box)
        self.refused(RT.make, bare)
        self.refused(RT.add, None, "A", "x", "2026-01-01", "MS")
        self.refused(RT.add, bare, "A", "x", "2026-01-01", "MS")
        self.refused(RT.add, page, None, "x", "2026-01-01", "MS")
        self.refused(RT.add, page, "A", "x", 20260101, "MS")
        v = RT.make(page)
        n = self.doc.UndoCount
        self.assertEqual(RT.make(page).Name, v.Name)
        self.assertEqual(self.doc.UndoCount, n)

    def test_r19_an_empty_or_formula_rev_and_an_empty_description_are_refused(self):
        page = self.page(os.path.join("ISO5457-minimal", "A4", "landscape", "A4_Landscape_ISO5457_minimal.svg"))
        for rev in ("", "  ", "=1", "+1", "-1", "@A"):
            self.refused(RT.add, page, rev, "x", "2026-01-01", "MS")
        self.refused(RT.add, page, "A", "", "2026-01-01", "MS")
        self.refused(RT.add, page, "A", " ", "2026-01-01", "MS")

    def test_add_rows_template_fields_and_drawn_text(self):
        for tpl, keys in (
            (os.path.join("ISO5457-minimal", "A4", "landscape", "A4_Landscape_ISO5457_minimal.svg"), ("revision_index", "date_of_issue")),
            (os.path.join("ISO5457", "A4", "landscape", "A4_Landscape_ISO5457_advanced.svg"), ("revision_index", "date_of_issue")),  # was the ISO7200 title-block-only sheet, removed upstream
            (os.path.join("ASME Y14.1", "A", "landscape", "ANSIA_Landscape.svg"), ("revision_index",)),
        ):
            page = self.page(tpl)
            if not os.path.exists(os.path.join(T, tpl)):
                continue
            RT.make(page)
            RT.add(page, "A", "First release", "2026-01-02", "MS")
            RT.add(page, "B", "Hole moved", "2026-02-03", "MS", zone="B3")
            view = RT.add(page, "C", "Fillet added", "2026-03-04", "AB")
            texts = page.Template.EditableTexts
            self.assertEqual(texts["revision_index"], "C", tpl)
            if "date_of_issue" in keys:
                self.assertEqual(texts["date_of_issue"], "2026-03-04", tpl)
            want = [
                ["ZONE", "REV", "DESCRIPTION", "DATE", "APPROVED"],
                ["", "A", "First release", "2026-01-02", "MS"],
                ["B3", "B", "Hole moved", "2026-02-03", "MS"],
                ["", "C", "Fillet added", "2026-03-04", "AB"],
            ]
            self.assertEqual(self.rows(page), want, tpl)
            self.assertEqual([r for r in cells(view) if r], want, tpl)
            self.assertEqual(self.untouched(), [], tpl)
            if RT.warning_of(page):  # a title-block-only template is a page smaller than the table
                continue
            area, title = PL.page_areas(page)
            b = HT.sheet_view_box(view)
            self.assertTrue(b[0] >= area[0] and b[2] <= area[2] and b[1] >= area[1] and b[3] <= area[3], tpl)
            self.assertGreater(0.5 * (b[0] + b[2]), 0.5 * (area[0] + area[2]), "top right")
            self.assertGreater(0.5 * (b[1] + b[3]), 0.5 * (area[1] + area[3]), "top right")
            if title:
                self.assertFalse(HT.overlap(b, tuple(title)))

    def test_blank_template_is_left_untouched(self):
        page = self.page(os.path.join("Blank", "A4", "landscape", "A4_blank_landscape.svg"))
        before = dict(page.Template.EditableTexts)
        RT.make(page)
        RT.add(page, "A", "First", "2026-01-02", "MS")
        self.assertEqual(dict(page.Template.EditableTexts), before)

    def test_editing_a_rev_in_the_sheet_updates_the_template(self):
        page = self.page(os.path.join("ISO5457-minimal", "A4", "landscape", "A4_Landscape_ISO5457_minimal.svg"))
        RT.add(page, "A", "First", "2026-01-02", "MS")
        RT.add(page, "B", "Second", "2026-02-03", "MS")
        sheet = RT.drivers_on(page)[0].Sheet
        sheet.set("B3", "'D")
        sheet.set("D3", "'2026-09-09")
        self.doc.recompute()
        self.assertEqual(page.Template.EditableTexts["revision_index"], "D")
        self.assertEqual(page.Template.EditableTexts["date_of_issue"], "2026-09-09")
        self.assertEqual(self.untouched(), [])

    def test_from_pdm_adds_released_revisions_once(self):
        page = self.page(os.path.join("ISO5457-minimal", "A4", "landscape", "A4_Landscape_ISO5457_minimal.svg"))
        recs = [
            {"revision": "B.2", "released": False, "message": "wip", "time": "2026-05-01T10:00:00", "author": "ann"},
            {"revision": "B.1", "released": True, "message": "Second release\nlonger text", "time": "2026-04-01T10:00:00", "author": "bob"},
            {"revision": "A.1", "released": True, "message": "First release", "time": "2026-03-01T10:00:00", "author": "ann"},
            {"revision": "A.1", "released": True, "message": "older record of A.1", "time": "2026-02-01T10:00:00", "author": "ann"},
        ]
        RT.add(page, "X", "by hand", "2026-01-01", "MS")
        RT.from_pdm(page, "bracket", FakeVault(recs))
        RT.from_pdm(page, "bracket", FakeVault(recs))
        self.assertEqual(
            self.rows(page)[1:],
            [["", "X", "by hand", "2026-01-01", "MS"], ["", "A.1", "First release", "2026-03-01", "ann"], ["", "B.1", "Second release", "2026-04-01", "bob"]],
        )
        self.assertEqual(page.Template.EditableTexts["revision_index"], "B.1")

    def test_undo_and_persistence(self):
        page = self.page(os.path.join("ISO5457-minimal", "A4", "landscape", "A4_Landscape_ISO5457_minimal.svg"))
        before = {o.Name for o in self.doc.Objects}
        RT.add(page, "A", "First", "2026-01-02", "MS")
        self.doc.undo()
        self.assertEqual({o.Name for o in self.doc.Objects}, before)
        self.doc.redo()
        RT.add(page, "B", "Second", "2026-02-03", "MS")
        path = os.path.join(tempfile.mkdtemp(), "rev.FCStd")
        self.doc.saveAs(path)
        App.closeDocument(self.doc.Name)
        self.doc = App.openDocument(path)
        page = [o for o in self.doc.Objects if o.TypeId == "TechDraw::DrawPage"][0]
        self.doc.recompute()
        self.assertEqual(len(self.rows(page)), 3)
        sheet = RT.drivers_on(page)[0].Sheet
        sheet.set("B3", "'Z")
        self.doc.recompute()
        self.assertEqual(page.Template.EditableTexts["revision_index"], "Z")

    def test_moved_table_keeps_its_place_and_add_is_fast(self):
        page = self.page(os.path.join("ISO5457-minimal", "A4", "landscape", "A4_Landscape_ISO5457_minimal.svg"))
        v = RT.make(page)
        v.X, v.Y = 150.0, 100.0
        t0 = time.time()
        RT.add(page, "A", "First", "2026-01-02", "MS")
        self.assertLess(time.time() - t0, 0.5)
        self.assertAlmostEqual(v.X.Value, 150.0, delta=1e-6)
        self.assertAlmostEqual(v.Y.Value, 100.0, delta=1e-6)

    def test_from_pdm_without_a_vault_argument_uses_the_environment_vault(self):
        import shutil
        from PDM import vault as V

        tmp = tempfile.mkdtemp(prefix="revpdm")
        try:
            wc = os.path.join(tmp, "wc")
            vault = V.Vault.clone(V.Vault.create(os.path.join(tmp, "v.git")), wc, "alice")
            os.makedirs(vault.doc_path("bracket"))
            with open(os.path.join(vault.doc_path("bracket"), "Document.xml"), "w") as fh:
                fh.write("<Document/>")
            vault.add_document("bracket", message="Initial revision")
            vault.transition("bracket", "InReview", message="Ready")
            vault.transition("bracket", "Released", message="Release to production")
            old = {k: os.environ.get(k) for k in ("PDM_WORKDIR", "PDM_USER")}
            os.environ["PDM_WORKDIR"], os.environ["PDM_USER"] = wc, "alice"
            try:
                page = self.page(os.path.join("ISO5457-minimal", "A4", "landscape", "A4_Landscape_ISO5457_minimal.svg"))
                RT.from_pdm(page, "bracket")
                RT.from_pdm(page, "bracket")
            finally:
                for k, v in old.items():
                    os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
            rows = self.rows(page)[1:]
            self.assertEqual(len(rows), 1)
            self.assertTrue(rows[0][1].startswith("B") or rows[0][1].startswith("A"), rows)
            self.assertEqual(rows[0][4], "alice")
            self.assertEqual(rows[0][2], "Release to production")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    # ---- run 089: template fields by key, a swapped template, a caller's transaction

    def test_issue_date_key_is_written_where_the_template_has_it(self):
        # the Catalan ISO 5457 sheets (removed upstream in run 147) named the date field issue_date, not date_of_issue: derive the same from the A4 minimal sheet
        tmp = tempfile.mkdtemp(prefix="revtable_issue_date_")
        self.addCleanup(shutil.rmtree, tmp, True)
        with open(os.path.join(T, "ISO5457-minimal", "A4", "landscape", "A4_Landscape_ISO5457_minimal.svg"), encoding="utf-8") as fh:
            svg = fh.read()
        self.assertIn('freecad:editable="date_of_issue"', svg)
        tpl = os.path.join(tmp, "A4_Landscape_ISO5457_minimal_issue_date.svg")
        with open(tpl, "w", encoding="utf-8") as fh:
            fh.write(svg.replace('freecad:editable="date_of_issue"', 'freecad:editable="issue_date"'))
        page = self.page(tpl)
        texts = dict(page.Template.EditableTexts)
        self.assertIn("issue_date", texts)
        self.assertNotIn("date_of_issue", texts)
        RT.add(page, "A", "First", "2026-01-02", "MS")
        RT.add(page, "B", "Second", "2026-05-06", "MS")
        texts = dict(page.Template.EditableTexts)
        self.assertEqual(texts["issue_date"], "2026-05-06")
        self.assertEqual(texts["revision_index"], "B")
        self.assertNotIn("date_of_issue", texts)

    def test_swapping_the_template_writes_the_newest_revision_into_the_new_one(self):
        # check 49
        page = self.page(os.path.join("ISO5457-minimal", "A4", "landscape", "A4_Landscape_ISO5457_minimal.svg"))
        RT.add(page, "A", "First", "2026-01-02", "MS")
        RT.add(page, "B", "Second", "2026-02-03", "MS")
        new = self.doc.addObject("TechDraw::DrawSVGTemplate", "Template2")
        new.Template = os.path.join(T, "ISO5457", "A4", "landscape", "A4_Landscape_ISO5457_advanced.svg")
        page.Template = new
        self.doc.recompute()
        self.assertEqual(page.Template.EditableTexts["revision_index"], "B")
        self.assertEqual(page.Template.EditableTexts["date_of_issue"], "2026-02-03")
        self.assertEqual(self.untouched(), [])
        # and onto a template with other keys (ANSI A has the revision only)
        ansi = self.doc.addObject("TechDraw::DrawSVGTemplate", "Template3")
        ansi.Template = os.path.join(T, "ASME Y14.1", "A", "landscape", "ANSIA_Landscape.svg")
        page.Template = ansi
        self.doc.recompute()
        self.assertEqual(page.Template.EditableTexts["revision_index"], "B")

    def test_add_joins_a_callers_open_transaction(self):
        # check 47
        page = self.page(os.path.join("ISO5457-minimal", "A4", "landscape", "A4_Landscape_ISO5457_minimal.svg"))
        before = {o.Name for o in self.doc.Objects}
        self.doc.openTransaction("macro")
        page2 = self.doc.addObject("TechDraw::DrawPage", "Page2")
        page2.Template = page.Template
        RT.add(page2, "A", "First", "2026-01-02", "MS")
        self.assertIsNotNone(App.getActiveTransaction(), "add closed the caller's transaction")
        RT.add(page2, "B", "Second", "2026-02-03", "MS")
        self.assertIsNotNone(App.getActiveTransaction())
        self.doc.commitTransaction()
        self.assertEqual(len(self.rows(page2)), 3)
        self.doc.undo()
        self.assertEqual({o.Name for o in self.doc.Objects}, before)

    def test_make_and_from_pdm_join_a_callers_transaction_too(self):
        page = self.page(os.path.join("ISO5457-minimal", "A4", "landscape", "A4_Landscape_ISO5457_minimal.svg"))
        before = {o.Name for o in self.doc.Objects}
        self.doc.openTransaction("macro")
        RT.make(page)
        self.assertIsNotNone(App.getActiveTransaction())
        RT.from_pdm(page, "bracket", FakeVault([{"revision": "A.1", "released": True, "message": "m", "time": "2026-03-01T10:00:00", "author": "ann"}]))
        self.assertIsNotNone(App.getActiveTransaction())
        RT.add(page, "B", "x", "2026-04-01", "MS")
        self.assertIsNotNone(App.getActiveTransaction())
        self.doc.commitTransaction()
        self.doc.undo()
        self.assertEqual({o.Name for o in self.doc.Objects}, before)

    def test_a_failed_add_aborts_its_own_transaction(self):
        page = self.page(os.path.join("ISO5457-minimal", "A4", "landscape", "A4_Landscape_ISO5457_minimal.svg"))
        before = {o.Name for o in self.doc.Objects}
        real = RT._settle

        def boom(doc, drv):
            raise RuntimeError("boom")

        RT._settle = boom
        try:
            self.assertRaises(RuntimeError, RT.add, page, "A", "x", "2026-01-01", "MS")
        finally:
            RT._settle = real
        self.assertIsNone(App.getActiveTransaction())
        self.assertEqual({o.Name for o in self.doc.Objects}, before)
