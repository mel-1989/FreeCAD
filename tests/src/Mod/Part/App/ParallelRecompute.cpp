// SPDX-License-Identifier: LGPL-2.1-or-later

// THROWAWAY PROBE (G05 slice 6, stage 2): drives the parallel recompute prototype on four
// independent Part chains (box, cylinder, cut, fuse) so a ThreadSanitizer build can count races.

#include <gtest/gtest.h>

#include <cstdio>
#include <cstdlib>
#include <vector>

#include <App/Application.h>
#include <App/Document.h>
#include "Mod/Part/App/FeaturePartBox.h"
#include "Mod/Part/App/FeaturePartCut.h"
#include "Mod/Part/App/FeaturePartFuse.h"
#include <src/App/InitApplication.h>

#include "PartTestHelpers.h"

class ParallelRecomputeProbe: public ::testing::Test
{
protected:
    static void SetUpTestSuite()
    {
        tests::initApplication();
    }
};

static void fourChains()
{
    fprintf(stderr, "STAGE resdir %s\n", App::Application::getResourceDir().c_str());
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
    fprintf(stderr, "STAGE built\n");
    // serial reference
    unsetenv("FC_PROBE_PARALLEL_RECOMPUTE");
    doc->recompute();
    double ref = PartTestHelpers::getVolume(tops[0]->Shape.getValue());
    fprintf(stderr, "STAGE serial ref %f\n", ref);
    ASSERT_GT(ref, 0.0);

    setenv("FC_PROBE_PARALLEL_RECOMPUTE", "4", 1);
    for (int rep = 0; rep < 5; ++rep) {
        for (auto* o : doc->getObjects()) {
            o->touch();
        }
        doc->recompute();
        for (auto* t : tops) {
            EXPECT_DOUBLE_EQ(PartTestHelpers::getVolume(t->Shape.getValue()), ref);
        }
    }
    unsetenv("FC_PROBE_PARALLEL_RECOMPUTE");
    App::GetApplication().closeDocument(name.c_str());
}

TEST_F(ParallelRecomputeProbe, fourIndependentChains)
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
