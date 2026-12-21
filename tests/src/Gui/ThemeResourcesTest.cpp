// SPDX-License-Identifier: LGPL-2.1-or-later

#include <gtest/gtest.h>

#include <QColor>
#include <QCoreApplication>
#include <QDir>
#include <QFile>
#include <QGuiApplication>
#include <QImage>
#include <QPixmap>
#include <QTemporaryDir>

#include <Base/Parameter.h>
#include <Gui/BitmapFactory.h>
#include <Gui/PreferencePackManager.h>

#include <src/App/InitApplication.h>

namespace
{

const char* inkSvg =
    "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 24 24\" width=\"24\" height=\"24\">"
    "<rect width=\"24\" height=\"24\" fill=\"#14213d\"/></svg>";
const char* stockSvg =
    "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 24 24\" width=\"24\" height=\"24\">"
    "<rect width=\"24\" height=\"24\" fill=\"#00ff00\"/></svg>";

QRgb center(const QPixmap& pixmap)
{
    const QImage image = pixmap.toImage();
    return image.pixel(image.width() / 2, image.height() / 2) | 0xff000000;
}

class ThemeResourcesTest: public ::testing::Test
{
protected:
    static void SetUpTestSuite()
    {
        tests::initApplication();
        if (!QCoreApplication::instance()) {
            static int argc = 1;
            static char arg0[] = "Gui_tests_run";
            static char* argv[] = {arg0, nullptr};
            static QGuiApplication app(argc, argv);
        }
    }

    void write(const QString& relative, const char* content)
    {
        QDir().mkpath(QFileInfo(dir.filePath(relative)).absolutePath());
        QFile file(dir.filePath(relative));
        ASSERT_TRUE(file.open(QIODevice::WriteOnly));
        file.write(content);
    }

    void SetUp() override
    {
        ASSERT_TRUE(dir.isValid());
        oldQss = QDir::searchPaths(QStringLiteral("qss"));
        oldIcons = QDir::searchPaths(QStringLiteral("icons"));
        QDir::addSearchPath(QStringLiteral("qss"), dir.path());
        QDir::addSearchPath(QStringLiteral("icons"), dir.filePath(QStringLiteral("stock")));
        write(QStringLiteral("stock/Test_Icon.svg"), stockSvg);
        write(QStringLiteral("themed/Test_Icon.svg"), inkSvg);
        Gui::BitmapFactory().setThemeIcons(QString(), QColor(), QColor());
    }

    void TearDown() override
    {
        Gui::BitmapFactory().setThemeIcons(QString(), QColor(), QColor());
        QDir::setSearchPaths(QStringLiteral("qss"), oldQss);
        QDir::setSearchPaths(QStringLiteral("icons"), oldIcons);
    }

    QTemporaryDir dir;
    QStringList oldQss, oldIcons;
};

}  // namespace

TEST_F(ThemeResourcesTest, withoutThemeFolderStockIconIsUsed)
{
    EXPECT_EQ(center(Gui::BitmapFactory().pixmap("Test_Icon")), QColor(0, 255, 0).rgb());
}

TEST_F(ThemeResourcesTest, themeFolderComesBeforeStockAndInkIsSubstituted)
{
    Gui::BitmapFactory().setThemeIcons(QStringLiteral("themed"), QColor(255, 0, 0), QColor(0, 0, 255));
    EXPECT_EQ(center(Gui::BitmapFactory().pixmap("Test_Icon")), QColor(255, 0, 0).rgb());
    // the SVG path used by overlays and the tree resolves the same file
    const QPixmap px = Gui::BitmapFactory().pixmapFromSvg("Test_Icon", QSizeF(16, 16));
    EXPECT_EQ(center(px), QColor(255, 0, 0).rgb());
}

TEST_F(ThemeResourcesTest, changingColourOrSwitchingOffDropsCachedPixmaps)
{
    Gui::BitmapFactory().setThemeIcons(QStringLiteral("themed"), QColor(255, 0, 0), QColor(0, 0, 255));
    EXPECT_EQ(center(Gui::BitmapFactory().pixmap("Test_Icon")), QColor(255, 0, 0).rgb());
    Gui::BitmapFactory().setThemeIcons(QStringLiteral("themed"), QColor(1, 2, 3), QColor(0, 0, 255));
    EXPECT_EQ(center(Gui::BitmapFactory().pixmap("Test_Icon")), QColor(1, 2, 3).rgb());
    Gui::BitmapFactory().setThemeIcons(QString(), QColor(), QColor());
    EXPECT_EQ(center(Gui::BitmapFactory().pixmap("Test_Icon")), QColor(0, 255, 0).rgb());
}

TEST_F(ThemeResourcesTest, nameWithoutThemeIconFallsBackToStock)
{
    write(QStringLiteral("stock/Only_Stock.svg"), stockSvg);
    Gui::BitmapFactory().setThemeIcons(QStringLiteral("themed"), QColor(255, 0, 0), QColor(0, 0, 255));
    EXPECT_EQ(center(Gui::BitmapFactory().pixmap("Only_Stock")), QColor(0, 255, 0).rgb());
}

namespace
{
}  // namespace

class PreferenceRestoreTest: public ::testing::Test
{
protected:
    static void SetUpTestSuite()
    {
        tests::initApplication();
    }
};

TEST_F(PreferenceRestoreTest, restoresValuesAndAbsenceAndKeepsUserChanges)
{
    auto mgr = ParameterManager::Create();
    mgr->CreateDocument();
    auto user = mgr->GetGroup("BaseApp");
    user->GetGroup("Preferences/View")->SetUnsigned("BackgroundColor", 1);
    user->GetGroup("Preferences/View")->SetBool("Kept", true);

    auto packMgr = ParameterManager::Create();
    packMgr->CreateDocument();
    auto pack = packMgr->GetGroup("BaseApp");
    pack->GetGroup("Preferences/View")->SetUnsigned("BackgroundColor", 2);  // existed
    pack->GetGroup("Preferences/View")->SetUnsigned("BackgroundColor2", 3);  // absent before
    pack->GetGroup("Preferences/View")->SetBool("Kept", false);              // user changes later

    Gui::PreferencePack::recordPrevious(user, pack);
    pack->insertTo(user);
    user->GetGroup("Preferences/View")->SetBool("Kept", true);  // the user's own change

    EXPECT_TRUE(Gui::PreferencePack::restorePrevious(user));
    auto view = user->GetGroup("Preferences/View");
    EXPECT_EQ(view->GetUnsigned("BackgroundColor", 99), 1UL);
    EXPECT_EQ(view->GetUnsigned("BackgroundColor2", 99), 99UL);
    EXPECT_TRUE(view->GetBool("Kept", false));
    EXPECT_FALSE(user->GetGroup("Preferences/Themes")->HasGroup("Restore"));
    EXPECT_FALSE(Gui::PreferencePack::restorePrevious(user));  // nothing left to restore
}

TEST_F(PreferenceRestoreTest, hiddenDockFlagsLeftByAnOverlayThemeAreDropped)
{
    auto mgr = ParameterManager::Create();
    mgr->CreateDocument();
    auto user = mgr->GetGroup("BaseApp");
    auto docks = user->GetGroup("MainWindow/DockWindows");

    auto packMgr = ParameterManager::Create();
    packMgr->CreateDocument();
    auto pack = packMgr->GetGroup("BaseApp");
    pack->GetGroup("MainWindow/DockWindows/OverlayLeft")->SetASCII("Widgets", "Tree view,");

    Gui::PreferencePack::recordPrevious(user, pack);
    pack->insertTo(user);
    docks->SetBool("Std_TreeView", false);      // saved while the tree lived in the overlay
    docks->SetBool("Std_PropertyView", false);
    docks->SetBool("Std_ComboView", true);      // visible: stays

    EXPECT_TRUE(Gui::PreferencePack::restorePrevious(user));
    EXPECT_EQ(docks->GetBool("Std_TreeView", true), true);  // gone, so the default shows
    EXPECT_EQ(docks->GetBool("Std_PropertyView", true), true);
    EXPECT_TRUE(docks->GetBool("Std_ComboView", false));
    EXPECT_TRUE(docks->GetBoolMap().size() == 1);
}

TEST_F(PreferenceRestoreTest, switchingBetweenTwoPacksKeepsTheOriginal)
{
    auto mgr = ParameterManager::Create();
    mgr->CreateDocument();
    auto user = mgr->GetGroup("BaseApp");
    user->GetGroup("Preferences/View")->SetUnsigned("BackgroundColor", 1);

    auto aMgr = ParameterManager::Create();
    aMgr->CreateDocument();
    auto a = aMgr->GetGroup("BaseApp");
    a->GetGroup("Preferences/View")->SetUnsigned("BackgroundColor", 2);
    a->GetGroup("Preferences/View")->SetUnsigned("OnlyInA", 5);
    auto bMgr = ParameterManager::Create();
    bMgr->CreateDocument();
    auto b = bMgr->GetGroup("BaseApp");
    b->GetGroup("Preferences/View")->SetUnsigned("BackgroundColor", 3);

    // what PreferencePack::apply does for each pack: restore, record, write
    for (auto& pack : {a, b, a}) {
        Gui::PreferencePack::restorePrevious(user);
        Gui::PreferencePack::recordPrevious(user, pack);
        pack->insertTo(user);
    }
    EXPECT_EQ(user->GetGroup("Preferences/View")->GetUnsigned("BackgroundColor"), 2UL);

    // a pack without the tag: only the restore step
    Gui::PreferencePack::restorePrevious(user);
    auto view = user->GetGroup("Preferences/View");
    EXPECT_EQ(view->GetUnsigned("BackgroundColor", 99), 1UL);
    EXPECT_EQ(view->GetUnsigned("OnlyInA", 99), 99UL);
}

TEST_F(PreferenceRestoreTest, noRecordMeansNoChange)
{
    auto mgr = ParameterManager::Create();
    mgr->CreateDocument();
    auto user = mgr->GetGroup("BaseApp");
    user->GetGroup("Preferences/View")->SetUnsigned("BackgroundColor", 1);
    EXPECT_FALSE(Gui::PreferencePack::restorePrevious(user));
    EXPECT_EQ(user->GetGroup("Preferences/View")->GetUnsigned("BackgroundColor"), 1UL);
    EXPECT_FALSE(user->GetGroup("Preferences")->HasGroup("Themes"));
}
