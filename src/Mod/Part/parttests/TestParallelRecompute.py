# SPDX-License-Identifier: LGPL-2.1-or-later

# G05 slice 6: parallel recompute of independent Part features. Every test restores the
# preference it sets (the user.cfg is saved on exit).

import unittest

import FreeCAD
import Part

PREF = "User parameter:BaseApp/Preferences/Document"
KEY = "ParallelRecomputeThreads"


class _ProxyFeature:
    def __init__(self, obj):
        obj.Proxy = self

    def execute(self, obj):
        obj.Shape = Part.makeBox(3, 3, 3)


class TestParallelRecompute(unittest.TestCase):
    def setUp(self):
        self.grp = FreeCAD.ParamGet(PREF)
        self.saved = self.grp.GetInt(KEY, 0)
        self.doc = FreeCAD.newDocument("ParallelRecomputeTest")

    def tearDown(self):
        self.grp.SetInt(KEY, self.saved)
        FreeCAD.closeDocument(self.doc.Name)

    def chains(self, n=4):
        tops = []
        for k in range(n):
            a = self.doc.addObject("Part::Box", f"A{k}")
            a.Length, a.Width, a.Height = 40, 30, 20
            b = self.doc.addObject("Part::Box", f"B{k}")
            b.Length, b.Width, b.Height = 12, 12, 30
            b.Placement.Base = FreeCAD.Vector(14, 9, -5)
            c = self.doc.addObject("Part::Cut", f"C{k}")
            c.Base, c.Tool = a, b
            tops.append(c)
        self.doc.recompute()
        return tops

    def forced(self):
        for o in self.doc.Objects:
            o.touch()
        self.doc.recompute()

    def volumes(self, tops):
        return [round(t.Shape.Volume, 6) for t in tops]

    def testStatsAtPreferenceOff(self):
        tops = self.chains()
        self.grp.SetInt(KEY, 0)
        self.forced()
        s = FreeCAD.ParallelRecomputeStats()
        self.assertEqual(s["worker_tasks"], 0)
        self.assertEqual(s["threads"], 0)
        self.assertIn("preference_off", [f["reason"] for f in s["fallbacks"]])
        self.assertTrue(all(f["object"] is None for f in s["fallbacks"]))
        self.assertEqual(s["cross_object_writes"], [])

    def testPreferenceIsReadOnEveryRecompute(self):
        tops = self.chains()
        self.grp.SetInt(KEY, 0)
        self.forced()
        serial = self.volumes(tops)
        self.grp.SetInt(KEY, 4)
        self.forced()
        s = FreeCAD.ParallelRecomputeStats()
        self.assertEqual(s["threads"], 4)
        self.assertGreater(s["worker_tasks"], 0)
        self.assertGreater(s["levels"], 0)
        self.assertEqual(self.volumes(tops), serial)
        self.grp.SetInt(KEY, 0)
        self.forced()
        self.assertEqual(FreeCAD.ParallelRecomputeStats()["worker_tasks"], 0)
        self.assertEqual(self.volumes(tops), serial)

    def testPythonFeatureStaysSerial(self):
        tops = self.chains()
        py = self.doc.addObject("Part::FeaturePython", "PyFeature")
        _ProxyFeature(py)
        self.doc.recompute()
        self.grp.SetInt(KEY, 4)
        self.forced()
        s = FreeCAD.ParallelRecomputeStats()
        self.assertGreater(s["worker_tasks"], 0)
        listed = [f for f in s["fallbacks"] if f["reason"] == "python_feature"]
        self.assertEqual([f["object"] for f in listed], ["PyFeature"])
        self.assertAlmostEqual(py.Shape.Volume, 27.0)

    def testOpenTransactionFallsBackAndUndoRedoWork(self):
        tops = self.chains()
        serial = self.volumes(tops)
        self.doc.UndoMode = 1
        self.grp.SetInt(KEY, 4)
        self.doc.openTransaction("edit")
        tops[0].Base.Length = 50
        self.doc.recompute()
        s = FreeCAD.ParallelRecomputeStats()
        self.assertEqual(s["worker_tasks"], 0)
        self.assertTrue(
            {"transaction", "booked_transaction"} & {f["reason"] for f in s["fallbacks"]}
        )
        self.doc.commitTransaction()
        edited = self.volumes(tops)
        self.assertNotEqual(edited[0], serial[0])
        self.doc.undo()
        self.doc.recompute()
        self.assertEqual(self.volumes(tops), serial)
        self.doc.redo()
        self.doc.recompute()
        self.assertEqual(self.volumes(tops), edited)
        self.forced()
        self.assertGreater(FreeCAD.ParallelRecomputeStats()["worker_tasks"], 0)

    def testBookedTransactionFallsBack(self):
        tops = self.chains()
        self.doc.UndoMode = 1
        self.grp.SetInt(KEY, 4)
        FreeCAD.setActiveTransaction("booked")
        try:
            self.forced()
            s = FreeCAD.ParallelRecomputeStats()
            self.assertEqual(s["worker_tasks"], 0)
            self.assertIn("booked_transaction", [f["reason"] for f in s["fallbacks"]])
        finally:
            FreeCAD.closeActiveTransaction()
        self.forced()
        self.assertGreater(FreeCAD.ParallelRecomputeStats()["worker_tasks"], 0)

    def testFailingFeatureGivesTheSameErrorState(self):
        def run(threads):
            doc = FreeCAD.newDocument(f"PRFail{threads}")
            try:
                self.grp.SetInt(KEY, threads)
                ok = []
                for k in range(3):
                    ok.append(doc.addObject("Part::Box", f"Ok{k}"))
                bad = doc.addObject("Part::Box", "Bad")
                bad.Length = 0  # execute() returns an error code
                cut = doc.addObject("Part::Cut", "Cut")
                cut.Base, cut.Tool = bad, ok[0]
                doc.recompute()
                for o in doc.Objects:
                    o.touch()
                doc.recompute()
                return {o.Name: (tuple(sorted(o.State)), o.isValid()) for o in doc.Objects}
            finally:
                FreeCAD.closeDocument(doc.Name)

        serial = run(0)
        parallel = run(4)
        self.assertEqual(serial, parallel)
        self.assertIn("Invalid", serial["Bad"][0])
