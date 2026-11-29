// SPDX-License-Identifier: LGPL-2.1-or-later

// G05 slice 6: drives the parallel recompute on four independent Part chains (box, cut, fuse),
// also the lane a ThreadSanitizer build counts races on.

#include <gtest/gtest.h>

#include <string>
#include <thread>
#include <vector>

#include <App/Application.h>
#include <App/Document.h>
#include <App/ParallelFlag.h>
#include <App/StringHasher.h>
#include "Mod/Part/App/FeaturePartBox.h"
#include "Mod/Part/App/FeaturePartCut.h"
#include "Mod/Part/App/FeaturePartFuse.h"
#include <src/App/InitApplication.h>

#include "PartTestHelpers.h"

class ParallelRecompute: public ::testing::Test
{
protected:
    static void SetUpTestSuite()
    {
        tests::initApplication();
    }
};

static void fourChains()
{
    auto name = App::GetApplication().getUniqueDocumentName("par");
    App::Document* doc = App::GetApplication().newDocument(name.c_str(), "testUser");
    std::vector<Part::Fuse*> tops;
    for (int k = 0; k < 4; ++k) {
        auto* a = doc->addObject<Part::Box>();
        a->Length.setValue(40);
        a->Width.setValue(30);
        a->Height.setValue(20);
        auto* b = doc->addObject<Part::Box>();
        b->Length.setValue(12);
        b->Width.setValue(12);
        b->Height.setValue(30);
        b->Placement.setValue(Base::Placement(Base::Vector3d(14, 9, -5), Base::Rotation()));
        auto* c = doc->addObject<Part::Cut>();
        c->Base.setValue(a);
        c->Tool.setValue(b);
        auto* d = doc->addObject<Part::Box>();
        d->Length.setValue(10);
        d->Width.setValue(10);
        d->Height.setValue(10);
        d->Placement.setValue(Base::Placement(Base::Vector3d(35, 0, 15), Base::Rotation()));
        auto* e = doc->addObject<Part::Fuse>();
        e->Base.setValue(c);
        e->Tool.setValue(d);
        e->Refine.setValue(false);
        tops.push_back(e);
    }
    // serial reference
    auto hGrp = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Document");
    const long saved = hGrp->GetInt("ParallelRecomputeThreads", 0);
    hGrp->SetInt("ParallelRecomputeThreads", 0);
    doc->recompute();
    double ref = PartTestHelpers::getVolume(tops[0]->Shape.getValue());
    ASSERT_GT(ref, 0.0);

    hGrp->SetInt("ParallelRecomputeThreads", 4);
    for (int rep = 0; rep < 5; ++rep) {
        for (auto* o : doc->getObjects()) {
            o->touch();
        }
        doc->recompute();
        for (auto* t : tops) {
            EXPECT_DOUBLE_EQ(PartTestHelpers::getVolume(t->Shape.getValue()), ref);
        }
    }
    hGrp->SetInt("ParallelRecomputeThreads", saved);
    App::GetApplication().closeDocument(name.c_str());
}

TEST_F(ParallelRecompute, fourIndependentChains)
{
    try {
        fourChains();
    }
    catch (const Base::Exception& e) {
        FAIL() << "Base::Exception: " << e.what();
    }
    catch (const std::exception& e) {
        FAIL() << "std::exception: " << e.what();
    }
}

// Many workers of one level share one document hasher. Ids are handed out and released while
// the level flag is set; without the hasher lock the table is corrupted (the ThreadSanitizer lane
// reports it at once, a release build crashes or loses an id).
TEST_F(ParallelRecompute, ManyThreadsShareOneHasher)
{
    App::StringHasherRef hasher(new App::StringHasher);
    constexpr int threadCount = 8;
    constexpr int rounds = 20000;
    constexpr int names = 64;
    std::vector<std::thread> pool;
    std::vector<int> mismatches(threadCount, 0);
    App::ParallelRecompute::g_levelRunning = true;
    for (int t = 0; t < threadCount; ++t) {
        pool.emplace_back([&, t] {
            std::vector<App::StringIDRef> held;
            for (int i = 0; i < rounds; ++i) {
                const std::string text = "Face" + std::to_string((i * 7 + t) % names);
                App::StringIDRef sid = hasher->getID(text.c_str());
                if (!sid || sid.dataToText() != text) {
                    ++mismatches[t];
                }
                held.push_back(sid);
                if (held.size() > 8) {
                    held.erase(held.begin());
                }
            }
        });
    }
    for (auto& th : pool) {
        th.join();
    }
    App::ParallelRecompute::g_levelRunning = false;
    for (int m : mismatches) {
        EXPECT_EQ(m, 0);
    }
    EXPECT_LE(hasher->size(), static_cast<size_t>(names));
}
