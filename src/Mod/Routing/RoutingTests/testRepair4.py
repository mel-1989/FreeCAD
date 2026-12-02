# SPDX-License-Identifier: LGPL-2.1-or-later
"""Repair R162 tests (cad-fork G17): the mate roll bound and the BOM of no document."""

import unittest

import FreeCAD

from Routing import RoutingError, bom_csv, bom_rows, mate_placement

V = FreeCAD.Vector


class TestR162(unittest.TestCase):
    def _mate(self, roll):
        return mate_placement("tee", "DN50 Sch 40", None, "branch", V(0, 0, 0), V(0, 0, 1), roll)

    def test_roll_at_the_bound_is_accepted(self):
        for roll in (-360.0, 360.0, 0.0, 359.999999, -360):
            self._mate(roll)

    def test_roll_beyond_the_bound_is_refused(self):
        for roll in (360.000001, -360.000001, 1e300, -1e300, 361):
            with self.subTest(roll=roll):
                with self.assertRaises(RoutingError) as cm:
                    self._mate(roll)
                self.assertEqual(str(cm.exception), "roll_deg must be between -360 and 360 degrees")

    def test_bom_of_none_is_refused(self):
        for call in (bom_rows, bom_csv):
            with self.subTest(call=call.__name__):
                with self.assertRaises(RoutingError) as cm:
                    call(None)
                self.assertEqual(str(cm.exception), "no document")
