// SPDX-License-Identifier: LGPL-2.1-or-later

// THROWAWAY PROBE (G05 slice 6, stage 2): level-by-level parallel execute() of independent
// features. Never merged. Enabled only when FC_PROBE_PARALLEL_RECOMPUTE=<threads> is set in the
// environment (read on every recompute); unset means the stock serial path.

#ifndef APP_PARALLELRECOMPUTE_H
#define APP_PARALLELRECOMPUTE_H

#include <FCGlobal.h>

#include <chrono>
#include <cstdint>
#include <exception>
#include <functional>
#include <set>
#include <vector>

namespace App
{
class DocumentObject;
class DocumentObjectExecReturn;

namespace ParallelRecompute
{

/// Threads requested by FC_PROBE_PARALLEL_RECOMPUTE (0 = off). Read from the environment each call.
AppExport int requestedThreads();

/// True on a pool worker while it runs execute() of a feature.
AppExport bool inWorker();

/// On a worker: queue @a f for replay on the main thread and return true. Elsewhere: false.
/// @a kind counts the event (0 = changed hook).
AppExport bool defer(std::function<void()> f, int kind);

/// On a worker: count a dropped "before change" hook (document hook plus object signal).
AppExport void noteDroppedBeforeChange();

/// On a worker: count a property change on an object other than the one the task executes.
AppExport void noteChange(const DocumentObject* self);

AppExport std::uint64_t nowNs();

/// RAII for Part::Feature input reads: on a worker, serialises on one recursive mutex (releasing
/// the GIL while blocked on it) and records the wait.
class AppExport ShapeReadGuard
{
public:
    ShapeReadGuard();
    ~ShapeReadGuard();
    ShapeReadGuard(const ShapeReadGuard&) = delete;
    ShapeReadGuard& operator=(const ShapeReadGuard&) = delete;

private:
    bool locked {false};
    std::uint64_t t1 {0};
};

/// Times one PyGILStateLocker acquisition on a worker: construct, then call acquired() right
/// after the locker; hold time is recorded when this object is destroyed.
class AppExport GilProbe
{
public:
    GilProbe();
    void acquired();
    ~GilProbe();
    GilProbe(const GilProbe&) = delete;
    GilProbe& operator=(const GilProbe&) = delete;

private:
    bool active;
    std::uint64_t t0 {0};
    std::uint64_t t1 {0};
};

/// Result of the parallel part of one object's recompute (execute plus extensions).
struct Task
{
    DocumentObject* obj {nullptr};
    std::exception_ptr ex;
    DocumentObjectExecReturn* ret {nullptr};
    bool skipWorker {false};
    std::vector<std::function<void()>> deferred;
    std::uint64_t ns {0};
};

/// Is there a precomputed result for @a obj (peek)?
AppExport bool hasPre(const DocumentObject* obj);
/// Take and forget the precomputed result for @a obj; nullptr in the stock path.
AppExport Task* takePre(const DocumentObject* obj);

class Pool;

/// One recompute pass. Reorders @a topo stably by level (still a valid dependency order), then
/// runs the independent, parallel-safe objects of each level on worker threads.
class AppExport Session
{
public:
    Session(std::vector<DocumentObject*>& topo, bool allowed);
    ~Session();
    Session(const Session&) = delete;
    Session& operator=(const Session&) = delete;

    bool enabled() const
    {
        return threads > 0;
    }
    /// Called by the stock loop before it handles topo[idx] in pass 0.
    void beforeObject(size_t idx, const std::set<DocumentObject*>& filter);

private:
    std::vector<DocumentObject*>& topo;
    std::vector<int> level;
    size_t preparedUpTo {0};
    int threads {0};
    Pool* pool {nullptr};
    std::vector<int> widths;
    std::vector<std::vector<Task>> keep;
    std::uint64_t tasks {0};
    std::uint64_t wallNs {0};
    std::uint64_t taskNs {0};
    std::uint64_t skipped {0};
};

}  // namespace ParallelRecompute
}  // namespace App

#endif
