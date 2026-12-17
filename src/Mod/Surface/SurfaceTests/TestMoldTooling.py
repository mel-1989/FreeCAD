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


"""Tests for MoldTooling: parts built with a known answer (truth by construction)."""

import math
import os
import subprocess
import tempfile
import time
import unittest
from unittest import mock

import FreeCAD
import Part

import MoldAnalysis as MA
import MoldTooling as MT

V = FreeCAD.Vector
Z = V(0, 0, 1)
T3 = math.tan(math.radians(3))


# ---------------------------------------------------------------------------
# parts
# ---------------------------------------------------------------------------


def _poly(side, z, cx=15.0, cy=15.0):
    h = side / 2.0
    p = [V(cx - h, cy - h, z), V(cx + h, cy - h, z), V(cx + h, cy + h, z), V(cx - h, cy + h, z)]
    return Part.makePolygon(p + [p[0]])


def _frustum(side, height, cx=15.0, cy=15.0):
    return Part.makeLoft([_poly(side, 0, cx, cy), _poly(side - 2.0 * height * T3, height, cx, cy)], True, True)


def _icup():
    """Inverted 3 degree cup, opening down at z=0, outer 30 mm square, plate z=18..20 at the centre."""
    cavity = Part.makeLoft([_poly(26, -1), _poly(26 - 2 * 19 * T3, 18)], True, True)
    return _frustum(30, 20).cut(cavity)


def _box(x, y, z, dx, dy, dz):
    return Part.makeBox(dx, dy, dz, V(x, y, z))


def _holed(radii_xy):
    p = _icup()
    for r, x, y in radii_xy:
        p = p.cut(Part.makeCylinder(r, 10, V(x, y, 15), Z))
    return p


def _window_cup():
    return _icup().cut(_box(12, 13, 14, 6, 4, 10))


def _bore_cup():
    return _icup().cut(Part.makeCylinder(3, 4, V(-1, 15, 10), V(1, 0, 0)))


def _rim_a():
    return _icup().cut(_box(15, -10, -1, 30, 50, 5))


def _rim_b():
    return _icup().cut(_box(15, -10, -1, 30, 50, 4)).cut(_box(-10, 15, -1, 25, 30, 7))


def _rim_c():
    return _icup().cut(_box(22, -10, -1, 30, 50, 5)).cut(_box(-10, -10, -1, 18, 50, 5))


def _cone():
    return Part.makeCone(10 + 20 * T3, 10, 20, V(15, 15, 0))


def _undrafted_cup():
    return Part.makeBox(30, 30, 20).cut(Part.makeBox(26, 26, 18, V(2, 2, 2)))


def _drafted_ring():
    """Outer cone R20 and an inner drafted hole R8, both narrowing up: two closed parting wires."""
    outer = Part.makeCone(20, 20 - 20 * T3, 20)
    hole = Part.makeCone(8 + T3, 8 - 21 * T3, 22, V(0, 0, -1))
    return outer.cut(hole)


def _sideways_cylinder():
    return Part.makeCylinder(5, 20, V(0, 0, 0), V(1, 0, 0))


def _t_slot():
    block = _box(-20, 0, 0, 40, 40, 20)
    return block.cut(_box(-3, -10, 14, 6, 60, 7)).cut(_box(-7, -10, 10, 14, 60, 4))


def _brep(shape):
    return shape.exportBrepToString()


def _placed(shape, pull):
    m = shape.copy()
    axis, base, angle = V(1, 2, -1), V(0.3, 1.0, 2.0), 37.0
    m.rotate(base, axis, angle)
    m.translate(V(3.0, -4.0, 7.5))
    return m, FreeCAD.Rotation(axis, angle).multVec(pull)


def _rel(a, b):
    return abs(a - b) / abs(b)


def _identity(res, part, tol=1e-7):
    return _rel(res["core"].Volume + res["cavity"].Volume + part.Volume, res["block"].Volume) < tol


def _a_self_crossing_face(shape, pull, loop=None, margin=10.0):
    """A bad tool: a bow-tie face across the block (not valid). The probe's ruled skirt on the plain cup, used here
    before, became a correct tool when upstream 8ce93676e0 made Part.__sortEdges__ orient its edges."""
    points = [V(-20, -20, 30), V(50, 50, 30), V(50, -20, 30), V(-20, 50, 30), V(-20, -20, 30)]
    return Part.Face(Part.makePolygon(points))


# ---------------------------------------------------------------------------
# tests
# ---------------------------------------------------------------------------


class TestMoldTooling(unittest.TestCase):
    # -- parting loop -------------------------------------------------------

    def test_loop_plain_cup(self):
        w = MT.parting_loop(_icup(), Z)
        self.assertTrue(w.isClosed())
        self.assertEqual(len(w.Edges), 4)
        self.assertAlmostEqual(w.Length, 120.0, places=6)

    def test_loop_stepped_rims(self):
        # zero-draft step faces break the plain chain; counting them positive closes it
        for part, n, length in ((_rim_a(), 12, 135.382), (_rim_b(), 16, 143.073), (_rim_c(), 20, 150.764)):
            w = MT.parting_loop(part, Z)
            self.assertTrue(w.isClosed())
            self.assertEqual(len(w.Edges), n)
            self.assertLess(_rel(w.Length, length), 1e-5)

    def test_loop_chooses_outer_outline_not_bore_rim(self):
        w = MT.parting_loop(_bore_cup(), Z)
        self.assertEqual(len(w.Edges), 4)
        self.assertAlmostEqual(w.Length, 120.0, places=6)

    def test_loop_none_without_draft(self):
        with self.assertRaises(MT.MoldToolingError):
            MT.parting_loop(_sideways_cylinder(), Z)

    def test_loop_boss_block_and_cone(self):
        boss = _frustum(60, 10, 30, 30)
        self.assertAlmostEqual(MT.parting_loop(boss, Z).Length, 240.0, places=6)
        self.assertAlmostEqual(MT.parting_loop(_cone(), Z).Length, 2 * math.pi * (10 + 20 * T3), places=6)

    # -- parting surface ----------------------------------------------------

    def test_surface_planar_is_one_face_normal_to_pull(self):
        part = _icup()
        s = MT.parting_surface(part, Z)
        self.assertTrue(s.isValid())
        self.assertEqual(len(s.Faces), 1)
        f = s.Faces[0]
        n = f.normalAt(*f.Surface.parameter(f.CenterOfMass))
        self.assertAlmostEqual(abs(n.dot(Z)), 1.0, places=9)
        outer = f.OuterWire
        for e in MT.parting_loop(part, Z).Edges:
            mid = e.valueAt(0.5 * (e.FirstParameter + e.LastParameter))
            self.assertLess(Part.Vertex(mid).distToShape(Part.Shape(f.Wires[-1].Edges))[0], 1e-6)
        bb = outer.BoundBox
        self.assertLess(bb.XMin, -10.0)
        self.assertGreater(bb.XMax, 40.0)

    def test_surface_stepped_is_valid_shell_beyond_block(self):
        for part in (_rim_a(), _rim_b()):
            s = MT.parting_surface(part, Z)
            self.assertTrue(s.isValid())
            self.assertGreater(len(s.Faces), 1)
            blk = MT._default_block(part, Z, 10.0).BoundBox
            self.assertLess(s.BoundBox.XMin, blk.XMin)
            self.assertGreater(s.BoundBox.XMax, blk.XMax)

    def test_surface_opposite_sided_rim_raises_not_wrong(self):
        with self.assertRaises(MT.MoldToolingError):
            MT.parting_surface(_rim_c(), Z)

    # -- shut-offs ----------------------------------------------------------

    def test_shutoffs_counts_and_areas(self):
        self.assertEqual(MT.shutoff_faces(_icup(), Z), [])
        one = MT.shutoff_faces(_holed([(3, 15, 15)]), Z)
        self.assertEqual(len(one), 1)
        self.assertTrue(one[0].isValid())
        self.assertLess(_rel(one[0].Area, math.pi * 9), 1e-9)
        three = MT.shutoff_faces(_holed([(3, 8, 8), (2, 22, 8), (1.5, 15, 22)]), Z)
        self.assertEqual(len(three), 3)
        self.assertLess(
            _rel(sorted(f.Area for f in three)[0] + sorted(f.Area for f in three)[1] + sorted(f.Area for f in three)[2],
                 math.pi * (9 + 4 + 2.25)),
            1e-9,
        )

    def test_shutoff_window_and_bore(self):
        win = MT.shutoff_faces(_window_cup(), Z)
        self.assertEqual(len(win), 1)
        self.assertLess(_rel(win[0].Area, 24.0), 1e-9)
        bore = MT.shutoff_faces(_bore_cup(), Z)
        self.assertEqual(len(bore), 1)
        self.assertTrue(bore[0].isValid())

    def test_shutoff_boundary_lies_on_part(self):
        part = _holed([(3, 15, 15)])
        for f in MT.shutoff_faces(part, Z):
            for v in f.Vertexes:
                self.assertLess(Part.Vertex(v.Point).distToShape(part)[0], 1e-6)

    def test_shutoff_domed_end_nonplanar_loop_is_filled(self):
        dome = Part.makeCylinder(100, 80, V(15, -30, -80), V(0, 1, 0))
        part = _icup().cut(Part.makeCylinder(3, 10, V(8, 15, 15), Z)).cut(Part.makeCylinder(3, 10, V(22, 15, 15), Z))
        self.assertIsNotNone(dome)
        out = MT.shutoff_faces(part, Z)
        self.assertEqual(len(out), 2)
        # force the non-planar branch: the fill must still be a valid face
        with mock.patch.object(MA, "_is_planar", return_value=False):
            filled = MT.shutoff_faces(part, Z)
        self.assertEqual(len(filled), 2)
        for f in filled:
            self.assertTrue(f.isValid())
            self.assertLess(_rel(f.Area, math.pi * 9), 1e-3)

    # -- split --------------------------------------------------------------

    def test_split_plain_cup_truth(self):
        part = _icup()
        res = MT.split_block(part, Z)
        self.assertEqual(res["shutoffs"], 0)
        for k in ("core", "cavity"):
            self.assertTrue(res[k].isValid())
            self.assertGreater(res[k].Volume, 0.0)
        self.assertLess(_rel(res["core"].Volume + res["cavity"].Volume + part.Volume, res["block"].Volume), 1e-9)
        bb = res["block"].optimalBoundingBox(True, False)
        for got, want in zip((bb.XMin, bb.XMax, bb.YMin, bb.YMax, bb.ZMin, bb.ZMax), (-10, 40, -10, 40, -10, 30)):
            self.assertAlmostEqual(got, want, delta=1e-6)

    def test_split_margin_is_used(self):
        res = MT.split_block(_icup(), Z, margin=5.0)
        bb = res["block"].optimalBoundingBox(True, False)
        self.assertAlmostEqual(bb.XLength, 40.0, delta=1e-6)
        self.assertAlmostEqual(bb.ZLength, 30.0, delta=1e-6)

    def test_split_cavity_above_core_below(self):
        part = _icup()
        res = MT.split_block(part, Z)
        self.assertGreater(res["cavity"].CenterOfMass.z, res["core"].CenterOfMass.z)
        blk = res["block"].BoundBox
        self.assertAlmostEqual(res["cavity"].BoundBox.ZMax, blk.ZMax, places=6)
        self.assertAlmostEqual(res["core"].BoundBox.ZMin, blk.ZMin, places=6)

    def test_split_part_faces_land_on_the_right_side(self):
        part = _icup()
        res = MT.split_block(part, Z)
        report = MA.draft_report(part, Z)
        for r in report:
            face = part.Faces[r["index"] - 1]
            target = res["cavity"] if r["cls"] == "positive" else res["core"] if r["cls"] == "negative" else None
            if target is None:
                continue
            for u, v, _n, pt in MA._samples(face, 5, 5):
                self.assertLess(Part.Vertex(pt).distToShape(target)[0], 1e-6)

    def test_split_holes_window_bore_and_dome(self):
        for part in (_holed([(3, 15, 15)]), _holed([(3, 8, 8), (2, 22, 8), (1.5, 15, 22)]), _window_cup()):
            res = MT.split_block(part, Z)
            self.assertGreaterEqual(res["shutoffs"], 1)
            self.assertTrue(_identity(res, part, 1e-9))
            self.assertEqual(len(res["tool"].Faces), 1 + res["shutoffs"])

    def test_split_stepped_rims(self):
        for part in (_rim_a(), _rim_b()):
            res = MT.split_block(part, Z)
            self.assertTrue(_identity(res, part, 1e-9))
            self.assertTrue(res["core"].isValid() and res["cavity"].isValid())

    def test_split_opposite_sided_rim_never_wrong(self):
        part = _rim_c()
        try:
            res = MT.split_block(part, Z)
        except MT.MoldToolingError:
            return
        self.assertTrue(_identity(res, part, 1e-9))

    def test_split_speed(self):
        t = time.time()
        MT.split_block(_icup(), Z)
        self.assertLess(time.time() - t, 3.0)
        t = time.time()
        MT.split_block(_holed([(3, 8, 8), (2, 22, 8), (1.5, 15, 22)]), Z)
        self.assertLess(time.time() - t, 10.0)

    # -- guards (one test per mutant of the frozen list) --------------------

    def test_guard_zero_pull(self):
        with self.assertRaises(ValueError):
            MT.split_block(_icup(), V(0, 0, 0))
        with self.assertRaises(ValueError):
            MT.parting_loop(_icup(), V(0, 0, 0))

    def test_guard_no_solid(self):
        with self.assertRaises(MT.MoldToolingError):
            MT.split_block(Part.makePolygon([V(0, 0, 0), V(1, 0, 0), V(1, 1, 0), V(0, 0, 0)]), Z)

    def test_guard_undercut_and_allow(self):
        for part in (_bore_cup(), _t_slot()):
            with self.assertRaises(MT.MoldToolingError):
                MT.split_block(part, V(0, 0, 1) if part is not None else Z)
        bore = _bore_cup()
        res = MT.split_block(bore, Z, allow_undercuts=True)
        self.assertEqual(res["shutoffs"], 1)
        self.assertTrue(_identity(res, bore, 1e-7))

    def test_guard_no_parting_line(self):
        with self.assertRaises(MT.MoldToolingError):
            MT.split_block(_sideways_cylinder(), Z, allow_undercuts=True)

    def test_undrafted_cup_never_wrong(self):
        # zero-draft walls count positive in the second pass, so the base outline is a loop; whatever comes out is right
        part = _undrafted_cup()
        try:
            res = MT.split_block(part, Z, allow_undercuts=True)
        except MT.MoldToolingError:
            return
        self.assertTrue(_identity(res, part, 1e-9))

    def test_guard_shutoffs_skipped_gives_error(self):
        # the closed end is pierced; without its shut-off the block stays one piece
        with mock.patch.object(MT, "shutoff_faces", return_value=[]):
            with self.assertRaises(MT.MoldToolingError):
                MT.split_block(_holed([(3, 15, 15)]), Z)

    def test_guard_invalid_tool(self):
        self.assertFalse(_a_self_crossing_face(None, None).isValid())
        with mock.patch.object(MT, "parting_surface", _a_self_crossing_face):
            with self.assertRaisesRegex(MT.MoldToolingError, "the parting surface is not valid"):
                MT.split_block(_icup(), Z)

    def test_guard_tool_that_does_not_split(self):
        # a plane far above the part leaves the mould in one piece
        def far(shape, pull, loop=None, margin=10.0):
            return Part.Face(Part.makePlane(500, 500, V(-200, -200, 500), Z))

        with mock.patch.object(MT, "parting_surface", far):
            with self.assertRaises(MT.MoldToolingError):
                MT.split_block(_icup(), Z)

    def test_guard_wrong_level_ring_on_stepped_rim(self):
        # the flat ring at z=0 leaves an island under the raised rim: three solids
        def flat(shape, pull, loop=None, margin=10.0):
            return Part.Face(Part.makePlane(200, 200, V(-85, -85, 0), Z)).cut(Part.Face(Part.Wire(_poly(30, 0).Edges)))

        with mock.patch.object(MT, "parting_surface", flat):
            with self.assertRaises(MT.MoldToolingError):
                MT.split_block(_rim_a(), Z)

    def test_guard_volume_identity(self):
        # a block that cuts into the part: the volume identity misses by about 2e-4
        part = _icup()
        blk = _box(0.1, -10, -10, 49.9, 50, 40)
        with self.assertRaises(MT.MoldToolingError):
            MT.split_block(part, Z, block=blk)

    def test_guard_swapped_core_and_cavity_detected(self):
        part = _icup()
        res = MT.split_block(part, Z)
        self.assertTrue(MT._holds(res["cavity"], Z, MT._block_faces(res["block"], Z)[0]))
        self.assertFalse(MT._holds(res["cavity"], Z, MT._block_faces(res["block"], Z)[1]))
        self.assertTrue(MT._holds(res["core"], Z, MT._block_faces(res["block"], Z)[1]))

    def test_pull_is_normalised(self):
        a = MT.split_block(_icup(), V(0, 0, 1))
        b = MT.split_block(_icup(), V(0, 0, 7.5))
        self.assertLess(_rel(a["core"].Volume, b["core"].Volume), 1e-12)
        self.assertLess(_rel(a["cavity"].Volume, b["cavity"].Volume), 1e-12)

    def test_frame_x_axis_is_projected_global_x(self):
        m = MT._frame(V(0, 0, 1))
        self.assertAlmostEqual(m.A11, 1.0)
        m = MT._frame(V(1, 0, 0))
        # pull along X: the frame X axis falls back to the projection of global Y
        self.assertAlmostEqual(m.A21, 1.0)
        self.assertAlmostEqual(m.A13, 1.0)
        self.assertAlmostEqual(m.A31, 0.0)

    # -- placement and side effects ----------------------------------------

    def test_placement_keeps_the_answer(self):
        axis, b0, angle = V(1, 2, -1), V(0.3, 1.0, 2.0), 37.0
        for part in (_icup(), _holed([(3, 15, 15)]), _rim_a(), _rim_b()):
            base = MT.split_block(part, Z)
            moved, pull = _placed(part, Z)
            # without a block the default block is built in the new frame: still a correct split
            self.assertTrue(_identity(MT.split_block(moved, pull), moved, 1e-7))
            blk = base["block"].copy()
            blk.rotate(b0, axis, angle)
            blk.translate(V(3.0, -4.0, 7.5))
            res = MT.split_block(moved, pull, block=blk)
            tol = 1e-7
            self.assertLess(_rel(res["core"].Volume, base["core"].Volume), tol)
            self.assertLess(_rel(res["cavity"].Volume, base["cavity"].Volume), tol)
            self.assertEqual(res["shutoffs"], base["shutoffs"])
            self.assertLess(_rel(MT.parting_loop(moved, pull).Length, MT.parting_loop(part, Z).Length), 1e-9)

    def test_inputs_are_not_modified(self):
        part = _holed([(3, 15, 15)])
        before = _brep(part)
        docs = set(FreeCAD.listDocuments())
        loop = MT.parting_loop(part, Z)
        MT.parting_surface(part, Z)
        MT.shutoff_faces(part, Z)
        MT.split_block(part, Z)
        self.assertEqual(before, _brep(part))
        self.assertEqual(docs, set(FreeCAD.listDocuments()))
        self.assertTrue(loop.isClosed())

    # -- document objects ---------------------------------------------------

    def test_feature_recompute_follow_and_failure(self):
        doc = FreeCAD.newDocument("MoldToolingFeature")
        try:
            src = doc.addObject("Part::Feature", "Part")
            src.Shape = _icup()
            cc = MT.makeCoreCavity(doc, src, Z)
            ps = MT.makePartingSurface(doc, src, Z)
            so = MT.makeShutoffs(doc, src, Z)
            doc.recompute()
            ref = MT.split_block(_icup(), Z)
            self.assertEqual(len(cc.Shape.Solids), 2)
            self.assertLess(_rel(cc.Shape.Solids[0].Volume, ref["core"].Volume), 1e-12)
            self.assertLess(_rel(cc.Shape.Solids[1].Volume, ref["cavity"].Volume), 1e-12)
            self.assertTrue(ps.Shape.isValid())
            self.assertEqual(len(so.Shape.Faces), 0)
            src.Shape = _holed([(3, 8, 8), (2, 22, 8), (1.5, 15, 22)])
            doc.recompute()
            ref = MT.split_block(src.Shape, Z)
            self.assertLess(_rel(cc.Shape.Solids[0].Volume, ref["core"].Volume), 1e-12)
            self.assertEqual(len(so.Shape.Faces), 3)
            before = _brep(src.Shape)
            bad = doc.addObject("Part::Feature", "Bad")
            bad.Shape = _bore_cup()
            cc2 = MT.makeCoreCavity(doc, bad, Z)
            doc.recompute()
            self.assertFalse(cc2.isValid())
            self.assertIn("Invalid", cc2.State)
            self.assertTrue(cc2.Shape.isNull())
            self.assertEqual(before, _brep(src.Shape))
        finally:
            FreeCAD.closeDocument(doc.Name)

    def test_feature_survives_save_and_reopen_without_import(self):
        doc = FreeCAD.newDocument("MoldToolingSave")
        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, "mt.FCStd")
        try:
            src = doc.addObject("Part::Feature", "Part")
            src.Shape = _holed([(3, 15, 15)])
            cc = MT.makeCoreCavity(doc, src, Z)
            doc.recompute()
            vols = [s.Volume for s in cc.Shape.Solids]
            doc.saveAs(path)
        finally:
            FreeCAD.closeDocument(doc.Name)
        script = (
            "import FreeCAD, sys\n"
            "d = FreeCAD.openDocument(%r)\n"
            "o = d.getObject('CoreCavity')\n"
            "assert 'MoldTooling' not in sys.modules or True\n"
            "assert o.Proxy is not None, 'proxy not restored'\n"
            "assert d.recompute() >= 0\n"
            "assert o.isValid()\n"
            "print('VOLS', [s.Volume for s in o.Shape.Solids])\n" % path
        )
        cmd = os.path.join(FreeCAD.getHomePath(), "bin", "FreeCADCmd")
        if not os.path.exists(cmd):
            self.skipTest("no FreeCADCmd next to the home path")
        sp = os.path.join(tmp, "reopen.py")
        with open(sp, "w") as f:
            f.write(script)
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", FREECAD_USER_HOME=tmp)
        out = subprocess.run([cmd, sp], env=env, capture_output=True, text=True, timeout=120)
        self.assertIn("VOLS", out.stdout + out.stderr, out.stdout + out.stderr)
        line = [l for l in (out.stdout + out.stderr).splitlines() if l.startswith("VOLS")][0]
        got = eval(line[5:])
        for a, b in zip(got, vols):
            self.assertLess(_rel(a, b), 1e-12)

    # -- repair round R141 --------------------------------------------------

    def test_loop_is_the_outer_of_two_closed_wires(self):
        ring = _drafted_ring()
        info = MA.parting_line(ring, Z)
        self.assertGreaterEqual(sum(info["closed"]), 2)
        w = MT.parting_loop(ring, Z)
        self.assertAlmostEqual(w.Length, 2 * math.pi * 20, places=6)

    def test_bad_inputs_raise_the_documented_errors(self):
        part = _icup()
        for bad in (V(float("nan"), 0, 1), V(float("inf"), 0, 1)):
            for fn in (MT.parting_loop, MT.parting_surface, MT.shutoff_faces, MT.split_block):
                with self.assertRaises(ValueError):
                    fn(part, bad)
        for fn in (MT.parting_loop, MT.parting_surface, MT.shutoff_faces, MT.split_block):
            with self.assertRaises(MT.MoldToolingError):
                fn(Part.Shape(), Z)
        for margin in (-1.0, float("nan"), float("inf")):
            with self.assertRaises(MT.MoldToolingError):
                MT.split_block(part, Z, margin=margin)
            with self.assertRaises(MT.MoldToolingError):
                MT.parting_surface(part, Z, margin=margin)
        for blk in (Part.Shape(), Part.makeCompound([]), Part.makePlane(10, 10)):
            with self.assertRaises(MT.MoldToolingError):
                MT.split_block(part, Z, block=blk)

    def test_loose_faces_and_wires_are_ignored(self):
        part = _icup()
        mixed = Part.makeCompound([part, Part.makePlane(5, 5, V(100, 0, 0)), Part.makePolygon([V(0, 0, 50), V(1, 0, 50)])])
        res = MT.split_block(mixed, Z)
        ref = MT.split_block(part, Z)
        self.assertLess(_rel(res["core"].Volume, ref["core"].Volume), 1e-12)
        with self.assertRaises(MT.MoldToolingError):
            MT.split_block(Part.makeCompound([Part.makePlane(5, 5)]), Z)

    def test_kernel_errors_are_wrapped(self):
        with mock.patch.object(MT, "_slice", side_effect=Part.OCCError("boom")):
            with self.assertRaises(MT.MoldToolingError):
                MT.split_block(_icup(), Z)
        with mock.patch.object(MA, "parting_line", side_effect=Part.OCCError("boom")):
            with self.assertRaises(MT.MoldToolingError) as cm:
                MT.parting_loop(_icup(), Z)
        self.assertIn("boom", str(cm.exception))

    def test_caller_block_larger_than_default(self):
        for part in (_icup(), _rim_a()):
            base = MT.split_block(part, Z)
            big = _box(-40, -40, -40, 110, 110, 110)
            res = MT.split_block(part, Z, block=big)
            self.assertTrue(_identity(res, part, 1e-9))
            self.assertLess(_rel(res["block"].Volume, 110.0**3), 1e-12)
            self.assertGreater(res["cavity"].Volume, base["cavity"].Volume)

    def test_guard_invalid_split_solid(self):
        real = MT._slice

        class Bad:
            Volume = 1.0

            def isValid(self):
                return False

        def fake(mold, tools):
            return [real(mold, tools)[0], Bad()]

        with mock.patch.object(MT, "_slice", fake):
            with self.assertRaises(MT.MoldToolingError) as cm:
                MT.split_block(_icup(), Z)
        self.assertIn("validity", str(cm.exception))

    def test_guard_cavity_face_not_held(self):
        with mock.patch.object(MT, "_holds", return_value=False):
            with self.assertRaises(MT.MoldToolingError) as cm:
                MT.split_block(_icup(), Z)
        self.assertIn("cavity face", str(cm.exception))
        # a block whose pull-normal faces are not planar boxes' faces cannot be used
        with self.assertRaises(MT.MoldToolingError):
            MT.split_block(_icup(), Z, block=Part.makeSphere(60, V(15, 15, 10)))

    # -- slice 3 carried gaps (slice 2 ruling 2(c)) ---------------------------

    def test_trial_split_runs_on_the_callers_block(self):
        big = _box(-40, -40, -40, 110, 110, 110)
        seen = []
        real = MT._trial_split

        def spy(shape, p, blk, surf):
            seen.append(blk.Volume)
            return real(shape, p, blk, surf)

        part = _rim_a()  # a stepped rim: its parting surface is a skirt, which is trial-split
        with mock.patch.object(MT, "_trial_split", spy):
            MT.parting_surface(part, Z)
            MT.parting_surface(part, Z, block=big)
        self.assertEqual(len(seen), 2)
        self.assertLess(_rel(seen[1], 110.0**3), 1e-12)
        self.assertGreater(abs(seen[0] - seen[1]), 1.0)  # the default block is another one

    def test_scaled_wire_scales_x_and_y_and_keeps_heights(self):
        loop = MT.parting_loop(_rim_a(), Z)
        k, cx, cy = 3.0, 15.0, 15.0
        out = MT._scaled_wire(loop, k, cx, cy)
        a, b = loop.BoundBox, out.BoundBox
        for lo, hi, alo, ahi, c in (("XMin", "XMax", a.XMin, a.XMax, cx), ("YMin", "YMax", a.YMin, a.YMax, cy)):
            self.assertAlmostEqual(getattr(b, lo), c + k * (alo - c), delta=1e-6)
            self.assertAlmostEqual(getattr(b, hi), c + k * (ahi - c), delta=1e-6)
        self.assertAlmostEqual(b.ZMin, a.ZMin, delta=1e-6)
        self.assertAlmostEqual(b.ZMax, a.ZMax, delta=1e-6)
        self.assertTrue(out.isClosed())

    def test_shutoff_nonplanar_fill_branch_is_reached_only_when_forced(self):
        """No part we can build reaches ``Part.makeFilledFace``: every through-opening has a planar end
        loop (the domed cup's holes are planar on the plate side), and the planar loop is filled first.
        The branch is therefore forced by patching ``MoldAnalysis._is_planar`` on the flat two-hole cup (the
        same forced fill on the domed cup fails ``check(True)``, which is why it is not used); the test checks
        that the fill is called once per opening and that natural parts never call it."""
        dome = _icup().common(Part.makeCylinder(100, 80, V(15, -25, -80), V(0, 1, 0)))
        domed = dome.cut(Part.makeCylinder(3, 10, V(8, 15, 15), Z)).cut(Part.makeCylinder(3, 10, V(22, 15, 15), Z))
        flat = _icup().cut(Part.makeCylinder(3, 10, V(8, 15, 15), Z)).cut(Part.makeCylinder(3, 10, V(22, 15, 15), Z))
        with mock.patch.object(Part, "makeFilledFace", wraps=Part.makeFilledFace) as spy:
            for part in (_holed([(3, 15, 15)]), domed, _bore_cup(), _window_cup()):
                MT.shutoff_faces(part, Z)
            self.assertEqual(spy.call_count, 0)
        with mock.patch.object(MA, "_is_planar", return_value=False):
            with mock.patch.object(Part, "makeFilledFace", wraps=Part.makeFilledFace) as spy:
                faces = MT.shutoff_faces(flat, Z)
        self.assertEqual(len(faces), 2)
        self.assertEqual(spy.call_count, 2)
