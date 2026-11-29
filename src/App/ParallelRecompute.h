// SPDX-License-Identifier: LGPL-2.1-or-later

// Parallel recompute of independent DAG branches (G05 slice 6).
//
// Document::recompute() can run the execute() of independent, non-Python Part::Feature objects
// on a small pool of worker threads, one dependency level at a time (level-synchronous
// scheduling of a task DAG: every object of a level has all its inputs in earlier levels, so the
// level is run, joined, and only then the next level starts). Everything outside
// DocumentObject::recompute() (expressions with output, signals, purgeTouched, error handling,
// the second pass) stays on the calling thread in the stock order. Enabled by the integer
// preference User parameter:BaseApp/Preferences/Document/ParallelRecomputeThreads (0, the
// default, is the stock path); the preference is read on every recompute.

#ifndef APP_PARALLELRECOMPUTE_H
#define APP_PARALLELRECOMPUTE_H

#include <FCGlobal.h>

#include <exception>
#include <functional>
#include <map>
#include <optional>
#include <set>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

struct _object;
using PyObject = _object;

namespace App
{
class DocumentObject;
class DocumentObjectExecReturn;
class Property;

namespace ParallelRecompute
{

/// True on a pool worker while it runs recompute() of a feature.
AppExport bool inWorker();

/// On a worker: queue @a f for replay on the calling thread and return true. Elsewhere false.
AppExport bool defer(std::function<void()> f);

/// On a worker: a "before change" hook of @a self for @a prop was queued (the transaction
/// recorder never runs inside a parallel level). Also detects a write to an object other than
/// the one the task executes.
AppExport void noteBeforeChange(const DocumentObject* self, const Property* prop);

/// On a worker: a property of @a self changed; detects a write to a foreign object.
AppExport void noteChange(const DocumentObject* self, const Property* prop);

/// RAII for input reads and shared-registry access of Part::Feature: on a worker, serialises on
/// one recursive mutex (releasing the GIL while blocked on it). Does nothing elsewhere.
class AppExport ShapeReadGuard
{
public:
    ShapeReadGuard();
    ~ShapeReadGuard();
    ShapeReadGuard(const ShapeReadGuard&) = delete;
    ShapeReadGuard& operator=(const ShapeReadGuard&) = delete;

private:
    bool locked {false};
};

struct CrossWrite
{
    std::string task;
    std::string object;
    std::string property;
};

/// Result of the parallel part of one object's recompute.
struct Task
{
    DocumentObject* obj {nullptr};
    std::exception_ptr ex;
    DocumentObjectExecReturn* ret {nullptr};
    bool skipWorker {false};
    std::vector<std::function<void()>> deferred;
    std::vector<CrossWrite> cross;
    int dropped {0};
};

struct Fallback
{
    std::string reason;
    std::optional<std::string> object;
};

/// What the last recompute in the process did, as returned by App.ParallelRecomputeStats().
struct Stats
{
    int threads {0};
    int levels {0};
    int workerTasks {0};
    int fallbackCount {0};
    int deferredEvents {0};
    int beforeChangeEvents {0};
    std::vector<Fallback> fallbacks;
    std::vector<CrossWrite> crossWrites;
};

/// Copy of the stats of the last recompute.
AppExport Stats lastStats();

/// Python entry of App.ParallelRecomputeStats() (registered from FreeCAD.module.pyi).
AppExport PyObject* pyStats(PyObject* self, PyObject* args);

/// Take and forget the precomputed result for @a obj from the innermost session of this
/// thread; nullptr in the stock path.
AppExport Task* takePre(const DocumentObject* obj);

class Pool;

/// One recompute. @a threads is the preference value; @a blockedBy is nullptr when the
/// document allows a parallel recompute, else the reason it must take the stock path.
class AppExport Session
{
public:
    Session(std::vector<DocumentObject*>& topo,
            int threads,
            const char* blockedBy,
            std::function<const char*()> blockedNow = {});
    ~Session();
    Session(const Session&) = delete;
    Session& operator=(const Session&) = delete;

    bool enabled() const
    {
        return active;
    }
    /// Called by the stock loop before it handles topo[idx] in pass 0.
    void beforeObject(size_t idx, const std::set<DocumentObject*>& filter);
    /// The stock loop started its second pass.
    void noteDependencyInversion();
    /// Is there a precomputed result for @a obj?
    bool hasPre(const DocumentObject* obj) const;
    /// Take and forget the precomputed result for @a obj; nullptr in the stock path.
    Task* takePre(const DocumentObject* obj);

private:
    void addFallback(const char* reason, const DocumentObject* obj);
    void publish();

    void startSegment(size_t idx);

    // The stock order, kept as the document gave it; only a segment between two barriers is
    // ever permuted (by level), and only when that segment has a level to run in parallel.
    std::vector<DocumentObject*>& topo;
    std::unordered_map<const DocumentObject*, int> level;
    std::unordered_set<const DocumentObject*> willRun;
    std::unordered_set<const DocumentObject*> barrier;
    size_t segEnd {0};
    bool segSorted {false};
    size_t preparedUpTo {0};
    bool active {false};
    Pool* pool {nullptr};
    Session* outer {nullptr};
    std::vector<std::vector<Task>> keep;
    std::map<const DocumentObject*, Task*> pre;
    Stats stats;
    std::function<const char*()> blockedNow;
};

}  // namespace ParallelRecompute
}  // namespace App

#endif
