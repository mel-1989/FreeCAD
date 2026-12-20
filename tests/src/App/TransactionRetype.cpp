// SPDX-License-Identifier: LGPL-2.1-or-later
// cad-fork run 169: a step that replaces a dynamic property by another one of the same name.

#include <random>
#include <string>
#include <vector>

#include <gtest/gtest.h>

#include "App/Application.h"
#include "App/Document.h"
#include "App/DocumentObject.h"
#include "App/PropertyStandard.h"
#include "App/PropertyUnits.h"
#include <src/App/InitApplication.h>

class TransactionRetypeTest: public ::testing::Test
{
protected:
    static void SetUpTestSuite()
    {
        tests::initApplication();
    }

    void SetUp() override
    {
        _name = App::GetApplication().getUniqueDocumentName("retype");
        _doc = App::GetApplication().newDocument(_name.c_str(), "testUser");
    }

    void TearDown() override
    {
        App::GetApplication().closeDocument(_name.c_str());
    }

    static std::string typeOf(App::DocumentObject* obj, const char* name)
    {
        auto* prop = obj->getDynamicPropertyByName(name);
        return prop ? std::string(prop->getTypeId().getName()) : "lost";
    }

    static double valueOf(App::DocumentObject* obj, const char* name)
    {
        auto* prop = freecad_cast<App::PropertyFloat*>(obj->getDynamicPropertyByName(name));
        return prop ? prop->getValue() : 0.0;
    }

    std::string _name;
    App::Document* _doc {};
};

// The entries of one step sit in an unordered map keyed by property id, so the order in which they
// are applied depends on the ids and on how many other properties changed. Vary both.
TEST_F(TransactionRetypeTest, undoAndRedoKeepAPropertyThatChangedItsType)
{
    std::mt19937 random(169);  // NOLINT: a fixed seed, so that every run tests the same histories
    auto* obj = _doc->addObject("App::FeatureTest", "Obj");
    ASSERT_NE(obj, nullptr);
    for (int round = 0; round < 500; ++round) {
        const int others = static_cast<int>(random() % 8);
        const int before = static_cast<int>(random() % (others + 1));
        auto* width = static_cast<App::PropertyFloat*>(
            obj->addDynamicProperty("App::PropertyLength", "width", "Test")
        );
        width->setValue(3.0);
        std::vector<App::PropertyFloat*> extra;
        for (int i = 0; i < others; ++i) {
            extra.push_back(static_cast<App::PropertyFloat*>(
                obj->addDynamicProperty("App::PropertyFloat", ("x" + std::to_string(i)).c_str())
            ));
        }
        for (auto shift = random() % 40; shift > 0; --shift) {  // moves the next property id on
            obj->addDynamicProperty("App::PropertyFloat", "shift");
            obj->removeDynamicProperty("shift");
        }
        _doc->clearUndos();

        _doc->openTransaction("retype");
        for (int i = 0; i < before; ++i) {
            extra[i]->setValue(i + 1.0);
        }
        obj->removeDynamicProperty("width");
        width = static_cast<App::PropertyFloat*>(
            obj->addDynamicProperty("App::PropertyDistance", "width", "Test")
        );
        width->setValue(-5.0);
        for (int i = before; i < others; ++i) {
            extra[i]->setValue(i + 1.0);
        }
        _doc->commitTransaction();

        for (int pass = 0; pass < 2; ++pass) {
            ASSERT_TRUE(_doc->undo());
            ASSERT_EQ(typeOf(obj, "width"), "App::PropertyLength") << "undo, round " << round;
            ASSERT_DOUBLE_EQ(valueOf(obj, "width"), 3.0);
            ASSERT_TRUE(_doc->redo());
            ASSERT_EQ(typeOf(obj, "width"), "App::PropertyDistance") << "redo, round " << round;
            ASSERT_DOUBLE_EQ(valueOf(obj, "width"), -5.0);
            for (int i = 0; i < others; ++i) {
                ASSERT_DOUBLE_EQ(valueOf(obj, ("x" + std::to_string(i)).c_str()), i + 1.0);
            }
        }

        obj->removeDynamicProperty("width");
        for (int i = 0; i < others; ++i) {
            obj->removeDynamicProperty(("x" + std::to_string(i)).c_str());
        }
    }
}

// A property that was only added, or only removed, in a step behaves as before.
TEST_F(TransactionRetypeTest, plainAddAndRemoveStillUndo)
{
    auto* obj = _doc->addObject("App::FeatureTest", "Obj");
    _doc->clearUndos();
    _doc->openTransaction("add");
    static_cast<App::PropertyFloat*>(obj->addDynamicProperty("App::PropertyLength", "width"))->setValue(3.0);
    _doc->commitTransaction();
    _doc->openTransaction("remove");
    obj->removeDynamicProperty("width");
    _doc->commitTransaction();
    _doc->undo();
    EXPECT_DOUBLE_EQ(valueOf(obj, "width"), 3.0);
    _doc->undo();
    EXPECT_EQ(typeOf(obj, "width"), "lost");
    _doc->redo();
    EXPECT_DOUBLE_EQ(valueOf(obj, "width"), 3.0);
    _doc->redo();
    EXPECT_EQ(typeOf(obj, "width"), "lost");
}
