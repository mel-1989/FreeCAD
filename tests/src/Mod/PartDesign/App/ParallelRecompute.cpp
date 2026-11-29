// SPDX-License-Identifier: LGPL-2.1-or-later

// G05 slice 6: parallel recompute of independent PartDesign Bodies (sketch and pad each, which
// reaches the StringHasher, IndexedName and ParameterGrp paths from worker threads). The
// ThreadSanitizer lane runs this too.

#include <gtest/gtest.h>

#include <atomic>
#include <string>
#include <thread>
#include <vector>

#include <BRepGProp.hxx>
#include <GProp_GProps.hxx>

#include <App/Application.h>
#include <App/Datums.h>
#include <App/Document.h>
#include <App/MainThreadSignal.h>
#include <App/Origin.h>
#include <App/ParallelRecompute.h>
#include <Mod/Part/App/Geometry.h>
#include <Mod/Part/App/PartFeature.h>
#include <Mod/PartDesign/App/Body.h>
#include <Mod/PartDesign/App/FeaturePad.h>
#include <Mod/Sketcher/App/SketchObject.h>
#include <src/App/InitApplication.h>

// NOLINTBEGIN(readability-magic-numbers,cppcoreguidelines-avoid-magic-numbers)

class ParallelRecomputeBodies: public ::testing::Test
{
protected:
    static void SetUpTestSuite()
    {
        tests::initApplication();
    }

    void SetUp() override
    {
        hGrp = App::GetApplication().GetParameterGroupByPath(
            "User parameter:BaseApp/Preferences/Document");
        saved = hGrp->GetInt("ParallelRecomputeThreads", 0);
        doc = App::GetApplication().newDocument("ParallelBodies", "testUser");
    }

    void TearDown() override
    {
        hGrp->SetInt("ParallelRecomputeThreads", saved);
        App::GetApplication().closeDocument(doc->getName());
    }

    void buildBodies(int n)
    {
        try {
            buildBodiesImpl(n);
        }
        catch (const Base::Exception& e) {
            FAIL() << "Base::Exception: " << e.what();
        }
        catch (const std::exception& e) {
            FAIL() << "std::exception: " << e.what();
        }
    }

    void buildBodiesImpl(int n)
    {
        for (int k = 0; k < n; ++k) {
            auto* body = doc->addObject<PartDesign::Body>();
            auto* sketch = doc->addObject<Sketcher::SketchObject>();
            body->addObject(sketch);
            App::DocumentObject* xy = nullptr;
            for (auto* o : body->getOrigin()->OriginFeatures.getValues()) {
                auto* el = dynamic_cast<App::DatumElement*>(o);
                if (el && std::string(el->Role.getValue()) == "XY_Plane") {
                    xy = o;
                }
            }
            ASSERT_NE(xy, nullptr) << "no XY plane";
            sketch->AttachmentSupport.setValue(xy, "");
            sketch->MapMode.setValue("FlatFace");
            Part::GeomCircle circle;
            circle.setRadius(5.0 + k);
            sketch->addGeometry(&circle, false);
            auto* pad = doc->addObject<PartDesign::Pad>();
            body->addObject(pad);
            pad->Profile.setValue(sketch, {""});
            pad->Length.setValue(10.0);
            bodies.push_back(body);
        }
    }

    void forceRecompute()
    {
        for (auto* o : doc->getObjects()) {
            o->touch();
        }
        doc->recompute();
    }

    std::vector<double> volumes() const
    {
        std::vector<double> v;
        for (auto* b : bodies) {
            auto shape = b->Shape.getShape().getShape();
            GProp_GProps props;
            BRepGProp::VolumeProperties(shape, props);
            v.push_back(props.Mass());
        }
        return v;
    }

    App::Document* doc {nullptr};
    ParameterGrp::handle hGrp;
    long saved {0};
    std::vector<PartDesign::Body*> bodies;
};

TEST_F(ParallelRecomputeBodies, BodiesRecomputeInParallelAndMatchSerial)
{
    buildBodies(6);
    hGrp->SetInt("ParallelRecomputeThreads", 0);
    forceRecompute();
    const auto serial = volumes();
    ASSERT_GT(serial[0], 0.0);
    EXPECT_EQ(App::ParallelRecompute::lastStats().workerTasks, 0);

    hGrp->SetInt("ParallelRecomputeThreads", 4);
    for (int rep = 0; rep < 5; ++rep) {
        forceRecompute();
        EXPECT_EQ(volumes(), serial);
    }
    const auto stats = App::ParallelRecompute::lastStats();
    EXPECT_GT(stats.workerTasks, 0);
    EXPECT_GT(stats.levels, 0);
    EXPECT_TRUE(stats.crossWrites.empty());
}

TEST_F(ParallelRecomputeBodies, PreferenceOffReportsItself)
{
    buildBodies(3);
    hGrp->SetInt("ParallelRecomputeThreads", 0);
    forceRecompute();
    const auto stats = App::ParallelRecompute::lastStats();
    ASSERT_FALSE(stats.fallbacks.empty());
    EXPECT_EQ(stats.fallbacks.front().reason, "preference_off");
    EXPECT_FALSE(stats.fallbacks.front().object.has_value());
}

// The GUI installs hooks that run a Document signal on the main thread and block the emitting
// thread until it is done. A worker that emitted one would wait for the main thread, which waits
// for the worker (and the real hook releases a GIL the worker does not hold). These hooks count
// such calls, and run them inline otherwise.
namespace
{
std::thread::id g_mainThread;
std::atomic<int> g_blockingFromWorker {0};

bool testIsMainThread()
{
    return std::this_thread::get_id() == g_mainThread;
}

void testInvoke(std::function<void()>&& fn, bool blocking)
{
    if (blocking && !testIsMainThread()) {
        ++g_blockingFromWorker;
    }
    fn();
}
}  // namespace

TEST_F(ParallelRecomputeBodies, WorkersNeverReachTheMainThreadSignalHooks)
{
    buildBodies(6);
    hGrp->SetInt("ParallelRecomputeThreads", 0);
    forceRecompute();
    const auto serial = volumes();

    int changeEditor = 0;
    auto conn = doc->signalChangePropertyEditor.connect(
        [&changeEditor](const App::Document&, const App::Property&) { ++changeEditor; });

    g_mainThread = std::this_thread::get_id();
    g_blockingFromWorker = 0;
    App::MainThreadSignalConfig::setHooks(&testIsMainThread, &testInvoke);
    hGrp->SetInt("ParallelRecomputeThreads", 4);
    for (int rep = 0; rep < 3; ++rep) {
        forceRecompute();
    }
    App::MainThreadSignalConfig::setHooks(nullptr, nullptr);
    conn.disconnect();

    EXPECT_GT(App::ParallelRecompute::lastStats().workerTasks, 0);
    EXPECT_EQ(g_blockingFromWorker.load(), 0);
    // Pad::execute marks Direction read-only on a worker; the observer still hears about it,
    // on the calling thread
    EXPECT_GT(changeEditor, 0);
    EXPECT_EQ(volumes(), serial);
}

// NOLINTEND(readability-magic-numbers,cppcoreguidelines-avoid-magic-numbers)
