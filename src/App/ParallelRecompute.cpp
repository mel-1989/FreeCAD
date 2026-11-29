// SPDX-License-Identifier: LGPL-2.1-or-later

// Parallel recompute of independent DAG branches (G05 slice 6). See ParallelRecompute.h.
//
// Techniques: level-synchronous scheduling of a task DAG (levels from the dependency order, a
// barrier between levels) on a std::thread pool, thread_local state for the per-task bookkeeping.

#include <Python.h>

#include "ParallelRecompute.h"
#include "ParallelFlag.h"

#include <algorithm>
#include <condition_variable>
#include <mutex>
#include <string>
#include <thread>
#include <unordered_map>

#include <Base/Interpreter.h>
#include <Base/Type.h>

#include "Document.h"
#include "DocumentObject.h"
#include "DocumentObjectExtension.h"
#include "Property.h"
#include "ObjectIdentifier.h"
#include "PropertyExpressionEngine.h"

namespace App
{
// DocumentObject befriends this name; it is the only way in to the protected recompute().
class ObjectExecution
{
public:
    static DocumentObjectExecReturn* run(DocumentObject* o)
    {
        return o->recompute();
    }
};
}  // namespace App

namespace App::ParallelRecompute
{

std::atomic<bool> g_levelRunning {false};

namespace
{
thread_local Task* t_task = nullptr;
thread_local Session* t_session = nullptr;

std::recursive_mutex g_shapeMutex;

std::mutex g_statsMutex;
Stats g_stats;

constexpr size_t maxListed = 256;

bool endsWith(const std::string& s, const char* suffix)
{
    std::string x(suffix);
    return s.size() >= x.size() && s.compare(s.size() - x.size(), x.size(), x) == 0;
}

std::string nameOf(const DocumentObject* obj)
{
    const char* n = obj ? obj->getNameInDocument() : nullptr;
    return n ? std::string(n) : std::string();
}

bool isPythonDriven(DocumentObject* obj)
{
    for (Base::Type t = obj->getTypeId(); !t.isBad(); t = t.getParent()) {
        std::string n(t.getName());
        if (endsWith(n, "Python") || n.find("Binder") != std::string::npos) {
            return true;
        }
    }
    if (obj->getPropertyByName("Proxy")) {
        return true;
    }
    for (auto* ext : obj->getExtensionsDerivedFromType<App::DocumentObjectExtension>()) {
        if (endsWith(std::string(ext->getExtensionTypeId().getName()), "Python")) {
            return true;
        }
    }
    return false;
}

bool isPartFeature(DocumentObject* obj)
{
    static const Base::Type partFeature = Base::Type::fromName("Part::Feature");
    return !partFeature.isBad() && obj->isDerivedFrom(partFeature);
}

// Objects whose execute() only looks up their own origin features (App::LocalCoordinateSystem,
// which App::Origin derives from) or does nothing (App::DatumElement: the origin's axes and
// planes). They run on the calling thread in the stock loop, but no other
// object can tell when they run, so they do not split the stock order.
bool isInert(DocumentObject* obj)
{
    static const Base::Type lcs = Base::Type::fromName("App::LocalCoordinateSystem");
    static const Base::Type datum = Base::Type::fromName("App::DatumElement");
    return (obj->isDerivedFrom(lcs) || obj->isDerivedFrom(datum))
        && !isPythonDriven(obj) && obj->ExpressionEngine.getExpressions().empty();
}

void noteForeign(const DocumentObject* self, const Property* prop)
{
    if (!t_task || self == t_task->obj) {
        return;
    }
    CrossWrite w {nameOf(t_task->obj),
                  nameOf(self),
                  prop && prop->getName() ? std::string(prop->getName()) : std::string()};
    for (const auto& c : t_task->cross) {
        if (c.object == w.object && c.property == w.property) {
            return;
        }
    }
    t_task->cross.push_back(std::move(w));
}

PyObject* statsDict()
{
    Stats s = lastStats();
    PyObject* d = PyDict_New();
    auto set = [&](const char* k, PyObject* v) {
        PyDict_SetItemString(d, k, v);
        Py_DECREF(v);
    };
    auto str = [](const std::string& x) {
        return PyUnicode_FromStringAndSize(x.data(), static_cast<Py_ssize_t>(x.size()));
    };
    set("worker_tasks", PyLong_FromLong(s.workerTasks));
    set("levels", PyLong_FromLong(s.levels));
    set("threads", PyLong_FromLong(s.threads));
    set("fallback_count", PyLong_FromLong(s.fallbackCount));
    set("deferred_events", PyLong_FromLong(s.deferredEvents));
    set("before_change_events", PyLong_FromLong(s.beforeChangeEvents));
    PyObject* fb = PyList_New(0);
    for (const auto& f : s.fallbacks) {
        PyObject* e = PyDict_New();
        PyObject* r = str(f.reason);
        PyDict_SetItemString(e, "reason", r);
        Py_DECREF(r);
        PyObject* o = f.object ? str(*f.object) : Py_NewRef(Py_None);
        PyDict_SetItemString(e, "object", o);
        Py_DECREF(o);
        PyList_Append(fb, e);
        Py_DECREF(e);
    }
    set("fallbacks", fb);
    PyObject* cw = PyList_New(0);
    for (const auto& c : s.crossWrites) {
        PyObject* e = PyDict_New();
        for (auto [k, v] : {std::pair<const char*, const std::string*> {"task", &c.task},
                            {"object", &c.object},
                            {"property", &c.property}}) {
            PyObject* x = str(*v);
            PyDict_SetItemString(e, k, x);
            Py_DECREF(x);
        }
        PyList_Append(cw, e);
        Py_DECREF(e);
    }
    set("cross_object_writes", cw);
    return d;
}

}  // namespace

PyObject* pyStats(PyObject*, PyObject* args)
{
    if (!PyArg_ParseTuple(args, "")) {
        return nullptr;
    }
    return statsDict();
}

Stats lastStats()
{
    std::lock_guard<std::mutex> g(g_statsMutex);
    return g_stats;
}

bool inWorker()
{
    return t_task != nullptr;
}

bool defer(std::function<void()> f)
{
    if (!t_task) {
        return false;
    }
    t_task->deferred.push_back(std::move(f));
    return true;
}

void noteBeforeChange(const DocumentObject* self, const Property* prop)
{
    if (t_task) {
        ++t_task->dropped;
        noteForeign(self, prop);
    }
}

void noteChange(const DocumentObject* self, const Property* prop)
{
    noteForeign(self, prop);
}

ShapeReadGuard::ShapeReadGuard()
{
    if (!t_task) {
        return;
    }
    if (!g_shapeMutex.try_lock()) {
        if (Py_IsInitialized() != 0 && PyGILState_Check()) {
            PyThreadState* s = PyEval_SaveThread();
            g_shapeMutex.lock();
            PyEval_RestoreThread(s);
        }
        else {
            g_shapeMutex.lock();
        }
    }
    locked = true;
}

ShapeReadGuard::~ShapeReadGuard()
{
    if (locked) {
        g_shapeMutex.unlock();
    }
}

// A persistent-per-session pool: run(tasks) blocks until every task has run.
class Pool
{
public:
    explicit Pool(int n)
    {
        for (int i = 0; i < n; ++i) {
            threads.emplace_back([this] { loop(); });
        }
    }
    ~Pool()
    {
        // The workers re-take the GIL to retire their thread states: drop it while joining.
        PyThreadState* gs = nullptr;
        bool released = false;
        if (Py_IsInitialized() != 0 && PyGILState_Check()) {
            gs = PyEval_SaveThread();
            released = true;
        }
        {
            std::lock_guard<std::mutex> g(m);
            stop = true;
        }
        cv.notify_all();
        for (auto& t : threads) {
            t.join();
        }
        if (released) {
            PyEval_RestoreThread(gs);
        }
    }
    void run(std::vector<Task*>& ts)
    {
        {
            std::lock_guard<std::mutex> g(m);
            cur = ts;  // own copy: a late worker must never touch the caller's vector
            next = 0;
            finished = 0;
            ++generation;
        }
        g_levelRunning.store(true);
        cv.notify_all();
        // The calling thread releases the GIL while the workers run.
        PyThreadState* s = nullptr;
        bool released = false;
        if (Py_IsInitialized() != 0 && PyGILState_Check()) {
            s = PyEval_SaveThread();
            released = true;
        }
        {
            std::unique_lock<std::mutex> lk(m);
            cvDone.wait(lk, [&] { return finished == ts.size(); });
        }
        g_levelRunning.store(false);
        if (released) {
            PyEval_RestoreThread(s);
        }
    }

private:
    void loop()
    {
        PyGILState_STATE gs {};
        PyThreadState* ts = nullptr;
        bool py = Py_IsInitialized() != 0;
        if (py) {
            // One persistent thread state per worker; the GIL is dropped until an input read
            // needs it.
            gs = PyGILState_Ensure();
            ts = PyEval_SaveThread();
        }
        std::uint64_t seen = 0;
        for (;;) {
            {
                std::unique_lock<std::mutex> lk(m);
                cv.wait(lk, [&] { return stop || generation != seen; });
                if (stop) {
                    break;
                }
                seen = generation;
            }
            for (;;) {
                size_t i;
                Task* t;
                {
                    std::lock_guard<std::mutex> g(m);
                    if (generation != seen || next >= cur.size()) {
                        break;
                    }
                    i = next++;
                    t = cur[i];
                }
                t_task = t;
                try {
                    t->ret = ObjectExecution::run(t->obj);
                }
                catch (...) {
                    t->ex = std::current_exception();
                }
                t_task = nullptr;
                {
                    std::lock_guard<std::mutex> g(m);
                    ++finished;
                    if (finished == cur.size()) {
                        cvDone.notify_all();
                    }
                }
            }
        }
        if (py) {
            PyEval_RestoreThread(ts);
            PyGILState_Release(gs);
        }
    }

    std::vector<std::thread> threads;
    std::mutex m;
    std::condition_variable cv;
    std::condition_variable cvDone;
    std::vector<Task*> cur;
    size_t next {0};
    size_t finished {0};
    std::uint64_t generation {0};
    bool stop {false};
};

Task* takePre(const DocumentObject* obj)
{
    return t_session ? t_session->takePre(obj) : nullptr;
}

Session::Session(std::vector<DocumentObject*>& topo_,
                 int threads,
                 const char* blockedBy,
                 std::function<const char*()> blockedNow_)
    : topo(topo_)
    , outer(t_session)
    , blockedNow(std::move(blockedNow_))
{
    t_session = this;
    stats.threads = threads > 0 ? threads : 0;
    const char* why = nullptr;
    if (threads <= 0) {
        why = "preference_off";
    }
    else if (blockedBy) {
        why = blockedBy;
    }
    else if (topo.size() < 2) {
        why = "level_too_small";
    }
    if (why) {
        addFallback(why, nullptr);
        publish();
        return;
    }
    active = true;
    level.reserve(topo.size());
    willRun.reserve(topo.size());
    // Levels from the dependency order; and the objects that can execute in this recompute: the
    // ones that must now, plus everything that depends on one (the stock loop forces those).
    for (auto* o : topo) {
        int l = 0;
        bool run = o->mustRecompute() || o->isTouched();
        for (auto* d : o->getOutList()) {
            auto it = level.find(d);
            if (it != level.end()) {
                l = std::max(l, it->second + 1);
            }
            if (willRun.contains(d)) {
                run = true;
            }
        }
        level[o] = l;
        if (run) {
            willRun.insert(o);
            // Runs on the calling thread and may read or write anything: it keeps its place
            // in the stock order relative to every other object.
            if (!(isPartFeature(o) && !isPythonDriven(o)) && !isInert(o)) {
                barrier.insert(o);
            }
        }
    }
    publish();
}

void Session::addFallback(const char* reason, const DocumentObject* obj)
{
    ++stats.fallbackCount;
    if (stats.fallbacks.size() < maxListed) {
        Fallback f;
        f.reason = reason;
        if (obj) {
            f.object = nameOf(obj);
        }
        stats.fallbacks.push_back(std::move(f));
    }
}

void Session::publish()
{
    std::lock_guard<std::mutex> g(g_statsMutex);
    g_stats = stats;
}

void Session::noteDependencyInversion()
{
    if (active) {
        addFallback("dependency_inversion", nullptr);
    }
}

bool Session::hasPre(const DocumentObject* obj) const
{
    return !pre.empty() && pre.count(obj) != 0;
}

Task* Session::takePre(const DocumentObject* obj)
{
    if (pre.empty()) {
        return nullptr;
    }
    auto it = pre.find(obj);
    if (it == pre.end()) {
        return nullptr;
    }
    Task* t = it->second;
    pre.erase(it);
    // Replay the queued hooks at the object's stock position, so an abort in an earlier object
    // of the level also stops the later objects' signals, as in the stock loop.
    for (auto& f : t->deferred) {
        f();
    }
    t->deferred.clear();
    return t;
}

void Session::startSegment(size_t idx)
{
    // The segment is the run of objects from idx up to the next barrier (or just the barrier).
    if (barrier.contains(topo[idx])) {
        segEnd = idx + 1;
        segSorted = false;
        return;
    }
    size_t end = idx;
    while (end < topo.size() && !barrier.contains(topo[end])) {
        ++end;
    }
    segEnd = end;
    // Reorder only when a level of the segment can run on workers: two objects that will run
    // at one level. Otherwise the segment runs in exactly the stock order.
    std::unordered_map<int, int> perLevel;
    bool wide = false;
    for (size_t i = idx; i < end && !wide; ++i) {
        DocumentObject* o = topo[i];
        if (willRun.contains(o) && isPartFeature(o) && !isInert(o)) {
            wide = ++perLevel[level.at(o)] >= 2;
        }
    }
    segSorted = wide;
    if (wide) {
        std::stable_sort(topo.begin() + static_cast<std::ptrdiff_t>(idx),
                         topo.begin() + static_cast<std::ptrdiff_t>(end),
                         [this](DocumentObject* a, DocumentObject* b) {
                             return level.at(a) < level.at(b);
                         });
    }
}

void Session::beforeObject(size_t idx, const std::set<DocumentObject*>& filter)
{
    if (!active || idx < preparedUpTo || idx >= topo.size()) {
        return;
    }
    // Main-thread code of an earlier level (a Python feature) may have opened a transaction:
    // the rest of this recompute then takes the stock path.
    if (blockedNow) {
        if (const char* why = blockedNow()) {
            addFallback(why, nullptr);
            active = false;
            publish();
            return;
        }
    }
    if (idx >= segEnd) {
        startSegment(idx);
        if (!segSorted) {
            preparedUpTo = segEnd;
            DocumentObject* o = topo[idx];
            if (barrier.contains(o) && isPythonDriven(o) && o->isAttachedToDocument()
                && !filter.contains(o)) {
                addFallback("python_feature", o);
                publish();
            }
            return;
        }
    }
    size_t end = idx;
    while (end < segEnd && level.at(topo[end]) == level.at(topo[idx])) {
        ++end;
    }
    preparedUpTo = end;
    std::vector<Task> store;
    store.reserve(end - idx);
    for (size_t i = idx; i < end; ++i) {
        DocumentObject* o = topo[i];
        if (!o->isAttachedToDocument() || filter.contains(o) || !o->mustRecompute()) {
            continue;
        }
        if (isPythonDriven(o)) {
            addFallback("python_feature", o);
            continue;
        }
        if (!isPartFeature(o)) {
            continue;
        }
        store.emplace_back();
        store.back().obj = o;
    }
    if (store.size() < 2) {
        if (store.size() == 1) {
            addFallback("level_too_small", store.front().obj);
        }
        publish();
        return;
    }
    std::vector<Task*> run;
    for (auto& t : store) {
        // The expression engine (non-output) stays on the calling thread, in the stock position.
        try {
            t.ret = t.obj->ExpressionEngine.execute(PropertyExpressionEngine::ExecuteNonOutput);
        }
        catch (...) {
            t.ex = std::current_exception();
        }
        if (t.ex || t.ret != DocumentObject::StdReturn) {
            t.skipWorker = true;
            addFallback("expression", t.obj);
        }
        else {
            run.push_back(&t);
        }
    }
    bool parallel = run.size() >= 2;
    if (parallel) {
        if (!pool) {
            pool = new Pool(stats.threads);
        }
        pool->run(run);
    }
    else {
        // not worth a level barrier: run the single one inline in the stock way
        if (run.size() == 1) {
            addFallback("level_too_small", run.front()->obj);
        }
        for (auto* t : run) {
            try {
                t->ret = ObjectExecution::run(t->obj);
            }
            catch (...) {
                t->ex = std::current_exception();
            }
        }
    }
    // A worker that wrote to another object broke the independence of the level, and the write
    // cannot be undone (the object and the foreign one were both changed in place): fail the
    // writer loudly instead of keeping or rerunning anything. The known writers (element
    // reference updates after a shape change) are deferred to the calling thread and never get
    // here.
    for (auto& t : store) {
        for (auto& c : t.cross) {
            stats.crossWrites.push_back(c);
            addFallback("cross_object_write", t.obj);
            if (!t.ex && t.ret == DocumentObject::StdReturn) {
                t.ret = new DocumentObjectExecReturn(
                    "Parallel recompute: this feature wrote property '" + c.property
                    + "' of object '" + c.object
                    + "'; set Document/ParallelRecomputeThreads to 0 and recompute");
            }
            break;
        }
    }
    if (parallel) {
        ++stats.levels;
        stats.workerTasks += static_cast<int>(run.size());
    }
    // The queued hooks are replayed on the calling thread, in topological order, when the stock
    // loop takes each result (takePre).
    for (auto& t : store) {
        stats.beforeChangeEvents += t.dropped;
        stats.deferredEvents += static_cast<int>(t.deferred.size());
    }
    keep.emplace_back(std::move(store));
    for (auto& t : keep.back()) {
        pre[t.obj] = &t;
    }
    publish();
}

Session::~Session()
{
    delete pool;
    t_session = outer;
    publish();
}

}  // namespace App::ParallelRecompute
