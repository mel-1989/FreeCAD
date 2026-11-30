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

"""Tests for MoldAnalysis: parts built with a known answer (truth by construction)."""

import math
import os
import time
import unittest

import FreeCAD
import Part

import MoldAnalysis as MA

V = FreeCAD.Vector
Z = V(0, 0, 1)
T3 = math.tan(math.radians(3))


# ---------------------------------------------------------------------------
# parts
# ---------------------------------------------------------------------------


def _poly(pts, z):
    p = [V(x, y, z) for x, y in pts]
    return Part.makePolygon(p + [p[0]])


def _square(side, z, cx=15.0, cy=15.0):
    h = side / 2.0
    return _poly([(cx - h, cy - h), (cx + h, cy - h), (cx + h, cy + h), (cx - h, cy + h)], z)


def _frustum(side, height, deg=3.0, cx=15.0, cy=15.0):
    """Square frustum, wide end at z=0, every wall drafted ``deg`` degrees."""
    top = side - 2.0 * height * math.tan(math.radians(deg))
    return Part.makeLoft([_square(side, 0, cx, cy), _square(top, height, cx, cy)], True, True)


def _hexagon(apothem, z):
    r = apothem * 2.0 / math.sqrt(3.0)
    return _poly([(r * math.cos(k * math.pi / 3), r * math.sin(k * math.pi / 3)) for k in range(6)], z)


def _hex_frustum(side=10.0, height=15.0, deg=3.0):
    a = side * math.sqrt(3.0) / 2.0
    top = a - height * math.tan(math.radians(deg))
    return Part.makeLoft([_hexagon(a, 0), _hexagon(top, height)], True, True)


def _cup():
    """Upright undrafted cup: 30x30x20, 26x26 cavity of depth 18."""
    return Part.makeBox(30, 30, 20).cut(Part.makeBox(26, 26, 18, V(2, 2, 2)))


def _icup():
    """Inverted 3 degree cup, opening down at z=0, outer 30 mm square."""
    outer = _frustum(30, 20)
    cavity = Part.makeLoft([_square(26, -1), _square(26 - 2 * 19 * T3, 18)], True, True)
    return outer.cut(cavity)


def _boss_block():
    base = _frustum(60, 10, cx=30, cy=30)
    for x, y in ((15, 15), (45, 15), (30, 45)):
        base = base.fuse(Part.makeCone(5 + T3, 5 - 8 * T3, 9, V(x, y, 9)))
    return base.removeSplitter()


def _extrude_profile(pts, depth=10.0):
    """Closed (x, z) profile extruded along +Y."""
    wire = Part.makePolygon([V(x, 0, z) for x, z in pts] + [V(pts[0][0], 0, pts[0][1])])
    return Part.Face(wire).extrude(V(0, depth, 0))


def _snap_hook():
    return _extrude_profile(
        [(-10, 0), (10, 0), (10, 3), (2, 3), (2, 17), (5, 17), (5, 18), (2, 20), (-0, 20), (0, 3), (-10, 3)]
    )


def _t_slot():
    block = Part.makeBox(40, 40, 20, V(-20, 0, 0))
    stem = Part.makeBox(6, 60, 7, V(-3, -10, 14))
    bar = Part.makeBox(14, 60, 4, V(-7, -10, 10))
    return block.cut(stem).cut(bar)


def _window_cup():
    return _cup().cut(Part.makeBox(10, 5, 6, V(10, -1, 8)))


def _boss_under_overhang():
    plate = Part.makeBox(40, 40, 5)
    column = Part.makeBox(10, 40, 15, V(0, 0, 5))
    arm = Part.makeBox(30, 40, 5, V(10, 0, 15))
    boss = Part.makeCylinder(4, 6, V(25, 20, 5))
    return plate.fuse(column).fuse(arm).fuse(boss).removeSplitter()


def _groove_cup():
    return _cup().cut(Part.makeBox(28, 28, 3, V(1, 1, 10)))


def _bore_cup():
    return _cup().cut(Part.makeCylinder(3, 4, V(-1, 15, 10), V(1, 0, 0)))


def _grooved_shaft():
    shaft = Part.makeCylinder(10, 40)
    ring = Part.makeCylinder(12, 4, V(0, 0, 18)).cut(Part.makeCylinder(8, 4, V(0, 0, 18)))
    return shaft.cut(ring)


def _hundred_face_part():
    plate = _frustum(100, 10, cx=50, cy=50)
    for k in range(47):
        x, y = 10 + 13 * (k % 7), 10 + 13 * (k // 7)
        plate = plate.fuse(Part.makeCone(3.0, 3.0 - 2.0 * T3, 2.0, V(x, y, 10)))
    return plate.removeSplitter()


def _face_at(shape, point):
    """1-based index of the unique face of ``shape`` through ``point``."""
    hits = [
        i
        for i, f in enumerate(shape.Faces, start=1)
        if Part.Vertex(point).distToShape(f)[0] < 1e-6
    ]
    assert len(hits) == 1, (point, hits)
    return hits[0]


def _placed(shape, pull):
    m = shape.copy()
    axis, base, angle = V(1, 2, -1), V(0.3, 1.0, 2.0), 37.0
    m.rotate(base, axis, angle)
    m.translate(V(3.0, -4.0, 7.5))
    return m, FreeCAD.Rotation(axis, angle).multVec(pull)


def _brep(shape):
    return shape.exportBrepToString()


# ---------------------------------------------------------------------------
# tests
# ---------------------------------------------------------------------------


class TestMoldAnalysis(unittest.TestCase):
    def _report(self, shape, pull=Z, **kw):
        return MA.draft_report(shape, pull, **kw)

    def _by_class(self, rep):
        out = {}
        for r in rep:
            out.setdefault(r["cls"], []).append(r["index"])
        return out

    # check 1: draft classes ------------------------------------------------
    def test_box_draft_classes(self):
        box = Part.makeBox(10, 10, 10)
        rep = self._report(box)
        self.assertEqual(len(rep), 6)
        top = _face_at(box, V(5, 5, 10))
        bottom = _face_at(box, V(5, 5, 0))
        for r in rep:
            self.assertGreaterEqual(r["samples"], 1)
            if r["index"] == top:
                self.assertEqual(r["cls"], "positive")
                self.assertAlmostEqual(r["min"], 90.0, delta=1e-6)
                self.assertAlmostEqual(r["max"], 90.0, delta=1e-6)
            elif r["index"] == bottom:
                self.assertEqual(r["cls"], "negative")
                self.assertAlmostEqual(r["min"], -90.0, delta=1e-6)
            else:
                self.assertEqual(r["cls"], "vertical")
                self.assertAlmostEqual(r["min"], 0.0, delta=1e-6)
                self.assertAlmostEqual(r["max"], 0.0, delta=1e-6)

    def test_known_draft_cone_and_loft(self):
        for deg in (3.0, 7.0):
            r2 = 5.0 - 10.0 * math.tan(math.radians(deg))
            cone = Part.makeCone(5.0, r2, 10.0)
            walls = [r for r in self._report(cone) if abs(r["max"]) < 89]
            self.assertEqual(len(walls), 1)
            self.assertAlmostEqual(walls[0]["min"], deg, delta=1e-6)
            self.assertAlmostEqual(walls[0]["max"], deg, delta=1e-6)
            loft = _frustum(10.0, 10.0, deg)
            walls = [r for r in self._report(loft) if abs(r["max"]) < 89]
            self.assertEqual(len(walls), 4)
            for w in walls:
                self.assertAlmostEqual(w["min"], deg, delta=1e-6)
                self.assertAlmostEqual(w["max"], deg, delta=1e-6)

    def test_classes_follow_min_draft(self):
        cone7 = Part.makeCone(5.0, 5.0 - 10.0 * math.tan(math.radians(7.0)), 10.0)
        loft3 = _frustum(10.0, 10.0, 3.0)
        for shape, deg in ((cone7, 7.0), (loft3, 3.0)):
            for md, expect in ((1.0, "positive"), (3.0, "positive" if deg >= 3.0 else "vertical"),
                               (5.0, "positive" if deg >= 5.0 else "vertical"), (8.0, "vertical")):
                walls = [r for r in self._report(shape, min_draft=md) if abs(r["max"]) < 89]
                self.assertTrue(all(w["cls"] == expect for w in walls), (deg, md, walls))

    def test_cylinder_vertical_and_sphere_mixed(self):
        cyl = self._report(Part.makeCylinder(5, 10))
        self.assertEqual(sorted(r["cls"] for r in cyl), ["negative", "positive", "vertical"])
        sph = self._report(Part.makeSphere(5))
        self.assertEqual(len(sph), 1)
        self.assertEqual(sph[0]["cls"], "mixed")
        self.assertLess(sph[0]["min"], -60)
        self.assertGreater(sph[0]["max"], 60)

    def test_reversed_face_flips_sign(self):
        loft = _frustum(10.0, 10.0, 3.0)
        for face in loft.Faces:
            rev = face.copy()
            rev.reverse()
            a = MA._samples(face, 4, 4)
            b = MA._samples(rev, 4, 4)
            da = MA.SA.draft_angle(face, a[0][0], a[0][1], Z)
            db = MA.SA.draft_angle(rev, b[0][0], b[0][1], Z)
            self.assertAlmostEqual(da, -db, delta=1e-9)

    # check 2: every face reported -------------------------------------------
    def _assert_all_faces_sampled(self, shape):
        rep = MA.draft_report(shape, Z)
        self.assertEqual([r["index"] for r in rep], list(range(1, len(shape.Faces) + 1)))
        for r, face in zip(rep, shape.Faces):
            self.assertGreaterEqual(r["samples"], 1)
            for _u, _v, _n, pt in MA._samples(face, 10, 10):
                self.assertLess(Part.Vertex(pt).distToShape(face)[0], 1e-7)

    def test_annular_face_reported(self):
        self._assert_all_faces_sampled(_cup())
        thin = Part.makeBox(40, 40, 5).cut(Part.makeBox(39.0, 39.0, 5, V(0.5, 0.5, 0)))
        rep = MA.draft_report(thin, Z, nu=3, nv=3)
        self.assertTrue(all(r["samples"] >= 1 for r in rep))

    def test_face_with_many_holes_reported(self):
        plate = Part.makeBox(100, 100, 5)
        for i in range(10):
            for j in range(10):
                plate = plate.cut(Part.makeCylinder(3.2, 5, V(5 + 10 * i, 5 + 10 * j, 0)))
        self._assert_all_faces_sampled(plate)

    def test_sliver_face_reported(self):
        wedge = _extrude_profile([(0, 0), (100, 0), (100, 0.02)], 5.0)
        self._assert_all_faces_sampled(wedge)

    def test_tessellation_fallback_gives_a_sample(self):
        face = _cup().Faces[0]
        pt = MA._tessellation_point(face)
        self.assertIsNotNone(pt)
        self.assertLess(Part.Vertex(face.valueAt(*pt)).distToShape(face)[0], 1e-7)

    # check 3: undercuts ----------------------------------------------------------
    def _undercut(self, shape, pull=Z):
        return MA.undercut_faces(shape, pull)["undercut"]

    def test_undercut_free_parts(self):
        for shape in (_cup(), _icup(), _boss_block(), _hex_frustum(), Part.makeBox(5, 6, 7)):
            self.assertEqual(self._undercut(shape), [])

    def test_internal_groove(self):
        s = _groove_cup()
        self.assertEqual(len(s.Faces), 21)
        expect = sorted(
            _face_at(s, p)
            for p in (V(1.5, 15, 10), V(1.5, 15, 13), V(1, 15, 11.5), V(29, 15, 11.5),
                      V(15, 1, 11.5), V(15, 29, 11.5))
        )
        self.assertEqual(self._undercut(s), expect)

    def test_side_bore(self):
        s = _bore_cup()
        self.assertEqual(self._undercut(s), [_face_at(s, V(1, 15, 13))])

    def test_external_groove_on_shaft(self):
        s = _grooved_shaft()
        expect = sorted(_face_at(s, p) for p in (V(8, 0, 20), V(9, 0, 18), V(9, 0, 22)))
        self.assertEqual(self._undercut(s), expect)

    def test_snap_hook(self):
        s = _snap_hook()
        expect = sorted(_face_at(s, p) for p in (V(3, 5, 17), V(2, 5, 10), V(6, 5, 3)))
        self.assertEqual(self._undercut(s), expect)

    def test_t_slot(self):
        s = _t_slot()
        expect = sorted(
            _face_at(s, p)
            for p in (V(-5, 20, 14), V(5, 20, 14), V(-7, 20, 12), V(7, 20, 12), V(0, 20, 10))
        )
        self.assertEqual(self._undercut(s), expect)

    def test_side_window(self):
        s = _window_cup()
        expect = sorted(
            _face_at(s, p) for p in (V(15, 1, 14), V(15, 1, 8), V(10, 1, 11), V(20, 1, 11))
        )
        self.assertEqual(self._undercut(s), expect)

    def test_boss_under_overhang(self):
        s = _boss_under_overhang()
        expect = sorted(
            _face_at(s, p)
            for p in (V(30, 5, 15), V(20, 5, 5), V(10, 5, 10), V(25 + 4, 20, 8), V(25, 20, 11))
        )
        self.assertEqual(self._undercut(s), expect)

    def test_blocked_fractions(self):
        rep = MA.undercut_faces(_cup(), Z)
        self.assertEqual(len(rep["faces"]), 11)
        for f in rep["faces"]:
            self.assertTrue(0.0 <= f["blocked_plus"] <= 1.0)
            self.assertTrue(0.0 <= f["blocked_minus"] <= 1.0)
        top = _face_at(_cup(), V(1, 1, 20))
        self.assertEqual(rep["faces"][top - 1]["blocked_plus"], 0.0)
        self.assertEqual(rep["faces"][top - 1]["blocked_minus"], 1.0)

    # check 4: parting line ---------------------------------------------------------
    def _line(self, shape, pull=Z, **kw):
        return MA.parting_line(shape, pull, **kw)

    def test_parting_inverted_cup(self):
        s = _icup()
        r = self._line(s)
        self.assertEqual(len(r["edges"]), 4)
        self.assertEqual(len(r["wires"]), 1)
        self.assertEqual(r["closed"], [True])
        self.assertEqual(r["planar"], [True])
        self.assertAlmostEqual(r["length"][0], 120.0, delta=1e-6 * 120)
        for i in r["edges"]:
            e = s.Edges[i - 1]
            self.assertAlmostEqual(e.CenterOfMass.z, 0.0, delta=1e-9)

    def test_parting_block_with_bosses(self):
        r = self._line(_boss_block())
        self.assertEqual(len(r["edges"]), 4)
        self.assertEqual(r["closed"], [True])
        self.assertAlmostEqual(r["length"][0], 240.0, delta=1e-6 * 240)

    def test_parting_drafted_cylinder(self):
        cone = Part.makeCone(10.0, 10.0 - 20.0 * T3, 20.0)
        r = self._line(cone)
        self.assertEqual(len(r["edges"]), 1)
        self.assertEqual((r["closed"], r["planar"]), ([True], [True]))
        self.assertAlmostEqual(r["length"][0], 2 * math.pi * 10.0, delta=1e-6 * 62.8)

    def test_parting_undrafted_has_none(self):
        for s in (_cup(), Part.makeCylinder(5, 10)):
            r = self._line(s)
            self.assertEqual((r["edges"], r["wires"], r["closed"], r["planar"], r["length"]),
                             ([], [], [], [], []))

    def test_parting_other_drafted_parts(self):
        hexa = self._line(_hex_frustum(10.0, 15.0))
        self.assertEqual(len(hexa["edges"]), 6)
        self.assertEqual((hexa["closed"], hexa["planar"]), ([True], [True]))
        self.assertAlmostEqual(hexa["length"][0], 60.0, delta=1e-6 * 60)
        sq = self._line(_frustum(40, 12))
        self.assertEqual(len(sq["edges"]), 4)
        self.assertAlmostEqual(sq["length"][0], 160.0, delta=1e-6 * 160)

    def test_two_separate_chains(self):
        two = Part.makeCompound([_frustum(20, 10, cx=10, cy=10), _frustum(30, 10, cx=100, cy=10)])
        r = self._line(two)
        self.assertEqual(len(r["wires"]), 2)
        self.assertEqual(r["closed"], [True, True])
        self.assertEqual(sorted(round(x, 6) for x in r["length"]), [80.0, 120.0])

    def test_seam_edges_never_parting(self):
        cone = Part.makeCone(10.0, 10.0 - 20.0 * T3, 20.0)
        seams = [
            i for i, e in enumerate(cone.Edges, start=1)
            if len(cone.ancestorsOfType(e, Part.Face)) == 1
        ]
        self.assertTrue(seams)
        self.assertFalse(set(seams) & set(MA.parting_edges(cone, Z)))

    # R140: tests that pin the branches the first round left unexercised ------------
    def test_edge_sign_test_needs_all_three_samples(self):
        # A sphere cap cut by a plane tilted 20 degrees: the sphere reads 0, 70, 0 degrees at
        # 1/4, 1/2, 3/4 of the shared circle and the plane reads -20, so only the middle passes.
        s = math.sin(math.radians(20.0))
        n = V(math.sqrt(1.0 - s * s), 0, s)
        half = Part.makeBox(40, 40, 20, V(-20, -20, 0))
        rot = FreeCAD.Rotation(V(0, 0, 1), n)
        half.rotate(V(0, 0, 0), rot.Axis, math.degrees(rot.Angle))
        cap = Part.makeSphere(10).common(half)
        shared = [e for e in cap.Edges if len(cap.ancestorsOfType(e, Part.Face)) == 2]
        self.assertEqual(len(shared), 1)
        d = [MA._edge_drafts(f, shared[0], Z) for f in MA._edge_faces(cap, shared[0])]
        ok = [(x >= 1.0 and y <= -1.0) or (x <= -1.0 and y >= 1.0) for x, y in zip(*d)]
        self.assertTrue(ok[1])
        self.assertFalse(all(ok))
        self.assertEqual(MA.parting_edges(cap, Z), [])

    def test_tiny_pull_still_finds_undercuts(self):
        s = _groove_cup()
        expect = MA.undercut_faces(s, Z)["undercut"]
        self.assertEqual(len(expect), 6)
        self.assertEqual(MA.undercut_faces(s, V(0, 0, 0.01))["undercut"], expect)
        self.assertEqual(MA.undercut_faces(s, V(0, 0, 1e-6))["undercut"], expect)

    def test_stepped_rim_chains_are_open(self):
        s = _icup().cut(Part.makeBox(30, 50, 5, V(15, -10, -1)))
        r = self._line(s)
        self.assertEqual(len(r["wires"]), 2)
        self.assertEqual(r["closed"], [False, False])
        self.assertEqual(r["planar"], [True, True])

    def test_curved_rim_is_not_planar(self):
        # Drafted cup whose rim follows a cylinder of radius 200 (axis along Y).
        cyl = Part.makeCylinder(200, 40, V(15, -5, 200), V(0, 1, 0))
        s = _icup().common(cyl)
        r = self._line(s)
        self.assertEqual(len(r["wires"]), 1)
        self.assertEqual(r["closed"], [True])
        self.assertEqual(r["planar"], [False])

    def test_fillet_only_rim_has_no_parting_edge(self):
        # Documented limit: a rim made of fillets reads mixed, so no edge changes sign.
        self.assertEqual(MA.parting_edges(Part.makeSphere(5), Z), [])

    def test_hairline_tube_faces_all_sampled(self):
        tube = Part.makeCylinder(5, 10).cut(Part.makeCylinder(5 - 2e-5, 10))
        rep = MA.draft_report(tube, Z)
        self.assertEqual(len(rep), len(tube.Faces))
        self.assertTrue(all(r["samples"] >= 1 for r in rep))

    def test_hits_within_a_tenth_of_a_millimetre_block(self):
        # Two 0.02 mm fins 0.05 mm apart: every hit of a ray from the strip between them lies
        # within 0.1 mm of its start, and the strip is still an undercut.
        body = Part.makeBox(10, 10, 10)
        low = Part.makeBox(10, 10, 0.02, V(10, 0, 5))
        high = Part.makeBox(10, 10, 0.02, V(10, 0, 5.07))
        s = body.fuse(low).fuse(high).removeSplitter()
        expect = sorted(_face_at(s, p) for p in (V(10, 5, 5.045), V(15, 5, 5.02), V(15, 5, 5.07)))
        self.assertEqual(MA.undercut_faces(s, Z)["undercut"], expect)

    # check 5: placement ---------------------------------------------------------------
    def _fixtures(self):
        return {
            "cup": _cup(), "icup": _icup(), "bosses": _boss_block(), "groove": _groove_cup(),
            "bore": _bore_cup(), "hook": _snap_hook(), "tslot": _t_slot(), "hex": _hex_frustum(),
            "cone": Part.makeCone(10.0, 10.0 - 20.0 * T3, 20.0), "box": Part.makeBox(5, 6, 7),
        }

    def test_placement_invariance(self):
        for name, shape in self._fixtures().items():
            moved, pull = _placed(shape, Z)
            a, b = MA.draft_report(shape, Z), MA.draft_report(moved, pull)
            self.assertEqual([r["cls"] for r in a], [r["cls"] for r in b], name)
            self.assertEqual(MA.undercut_faces(shape, Z)["undercut"],
                             MA.undercut_faces(moved, pull)["undercut"], name)
            la, lb = self._line(shape), self._line(moved, pull)
            self.assertEqual(la["edges"], lb["edges"], name)
            for x, y in zip(la["length"], lb["length"]):
                self.assertAlmostEqual(x, y, delta=1e-9 * y)

    # check 6: pull reversal ------------------------------------------------------------
    def test_pull_reversal(self):
        swap = {"positive": "negative", "negative": "positive", "vertical": "vertical", "mixed": "mixed"}
        for name, shape in self._fixtures().items():
            a, b = MA.draft_report(shape, Z), MA.draft_report(shape, V(0, 0, -1))
            for x, y in zip(a, b):
                self.assertEqual(swap[x["cls"]], y["cls"], name)
                self.assertAlmostEqual(x["min"], -y["max"], delta=1e-9)
                self.assertAlmostEqual(x["max"], -y["min"], delta=1e-9)
            self.assertEqual(MA.parting_edges(shape, Z), MA.parting_edges(shape, V(0, 0, -1)), name)

    def test_pull_is_normalised(self):
        s = _icup()
        self.assertEqual(MA.draft_report(s, V(0, 0, 7.0)), MA.draft_report(s, Z))
        self.assertEqual(MA.parting_edges(s, V(0, 0, 0.01)), MA.parting_edges(s, Z))
        self.assertEqual(MA.undercut_faces(_groove_cup(), V(0, 0, 5.0)),
                         MA.undercut_faces(_groove_cup(), Z))

    # check 7: errors ---------------------------------------------------------------------
    def test_errors(self):
        box = Part.makeBox(1, 1, 1)
        for fn in (MA.draft_report, MA.undercut_faces, MA.parting_edges, MA.parting_line):
            with self.assertRaises(ValueError):
                fn(box, V(0, 0, 0))
            with self.assertRaises(ValueError):
                fn(Part.makeBox(1, 1, 1).Faces[0], Z)
            with self.assertRaises(ValueError):
                fn(Part.makeLine(V(0, 0, 0), V(1, 0, 0)), Z)

    def test_compound_of_two_solids(self):
        comp = Part.makeCompound([Part.makeBox(10, 10, 10), Part.makeBox(10, 10, 10, V(30, 0, 0))])
        rep = MA.draft_report(comp, Z)
        self.assertEqual(len(rep), 12)
        self.assertEqual(MA.undercut_faces(comp, Z)["undercut"], [])
        self.assertEqual(MA.parting_line(comp, Z)["edges"], [])

    # check 8: speed ----------------------------------------------------------------------
    def test_speed_hundred_faces(self):
        s = _hundred_face_part()
        self.assertEqual(len(s.Faces), 100)
        t0 = time.time()
        MA.draft_report(s, Z)
        t1 = time.time()
        MA.undercut_faces(s, Z)
        t2 = time.time()
        self.assertLess(t1 - t0, 2.0)
        self.assertLess(t2 - t1, 10.0)

    # check 9: no side effects --------------------------------------------------------------
    def test_inputs_unchanged_and_no_document(self):
        before_docs = set(FreeCAD.listDocuments())
        for name, shape in self._fixtures().items():
            before = _brep(shape)
            MA.draft_report(shape, Z)
            MA.undercut_faces(shape, Z)
            MA.parting_line(shape, Z)
            self.assertEqual(before, _brep(shape), name)
        self.assertEqual(before_docs, set(FreeCAD.listDocuments()))

    def test_module_source_has_no_document_calls(self):
        with open(MA.__file__, encoding="utf-8") as f:
            src = f.read()
        for word in ("addObject", "newDocument", "Proxy", "FeaturePython"):
            self.assertNotIn(word, src)
        self.assertIn("SPDX-License-Identifier: LGPL-2.1-or-later", src)
        self.assertNotIn("/" + "Users/", src)
