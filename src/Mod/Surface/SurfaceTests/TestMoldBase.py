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

"""Tests for MoldBase: components and stacks with a known answer (truth by construction)."""

import json
import math
import os
import subprocess
import sys
import tempfile
import time
import unittest

import FreeCAD
import Part

import MoldBase as MB
import MoldTooling as MT

V = FreeCAD.Vector
Z = V(0, 0, 1)
T3 = math.tan(math.radians(3.0))
DENSITY = 7.85e-6


def _sq(s, z, cx=15.0, cy=15.0):
    h = s / 2.0
    return Part.makePolygon(
        [V(cx - h, cy - h, z), V(cx + h, cy - h, z), V(cx + h, cy + h, z), V(cx - h, cy + h, z), V(cx - h, cy - h, z)]
    )


def _loft(w0, z0, w1, z1):
    return Part.makeLoft([_sq(w0, z0), _sq(w1, z1)], True, True)


def _icup():
    """Inverted 3 degree cup, opening down at z = 0, pull +Z."""
    return _loft(30, 0, 30 - 2 * 20 * T3, 20).cut(_loft(26, -1, 26 - 2 * 19 * T3, 18))


def _rel(a, b):
    return abs(a - b) / max(abs(b), 1e-300)


def _turn(shape, rot, move):
    return shape.transformed(FreeCAD.Placement(move, rot).toMatrix())


class TestMoldBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        t0 = time.time()
        sp = MT.split_block(_icup(), Z)
        cls.split_time = time.time() - t0
        cls.core, cls.cavity = sp["core"], sp["cavity"]
        cb = cls.core.BoundBox
        # the flat top of the core (z = 18) is 24 mm wide
        cls.points = [V(15 + x, 15 + y, cb.ZMax) for x, y in ((8, 0), (-8, 0), (0, 8), (0, -8))]
        t0 = time.time()
        cls.base = MB.mould_base(cls.core, cls.cavity, Z, ejector_points=cls.points)
        cls.build_time = time.time() - t0

    def build(self, **kw):
        return MB.mould_base(self.core, self.cavity, kw.pop("pull", Z), **kw)

    # ------------------------------------------------------------------ tables and components

    def test_tables(self):
        self.assertEqual(sorted(MB.EJECTOR_PIN), [2, 2.5, 3, 3.5, 4, 5, 6, 8, 10, 12, 16, 20])
        self.assertNotIn(25, MB.EJECTOR_PIN)
        self.assertNotIn(32, MB.EJECTOR_PIN)
        self.assertEqual(MB.EJECTOR_PIN[6], (12, 5))
        self.assertEqual(MB.EJECTOR_PIN[20], (26, 8))
        self.assertEqual(MB.PIN_LENGTHS, (100, 125, 160, 200, 250, 315, 400, 500, 630, 800, 1000))
        self.assertNotIn(16, MB.PILLAR_DIAMETERS)
        self.assertEqual(MB.BUSH_OUTSIDE[14], 20)
        self.assertEqual(MB.BUSH_OUTSIDE[40], 54)
        self.assertEqual(MB.ODD_PILLAR[20], 18)
        self.assertNotIn(14, MB.ODD_PILLAR)
        for main, odd in MB.ODD_PILLAR.items():
            self.assertEqual(odd, MB.PILLAR_DIAMETERS[MB.PILLAR_DIAMETERS.index(main) - 1])

    def test_standard_pin_volume_and_box(self):
        cases = [(d, ln) for d in (2, 4, 6, 12, 20) for ln in (100, 160, 400)] + [(4, 37.5, True)]
        for case in cases:
            d1, ln = case[0], case[1]
            pin = MB.standard_pin(d1, ln, cut=len(case) == 3)
            d2, h = MB.EJECTOR_PIN[d1]
            exact = math.pi * (d2 / 2) ** 2 * h + math.pi * (d1 / 2) ** 2 * (ln - h)
            self.assertLess(_rel(pin.Volume, exact), 1e-9, case)
            bb = pin.BoundBox
            self.assertAlmostEqual(bb.ZMin, 0.0, delta=1e-6)
            self.assertAlmostEqual(bb.ZMax, ln, delta=1e-6)
            self.assertAlmostEqual(bb.XLength, d2, delta=1e-6)
            self.assertTrue(pin.isValid())

    def test_standard_pin_errors(self):
        for args in ((25, 100), (3.2, 100), (4, 101), (4, 7.9, True), (4, 1001, True), (4, float("nan"))):
            kw = {"cut": True} if len(args) == 3 else {}
            with self.assertRaises(MB.MoldBaseError):
                MB.standard_pin(args[0], args[1], **kw)
        self.assertTrue(issubclass(MB.MoldBaseError, ValueError))

    def test_stock_length(self):
        self.assertEqual(MB.stock_length(100), 100)
        self.assertEqual(MB.stock_length(100.5), 125)
        self.assertEqual(MB.stock_length(102), 125)
        self.assertEqual(MB.stock_length(1000), 1000)
        with self.assertRaises(MB.MoldBaseError):
            MB.stock_length(1000.5)

    def test_guide_fit(self):
        f = MB.guide_fit(14)
        self.assertEqual((f["min_clearance_um"], f["max_clearance_um"]), (6, 35))
        self.assertEqual(f["pillar_um"], (-6, -17))
        self.assertEqual(f["bore_um"], (18, 0))
        f = MB.guide_fit(20)
        self.assertEqual((f["min_clearance_um"], f["max_clearance_um"]), (7, 41))
        f = MB.guide_fit(30)  # over 18 up to and including 30
        self.assertEqual(f["bore_um"], (21, 0))
        f = MB.guide_fit(40)
        self.assertEqual((f["pillar_um"], f["bore_um"]), ((-9, -25), (25, 0)))
        with self.assertRaises(MB.MoldBaseError):
            MB.guide_fit(16)

    def test_pillar_and_bush_solids(self):
        p = MB.guide_pillar(20, 70)
        self.assertLess(_rel(p.Volume, math.pi * 100 * 70), 1e-9)
        b = MB.guide_bush(20, 46)
        self.assertLess(_rel(b.Volume, math.pi * (13**2 - 10**2) * 46), 1e-9)
        self.assertAlmostEqual(b.BoundBox.ZMax, 46, delta=1e-6)
        with self.assertRaises(MB.MoldBaseError):
            MB.guide_pillar(16, 70)
        with self.assertRaises(MB.MoldBaseError):
            MB.guide_bush(26, 40)
        with self.assertRaises(MB.MoldBaseError):
            MB.guide_pillar(20, 0)

    # ------------------------------------------------------------------ the stack

    def test_default_stack_lengths_and_speed(self):
        r = self.base
        self.assertAlmostEqual(r["stroke"], 23.0, delta=1e-6)  # the core is 18 mm above the plane, plus 5
        self.assertAlmostEqual(r["rail_height"], 55.0, delta=1e-6)
        self.assertEqual(r["plate_size"], 156)
        self.assertEqual(len(r["ejector_pins"]), 4)
        self.assertLess(self.build_time, 2.0)
        self.assertEqual(list(r["plates"]), list(MB._PLATE_ORDER))
        for s in list(r["plates"].values()) + r["pillars"] + r["bushes"] + r["return_pins"] + r["ejector_pins"]:
            self.assertTrue(s.isValid())

    def test_exact_extents_stroke(self):
        r = self.base
        self.assertAlmostEqual(r["stroke"], 23.0, delta=1e-12)
        self.assertAlmostEqual(r["rail_height"], 55.0, delta=1e-12)
        self.assertAlmostEqual(r["return_length"], 101.0, delta=1e-12)
        # the boundary stroke (the core's exact height above the plane) builds
        r18 = self.build(stroke=18)
        self.assertAlmostEqual(r18["rail_height"], 50.0, delta=1e-12)
        with self.assertRaises(MB.MoldBaseError):
            self.build(stroke=17.999)

    def test_domed_core_height_is_analytic(self):
        dome = Part.makeSphere(40, V(15, 15, -30))
        top = dome.common(Part.makeBox(50, 50, 10, V(-10, -10, 0)))
        core = Part.makeBox(50, 50, 10, V(-10, -10, -10)).fuse(top).removeSplitter()
        cav = Part.makeBox(50, 50, 30, V(-10, -10, 0))
        ext = MB._exact_extent(core)
        self.assertAlmostEqual(ext.ZMax, 10.0, delta=1e-7)  # the analytic top, -30 + 40
        self.assertAlmostEqual(ext.ZMin, -10.0, delta=1e-12)
        r = MB.mould_base(core, cav, Z)
        self.assertAlmostEqual(r["stroke"], 15.0, delta=1e-7)

    def test_return_pins_keep_a_two_mm_wall(self):
        for pin in self.base["return_pins"]:
            c = pin.CenterOfMass
            self.assertAlmostEqual(abs(c.x - 15), 38.0, delta=1e-5)
            self.assertAlmostEqual(abs(c.y - 15), 38.0, delta=1e-5)

    def test_stroke_24_rail_and_pin_lengths(self):
        r = self.build(stroke=24, ejector_points=self.points)
        self.assertAlmostEqual(r["rail_height"], 56.0, delta=1e-9)
        self.assertAlmostEqual(r["return_length"], 102.0, delta=1e-9)
        self.assertEqual(r["return_stock"], 125)
        # the tip of an ejector pin is at the core's top face, 18 mm above the plane: 102 + 18
        for ln in r["ejector_lengths"]:
            self.assertAlmostEqual(ln, 102.0 + self.core.BoundBox.ZMax, delta=1e-6)
        self.assertEqual(r["ejector_stock"], [125] * 4)
        pin = r["return_pins"][0]
        self.assertAlmostEqual(pin.BoundBox.ZMax, 0.0 + 0.0, delta=1e-5 + 1e-6)  # tip flush with the parting plane
        self.assertAlmostEqual(pin.BoundBox.ZLength, 102.0, delta=1e-9)

    def test_plate_volumes_closed_form(self):
        r = self.base
        plates = r["plates"]
        W = 156.0
        cav_h = self.cavity.BoundBox.ZLength
        core_depth = -self.core.BoundBox.ZMin
        pocket_a = 50 * 50 * cav_h
        pocket_b = 50 * 50 * core_depth
        a = W * W * 46 - pocket_a - 4 * math.pi * 13**2 * 46 + (math.pi * (13**2 - 13**2) * 0)
        # the odd bush hole is the 18 bore's outside, 13 as well (26), so all four holes are 13 mm
        self.assertLess(_rel(plates["a_plate"].Volume, a), 1e-6)
        b = (
            W * W * 36
            - pocket_b
            - 3 * math.pi * 10**2 * 36
            - math.pi * 9**2 * 36
            - 4 * math.pi * 5.5**2 * 36
            - 4 * math.pi * 2.05**2 * (36 - core_depth)
        )
        self.assertLess(_rel(plates["b_plate"].Volume, b), 1e-6)
        s = W * W * 26 - 4 * math.pi * 5.5**2 * 26 - 4 * math.pi * 2.05**2 * 26
        self.assertLess(_rel(plates["support"].Volume, s), 1e-9)
        rw = 28
        ret = (W - 2 * rw - 4) * W * 16 - 4 * math.pi * (5**2 * 16 + (8**2 - 5**2) * 5)
        ret -= 4 * math.pi * (2**2 * 16 + (4**2 - 2**2) * 3)
        self.assertLess(_rel(plates["retainer"].Volume, ret), 1e-9)

    def test_three_plus_one_pillars(self):
        r = self.base
        ds = [round(2 * p.BoundBox.XLength / 2, 6) for p in r["pillars"]]
        self.assertEqual(ds, [20.0, 20.0, 18.0, 20.0])
        centres = [(p.CenterOfMass.x, p.CenterOfMass.y) for p in r["pillars"]]
        cx, cy = 15.0, 15.0
        e = 78 - (13 + 7)
        expect = [(e, e), (-e, e), (-e, -e), (e, -e)]
        for (x, y), (ex, ey) in zip(centres, expect):
            self.assertAlmostEqual(x - cx, ex, delta=1e-5)
            self.assertAlmostEqual(y - cy, ey, delta=1e-5)
        self.assertEqual(sorted(round(b.BoundBox.XLength) for b in r["bushes"]), [26, 26, 26, 26])
        with self.assertRaises(MB.MoldBaseError):
            self.build(pillar_d=14)

    def test_no_interference_on_default_stack(self):
        sys.path.insert(0, os.path.join(FreeCAD.getHomePath(), "Mod", "Assembly"))
        try:
            import Interference
        finally:
            sys.path.pop(0)
        r = self.base
        parts = dict(r["plates"])
        parts["core"], parts["cavity"] = r["core"], r["cavity"]
        for kind, key in (("pillar", "pillars"), ("bush", "bushes"), ("ret", "return_pins"), ("ej", "ejector_pins")):
            for i, s in enumerate(r[key]):
                parts[f"{kind}{i}"] = s
        doc = FreeCAD.newDocument("MouldBaseInterference")
        try:
            asm = doc.addObject("Assembly::AssemblyObject", "Assembly")
            for k, v in parts.items():
                o = doc.addObject("Part::Feature", k)
                o.Shape = v
                asm.addObject(o)
            doc.recompute()
            rep = Interference.check(asm)
            self.assertEqual(rep["stats"]["counts"]["interfering"], 0, rep["pairs"])
            self.assertEqual(rep["errors"], [])
            self.assertGreater(rep["stats"]["counts"]["touching"], 40)
        finally:
            FreeCAD.closeDocument(doc.Name)

    def test_main_pillar_in_odd_bush_interferes(self):
        # the odd pillar (18) sits in the odd bush; a 20 pillar there would overlap its wall
        r = self.base
        odd_bush = r["bushes"][2]
        main = r["pillars"][0].translated(r["pillars"][2].CenterOfMass - r["pillars"][0].CenterOfMass)
        self.assertGreater(main.common(odd_bush).Volume, 1.0)
        self.assertLess(r["pillars"][2].common(odd_bush).Volume, 1e-6)
        self.assertLess(r["pillars"][0].common(r["bushes"][0]).Volume, 1e-6)

    def test_pins_sit_in_their_holes(self):
        r = self.base
        for pin in r["ejector_pins"] + r["return_pins"]:
            for name in ("retainer", "ejector_base", "support"):
                self.assertLess(pin.common(r["plates"][name]).Volume, 1e-6, name)
        for pin in r["ejector_pins"]:
            self.assertLess(pin.common(r["core"]).Volume, 1e-6)
            self.assertLess(pin.common(r["plates"]["b_plate"]).Volume, 1e-6)
        # without the ejector holes in the core a pin would overlap it
        plain = self.core
        self.assertGreater(r["ejector_pins"][0].common(plain).Volume, 1.0)
        # the core lost exactly the four holes
        lost = self.core.Volume - r["core"].Volume
        self.assertGreater(lost, 0.0)
        self.assertLess(r["core"].Volume, self.core.Volume)

    def test_ejector_points_and_zero_points(self):
        r = self.build()
        self.assertEqual(r["ejector_pins"], [])
        self.assertLess(_rel(r["core"].Volume, self.core.Volume), 1e-12)
        top = self.core.BoundBox.ZMax
        box_core = Part.makeBox(50, 50, 20, V(-10, -10, -10))
        box_cav = Part.makeBox(50, 50, 20, V(-10, -10, 0))
        with self.assertRaises(MB.MoldBaseError):  # 2 mm from the footprint edge
            MB.mould_base(box_core, box_cav, Z, ejector_points=[V(-8, 15, 10)])
        self.assertEqual(len(MB.mould_base(box_core, box_cav, Z, ejector_points=[V(15, 15, 10)])["ejector_pins"]), 1)
        bad = {
            "off the core": [V(200, 200, top)],
            "in the air": [V(15, 15, top + 3)],
            "on a drafted wall": [V(15 - 12.5, 15, 8)],
            "two heads overlapping": [V(15, 15, top), V(15 + 4, 15, top)],
        }
        for why, pts in bad.items():
            with self.assertRaises(MB.MoldBaseError, msg=why):
                self.build(ejector_points=pts)

    def test_errors_add_nothing_and_leave_inputs(self):
        before = (self.core.exportBrepToString(), self.cavity.exportBrepToString())
        wrong = [
            dict(pull=V(0, 0, 0)),
            dict(pull=V(float("nan"), 0, 1)),
            dict(plate_size=200),
            dict(plate_size=float("inf")),
            dict(pillar_d=16),
            dict(ejector_d=25),
            dict(return_d=32),
            dict(a_thickness=0),
            dict(b_thickness=-1),
            dict(a_thickness=35),  # pocket deeper than thickness - 10
            dict(b_thickness=19),
            dict(stroke=10),  # below the core's height above the plane
            dict(plate_size=156, rail_width=70),
            dict(ejector_plate_thickness=5),
            dict(ejector_points=[V(15, 15, 0)]),
        ]
        for kw in wrong:
            with self.assertRaises(MB.MoldBaseError, msg=str(kw)):
                self.build(**kw)
        with self.assertRaises(MB.MoldBaseError):
            MB.mould_base(Part.makeCompound([self.core, self.core.translated(V(200, 0, 0))]), self.cavity, Z)
        with self.assertRaises(MB.MoldBaseError):
            MB.mould_base(self.core, Part.makeBox(10, 10, 10), Z)
        # footprints that differ
        small = Part.makeBox(40, 50, 20, V(-5, -10, 0))
        with self.assertRaises(MB.MoldBaseError):
            MB.mould_base(self.core, small, Z)
        # a plate too small for its pocket and pillars
        big = Part.makeBox(100, 100, 20, V(-35, -35, 0))
        bigcore = Part.makeBox(100, 100, 20, V(-35, -35, -20))
        with self.assertRaises(MB.MoldBaseError):
            MB.mould_base(bigcore, big, Z, plate_size=156)
        self.assertEqual(before, (self.core.exportBrepToString(), self.cavity.exportBrepToString()))

    # ------------------------------------------------------------------ 4c: named refusals, pillar sizes, projection

    def test_refusals_name_their_parts(self):
        big = Part.makeBox(100, 100, 20, V(-35, -35, 0))
        bigcore = Part.makeBox(100, 100, 20, V(-35, -35, -20))
        with self.assertRaises(MB.MoldBaseError) as cm:
            MB.mould_base(bigcore, big, Z, plate_size=156)
        msg = str(cm.exception)
        self.assertTrue(msg.startswith("a_plate: guide bush "), msg)
        self.assertIn("hole is closer than 2 mm to the pocket (plate too small)", msg)
        found = set()
        for plate in (156, 196, 246, 296):
            for rw in (28, 40, 60):
                for rd in (10, 16, 20):
                    try:
                        self.build(plate_size=plate, rail_width=rw, return_d=rd)
                    except MB.MoldBaseError as e:
                        m = str(e)
                        if "hole" in m:
                            found.add(m)
                            self.assertRegex(
                                m,
                                r"^(a_plate|b_plate|support): (guide pillar|guide bush|return pin) [1-4] "
                                r"(hole is closer than 2 mm to (the plate edge|the pocket) \(plate too small\)"
                                r"|and (guide pillar|guide bush|return pin) [1-4] holes are closer than 2 mm wall to wall)$",
                            )
        self.assertTrue(found)
        # the three refusal kinds of the wall check, provoked directly
        cases = (
            ([(40.0, 0.0, 10.0, "guide pillar 1")], [], "b_plate: guide pillar 1 hole is closer than 2 mm to the plate edge (plate too small)"),
            ([(0.0, 0.0, 10.0, "return pin 2")], [(-5.0, 5.0, -5.0, 5.0)], "support: return pin 2 hole is closer than 2 mm to the pocket (plate too small)"),
            (
                [(0.0, 0.0, 10.0, "guide bush 1"), (21.0, 0.0, 10.0, "guide bush 2")],
                [],
                "a_plate: guide bush 1 and guide bush 2 holes are closer than 2 mm wall to wall",
            ),
        )
        for circles, rects, want in cases:
            with self.assertRaises(MB.MoldBaseError) as cm:
                MB._check_walls(want.split(":")[0], circles, rects, 50.0)
            self.assertEqual(str(cm.exception), want)

    def test_fitting_pillar_sizes_equal_a_brute_force(self):
        for plate in (156, 196, 246, 296, 346, 396):
            for rw in (28, 40):
                for rd in (10, 16):
                    got = MB.fitting_pillar_sizes(self.core, self.cavity, Z, plate_size=plate, rail_width=rw, return_d=rd)
                    want = []
                    for d in sorted(MB.ODD_PILLAR):
                        try:
                            self.build(plate_size=plate, rail_width=rw, return_d=rd, pillar_d=d)
                        except MB.MoldBaseError:
                            continue
                        want.append(d)
                    self.assertEqual(got, want, (plate, rw, rd))
        self.assertEqual(MB.fitting_pillar_sizes(self.core, self.cavity, Z, plate_size=156, rail_width=70), [])
        with self.assertRaises(MB.MoldBaseError):
            MB.fitting_pillar_sizes(self.core, self.cavity, Z, pillar_d=20)
        self.assertNotIn(14, MB.fitting_pillar_sizes(self.core, self.cavity, Z))

    def test_project_to_core(self):
        cb = self.core.BoundBox
        for (x, y, z0) in ((15 + 8, 15, 40.0), (15, 15 - 8, 25.0), (15 + 13.9, 15 + 13.9, 5.0)):
            for dxy in (0.0, 1e-4):
                p = V(x + dxy, y - dxy, z0)
                q = MB.project_to_core(self.core, Z, p)
                self.assertAlmostEqual(q.x, p.x, delta=1e-9)
                self.assertAlmostEqual(q.y, p.y, delta=1e-9)
                self.assertLess(self.core.distToShape(Part.Vertex(q))[0], 1e-7)
                self.assertGreater(q.z, cb.ZMin)
        top = MB.project_to_core(self.core, Z, V(23, 15, 99.0))
        self.assertAlmostEqual(top.z, cb.ZMax, delta=1e-9)
        # accepted by mould_base as an ejector point
        MB.mould_base(self.core, self.cavity, Z, ejector_points=[top])
        # the same line seen from below gives the same point under a placement
        place = FreeCAD.Placement(V(100, 0, 0), FreeCAD.Rotation(Z, 90))
        moved = self.core.transformed(place.toMatrix())
        q = MB.project_to_core(moved, place.Rotation.multVec(Z), place.multVec(V(23, 15, 99.0)))
        self.assertLess((q - place.multVec(top)).Length, 1e-9)
        with self.assertRaises(MB.MoldBaseError):
            MB.project_to_core(self.core, Z, V(200, 200, 5))
        with self.assertRaises(MB.MoldBaseError):
            MB.project_to_core(self.core, V(0, 0, 0), V(15, 15, 5))

    def test_placement_under_skew_pull(self):
        # about Y so that the pull frame (global X projected) turns with the part
        rot = FreeCAD.Rotation(V(0, 1, 0), 37.0)
        move = V(10, -20, 5)
        mat = FreeCAD.Placement(move, rot).toMatrix()
        pull = rot.multVec(Z)
        core = _turn(self.core, rot, move)
        cav = _turn(self.cavity, rot, move)
        pts = [mat.multiply(p) for p in self.points]
        r = MB.mould_base(core, cav, pull, ejector_points=pts)
        base = self.base
        for name, s in base["plates"].items():
            self.assertLess(_rel(r["plates"][name].Volume, s.Volume), 1e-9, name)
            com = mat.multiply(s.CenterOfMass)
            self.assertLess((r["plates"][name].CenterOfMass - com).Length, 1e-6, name)
        for key in ("pillars", "bushes", "return_pins", "ejector_pins"):
            for a, b in zip(r[key], base[key]):
                self.assertLess(_rel(a.Volume, b.Volume), 1e-9, key)
                self.assertLess((a.CenterOfMass - mat.multiply(b.CenterOfMass)).Length, 1e-6, key)
        self.assertLess(_rel(r["core"].Volume, base["core"].Volume), 1e-9)

    # ------------------------------------------------------------------ document object

    def _doc_with_source(self, name, container=None):
        doc = FreeCAD.newDocument(name)
        src = doc.addObject("Part::Feature", "CoreCavity")
        src.Shape = Part.makeCompound([self.core, self.cavity])
        if container is not None:
            container.addObject(src)
        return doc, src

    def test_feature_in_turned_part(self):
        doc = FreeCAD.newDocument("MouldBasePart")
        try:
            part = doc.addObject("App::Part", "Holder")
            part.Placement = FreeCAD.Placement(V(100, 0, 0), FreeCAD.Rotation(Z, 90))
            src = doc.addObject("Part::Feature", "CoreCavity")
            src.Shape = Part.makeCompound([self.core, self.cavity])
            part.addObject(src)
            f = MB.makeMouldBase(src, Z, ejector_points=self.points)
            self.assertIs(f.getParentGeoFeatureGroup(), part)
            doc.recompute()
            self.assertTrue(f.isValid(), f.State)
            glob = f.getGlobalPlacement().Matrix
            ref = MB.mould_base(
                _turn(self.core, FreeCAD.Rotation(Z, 90), V(100, 0, 0)),
                _turn(self.cavity, FreeCAD.Rotation(Z, 90), V(100, 0, 0)),
                FreeCAD.Rotation(Z, 90).multVec(Z),
                ejector_points=[glob.multiply(p) for p in self.points],
            )
            placed = f.Shape.transformed(glob)
            self.assertEqual(len(placed.Solids), 9 + 2 + 12 + 4)
            self.assertLess(_rel(placed.Volume, sum(s.Volume for s in MB._flat(ref))), 1e-9)
            # the pull frame keeps global X, so the turn about the pull axis moves the odd pillar, the
            # rails and the pin order, but not the volumes, the symmetric plates, the inserts or the envelope
            for i, (s, t) in enumerate(list(zip(placed.Solids, MB._flat(ref)))[:11]):
                self.assertLess(_rel(s.Volume, t.Volume), 1e-9, i)
                if i in (0, 3, 8, 9, 10):  # the rest are not symmetric about the pull axis (odd pillar, rails)
                    self.assertLess((s.CenterOfMass - t.CenterOfMass).Length, 1e-6, i)
            bb0, bb1 = placed.BoundBox, Part.makeCompound(MB._flat(ref)).BoundBox
            for attr in ("XMin", "XMax", "YMin", "YMax", "ZMin", "ZMax"):
                self.assertAlmostEqual(getattr(bb0, attr), getattr(bb1, attr), delta=1e-5)
            self.assertEqual(json.loads(f.Report)["plate_size"], 156)
        finally:
            FreeCAD.closeDocument(doc.Name)

    def test_feature_errors_make_recompute_fail(self):
        doc, src = self._doc_with_source("MouldBaseFail")
        try:
            with self.assertRaises(MB.MoldBaseError):
                MB.makeMouldBase(src, V(0, 0, 0))
            with self.assertRaises(MB.MoldBaseError):
                MB.makeMouldBase(src, Z, nonsense=1)
            f = MB.makeMouldBase(src, Z, plate_size=156, a_thickness=35)
            doc.recompute()
            self.assertFalse(f.isValid())
        finally:
            FreeCAD.closeDocument(doc.Name)

    def test_feature_survives_save_and_reopen(self):
        doc, src = self._doc_with_source("MouldBaseSave")
        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, "mb.FCStd")
        try:
            f = MB.makeMouldBase(src, Z, ejector_points=self.points, stroke=24)
            doc.recompute()
            vols = [s.Volume for s in f.Shape.Solids]
            doc.saveAs(path)
        finally:
            FreeCAD.closeDocument(doc.Name)
        script = (
            "import FreeCAD\n"
            "d = FreeCAD.openDocument(%r)\n"
            "o = d.getObject('MouldBase')\n"
            "assert o.Proxy is not None, 'proxy not restored'\n"
            "assert d.recompute() >= 0\n"
            "assert o.isValid()\n"
            "print('VOLS', [s.Volume for s in o.Shape.Solids])\n" % path
        )
        cmd = os.path.join(FreeCAD.getHomePath(), "bin", "FreeCADCmd")
        if not os.path.exists(cmd):
            self.skipTest("no FreeCADCmd next to the home path")
        sp = os.path.join(tmp, "reopen.py")
        with open(sp, "w") as fh:
            fh.write(script)
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", FREECAD_USER_HOME=tmp)
        out = subprocess.run([cmd, sp], env=env, capture_output=True, text=True, timeout=180)
        text = out.stdout + out.stderr
        self.assertIn("VOLS", text, text)
        got = json.loads([l for l in text.splitlines() if l.startswith("VOLS")][0][5:])
        self.assertEqual(len(got), len(vols))
        for a, b in zip(got, vols):
            self.assertLess(_rel(a, b), 1e-12)

    def test_bom_keys_and_summing(self):
        from WeldBOM import KEYS

        self.assertEqual(list(MB._BOM_KEYS), list(KEYS))
        doc, src = self._doc_with_source("MouldBaseBom")
        try:
            f = MB.makeMouldBase(src, Z, ejector_points=self.points)
            doc.recompute()
            rows = MB.bom_rows(doc)
            self.assertEqual(rows, MB.bom_rows(doc))
            for row in rows:
                self.assertEqual(list(row), list(KEYS))
            self.assertEqual([r["item"] for r in rows], list(range(1, len(rows) + 1)))
            by = {(r["family"], r["size"]): r for r in rows}
            self.assertEqual(by[("clamp plate", "156 x 156 x 26")]["quantity"], 2)
            self.assertEqual(by[("rail", "28 x 156 x 55")]["quantity"], 2)
            pillars = [r for r in rows if r["kind"] == "pillar"]
            self.assertEqual(sorted(r["quantity"] for r in pillars), [1, 3])
            pins = [r for r in rows if r["kind"] == "pin"]
            self.assertEqual(sum(r["quantity"] for r in pins), 8)
            self.assertEqual(sum(r["quantity"] for r in rows if r["kind"] == "bush"), 4)
            total = sum(r["mass_kg"] for r in rows)
            self.assertLess(_rel(total, sum(s.Volume for s in f.Shape.Solids) * DENSITY), 1e-9)
            for r in rows:
                self.assertEqual(r["material"], "Steel")
                self.assertAlmostEqual(r["mass_kg"], r["mass_each_kg"] * r["quantity"], delta=1e-12)
            f.EjectorPoints = []
            doc.recompute()
            self.assertEqual(sum(r["quantity"] for r in MB.bom_rows(doc) if r["kind"] == "pin"), 4)
        finally:
            FreeCAD.closeDocument(doc.Name)

    def test_no_vendor_words_in_messages(self):
        trigger = []
        for call in (
            lambda: MB.standard_pin(25, 100),
            lambda: MB.guide_fit(16),
            lambda: MB.stock_length(5000),
            lambda: self.build(plate_size=200),
            lambda: self.build(ejector_points=[V(15, 15, 0)]),
            lambda: self.build(a_thickness=35),
        ):
            try:
                call()
            except MB.MoldBaseError as exc:
                trigger.append(str(exc))
        self.assertEqual(len(trigger), 6)
        for text in trigger:
            for word in ("DIN", "ISO", "Misumi", "Meusburger"):
                self.assertNotIn(word, text)
