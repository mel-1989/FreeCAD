---
tags: [type/method, for/human, status/live]
---

# G05 slice 6: audit of the before-change slots

Scope 4 of the brief: every slot of `DocumentObject::signalBeforeChange`, `Document::signalBeforeChangeObject` and `App::Application::signalBeforeChangeObject` in `src/App`, `src/Gui` and `src/Mod/{Part,PartDesign,Sketcher}`, and what a parallel recompute does to it. Method: `grep -rnE "signalBeforeChange(Object)?|slotBeforeChange|BeforeChangeObject"` over those trees on the branch `agent/G05-6-parallel`, then reading each hit.

## What a parallel level does with a before-change hook

`DocumentObject::onBeforeChange` on a worker no longer reaches `Document::onBeforeChangeProperty` (the transaction recorder, `_checkTransaction`, the agent-turn lock). It queues one closure per write. The calling thread runs the closure when the stock loop takes that object's result (`Session::takePre`), in topological order and before the object's post-processing: it emits `Document::signalBeforeChangeObject(obj, prop)` and then `DocumentObject::signalBeforeChange(obj, prop)`, the same two signals the stock hook emits. A slot therefore sees the property after the level has run, not the value before the write. The transaction half is skipped on purpose, and the fallbacks guarantee there is nothing for it to record: a parallel level never starts with an undo transaction, an agent turn, a booked or locked transaction, and the scheduler re-checks that before every level, so a transaction opened mid-recompute by a Python feature turns the rest of the recompute serial.

## Slots found

| # | Signal | Connected at | Slot | Reads the old value? | Verdict |
|---|---|---|---|---|---|
| 1 | `Document::signalBeforeChange` (document's own properties) | `src/App/Application.cpp:637` | `Application::slotBeforeChangeDocument` (`Application.cpp:1944`), forwards to `Application::signalBeforeChangeDocument` | no | Not reachable from a worker: workers write properties of `Part::Feature` objects, never of the `Document`. Unchanged. |
| 2 | `Document::signalBeforeChangeObject` | `src/App/Application.cpp:641` | `Application::slotBeforeChangeObject` (`Application.cpp:1966`), forwards to `Application::signalBeforeChangeObject` | no, it only forwards the reference | Replayed (see above). |
| 3 | `Application::signalBeforeChangeObject` | `src/App/DocumentObserverPython.cpp:100` (`FC_PY_ELEMENT_ARG2`) | `DocumentObserverPython::slotBeforeChangeObject` (`DocumentObserverPython.cpp:331`) | no: it passes the object and the property name to a Python `slotBeforeChangeObject` | Replayed on the calling thread with the GIL held by the slot's own locker, so Python observers keep receiving one event per write, in order. They see the new value if they read it. |
| 4 | `DocumentObject::signalBeforeChange` | no connection in `src/App`, `src/Gui` or `src/Mod/{Part,PartDesign,Sketcher}` | none | not applicable | Replayed for completeness; nothing listens. |
| 5 | `Gui::Application::signalBeforeChangeObject` (view providers) | emitted at `src/Gui/ViewProvider.cpp:600`, slot `Gui::DocumentObserverPython::slotBeforeChangeObject` (`src/Gui/DocumentObserverPython.cpp:194`) | Python observers of view-provider properties | no | Not reachable from a worker: view-provider properties are written on the GUI thread. Unchanged. |

No slot in `src/Mod/Part`, `src/Mod/PartDesign` or `src/Mod/Sketcher` connects to any of the three signals. No in-tree slot reads the old value of a property. Out-of-tree Python observers that read the old value inside `slotBeforeChangeObject` are the one behaviour change: they see the value written by the level. That is recorded as a known limit, and an observer that needs the old value can run with the preference at 0.

## The other three items of milestone 2, scope 4

| Item | Before | Now |
|---|---|---|
| `Property::signalChanged` replayed without the `Busy` guard | The replay called `signalChanged` bare. | The closure takes the same `Busy` guard the stock path holds, and skips the signal if the bit is set. |
| `AbortException` mid-level | Every task of the level had already replayed its signals, later objects were already executed. | Signals are replayed when the stock loop takes each result, so an abort in object k leaves the signals of objects after k unreplayed. Their shapes were computed but the objects stay touched, so the next recompute reruns them. |
| A transaction opened mid-recompute by main-thread code | Slipped past the check made once before the recompute. | `Session::beforeObject` re-checks the transaction state before every level and falls back for the rest of the recompute (`transaction` or `booked_transaction` in the stats). |
