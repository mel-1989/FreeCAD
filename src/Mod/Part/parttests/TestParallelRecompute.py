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


class _ReadsStock:
    """A Python feature that reads the shape of an object it has no link to (the pattern of a
    CAM operation reading its stock)."""

    def __init__(self, obj):
        obj.Proxy = self

    def execute(self, obj):
        stock = obj.Document.getObject("Stock")
        obj.Shape = Part.makeBox(1, 1, stock.Shape.BoundBox.ZMax)


class _Order:
    def __init__(self):
        self.names = []

    def slotRecomputedObject(self, obj):
        self.names.append(obj.Name)


class TestParallelRecomputeSchedule(unittest.TestCase):
    """R138: objects that do not run on a worker keep the stock order relative to every other
    object; a level is only run inside a stretch of worker-eligible objects."""

    def setUp(self):
        self.grp = FreeCAD.ParamGet(PREF)
        self.saved = self.grp.GetInt(KEY, 0)

    def tearDown(self):
        self.grp.SetInt(KEY, self.saved)

    def forced(self, doc):
        for o in doc.Objects:
            o.touch()
        order = _Order()
        FreeCAD.addDocumentObserver(order)
        try:
            doc.recompute()
        finally:
            FreeCAD.removeDocumentObserver(order)
        return order.names

    def reader_document(self, name, threads, wide):
        """Stock (one level above its box) is read by a feature that has no link to it. With
        `wide`, the document also has independent chains, so levels hold more than one object."""
        self.grp.SetInt(KEY, threads)
        doc = FreeCAD.newDocument(name)
        a = doc.addObject("Part::Box", "BoxA")
        if wide:
            b = doc.addObject("Part::Box", "BoxB")
            b.Length, b.Width, b.Height = 5, 5, 50
            cut = doc.addObject("Part::Cut", "Stock")
            cut.Base, cut.Tool = a, b
        else:
            # a single chain: no level has two objects, so nothing may be reordered
            mirror = doc.addObject("Part::Mirroring", "Stock")
            mirror.Source = a
            mirror.Normal = FreeCAD.Vector(1, 0, 0)
        reader = doc.addObject("Part::FeaturePython", "Reader")
        _ReadsStock(reader)
        if wide:
            for k in range(4):
                c = doc.addObject("Part::Box", f"WA{k}")
                d = doc.addObject("Part::Box", f"WB{k}")
                d.Length = 3
                e = doc.addObject("Part::Cut", f"WC{k}")
                e.Base, e.Tool = c, d
        doc.recompute()
        a.Height = 35
        return doc, reader

    def run_reader(self, threads, wide):
        doc, reader = self.reader_document(f"PRRead{threads}{wide}", threads, wide)
        try:
            order = self.forced(doc)
            stats = FreeCAD.ParallelRecomputeStats()
            z = round(reader.Shape.BoundBox.ZMax, 9)
            return order, z, stats
        finally:
            FreeCAD.closeDocument(doc.Name)

    def testPythonFeatureReadingUnlinkedObjectEqualAtZeroAndFour(self):
        o0, z0, _ = self.run_reader(0, True)
        o4, z4, s4 = self.run_reader(4, True)
        self.assertEqual(z0, 35.0, "stock recomputes Stock before Reader")
        self.assertEqual(z4, z0)
        self.assertGreater(s4["worker_tasks"], 0, "the document must still engage workers")
        self.assertLess(o4.index("Stock"), o4.index("Reader"))
        self.assertLess(o0.index("Stock"), o0.index("Reader"))

    def testRecomputeWithNoLevelRunsTheStockOrder(self):
        o0, z0, _ = self.run_reader(0, False)
        o4, z4, s4 = self.run_reader(4, False)
        self.assertEqual(s4["levels"], 0)
        self.assertEqual(s4["worker_tasks"], 0)
        self.assertEqual(o4, o0)
        self.assertEqual(z4, z0)

    def body(self, doc, k):
        body = doc.addObject("PartDesign::Body", f"Body{k}")
        xy = [f for f in body.Origin.OriginFeatures if f.Role == "XY_Plane"][0]
        sk = body.newObject("Sketcher::SketchObject", f"Sketch{k}")
        sk.AttachmentSupport = (xy, [""])
        sk.MapMode = "FlatFace"
        pts = [FreeCAD.Vector(0, 0, 0), FreeCAD.Vector(20, 0, 0), FreeCAD.Vector(20, 15, 0), FreeCAD.Vector(0, 15, 0)]
        for i in range(4):
            sk.addGeometry(Part.LineSegment(pts[i], pts[(i + 1) % 4]), False)
        pad = body.newObject("PartDesign::Pad", f"Pad{k}")
        pad.Profile = sk
        pad.Length = 10 + k
        doc.recompute()
        # a sketch attached to a face of the pad, and a dress-up on edges of the pad
        sk2 = body.newObject("Sketcher::SketchObject", f"Sketch2_{k}")
        sk2.AttachmentSupport = (pad, ["Face3"])
        sk2.MapMode = "FlatFace"
        sk2.addGeometry(Part.LineSegment(FreeCAD.Vector(1, 1, 0), FreeCAD.Vector(3, 3, 0)), False)
        fil = body.newObject("PartDesign::Fillet", f"Fillet{k}")
        fil.Base = (pad, ["Edge1", "Edge3"])
        fil.Radius = 1
        doc.recompute()
        return body

    def run_bodies(self, threads):
        self.grp.SetInt(KEY, threads)
        doc = FreeCAD.newDocument(f"PRBodies{threads}")
        try:
            bodies = [self.body(doc, k) for k in range(3)]
            self.forced(doc)
            stats = FreeCAD.ParallelRecomputeStats()
            vols = [round(b.Shape.Volume, 6) for b in bodies]
            sk = [
                (round(o.Placement.Base.z, 9), len(o.Shape.Edges))
                for o in doc.Objects
                if o.TypeId == "Sketcher::SketchObject"
            ]
            return vols, sk, stats, [o.Name for o in doc.Objects if "Invalid" in o.State]
        finally:
            FreeCAD.closeDocument(doc.Name)

    def testAttachedSketchAndDressUpEqualAtZeroAndFour(self):
        v0, sk0, _, err0 = self.run_bodies(0)
        v4, sk4, s4, err4 = self.run_bodies(4)
        self.assertEqual(err0, [])
        self.assertEqual(err4, [])
        self.assertEqual(v4, v0)
        self.assertEqual(sk4, sk0)
        self.assertGreater(s4["worker_tasks"], 0)
        # element-reference updates land on dependents on the calling thread, never on a worker
        self.assertEqual(s4["cross_object_writes"], [], "cross-object write count must be 0")

    def run_attached(self, threads):
        """Plain Part::Features (shape set directly) with a sketch attached to a face and a
        fillet on edges of each, the pattern of hole_puzzle. Marking the element map version
        old makes the recompute rewrite the references of the dependents, as a document saved
        by an older version does."""
        self.grp.SetInt(KEY, threads)
        doc = FreeCAD.newDocument(f"PRAttached{threads}")
        try:
            for k in range(3):
                pf = doc.addObject("Part::Feature", f"PF{k}")
                pf.Shape = Part.makeBox(20, 15, 10 + k)
                sk = doc.addObject("Sketcher::SketchObject", f"SkPF{k}")
                sk.AttachmentSupport = (pf, ["Face3"])
                sk.MapMode = "FlatFace"
                sk.addGeometry(Part.LineSegment(FreeCAD.Vector(1, 1, 0), FreeCAD.Vector(3, 3, 0)), False)
                fil = doc.addObject("Part::Fillet", f"Fil{k}")
                fil.Base = pf
                fil.Edges = [(1, 1.0, 1.0), (3, 1.0, 1.0)]
            doc.recompute()
            for o in doc.Objects:
                if o.TypeId == "Part::Feature":
                    o._ElementMapVersion = "legacy"
            self.forced(doc)
            stats = FreeCAD.ParallelRecomputeStats()
            result = [
                (o.Name, round(o.Shape.Volume, 6), round(o.Placement.Base.z, 6), o.AttachmentSupport[0][1] if hasattr(o, "AttachmentSupport") and o.AttachmentSupport else None)
                for o in doc.Objects
                if o.TypeId in ("Part::Fillet", "Sketcher::SketchObject")
            ]
            return result, stats, [o.Name for o in doc.Objects if "Invalid" in o.State]
        finally:
            FreeCAD.closeDocument(doc.Name)

    def testReferenceUpdatesOnDependentsEqualAtZeroAndFour(self):
        r0, _, err0 = self.run_attached(0)
        r4, s4, err4 = self.run_attached(4)
        self.assertEqual(err0, [])
        self.assertEqual(err4, [])
        self.assertEqual(r4, r0)
        self.assertGreater(s4["worker_tasks"], 0)
        writes = s4["cross_object_writes"]
        self.assertEqual(writes, [], f"{len(writes)} cross-object writes: {writes[:3]}")


class _ParamObserver:
    """A preference observer that recomputes inside the notification (a Python observer or a
    preferences page doing so)."""

    def __init__(self, doc, boxes):
        self.doc = doc
        self.boxes = boxes
        self.calls = 0

    def onChange(self, grp, reason):
        if reason != "trig":
            return
        self.calls += 1
        for k, b in enumerate(self.boxes):
            b.Length = 10 + k + self.calls
        self.doc.recompute()


class _ChangeLog:
    def __init__(self):
        self.events = []

    def slotChangedObject(self, obj, prop):
        self.events.append((obj.Name, prop))


class TestParallelRecomputeR139(unittest.TestCase):
    """R139: signals from workers reach observers, a throwing C++ feature gives the stock error
    state, and a recompute inside a preference notification does not deadlock."""

    body = TestParallelRecomputeSchedule.body

    def setUp(self):
        self.grp = FreeCAD.ParamGet(PREF)
        self.saved = self.grp.GetInt(KEY, 0)

    def tearDown(self):
        self.grp.SetInt(KEY, self.saved)

    def testObserverSeesTheSameChangeSignalsAtZeroAndFour(self):
        def run(threads):
            self.grp.SetInt(KEY, threads)
            doc = FreeCAD.newDocument(f"PRSig{threads}")
            try:
                for k in range(4):
                    self.body(doc, k)
                for o in doc.Objects:
                    o.touch()
                log = _ChangeLog()
                FreeCAD.addDocumentObserver(log)
                try:
                    doc.recompute()
                finally:
                    FreeCAD.removeDocumentObserver(log)
                return sorted(log.events), FreeCAD.ParallelRecomputeStats()
            finally:
                FreeCAD.closeDocument(doc.Name)

        e0, _ = run(0)
        e4, s4 = run(4)
        self.assertGreater(s4["worker_tasks"], 0)
        self.assertGreater(len(e0), 50)
        self.assertEqual(e4, e0)

    def testThrowingCxxFeatureGivesTheSameErrorState(self):
        def run(threads):
            self.grp.SetInt(KEY, threads)
            doc = FreeCAD.newDocument(f"PRThrow{threads}")
            try:
                for k in range(4):
                    b = doc.addObject("Part::Box", f"Ok{k}")
                    b.Length = 10 + k
                # these throw a C++ exception from execute() (nothing to fuse, no source to extrude)
                doc.addObject("Part::MultiFuse", "EmptyFuse")
                doc.addObject("Part::Extrusion", "NoBase")
                doc.recompute()
                for o in doc.Objects:
                    o.touch()
                rc = doc.recompute()
                state = {o.Name: (tuple(sorted(o.State)), o.isValid()) for o in doc.Objects}
                return rc, state, FreeCAD.ParallelRecomputeStats()
            finally:
                FreeCAD.closeDocument(doc.Name)

        rc0, st0, _ = run(0)
        rc4, st4, s4 = run(4)
        self.assertGreater(s4["worker_tasks"], 0)
        self.assertEqual(rc4, rc0)
        self.assertEqual(st4, st0)
        invalid = [n for n, (state, _) in st0.items() if "Invalid" in state]
        self.assertTrue({"EmptyFuse", "NoBase"} <= set(invalid), invalid)

    def testRecomputeInsideAPreferenceNotificationCompletes(self):
        import os
        import threading

        watchdog = threading.Timer(90.0, lambda: os._exit(3))
        watchdog.daemon = True
        watchdog.start()
        doc = FreeCAD.newDocument("PRParamObserver")
        grp = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/ZZParallelObserver")
        obs = None
        try:
            boxes = [doc.addObject("Part::Box", f"B{k}") for k in range(8)]
            doc.recompute()
            self.grp.SetInt(KEY, 4)
            obs = _ParamObserver(doc, boxes)
            grp.Attach(obs)
            grp.SetInt("trig", 5)  # the notification recomputes while the lock is held
            self.assertEqual(obs.calls, 1)
            self.assertEqual([round(b.Shape.Volume, 3) for b in boxes],
                             [round((11 + k) * 10 * 10, 3) for k in range(8)])
            s = FreeCAD.ParallelRecomputeStats()
            self.assertEqual(s["worker_tasks"], 0)
            self.assertIn("parameter_notification", [f["reason"] for f in s["fallbacks"]])
            # outside a notification the same document engages again
            for o in doc.Objects:
                o.touch()
            doc.recompute()
            self.assertGreater(FreeCAD.ParallelRecomputeStats()["worker_tasks"], 0)
        finally:
            watchdog.cancel()
            if obs is not None:
                grp.Detach(obs)
            FreeCAD.closeDocument(doc.Name)
