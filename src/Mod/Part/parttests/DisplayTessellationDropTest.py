# SPDX-License-Identifier: LGPL-2.1-or-later

"""GUI tests for G05 slice 3b: once the view provider has built the Coin nodes from a triangulation it
made itself, it drops that triangulation from the shape (unless KeepDisplayTessellation is set); a
triangulation the shape carried before display is kept."""

import unittest

import FreeCAD
import FreeCADGui
import Part

PREF = "User parameter:BaseApp/Preferences/Mod/Part/General"


def _nodes(shape):
    return sum(f.countNodes() for f in shape.Faces)


def _coin_points(obj):
    from pivy import coin

    vp = obj.ViewObject
    sg = vp.RootNode
    found = []

    def walk(n):
        if isinstance(n, coin.SoCoordinate3):
            found.append(n.point.getNum())
        if isinstance(n, coin.SoGroup):
            for i in range(n.getNumChildren()):
                walk(n.getChild(i))

    walk(sg)
    return sum(found)


class DisplayTessellationDropTest(unittest.TestCase):
    def setUp(self):
        self.doc = FreeCAD.newDocument("DisplayTessDrop")
        self.pref = FreeCAD.ParamGet(PREF)
        self.old = self.pref.GetBool("KeepDisplayTessellation", False)

    def tearDown(self):
        self.pref.SetBool("KeepDisplayTessellation", self.old)
        FreeCAD.closeDocument(self.doc.Name)

    def _box(self, name, hidden=False):
        box = self.doc.addObject("Part::Box", name)
        if hidden:
            box.ViewObject.Visibility = False
        self.doc.recompute()
        return box

    def test_dropped_after_display(self):
        self.pref.SetBool("KeepDisplayTessellation", False)
        box = self._box("BoxDropped")
        box.ViewObject.show()
        FreeCADGui.updateGui()
        self.assertEqual(_nodes(box.Shape), 0)
        self.assertGreater(_coin_points(box), 0)

    def test_python_tessellation_kept(self):
        self.pref.SetBool("KeepDisplayTessellation", False)
        box = self._box("BoxTessellated", hidden=True)
        box.Shape.tessellate(0.1)
        before = _nodes(box.Shape)
        self.assertGreater(before, 0)
        box.ViewObject.show()
        FreeCADGui.updateGui()
        self.assertGreater(_nodes(box.Shape), 0)
        self.assertGreater(_coin_points(box), 0)

    def test_preference_on_keeps_everything(self):
        self.pref.SetBool("KeepDisplayTessellation", True)
        box = self._box("BoxKept")
        box.ViewObject.show()
        FreeCADGui.updateGui()
        self.assertGreater(_nodes(box.Shape), 0)
        self.assertGreater(_coin_points(box), 0)

    def _loft(self, name):
        import math

        def wire(z, r):
            pts = [
                FreeCAD.Vector(
                    r * math.cos(t * math.pi / 4),
                    r * math.sin(t * math.pi / 4) * (1 + 0.2 * math.sin(t)),
                    z,
                )
                for t in range(8)
            ]
            bs = Part.BSplineCurve()
            bs.interpolate(pts, PeriodicFlag=True)
            return Part.Wire([bs.toShape()])

        obj = self.doc.addObject("Part::Feature", name)
        obj.Shape = Part.makeLoft([wire(0, 6), wire(10, 9), wire(20, 5)], True)
        self.doc.recompute()
        obj.ViewObject.show()
        FreeCADGui.updateGui()
        return obj

    def _points_after_deviation_change(self, keep, name):
        self.pref.SetBool("KeepDisplayTessellation", keep)
        obj = self._loft(name)
        first = _coin_points(obj)
        obj.ViewObject.Deviation = 0.2
        FreeCADGui.updateGui()
        return first, _coin_points(obj), _nodes(obj.Shape)

    def test_remesh_after_drop_matches_kept(self):
        # the requested deflection of a remesh must not depend on whether the previous display
        # triangulation was dropped (stock bounds read the triangulation left on the shape)
        kept = self._points_after_deviation_change(True, "LoftKept")
        dropped = self._points_after_deviation_change(False, "LoftDropped")
        self.assertGreater(kept[2], 0)
        self.assertEqual(dropped[2], 0)
        self.assertEqual(dropped[0], kept[0])
        self.assertEqual(dropped[1], kept[1])


    def _placed_points(self, keep, name, rot):
        # loft displayed at a placement, then moved (rotation or translation), then remeshed
        self.pref.SetBool("KeepDisplayTessellation", keep)
        obj = self._loft(name)
        obj.Placement = FreeCAD.Placement(
            FreeCAD.Vector(3, 4, 5), FreeCAD.Rotation(FreeCAD.Vector(1, 2, 3), 35)
        )
        self.doc.recompute()
        FreeCADGui.updateGui()
        first = _coin_points(obj)
        if rot:
            obj.Placement = FreeCAD.Placement(
                FreeCAD.Vector(3, 4, 5), FreeCAD.Rotation(FreeCAD.Vector(0, 1, 1), 70)
            )
        else:
            obj.Placement = FreeCAD.Placement(
                FreeCAD.Vector(30, -40, 15), FreeCAD.Rotation(FreeCAD.Vector(1, 2, 3), 35)
            )
        self.doc.recompute()
        FreeCADGui.updateGui()
        moved = _coin_points(obj)
        obj.ViewObject.Deviation = 0.2
        FreeCADGui.updateGui()
        return first, moved, _coin_points(obj)

    def test_remesh_after_drop_at_rotated_placement(self):
        kept = self._points_after_deviation_change_placed(True, "LoftPlacedKept")
        dropped = self._points_after_deviation_change_placed(False, "LoftPlacedDropped")
        self.assertEqual(dropped, kept)

    def _points_after_deviation_change_placed(self, keep, name):
        self.pref.SetBool("KeepDisplayTessellation", keep)
        obj = self._loft(name)
        obj.Placement = FreeCAD.Placement(
            FreeCAD.Vector(3, 4, 5), FreeCAD.Rotation(FreeCAD.Vector(1, 2, 3), 35)
        )
        self.doc.recompute()
        FreeCADGui.updateGui()
        first = _coin_points(obj)
        obj.ViewObject.Deviation = 0.2
        FreeCADGui.updateGui()
        return first, _coin_points(obj)

    def test_remesh_after_move_rotation(self):
        kept = self._placed_points(True, "LoftRotKept", True)
        dropped = self._placed_points(False, "LoftRotDropped", True)
        self.assertEqual(dropped, kept)

    def test_remesh_after_move_translation(self):
        kept = self._placed_points(True, "LoftTransKept", False)
        dropped = self._placed_points(False, "LoftTransDropped", False)
        self.assertEqual(dropped, kept)
