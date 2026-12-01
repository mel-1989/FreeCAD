# SPDX-License-Identifier: LGPL-2.1-or-later
"""G06 slice 1a: interference and clearance accuracy, mutants, speed, clearance sets.

The corpus (interference_corpus.py) holds cases with analytic truths. One document per case
is built once; accuracy, mutation and speed tests all iterate the same table.
"""

import contextlib
import json
import os
import tempfile
import unittest

import FreeCAD as App

import Interference
from AssemblyTests import interference_corpus as C

REL = 1e-6      # brief check 2: volume relative tolerance
ABS_VOL = 1e-9  # brief check 2: volume absolute tolerance, mm^3
ABS_DIST = 1e-6  # brief check 2: distance tolerance, mm


def _vol_ok(got, want):
    return abs(got - want) <= max(REL * abs(want), ABS_VOL)


def evaluate(rep, truth):
    """Compare a report with a truth; returns (problems, worst_volume_error, worst_distance_error)."""
    problems, wv, wd = [], 0.0, 0.0
    got = {"interfering": {}, "touching": set(), "close": {}}
    for p in rep["pairs"]:
        k = frozenset((p["a"]["path"], p["b"]["path"]))
        if p["class"] == "touching":
            got["touching"].add(k)
        else:
            got[p["class"]][k] = p["volume_mm3"] if p["class"] == "interfering" else p["distance_mm"]
    bad = [e for e in rep["errors"] if e.get("kind") != "unresolved"]
    if bad:
        problems.append("errors: %s" % bad)
    unres = {e["path"] for e in rep["errors"] if e.get("kind") == "unresolved"}
    if unres != truth["errors"]:
        problems.append("unresolved got %s want %s" % (sorted(unres), sorted(truth["errors"])))
    skipped = {e["path"] for e in rep["skipped_non_solid"]}
    if skipped != truth["skipped"]:
        problems.append("skipped_non_solid got %s want %s" % (sorted(skipped), sorted(truth["skipped"])))
    for cls in ("interfering", "close"):
        miss = set(truth[cls]) - set(got[cls])
        extra = set(got[cls]) - set(truth[cls])
        if miss or extra:
            problems.append("%s missing %s extra %s" % (cls, sorted(map(sorted, miss)), sorted(map(sorted, extra))))
        for k in set(truth[cls]) & set(got[cls]):
            want, have = truth[cls][k], got[cls][k]
            if cls == "interfering":
                wv = max(wv, abs(have - want) / max(abs(want), 1e-300) if abs(have - want) > ABS_VOL else 0.0)
                if not _vol_ok(have, want):
                    problems.append("volume %s: %r vs %r" % (sorted(k), have, want))
            else:
                wd = max(wd, abs(have - want))
                if abs(have - want) > ABS_DIST:
                    problems.append("distance %s: %r vs %r" % (sorted(k), have, want))
    if got["touching"] != truth["touching"]:
        problems.append("touching got %s want %s" % (sorted(map(sorted, got["touching"])),
                                                     sorted(map(sorted, truth["touching"]))))
    return problems, wv, wd


# ----------------------------------------------------------------- mutants

def _raw_shape(inst):
    lo = inst.objs[-1].getLinkedObject(True)
    shp = getattr(lo, "Shape", None)
    return shp.copy() if shp is not None and not shp.isNull() and shp.Solids else None


def _mut_broad_skips_first(I):
    orig = I._broad_phase
    I._broad_phase = lambda insts, ok, m: orig(insts, ok, m)[1:]


def _mut_link_placement_ignored(I):
    I._instance_shape = lambda root, inst: _raw_shape(inst)


def _mut_placement_applied_twice(I):
    orig = I._instance_shape

    def f(root, inst):
        s = orig(root, inst)
        if s is not None and len(inst.objs) >= 2:
            par = inst.objs[-2]
            if par.TypeId in ("App::Part", "Assembly::AssemblyObject"):
                s = s.copy()
                s.transformShape(par.Placement.toMatrix())
        return s
    I._instance_shape = f


def _drop_elements(which):
    def install(I):
        orig = I._walk

        def f(root):
            keep = []
            for inst in orig(root):
                par = inst.objs[-2] if len(inst.objs) >= 2 else None
                if par is not None and par.TypeId == "App::Link" and par.ElementCount > 0:
                    idx = int(inst.key.rsplit(".", 1)[1])
                    if idx == (par.ElementCount - 1 if which == "last" else 0):
                        continue
                keep.append(inst)
            return keep
        I._walk = f
    return install


def _mut_errors_swallowed(I):
    I._note_error = lambda *a, **k: None


def _mut_hidden_included(I):
    I._is_hidden = lambda inst: False


def _mut_hidden_leaf_only(I):
    I._is_hidden = lambda inst: getattr(inst.objs[-1], "Visibility", True) is False


def _mut_touching_as_interfering(I):
    orig = I._classify

    def f(*a, **k):
        r = orig(*a, **k)
        return ("interfering",) + tuple(r[1:]) if r[0] == "touching" else r
    I._classify = f


def _mut_same_part_not_ignored(I):
    I._same_part = lambda a, b: False


def _mut_ignore_dropped(I):
    I._ignored = lambda a, b, ignore, patterns: False


def _mut_bbox_distance(I):
    def dist(sa, sb):
        ba, bb = sa.BoundBox, sb.BoundBox
        dx = max(ba.XMin - bb.XMax, bb.XMin - ba.XMax, 0.0)
        dy = max(ba.YMin - bb.YMax, bb.YMin - ba.YMax, 0.0)
        dz = max(ba.ZMin - bb.ZMax, bb.ZMin - ba.ZMax, 0.0)
        return max(dx, dy, dz), None, None
    I._core = _Shim(I._core, min_distance=dist)


def _mut_margin_ignores_clearance(I):
    orig = I._broad_phase
    I._broad_phase = lambda insts, ok, m: orig(insts, ok, 0.0)


def _mut_volume_from_bbox(I):
    def vol(sa, sb):
        a, b = sa.BoundBox, sb.BoundBox
        dx = min(a.XMax, b.XMax) - max(a.XMin, b.XMin)
        dy = min(a.YMax, b.YMax) - max(a.YMin, b.YMin)
        dz = min(a.ZMax, b.ZMax) - max(a.ZMin, b.ZMin)
        return max(dx, 0) * max(dy, 0) * max(dz, 0)
    I._core = _Shim(I._core, common_volume=vol)


def _mut_common_skipped(I):
    I._core = _Shim(I._core, common_volume=lambda sa, sb: 0.0)


def _mut_instances_deduplicated_by_source(I):
    orig = I._walk

    def f(root):
        seen, keep = set(), []
        for inst in orig(root):
            src = inst.objs[-1].getLinkedObject(True).Name
            if src not in seen:
                seen.add(src)
                keep.append(inst)
        return keep
    I._walk = f


def _mut_contact_tol_zero(I):
    orig = I._resolve_tol
    I._resolve_tol = lambda p: {**orig(p), "contact_mm": 0.0}


def _mut_clear_pairs_reported(I):
    orig = I._classify
    I._classify = lambda a, b, cl, ct, vt: (orig(a, b, cl, ct, vt)[0] or "close",) + tuple(orig(a, b, cl, ct, vt)[1:])


class _Shim:
    """The F2 core module with some primitives replaced."""

    def __init__(self, base, **over):
        self._base, self._over = base, over

    def __getattr__(self, name):
        return self._over[name] if name in self._over else getattr(self._base, name)


# name -> (installer, case that must catch it)
MUTANTS = {
    "broad_phase_skips_a_pair": (_mut_broad_skips_first, "box_overlap_depth_1"),
    "link_placement_ignored": (_mut_link_placement_ignored, "link_offset_overlap"),
    "array_last_element_missed": (_drop_elements("last"), "array_last_element_only"),
    "array_first_element_missed": (_drop_elements("first"), "array_first_element_only"),
    "unresolved_parts_swallowed": (_mut_errors_swallowed, "link_deleted_target"),
    "hidden_part_included": (_mut_hidden_included, "hidden_box"),
    "hidden_parent_not_inherited": (_mut_hidden_leaf_only, "hidden_part_hides_children"),
    "subassembly_placement_applied_twice": (_mut_placement_applied_twice, "nested_part_translated"),
    "touching_counted_as_interfering": (_mut_touching_as_interfering, "touch_box_face_full"),
    "same_part_pairs_not_ignored": (_mut_same_part_not_ignored, "link_to_part_same_part_ignored"),
    "user_ignore_list_dropped": (_mut_ignore_dropped, "ignore_listed_pair"),
    "clearance_uses_bbox_gap": (_mut_bbox_distance, "near_box_diagonal"),
    "broad_phase_ignores_clearance_margin": (_mut_margin_ignores_clearance, "near_box_gap_1"),
    "volume_from_bounding_boxes": (_mut_volume_from_bbox, "box_rot45_octagon"),
    "exact_common_skipped": (_mut_common_skipped, "box_contained"),
    "instances_of_one_part_deduplicated": (_mut_instances_deduplicated_by_source, "link_two_instances_of_one_part"),
    "contact_tolerance_zero": (_mut_contact_tol_zero, "touch_sph_sph_tangent"),
    "clear_pairs_reported": (_mut_clear_pairs_reported, "near_sph_diagonal_clear"),
}


@contextlib.contextmanager
def mutated(name):
    saved = {k: getattr(Interference, k) for k in
             ("_broad_phase", "_instance_shape", "_walk", "_is_hidden", "_classify", "_same_part",
              "_ignored", "_core", "_resolve_tol", "_note_error")}
    try:
        MUTANTS[name][0](Interference)
        yield
    finally:
        for k, v in saved.items():
            setattr(Interference, k, v)


# -------------------------------------------------------------------- tests

class TestInterference(unittest.TestCase):
    docs = {}
    truths = {}
    summary = {}

    @classmethod
    def setUpClass(cls):
        for name in C.CASES:
            doc = App.newDocument("Itf_" + name)
            cls.docs[name], cls.truths[name] = C.build_case(doc, name)

    @classmethod
    def tearDownClass(cls):
        for asm in cls.docs.values():
            App.closeDocument(asm.Document.Name)
        cls.docs.clear()

    def run_case(self, name, **override):
        params = {**C.CASES[name].params, **override}
        return Interference.check(self.docs[name], **params)

    def test_corpus_shape(self):
        counts = {}
        for c in C.CASES.values():
            counts[c.klass] = counts.get(c.klass, 0) + 1
        print("\n  corpus: %d cases %s" % (len(C.CASES), counts))
        self.assertGreaterEqual(len(C.CASES), 40)
        self.assertGreaterEqual(sum(1 for c in C.CASES.values() if c.own), 5)
        for klass in ("interfering", "touching", "near_miss", "link", "array", "nested", "joint",
                      "hidden", "ignore", "own", "big"):
            self.assertIn(klass, counts)
        big = self.run_case("big_grid_225")
        self.assertGreaterEqual(big["stats"]["instances"], 200)

    def test_accuracy_all_cases(self):
        worst_v = worst_d = 0.0
        for name in C.CASES:
            with self.subTest(case=name):
                rep = self.run_case(name)
                problems, wv, wd = evaluate(rep, self.truths[name])
                worst_v, worst_d = max(worst_v, wv), max(worst_d, wd)
                self.assertEqual(problems, [], name)
        print("\n  worst relative volume error %.3g, worst distance error %.3g mm over %d cases"
              % (worst_v, worst_d, len(C.CASES)))

    def test_report_is_json_and_names_labels(self):
        rep = self.run_case("link_offset_overlap")
        rep2 = json.loads(json.dumps(rep))
        self.assertEqual(rep, rep2)
        pair = rep["pairs"][0]
        self.assertEqual(pair["class"], "interfering")
        self.assertEqual({pair["a"]["label"], pair["b"]["label"]}, {"A", "LB"})
        self.assertEqual(pair["b"]["link_path"], ["LB"])
        nested = self.run_case("nested_part_in_part")["pairs"][0]
        self.assertEqual(nested["b"]["link_path"], ["Outer", "Inner", "Box"])
        for key in ("pairs_total", "pairs_after_broad_phase", "exact_checks", "timings_s"):
            self.assertIn(key, rep["stats"])

    def test_array_elements_named_distinctly(self):
        for name in ("array_noshow_hidden_source", "array_noshow_visible_source"):
            rep = self.run_case(name)
            self.assertEqual(rep["stats"]["instances"], 3, name)
            labels = {p[s]["label"] for p in rep["pairs"] for s in ("a", "b")}
            self.assertEqual(labels, {"Arr[0]", "Arr[1]", "Arr[2]"}, name)
        hid = self.run_case("array_noshow_hidden_element")
        self.assertEqual(hid["stats"]["hidden_skipped"], 1)
        self.assertEqual(self.run_case("array_noshow_array_hidden")["stats"]["hidden_skipped"], 3)

    def test_unresolved_and_non_solid_reporting(self):
        rep = self.run_case("link_deleted_target")
        err = [e for e in rep["errors"] if e["kind"] == "unresolved"]
        self.assertEqual([(e["label"], e["path"]) for e in err], [("Broken", "Broken")])
        self.assertTrue(err[0]["reason"])
        self.assertEqual(rep["stats"]["unresolved"], 1)
        rep = self.run_case("face_wire_shell_sketch_listed")
        types = {e["label"]: e["shape_type"] for e in rep["skipped_non_solid"]}
        self.assertEqual(types, {"Face": "Face", "Wire": "Wire", "Shell": "Shell", "Sk": "Empty"})
        self.assertEqual(rep["stats"]["hidden_skipped"], 0)   # the hidden face is not a hidden solid
        self.assertEqual(rep["errors"], [])
        self.assertEqual(self.run_case("hidden_box")["stats"]["hidden_skipped"], 1)
        json.dumps(rep)

    def test_empty_body_is_not_an_error(self):
        # a Body with no features yet is shapeless by design: listed as a non-solid, never an unresolved error
        doc = App.newDocument("Itf_empty_body")
        try:
            asm = doc.addObject("Assembly::AssemblyObject", "Assembly")
            asm.addObject(doc.addObject("PartDesign::Body", "Body"))
            box = doc.addObject("Part::Box", "Box")
            asm.addObject(box)
            doc.recompute()
            rep = Interference.check(asm)
            self.assertEqual(rep["errors"], [])
            self.assertEqual([(e["label"], e["shape_type"]) for e in rep["skipped_non_solid"]], [("Body", "Empty")])
            asm.addObject(doc.addObject("Part::Box", "Fresh"))   # added, not recomputed: reported with a plain reason
            err = Interference.check(asm)["errors"]
            self.assertEqual([e["label"] for e in err], ["Fresh"])
            self.assertIn("not been recomputed", err[0]["reason"])
        finally:
            App.closeDocument(doc.Name)

    def test_verify_fails_on_unresolved_parts(self):
        from AgentCore import verify
        for name in ("link_deleted_target", "null_shape_part"):
            res = verify.run_checks(self.docs[name].Document, [{"check": "assembly_interference"}])["results"][0]
            self.assertEqual(res["status"], "ok", res)
            self.assertFalse(res["ok"], name)
            self.assertTrue(any("error" in v for v in res["details"]["violations"]), name)
        # a non-solid shape is listed but does not fail the check
        res = verify.run_checks(self.docs["face_wire_shell_sketch_listed"].Document,
                                [{"check": "assembly_interference"}])["results"][0]
        self.assertTrue(res["ok"], res)
        # a clearance-set selector naming an unresolved part is reported, not ok
        asm = self.docs["link_deleted_target"]
        rep = Interference.check_clearance_sets(asm, sets=[{"name": "s", "min_mm": 1.0, "pairs": [["Broken", "A"]]}])
        self.assertFalse(rep["ok"])
        self.assertIn("unresolved", rep["unresolved"][0]["error"])
        self.assertEqual(len(rep["errors"]), 1)

    def test_subassembly_through_plain_link_counted_once(self):
        from AgentCore import verify
        from AgentCore.verify import checks
        doc = App.newDocument("Itf_sublink")
        try:
            sub = doc.addObject("Assembly::AssemblyObject", "Sub")
            C.box(sub, "a")
            C.box(sub, "b", pos=(5, 0, 0))
            top = doc.addObject("Assembly::AssemblyObject", "Top")
            top.newObject("App::Link", "PL").LinkedObject = sub
            doc.recompute()
            self.assertEqual([o.Name for o in checks._top_assemblies(doc)], ["Top"])
            res = verify.run_checks(doc, [{"check": "assembly_interference"}])["results"][0]
            self.assertFalse(res["ok"])
            self.assertEqual(len(res["details"]["violations"]), 1)
            self.assertEqual(list(res["details"]["assemblies"]), ["Top"])
            # a stray link outside any assembly does not hide the sub-assembly
            doc2 = App.newDocument("Itf_sublink2")
            sub2 = doc2.addObject("Assembly::AssemblyObject", "Sub")
            doc2.addObject("App::Link", "Stray").LinkedObject = sub2
            doc2.recompute()
            self.assertEqual([o.Name for o in checks._top_assemblies(doc2)], ["Sub"])
            App.closeDocument(doc2.Name)
        finally:
            App.closeDocument(doc.Name)

    def test_ignore_entries_validated(self):
        asm = self.docs["ignore_listed_pair"]
        for bad in (["A", "B", "C"], ["A"], [[]], [("A", 3)]):
            with self.assertRaises(ValueError, msg=repr(bad)):
                Interference.check(asm, ignore=[bad])
        Interference.check(asm, ignore=["A", ("A", "B"), ["A", "B"]])

    def test_mutants_are_caught(self):
        self.assertGreaterEqual(len(MUTANTS), 10)
        small = [n for n, c in C.CASES.items() if not c.big]
        table = []
        for mname, (_inst, catcher) in MUTANTS.items():
            with self.subTest(mutant=mname), mutated(mname):
                failing = []
                for name in small:
                    try:
                        rep = self.run_case(name)
                        problems, _, _ = evaluate(rep, self.truths[name])
                    except Exception as exc:  # a crash also counts as a failing case
                        problems = [repr(exc)]
                    if problems:
                        failing.append(name)
                table.append((mname, catcher, failing))
                self.assertTrue(failing, "mutant %s survived" % mname)
                self.assertIn(catcher, failing, "mutant %s not caught by %s" % (mname, catcher))
        print("\n  mutants (%d), each: catching case / total failing cases" % len(table))
        for mname, catcher, failing in table:
            print("    %-40s %-34s %d" % (mname, catcher, len(failing)))
        # the unmutated corpus still passes after all patches were restored
        for name in small:
            self.assertEqual(evaluate(self.run_case(name), self.truths[name])[0], [], name)

    def test_speed_big_case(self):
        rep = self.run_case("big_grid_225")
        st = rep["stats"]
        print("\n  big case: %s" % json.dumps(st, sort_keys=True))
        self.assertLess(st["timings_s"]["total"], 30.0)
        self.assertGreaterEqual(st["broad_phase_discard"], 0.90)
        self.assertGreaterEqual(st["instances"], 200)
        self.assertEqual(evaluate(rep, self.truths["big_grid_225"])[0], [])

    def test_clearance_sets_survive_save_and_reopen(self):
        asm = self.docs["near_box_gap_1"]
        doc = asm.Document
        Interference.set_clearance_set(asm, "gearbox", 3.0, [("A", "B")])
        Interference.set_clearance_set(asm, "spare", 0.5, [("A", "B")])
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "sets.FCStd")
            doc.saveAs(path)
            name = doc.Name
            App.closeDocument(name)
            doc2 = App.openDocument(path)
            try:
                asm2 = doc2.getObject("Assembly")
                sets = Interference.get_clearance_sets(asm2)
                self.assertEqual([s["name"] for s in sets], ["gearbox", "spare"])
                rep = Interference.check_clearance_sets(asm2)
                self.assertFalse(rep["ok"])
                self.assertEqual(len(rep["violations"]), 1)
                v = rep["violations"][0]
                self.assertEqual(v["set"], "gearbox")
                self.assertAlmostEqual(v["distance_mm"], 1.0, delta=1e-6)
                self.assertEqual(v["required_mm"], 3.0)
                self.assertEqual({v["a"]["label"], v["b"]["label"]}, {"A", "B"})
                json.dumps(rep)
                # F2 verify loop cites the entities
                from AgentCore import verify
                out = verify.run_checks(doc2, [{"check": "clearance_sets"}])
                res = out["results"][0]
                self.assertEqual(res["status"], "ok")
                self.assertFalse(res["ok"])
                self.assertEqual(res["entities"], sorted({v["a"]["entity"], v["b"]["entity"]}))
                self.assertEqual(len(res["entities"]), 2)
                json.dumps(out)
                # removing the violated set makes the loop pass
                self.assertTrue(Interference.remove_clearance_set(asm2, "gearbox"))
                self.assertTrue(verify.run_checks(doc2, [{"check": "clearance_sets"}])["results"][0]["ok"])
                # an isolated worker process opens the saved file and reports the same
                doc2.saveAs(os.path.join(tmp, "sets2.FCStd"))
            finally:
                App.closeDocument(doc2.Name)
        # rebuild the closed case so later tests (and repeated runs) still find a document
        d = App.newDocument("Itf_near_box_gap_1")
        self.docs["near_box_gap_1"], self.truths["near_box_gap_1"] = C.build_case(d, "near_box_gap_1")

    def test_clearance_sets_in_isolated_worker(self):
        from AgentCore import verify
        asm = self.docs["near_box_gap_1e-2"]
        Interference.set_clearance_set(asm, "tight", 0.05, [("A", "B")])
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "w.FCStd")
            asm.Document.saveAs(path)
            with verify.Pool(size=1, timeout=120) as pool:
                out = pool.run(path, [{"check": "clearance_sets"},
                                      {"check": "assembly_interference", "clearance": 0.05}])
        r_sets, r_itf = out["results"]
        self.assertEqual(r_sets["status"], "ok", r_sets)
        self.assertFalse(r_sets["ok"])
        self.assertEqual(len(r_sets["entities"]), 2)
        self.assertEqual(r_itf["status"], "ok", r_itf)
        self.assertFalse(r_itf["ok"])  # the 0.01 mm gap is below the 0.05 clearance

    def test_verify_assembly_interference(self):
        from AgentCore import verify
        doc = self.docs["box_overlap_depth_1"].Document
        res = verify.run_checks(doc, [{"check": "assembly_interference"}])["results"][0]
        self.assertEqual(res["status"], "ok", res)
        self.assertFalse(res["ok"])
        self.assertEqual(len(res["entities"]), 2)
        clean = self.docs["touch_box_face_full"].Document
        res = verify.run_checks(clean, [{"check": "assembly_interference"}])["results"][0]
        self.assertTrue(res["ok"], res)
        res = verify.run_checks(clean, [{"check": "assembly_interference", "fail_on_touching": True}])["results"][0]
        self.assertFalse(res["ok"])

    def test_two_runs_identical(self):
        a = self.run_case("array_link_overlap")
        b = self.run_case("array_link_overlap")
        for r in (a, b):
            r["stats"].pop("timings_s")
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()


# ----------------------------------------------------- R160: crossings through torus segments

import math  # noqa: E402
import time  # noqa: E402

import Part  # noqa: E402

V = App.Vector
R1, R2 = 76.2, 30.1625       # bend radius and tube radius of the DN50 elbow segment used by the repair's oracle
NOTE_KEYS = {"class", "a", "b", "volume_mm3", "distance_mm", "points"}


def _torus_pair(angle3=90.0, tilt=0.0, off=0.0, gap=None, placed=False, torus_first=True, length=400.0):
    """(doc, assembly): a Part::Torus segment and a cylinder of the tube radius through its arc midpoint (Part-only).

    ``tilt`` turns the cylinder axis from the torus axis about the tangent; ``off`` shifts it sideways;
    ``gap`` (not None) instead stands the cylinder parallel to the torus axis beside the outer equator.
    """
    doc = App.newDocument("R160")
    asm = doc.addObject("Assembly::AssemblyObject", "Assembly")
    pa = asm.newObject("App::Part", "PartA") if placed else asm
    pb = asm.newObject("App::Part", "PartB") if placed else asm
    T = App.Placement(V(400, 300, -250), App.Rotation(V(1, 2, 3), 37)) if placed else App.Placement()
    if placed:
        pa.Placement = T
    phi = math.radians(angle3 / 2.0)
    M = V(R1 * math.cos(phi), R1 * math.sin(phi), 0)
    rh = V(math.cos(phi), math.sin(phi), 0)
    t = V(-math.sin(phi), math.cos(phi), 0)
    d = App.Rotation(t, tilt).multVec(V(0, 0, 1))
    ctr = M + t.cross(d).normalize() * off if off else M
    if gap is not None:
        d, ctr = V(0, 0, 1), M + rh * (2 * R2 + gap)

    def torus():
        o = pa.newObject("Part::Torus", "Torus")
        o.Radius1, o.Radius2, o.Angle1, o.Angle2, o.Angle3 = R1, R2, -180, 180, angle3
        return o

    def cylinder():
        o = pb.newObject("Part::Cylinder", "Cyl")
        o.Radius, o.Height = R2, length
        o.Placement = T.multiply(App.Placement(ctr - d * (length / 2), App.Rotation(V(0, 0, 1), d)))
        return o

    if torus_first:
        torus()
        cylinder()
    else:
        cylinder()
        torus()
    doc.recompute()
    return doc, asm


class TestInterferenceTorus(unittest.TestCase):
    """Repair R160: a solid crossing a torus segment is interfering, in both argument orders; the volume is absent."""

    def check(self, **kw):
        out = []
        for first in (True, False):
            doc, asm = _torus_pair(torus_first=first, **{k: v for k, v in kw.items() if k != "clearance"})
            try:
                out.append(Interference.check(asm, clearance=kw.get("clearance", 0.0)))
            finally:
                App.closeDocument(doc.Name)
        return out

    def assert_crossing(self, **kw):
        for rep in self.check(**kw):
            self.assertEqual(rep["errors"], [])
            self.assertEqual([p["class"] for p in rep["pairs"]], ["interfering"], rep["pairs"])
            self.assertIsNone(rep["pairs"][0]["volume_mm3"])
            self.assertIn("toroidal", rep["pairs"][0]["volume_note"])

    def test_offset_1e6_crossing(self):
        self.assert_crossing(off=1e-6)

    def test_tilt_45_crossing(self):
        self.assert_crossing(tilt=45.0)

    def test_radial_crossing(self):
        self.assert_crossing(tilt=90.0)

    def test_45_degree_segment_radial_crossing(self):
        self.assert_crossing(angle3=45.0, tilt=90.0)

    def test_placed_crossing(self):
        self.assert_crossing(tilt=45.0, placed=True)
        self.assert_crossing(off=1e-6, placed=True)

    def test_shallow_overlap_half_millimetre(self):
        self.assert_crossing(gap=-0.5)

    def test_tangent_is_touching_not_clashing(self):
        for g in (0.0, 1e-7):
            for rep in self.check(gap=g):
                self.assertEqual([p["class"] for p in rep["pairs"]], ["touching"], rep["pairs"])
                self.assertEqual(rep["pairs"][0]["volume_mm3"], 0.0)
                self.assertNotIn("volume_note", rep["pairs"][0])

    def test_clear_and_close(self):
        for rep in self.check(gap=5.0):
            self.assertEqual(rep["pairs"], [])
        for rep in self.check(gap=0.5, clearance=1.0):
            self.assertEqual([p["class"] for p in rep["pairs"]], ["close"])

    def test_report_row_keys_with_and_without_note(self):
        rep = self.check(tilt=45.0)[0]
        self.assertEqual(rep["schema"], "cadfork.assembly.interference/1")
        row = rep["pairs"][0]
        self.assertEqual(set(row), NOTE_KEYS | {"volume_note"})
        doc = App.newDocument("R160b")
        try:
            asm = doc.addObject("Assembly::AssemblyObject", "Assembly")
            a = asm.newObject("Part::Box", "A")
            b = asm.newObject("Part::Box", "B")
            a.Length = a.Width = a.Height = b.Length = b.Width = b.Height = 10
            b.Placement = App.Placement(V(5, 0, 0), App.Rotation())
            doc.recompute()
            plain = Interference.check(asm)["pairs"][0]
        finally:
            App.closeDocument(doc.Name)
        self.assertEqual(set(plain), NOTE_KEYS)
        self.assertAlmostEqual(plain["volume_mm3"], 500.0, delta=500e-6)

    def test_non_torus_volume_kept(self):
        doc = App.newDocument("R160c")
        try:
            asm = doc.addObject("Assembly::AssemblyObject", "Assembly")
            b = asm.newObject("Part::Box", "Box")
            b.Length = b.Width = b.Height = 40
            c = asm.newObject("Part::Cylinder", "Cyl")
            c.Radius, c.Height = 10.0, 100.0
            c.Placement = App.Placement(V(20, 20, -30), App.Rotation())
            doc.recompute()
            rep = Interference.check(asm)
        finally:
            App.closeDocument(doc.Name)
        self.assertEqual([p["class"] for p in rep["pairs"]], ["interfering"])
        self.assertAlmostEqual(rep["pairs"][0]["volume_mm3"], math.pi * 100 * 40, delta=1e-6 * math.pi * 4000)

    def test_panel_row_renders_none_volume(self):
        # the panel module needs FreeCADGui; its row builder calls Interference.volume_text, tested here
        rep = self.check(tilt=45.0)[0]
        self.assertEqual(Interference.volume_text(rep["pairs"][0]), "\u2014")
        row = dict(rep["pairs"][0], volume_mm3=12.5)
        self.assertEqual(Interference.volume_text(row), "12.500")
        self.assertEqual(Interference.volume_text(dict(row, **{"class": "touching"})), "-")

    def test_budget_constant_is_pinned(self):
        from AgentCore.verify import witness
        self.assertEqual(witness.BUDGET, 200000)

    def test_budget_exceeded_falls_back_to_boolean(self):
        from AgentCore.verify import witness
        saved = witness.BUDGET
        try:
            witness.BUDGET = 5
            for kw, want in (({"gap": 0.5, "clearance": 1.0}, ["close"]), ({"gap": 0.0}, ["touching"]),
                             ({"tilt": 45.0}, None)):  # the boolean alone misses this crossing: only "no errors row" is pinned
                for rep in self.check(**kw):
                    self.assertEqual(rep["errors"], [], kw)
                    if want is not None:
                        self.assertEqual([p["class"] for p in rep["pairs"]], want, kw)
        finally:
            witness.BUDGET = saved

    def test_unusable_boolean_gives_none_with_unusable_note(self):
        saved = Interference._core.common_volume
        try:
            Interference._core.common_volume = lambda a, b: -87000.0
            doc = App.newDocument("R160u")
            try:
                asm = doc.addObject("Assembly::AssemblyObject", "Assembly")
                a = asm.newObject("Part::Box", "A")
                b = asm.newObject("Part::Box", "B")
                a.Length = a.Width = a.Height = b.Length = b.Width = b.Height = 10
                b.Placement = App.Placement(V(5, 0, 0), App.Rotation())
                doc.recompute()
                rep = Interference.check(asm)
            finally:
                App.closeDocument(doc.Name)
            pair = rep["pairs"][0]
            self.assertEqual(pair["class"], "interfering")
            self.assertIsNone(pair["volume_mm3"])
            self.assertEqual(pair["volume_note"], Interference.UNUSABLE_NOTE)
            for rep in self.check(tilt=45.0):       # the torus crossing keeps the torus note
                self.assertEqual(rep["pairs"][0]["volume_note"], Interference.TORUS_NOTE)
        finally:
            Interference._core.common_volume = saved

    def test_details_line_for_none_volume(self):
        rec = self.check(tilt=45.0)[0]["pairs"][0]
        text = Interference.interfering_text(rec, "A / B")
        self.assertIn(rec["volume_note"], text)
        self.assertNotIn("share", text)
        self.assertIn("share 12.500", Interference.interfering_text(dict(rec, volume_mm3=12.5), "A / B"))

    def test_sphere_in_hollow_torus_bore_is_not_interfering(self):
        doc = App.newDocument("R160bore")
        try:
            asm = doc.addObject("Assembly::AssemblyObject", "Assembly")
            f = asm.newObject("Part::Feature", "Ring")
            f.Shape = Part.makeTorus(R1, R2, V(0, 0, 0), V(0, 0, 1), -180, 180, 360).cut(
                Part.makeTorus(R1, 26.2505, V(0, 0, 0), V(0, 0, 1), -180, 180, 360))
            s = asm.newObject("Part::Sphere", "Ball")
            s.Radius = 20.0
            s.Placement = App.Placement(V(R1, 0, 0), App.Rotation())
            doc.recompute()
            rep = Interference.check(asm)
        finally:
            App.closeDocument(doc.Name)
        self.assertEqual(rep["errors"], [])
        self.assertEqual([p["class"] for p in rep["pairs"]], [])


class TestInterferenceLargeFaceSharing(unittest.TestCase):
    """Large solids sharing a face are touching, quickly and without an errors row (verifier HIGH-1)."""

    def run_pair(self, size_a, size_b, pos_b):
        doc = App.newDocument("R160big")
        try:
            asm = doc.addObject("Assembly::AssemblyObject", "Assembly")
            for name, size, pos in (("A", size_a, (0, 0, 0)), ("B", size_b, pos_b)):
                o = asm.newObject("Part::Box", name)
                o.Length, o.Width, o.Height = size
                o.Placement = App.Placement(V(*pos), App.Rotation())
            doc.recompute()
            t = time.perf_counter()
            rep = Interference.check(asm)
            return rep, time.perf_counter() - t
        finally:
            App.closeDocument(doc.Name)

    def test_large_cubes_and_plates_touch(self):
        for sa, sb, pos in (((700,) * 3, (700,) * 3, (700, 0, 0)), ((1000,) * 3, (1000,) * 3, (1000, 0, 0)),
                            ((1200, 800, 20), (1200, 800, 20), (0, 0, 20))):
            rep, dt = self.run_pair(sa, sb, pos)
            self.assertEqual(rep["errors"], [], sa)
            self.assertEqual([p["class"] for p in rep["pairs"]], ["touching"], sa)
            self.assertLess(dt, 2.0, sa)
