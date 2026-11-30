# SPDX-License-Identifier: LGPL-2.1-or-later

# ***************************************************************************
# *                                                                         *
# *   This program is free software; you can redistribute it and/or modify  *
# *   it under the terms of the GNU Lesser General Public License (LGPL)    *
# *   as published by the Free Software Foundation; either version 2 of     *
# *   the License, or (at your option) any later version.                   *
# *   for detail see the LICENCE text file.                                 *
# *                                                                         *
# *   This program is distributed in the hope that it will be useful,       *
# *   but WITHOUT ANY WARRANTY; without even the implied warranty of        *
# *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the         *
# *   GNU Library General Public License for more details.                  *
# *                                                                         *
# *   You should have received a copy of the GNU Library General Public     *
# *   License along with this program; if not, write to the Free Software   *
# *   Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA  02111-1307  *
# *   USA                                                                   *
# *                                                                         *
# ***************************************************************************

"""Tests for MoldSideAction: parts built with a known answer (truth by construction)."""

import json
import math
import os
import subprocess
import tempfile
import time
import unittest

import FreeCAD
import Part

import MoldSideAction as MS

V = FreeCAD.Vector
Z = V(0, 0, 1)


def _cup():
    return Part.makeBox(30, 30, 20).cut(Part.makeBox(26, 26, 18, V(2, 2, 2)))


def _bore(r=3.0, centre=V(-1, 15, 10), axis=V(1, 0, 0), length=4.0):
    return _cup().cut(Part.makeCylinder(r, length, centre, axis))


def _window():
    return _cup().cut(Part.makeBox(4, 10, 6, V(-1, 10, 8)))


def _turned(shape, deg=17.0):
    return shape.rotated(V(15, 15, 0), Z, deg)


def _bore30():
    a = math.radians(30)
    return _cup().cut(Part.makeCylinder(3, 14, V(-4, 15, 10), V(math.cos(a), math.sin(a), 0)))


def _t_slot():
    slot = Part.makeBox(10, 32, 10, V(15, -1, 10)).fuse(Part.makeBox(30, 32, 6, V(5, -1, 4)))
    return Part.makeBox(40, 30, 20).cut(slot).removeSplitter()


def _blind_slot():
    cut = Part.makeBox(10, 31, 10, V(15, -1, 10)).fuse(Part.makeBox(30, 31, 6, V(5, -1, 4)))
    return Part.makeBox(40, 30, 20).cut(cut.cut(Part.makeBox(50, 3, 50, V(-5, 27, -5))))


def _two_bores():
    return _bore().cut(Part.makeCylinder(2, 4, V(27, 15, 12), V(1, 0, 0)))


def _hook():
    return (
        Part.makeBox(12, 30, 4)
        .fuse(Part.makeBox(4, 30, 20, V(4, 0, 4)))
        .fuse(Part.makeBox(4, 30, 4, V(8, 0, 18)))
    ).removeSplitter()


def _shaft_groove():
    ring = Part.makeCylinder(12, 5, V(0, 0, 15)).cut(Part.makeCylinder(7, 5, V(0, 0, 15)))
    return Part.makeCylinder(10, 40).cut(ring)


def _boss_overhang():
    return (
        Part.makeBox(40, 20, 4)
        .fuse(Part.makeBox(4, 20, 24))
        .fuse(Part.makeBox(32, 20, 4, V(4, 0, 20)))
        .fuse(Part.makeCylinder(3, 16, V(20, 10, 4)))
    ).removeSplitter()


def _groove_cup():
    return _cup().cut(Part.makeBox(28, 28, 3, V(1, 1, 10)))


def _void():
    return Part.makeBox(40, 40, 20).cut(Part.makeBox(10, 10, 6, V(15, 15, 7)))


def _void_pin():
    return _void().cut(Part.makeCylinder(1, 30, V(-5, 20, 10), V(1, 0, 0)))


def _angle(d):
    return math.degrees(math.atan2(d.y, d.x)) % 360.0


def _brep(shape):
    return shape.exportBrepToString()


def _escapes(shape, start, d):
    """Own ray test: does the ray from ``start`` along ``d`` meet material?"""
    length = 1.1 * shape.BoundBox.DiagonalLength
    seg = Part.LineSegment(start, start + d * length).toShape()
    sec = shape.section(seg)
    pts = [v.Point for v in sec.Vertexes]
    for e in sec.Edges:
        pts += [e.valueAt(e.FirstParameter), e.valueAt(e.LastParameter)]
    return all((p - start).Length < 1e-6 for p in pts)


class TestMoldSideAction(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.groove = _groove_cup()
        t0 = time.time()
        cls.groove_result = MS.side_actions(cls.groove, Z)
        cls.groove_time = time.time() - t0

    def _only(self, shape, pull=Z, **kw):
        res = MS.side_actions(shape, pull, **kw)
        self.assertEqual(res["count"], 1)
        self.assertEqual(len(res["groups"]), 1)
        return res["groups"][0]

    # -- one direction ------------------------------------------------------

    def test_side_bore_and_window_release_along_minus_x(self):
        for part in (_bore(), _window()):
            g = self._only(part)
            self.assertEqual(g["kind"], "external")
            self.assertLess((g["directions"][0] - V(-1, 0, 0)).Length, 1e-6)
            self.assertAlmostEqual(g["extent"], 2.0, delta=0.01)
            self.assertAlmostEqual(g["travel"], 3.0, delta=1e-9)
            self.assertEqual(g["faces"], sorted(g["faces"]))

    def test_clearance_is_added_to_travel_only(self):
        g = self._only(_bore(), clearance=2.5)
        self.assertAlmostEqual(g["travel"], g["extent"] + 2.5, delta=1e-9)
        self.assertAlmostEqual(g["extent"], 2.0, delta=0.01)
        g0 = self._only(_bore(), clearance=0.0)
        self.assertAlmostEqual(g0["travel"], g0["extent"], delta=1e-9)

    def test_through_slot_ties_break_to_the_smaller_angle(self):
        g = self._only(_t_slot())
        self.assertEqual(g["kind"], "external")
        free = [round(_angle(d)) for d in g["free"]]
        self.assertIn(90, free)
        self.assertIn(270, free)
        self.assertAlmostEqual(_angle(g["directions"][0]), 90.0, delta=1e-6)
        self.assertAlmostEqual(g["extent"], 30.0, delta=0.05)

    def test_pull_sign_flips_the_frame_and_the_tie_break(self):
        g = self._only(_t_slot(), pull=V(0, 0, -1))
        self.assertEqual(g["kind"], "external")
        self.assertLess((g["directions"][0] - V(0, -1, 0)).Length, 1e-6)
        bore = self._only(_bore(), pull=V(0, 0, -1))
        self.assertLess((bore["directions"][0] - V(-1, 0, 0)).Length, 1e-6)

    def test_blind_slot_has_one_free_direction(self):
        g = self._only(_blind_slot())
        self.assertEqual(g["kind"], "external")
        self.assertLess((g["directions"][0] - V(0, -1, 0)).Length, 1e-6)
        self.assertAlmostEqual(g["extent"], 27.0, delta=0.05)
        for d in g["free"]:
            self.assertGreater(_angle(d), 0.0)
            self.assertGreater(min(abs(_angle(d) - 90.0), 360 - abs(_angle(d) - 90.0)), 45.0)
        self.assertTrue(any((d - V(0, -1, 0)).Length < 1e-6 for d in g["free"]))

    def test_hook_releases_sideways_by_the_barb_width(self):
        g = self._only(_hook())
        self.assertEqual(g["kind"], "external")
        self.assertLess((g["directions"][0] - V(1, 0, 0)).Length, 1e-6)
        self.assertAlmostEqual(g["extent"], 4.0, delta=0.01)

    # -- lifter and tie-break corners (R143: each pins one product mutant) ----

    def test_groove_cup_upside_down_is_still_internal(self):
        part = _groove_cup().rotated(V(0, 0, 10), V(1, 0, 0), 180)
        g = self._only(part)
        self.assertEqual(g["kind"], "internal")
        self.assertAlmostEqual(g["extent"], 1.0, delta=0.01)
        self.assertGreater(len(g["directions"]), 0)

    def test_groove_with_thin_wall_left_needs_the_longer_lift(self):
        part = _cup().cut(Part.makeBox(28, 28, 3, V(0.2, 0.2, 10)))
        g = self._only(part)
        self.assertEqual(g["kind"], "internal")
        self.assertAlmostEqual(g["extent"], 2.0, delta=0.01)

    def test_corner_notch_picks_the_smaller_extent_not_the_first_free(self):
        g = self._only(_cup().cut(Part.makeBox(11, 5, 6, V(-1, -1, 8))))
        self.assertEqual(g["kind"], "external")
        self.assertLess((g["directions"][0] - V(0, -1, 0)).Length, 1e-6)
        self.assertAlmostEqual(g["extent"], 4.0, delta=0.01)
        self.assertTrue(any((d - V(-1, 0, 0)).Length < 1e-6 for d in g["free"]))

    def test_sample_stride_keeps_every_group_sampled(self):
        g = self._only(_groove_cup(), nu=7)
        self.assertEqual(g["kind"], "internal")
        self.assertAlmostEqual(g["extent"], 1.0, delta=0.01)
        self.assertGreater(g["samples"], 100)

    def test_n_dirs_sets_the_candidate_fan(self):
        for n in (10, 24):
            g = self._only(_shaft_groove(), n_dirs=n)
            self.assertEqual(g["kind"], "external_split")
            step = 360.0 / n
            for d in g["directions"]:
                k = _angle(d) / step
                self.assertAlmostEqual(k, round(k), delta=1e-6, msg="n_dirs=%d angle %g" % (n, _angle(d)))

    # -- derived candidates -------------------------------------------------

    def test_turned_bore_needs_the_derived_direction(self):
        g = self._only(_turned(_bore()))
        self.assertEqual(g["kind"], "external")
        self.assertAlmostEqual(math.radians(_angle(g["directions"][0])), math.radians(197.0), delta=1e-6)
        self.assertAlmostEqual(g["extent"], 2.0, delta=0.01)
        # a uniform fan of 24 alone (no derived directions) has no 197 degree member
        self.assertTrue(all(abs(_angle(d) - 197.0) > 1e-3 for d in [
            V(math.cos(math.radians(15 * k)), math.sin(math.radians(15 * k)), 0) for k in range(24)]))

    def test_bore_at_thirty_degrees(self):
        g = self._only(_bore30())
        self.assertEqual(g["kind"], "external")
        self.assertAlmostEqual(_angle(g["directions"][0]), 210.0, delta=1e-4)
        self.assertAlmostEqual(g["extent"], 5.773, delta=0.01)

    def test_two_bores_are_two_groups_by_face_index(self):
        res = MS.side_actions(_two_bores(), Z)
        self.assertEqual(res["count"], 2)
        a, b = res["groups"]
        self.assertLess(a["faces"][0], b["faces"][0])
        self.assertLess((a["directions"][0] - V(-1, 0, 0)).Length, 1e-6)
        self.assertLess((b["directions"][0] - V(1, 0, 0)).Length, 1e-6)
        self.assertAlmostEqual(a["extent"], 2.0, delta=0.01)
        self.assertAlmostEqual(b["extent"], 2.0, delta=0.01)

    # -- split, lifter, none ------------------------------------------------

    def test_ring_groove_and_boss_split_into_slides(self):
        for part in (_shaft_groove(), _boss_overhang()):
            g = self._only(part)
            self.assertEqual(g["kind"], "external_split")
            self.assertTrue(2 <= len(g["directions"]) <= 4)
            self.assertEqual(g["free"], [])
            self.assertAlmostEqual(g["travel"], g["extent"] + 1.0, delta=1e-9)
            work = part.copy()
            from MoldAnalysis import _samples

            for i in g["faces"]:
                for _u, _v, n, pt in _samples(work.Faces[i - 1], 3, 3):
                    start = pt + n * 1e-4
                    self.assertTrue(any(_escapes(work, start, d) for d in g["directions"]))

    def test_internal_groove_gets_a_lifter_within_the_time_bar(self):
        g = self.groove_result["groups"][0]
        self.assertEqual(g["kind"], "internal")
        self.assertAlmostEqual(g["extent"], 1.0, delta=0.25)
        self.assertAlmostEqual(g["travel"], g["extent"] + 1.0, delta=1e-9)
        self.assertTrue(1 <= len(g["directions"]) <= 8)
        for d in g["directions"]:
            self.assertAlmostEqual(d.dot(Z), 0.0, delta=1e-9)
            self.assertAlmostEqual(d.Length, 1.0, delta=1e-9)
        self.assertEqual(g["free"], [])
        self.assertLess(self.groove_time, 20.0)

    def test_turned_groove_still_a_lifter(self):
        g = self._only(_turned(_groove_cup()))
        self.assertEqual(g["kind"], "internal")
        self.assertAlmostEqual(g["extent"], 1.0, delta=0.25)

    def test_closed_void_and_pin_hole_void_have_no_release(self):
        for part in (_void(), _void_pin()):
            res = MS.side_actions(part, Z)
            self.assertGreaterEqual(res["count"], 1)
            for g in res["groups"]:
                self.assertEqual(g["kind"], "none")
                self.assertIsNone(g["travel"])
                self.assertIsNone(g["extent"])
                self.assertEqual(g["directions"], [])

    def test_open_cup_has_no_groups(self):
        self.assertEqual(MS.side_actions(_cup(), Z), {"groups": [], "count": 0})

    # -- placement, sampling, errors ----------------------------------------

    def test_placement_and_reversed_pull(self):
        m = FreeCAD.Placement(V(7, -3, 11), FreeCAD.Rotation(V(1, 2, 3), 40)).toMatrix()
        for part in (_bore(), _bore30()):
            base = self._only(part)
            moved = part.copy()
            moved.transformShape(m)
            rot = FreeCAD.Rotation(V(1, 2, 3), 40)
            g = self._only(moved, pull=rot.multVec(Z))
            self.assertEqual(g["kind"], base["kind"])
            self.assertEqual(g["faces"], base["faces"])
            self.assertAlmostEqual(g["extent"], base["extent"], delta=1e-6 * base["extent"])
            self.assertLess((g["directions"][0] - rot.multVec(base["directions"][0])).Length, 1e-6)
        rev = self._only(_bore(), pull=V(0, 0, -1))
        self.assertLess((rev["directions"][0] - V(-1, 0, 0)).Length, 1e-6)

    def test_max_samples_subsamples_but_never_skips(self):
        g = self._only(_window(), max_samples=5)
        self.assertLessEqual(g["samples"], 5)
        self.assertGreaterEqual(g["samples"], 1)
        self.assertEqual(g["kind"], "external")
        full = self._only(_window())
        self.assertEqual(full["samples"], 36)

    def test_bad_arguments_raise_and_leave_the_input_alone(self):
        part = _bore()
        before = _brep(part)
        for pull in (V(0, 0, 0), V(float("nan"), 0, 1), V(float("inf"), 0, 1)):
            with self.assertRaises(ValueError):
                MS.side_actions(part, pull)
        for kw in ({"clearance": -1.0}, {"clearance": float("nan")}, {"nu": 0}, {"n_dirs": 0},
                   {"max_samples": 0}):
            with self.assertRaises(ValueError):
                MS.side_actions(part, Z, **kw)
        with self.assertRaises(ValueError):
            MS.side_actions(part.Faces[0], Z)
        with self.assertRaises(ValueError):
            MS.side_actions(Part.Shape(), Z)
        MS.side_actions(part, Z)
        self.assertEqual(before, _brep(part))

    # -- feature ------------------------------------------------------------

    def test_feature_report_shape_and_failure(self):
        doc = FreeCAD.newDocument("SideActionFeature")
        try:
            src = doc.addObject("Part::Feature", "Src")
            src.Shape = _hook()
            f = MS.makeSideActions(src, Z, clearance=2.0)
            self.assertEqual(f.TypeId, "Part::FeaturePython")
            doc.recompute()
            self.assertTrue(f.isValid())
            self.assertNotIn("Invalid", f.State)
            expect = MS.side_actions(src.Shape, Z, clearance=2.0)
            rep = json.loads(f.Report)
            self.assertEqual(rep["count"], expect["count"])
            self.assertEqual(rep["groups"][0]["faces"], expect["groups"][0]["faces"])
            self.assertEqual(rep["groups"][0]["kind"], "external")
            self.assertAlmostEqual(rep["groups"][0]["travel"], expect["groups"][0]["travel"], delta=1e-12)
            self.assertAlmostEqual(rep["groups"][0]["directions"][0][0], 1.0, delta=1e-9)
            g = expect["groups"][0]
            sweeps = [src.Shape.Faces[i - 1].extrude(g["directions"][0] * g["travel"]) for i in g["faces"]]
            vol = sum(abs(s.Volume) for s in sweeps)
            got = sum(abs(c.Volume) for c in f.Shape.childShapes())
            self.assertEqual(len(f.Shape.childShapes()), len(sweeps))
            self.assertAlmostEqual(got, vol, delta=1e-9 * max(vol, 1.0))
            self.assertGreater(vol, 1.0)
            # a closed void gives an empty shape; a face source makes the feature invalid
            src2 = doc.addObject("Part::Feature", "Void")
            src2.Shape = _void()
            f2 = MS.makeSideActions(src2, Z)
            src3 = doc.addObject("Part::Feature", "FaceOnly")
            src3.Shape = _bore().Faces[0]
            f3 = MS.makeSideActions(src3, Z)
            doc.recompute()
            self.assertTrue(f2.isValid())
            self.assertEqual(len(f2.Shape.Solids) + len(f2.Shape.Faces), 0)
            self.assertFalse(f3.isValid())
            count = len(doc.Objects)
            with self.assertRaises(ValueError):
                MS.makeSideActions(src, V(0, 0, 0), doc=doc)
            with self.assertRaises(ValueError):
                MS.makeSideActions(src, Z, clearance=-1.0, doc=doc)
            self.assertEqual(count, len(doc.Objects))
        finally:
            FreeCAD.closeDocument(doc.Name)

    def test_feature_goes_into_the_source_container(self):
        doc = FreeCAD.newDocument("SideActionNested")
        try:
            part = doc.addObject("App::Part", "Holder")
            part.Placement = FreeCAD.Placement(V(100, 0, 0), FreeCAD.Rotation(Z, 90))
            src = doc.addObject("Part::Feature", "Src")
            src.Shape = _hook()
            part.addObject(src)
            f = MS.makeSideActions(src, Z, clearance=2.0)
            self.assertIs(f.getParentGeoFeatureGroup(), part)
            doc.recompute()
            self.assertTrue(f.isValid())
            expect = MS.side_actions(src.Shape, Z, clearance=2.0)
            self.assertEqual(json.loads(f.Report)["count"], expect["count"])
            self.assertGreater(len(f.Shape.childShapes()), 0)
            root = doc.addObject("Part::Feature", "RootSrc")
            root.Shape = _hook()
            g = MS.makeSideActions(root, Z)
            self.assertIsNone(g.getParentGeoFeatureGroup())
        finally:
            FreeCAD.closeDocument(doc.Name)

    def test_feature_in_a_body_source_goes_to_the_body_container(self):
        doc = FreeCAD.newDocument("SideActionBody")
        try:
            part = doc.addObject("App::Part", "Holder")
            body = doc.addObject("PartDesign::Body", "Body")
            part.addObject(body)
            sk = body.newObject("Sketcher::SketchObject", "Sketch")
            for a, b in ((V(0, 0, 0), V(10, 0, 0)), (V(10, 0, 0), V(10, 10, 0)), (V(10, 10, 0), V(0, 10, 0)), (V(0, 10, 0), V(0, 0, 0))):
                sk.addGeometry(Part.LineSegment(a, b))
            pad = body.newObject("PartDesign::Pad", "Pad")
            pad.Profile = sk
            pad.Length = 5
            doc.recompute()
            f = MS.makeSideActions(body, Z)
            self.assertIs(f.getParentGeoFeatureGroup(), part)
            self.assertNotIn(f, body.Group)
        finally:
            FreeCAD.closeDocument(doc.Name)

    def test_feature_survives_save_and_reopen(self):
        doc = FreeCAD.newDocument("SideActionSave")
        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, "sa.FCStd")
        try:
            src = doc.addObject("Part::Feature", "Src")
            src.Shape = _t_slot()
            f = MS.makeSideActions(src, Z)
            doc.recompute()
            vol = f.Shape.Volume
            doc.saveAs(path)
        finally:
            FreeCAD.closeDocument(doc.Name)
        script = (
            "import FreeCAD\n"
            "d = FreeCAD.openDocument(%r)\n"
            "o = d.getObject('SideActions')\n"
            "assert o.Proxy is not None, 'proxy not restored'\n"
            "assert d.recompute() >= 0\n"
            "assert o.isValid()\n"
            "print('VOL', o.Shape.Volume)\n" % path
        )
        cmd = os.path.join(FreeCAD.getHomePath(), "bin", "FreeCADCmd")
        if not os.path.exists(cmd):
            self.skipTest("no FreeCADCmd next to the home path")
        sp = os.path.join(tmp, "reopen.py")
        with open(sp, "w") as fh:
            fh.write(script)
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", FREECAD_USER_HOME=tmp)
        out = subprocess.run([cmd, sp], env=env, capture_output=True, text=True, timeout=120)
        text = out.stdout + out.stderr
        self.assertIn("VOL", text, text)
        got = float([l for l in text.splitlines() if l.startswith("VOL")][0].split()[1])
        self.assertLess(abs(got - vol) / vol, 1e-12)
