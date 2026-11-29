// SPDX-License-Identifier: LGPL-2.1-or-later

// THROWAWAY PROBE (G05 slice 6, stage 2). See ParallelRecompute.h.

#include "ParallelRecompute.h"

#include <algorithm>
#include <atomic>
#include <condition_variable>
#include <cstdlib>
#include <cstdio>
#include <mutex>
#include <string>
#include <thread>
#include <unordered_map>
#include <csignal>
#include <execinfo.h>
#include <unistd.h>

#include <Base/Interpreter.h>
#include <Base/Type.h>

#include "Document.h"
#include "DocumentObject.h"
#include "DocumentObjectExtension.h"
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

namespace
{
thread_local Task* t_task = nullptr;

std::atomic<std::uint64_t> g_gilWaitNs {0};
std::atomic<std::uint64_t> g_gilHoldNs {0};
std::atomic<std::uint64_t> g_gilCount {0};
std::atomic<std::uint64_t> g_shapeWaitNs {0};
std::atomic<std::uint64_t> g_shapeCount {0};
std::atomic<std::uint64_t> g_deferred {0};
std::atomic<std::uint64_t> g_droppedBefore {0};
std::atomic<std::uint64_t> g_crossObject {0};

std::recursive_mutex g_shapeMutex;
std::unordered_map<const DocumentObject*, Task*> g_pre;

bool endsWith(const std::string& s, const char* suffix)
{
    std::string x(suffix);
    return s.size() >= x.size() && s.compare(s.size() - x.size(), x.size(), x) == 0;
}

bool pythonReady()
{
    return Py_IsInitialized() != 0;
}

bool isEligible(DocumentObject* obj)
{
    static const Base::Type partFeature = Base::Type::fromName("Part::Feature");
    if (partFeature.isBad() || !obj->isDerivedFrom(partFeature)) {
        return false;
    }
    for (Base::Type t = obj->getTypeId(); !t.isBad(); t = t.getParent()) {
        std::string n(t.getName());
        if (endsWith(n, "Python") || n.find("Binder") != std::string::npos) {
            return false;
        }
    }
    if (obj->getPropertyByName("Proxy")) {
        return false;
    }
    for (auto* ext : obj->getExtensionsDerivedFromType<App::DocumentObjectExtension>()) {
        if (endsWith(std::string(ext->getExtensionTypeId().getName()), "Python")) {
            return false;
        }
    }
    return true;
}

}  // namespace

int requestedThreads()
{
    const char* v = std::getenv("FC_PROBE_PARALLEL_RECOMPUTE");
    if (!v || !*v) {
        return 0;
    }
    int n = std::atoi(v);
    return n > 0 ? n : 0;
}

bool inWorker()
{
    return t_task != nullptr;
}

std::uint64_t nowNs()
{
    return static_cast<std::uint64_t>(
        std::chrono::duration_cast<std::chrono::nanoseconds>(
            std::chrono::steady_clock::now().time_since_epoch())
            .count());
}

bool defer(std::function<void()> f, int)
{
    if (!t_task) {
        return false;
    }
    t_task->deferred.push_back(std::move(f));
    ++g_deferred;
    return true;
}

void noteDroppedBeforeChange()
{
    ++g_droppedBefore;
}

void noteChange(const DocumentObject* self)
{
    if (t_task && self != t_task->obj) {
        ++g_crossObject;
    }
}

ShapeReadGuard::ShapeReadGuard()
{
    if (!t_task) {
        return;
    }
    auto t0 = nowNs();
    if (!g_shapeMutex.try_lock()) {
        if (pythonReady() && PyGILState_Check()) {
            PyThreadState* s = PyEval_SaveThread();
            g_shapeMutex.lock();
            PyEval_RestoreThread(s);
        }
        else {
            g_shapeMutex.lock();
        }
    }
    locked = true;
    t1 = nowNs();
    g_shapeWaitNs += t1 - t0;
    ++g_shapeCount;
}

ShapeReadGuard::~ShapeReadGuard()
{
    if (locked) {
        g_shapeMutex.unlock();
    }
}

GilProbe::GilProbe()
    : active(t_task != nullptr)
{
    if (active) {
        t0 = nowNs();
    }
}

void GilProbe::acquired()
{
    if (active) {
        t1 = nowNs();
        g_gilWaitNs += t1 - t0;
        ++g_gilCount;
    }
}

GilProbe::~GilProbe()
{
    if (active && t1) {
        g_gilHoldNs += nowNs() - t1;
    }
}

bool hasPre(const DocumentObject* obj)
{
    return !g_pre.empty() && g_pre.count(obj) != 0;
}

Task* takePre(const DocumentObject* obj)
{
    if (g_pre.empty()) {
        return nullptr;
    }
    auto it = g_pre.find(obj);
    if (it == g_pre.end()) {
        return nullptr;
    }
    Task* t = it->second;
    g_pre.erase(it);
    return t;
}

// Simple persistent-per-session pool: run(tasks) blocks until every task has run.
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
        if (pythonReady() && PyGILState_Check()) {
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
            jobs = &ts;
            next = 0;
            finished = 0;
            ++generation;
        }
        cv.notify_all();
        // Main thread: release the GIL while the workers run.
        PyThreadState* s = nullptr;
        bool released = false;
        if (pythonReady() && PyGILState_Check()) {
            s = PyEval_SaveThread();
            released = true;
        }
        {
            std::unique_lock<std::mutex> lk(m);
            cvDone.wait(lk, [&] { return finished == ts.size(); });
            jobs = nullptr;
        }
        if (released) {
            PyEval_RestoreThread(s);
        }
    }

private:
    void loop()
    {
        PyGILState_STATE gs {};
        PyThreadState* ts = nullptr;
        bool py = pythonReady();
        if (py) {
            // One persistent thread state per worker; the GIL is dropped until an input read needs it.
            gs = PyGILState_Ensure();
            ts = PyEval_SaveThread();
        }
        std::uint64_t seen = 0;
        for (;;) {
            std::vector<Task*>* js = nullptr;
            {
                std::unique_lock<std::mutex> lk(m);
                cv.wait(lk, [&] { return stop || generation != seen; });
                if (stop) {
                    break;
                }
                seen = generation;
                js = jobs;
            }
            for (;;) {
                size_t i;
                {
                    std::lock_guard<std::mutex> g(m);
                    if (!js || next >= js->size()) {
                        break;
                    }
                    i = next++;
                }
                Task* t = (*js)[i];
                t_task = t;
                auto a = nowNs();
                try {
                    t->ret = ObjectExecution::run(t->obj);
                }
                catch (...) {
                    t->ex = std::current_exception();
                }
                t->ns = nowNs() - a;
                t_task = nullptr;
                {
                    std::lock_guard<std::mutex> g(m);
                    ++finished;
                    if (finished == js->size()) {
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
    std::vector<Task*>* jobs {nullptr};
    size_t next {0};
    size_t finished {0};
    std::uint64_t generation {0};
    bool stop {false};
};

static void probeCrashHandler(int sig)
{
    void* bt[40];
    int n = backtrace(bt, 40);
    const char msg[] = "PROBE CRASH backtrace\n";
    write(2, msg, sizeof(msg) - 1);
    backtrace_symbols_fd(bt, n, 2);
    signal(sig, SIG_DFL);
    raise(sig);
}

Session::Session(std::vector<DocumentObject*>& topo_, bool allowed)
    : topo(topo_)
{
    if (std::getenv("FC_PROBE_PARALLEL_STATS") && requestedThreads() > 0) {
        signal(SIGTRAP, probeCrashHandler);
        signal(SIGSEGV, probeCrashHandler);
        signal(SIGABRT, probeCrashHandler);
    }
    int n = requestedThreads();
    if (!allowed || n <= 0 || topo.size() < 2) {
        return;
    }
    threads = n;
    std::unordered_map<const DocumentObject*, int> lv;
    lv.reserve(topo.size());
    for (auto* o : topo) {
        int l = 0;
        for (auto* d : o->getOutList()) {
            auto it = lv.find(d);
            if (it != lv.end()) {
                l = std::max(l, it->second + 1);
            }
        }
        lv[o] = l;
    }
    std::vector<std::pair<int, DocumentObject*>> tmp;
    tmp.reserve(topo.size());
    for (auto* o : topo) {
        tmp.emplace_back(lv[o], o);
    }
    std::stable_sort(tmp.begin(), tmp.end(), [](auto& a, auto& b) { return a.first < b.first; });
    level.reserve(tmp.size());
    for (size_t i = 0; i < tmp.size(); ++i) {
        topo[i] = tmp[i].second;
        level.push_back(tmp[i].first);
    }
    g_gilWaitNs = g_gilHoldNs = g_gilCount = g_shapeWaitNs = g_shapeCount = 0;
    g_deferred = g_droppedBefore = g_crossObject = 0;
}

void Session::beforeObject(size_t idx, const std::set<DocumentObject*>& filter)
{
    if (threads <= 0 || idx < preparedUpTo || idx >= topo.size()) {
        return;
    }
    size_t end = idx;
    while (end < topo.size() && level[end] == level[idx]) {
        ++end;
    }
    preparedUpTo = end;
    std::vector<Task> store;
    store.reserve(end - idx);
    for (size_t i = idx; i < end; ++i) {
        DocumentObject* o = topo[i];
        if (!o->isAttachedToDocument() || filter.contains(o) || !isEligible(o)
            || !o->mustRecompute()) {
            continue;
        }
        store.emplace_back();
        store.back().obj = o;
    }
    if (store.size() < 2) {
        return;
    }
    std::vector<Task*> run;
    for (auto& t : store) {
        // Expression engine (non-output) stays on the main thread, in the stock position.
        try {
            t.ret = t.obj->ExpressionEngine.execute(PropertyExpressionEngine::ExecuteNonOutput);
        }
        catch (...) {
            t.ex = std::current_exception();
        }
        if (t.ex || t.ret != DocumentObject::StdReturn) {
            t.skipWorker = true;
            ++skipped;
        }
        else {
            run.push_back(&t);
        }
    }
    if (run.size() >= 2) {
        if (!pool) {
            pool = new Pool(threads);
        }
        auto a = nowNs();
        pool->run(run);
        wallNs += nowNs() - a;
        widths.push_back(static_cast<int>(run.size()));
        tasks += run.size();
        for (auto* t : run) {
            taskNs += t->ns;
        }
    }
    else {
        // not worth a level barrier: execute the single one inline in the stock way
        for (auto* t : run) {
            t->skipWorker = false;
            try {
                t->ret = ObjectExecution::run(t->obj);
            }
            catch (...) {
                t->ex = std::current_exception();
            }
        }
    }
    // Replay deferred hooks on the main thread in topological order, then hand each result to
    // the stock loop (which runs the output expressions, error handling and post-processing).
    for (auto& t : store) {
        for (auto& f : t.deferred) {
            f();
        }
        t.deferred.clear();
    }
    // `store` outlives the loop only until beforeObject returns: keep results in a session list.
    keep.emplace_back(std::move(store));
    for (auto& t : keep.back()) {
        g_pre[t.obj] = &t;
    }
}

Session::~Session()
{
    delete pool;
    g_pre.clear();
    if (threads > 0 && std::getenv("FC_PROBE_PARALLEL_STATS")) {
        std::fprintf(stderr,
                     "PARSTATS threads=%d levels=%zu tasks=%llu skipped=%llu wall_ms=%.3f "
                     "task_ms=%.3f gil_wait_ms=%.3f gil_hold_ms=%.3f gil_n=%llu "
                     "shape_wait_ms=%.3f shape_n=%llu deferred=%llu dropped_before=%llu "
                     "cross_obj=%llu\n",
                     threads,
                     widths.size(),
                     (unsigned long long)tasks,
                     (unsigned long long)skipped,
                     wallNs / 1e6,
                     taskNs / 1e6,
                     g_gilWaitNs.load() / 1e6,
                     g_gilHoldNs.load() / 1e6,
                     (unsigned long long)g_gilCount.load(),
                     g_shapeWaitNs.load() / 1e6,
                     (unsigned long long)g_shapeCount.load(),
                     (unsigned long long)g_deferred.load(),
                     (unsigned long long)g_droppedBefore.load(),
                     (unsigned long long)g_crossObject.load());
    }
}

}  // namespace App::ParallelRecompute
