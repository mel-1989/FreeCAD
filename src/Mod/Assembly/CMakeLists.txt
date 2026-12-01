# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileNotice: Part of the FreeCAD project.

disable_occt8_deprecation_warnings()

if (NOT FREECAD_USE_EXTERNAL_ONDSELSOLVER)
include_directories(
    ${CMAKE_SOURCE_DIR}/src/3rdParty/OndselSolver
)
else ()
    check_include_file_cxx(OndselSolver/enum.h HAVE_ONDSELSOLVER_H)
    if (NOT HAVE_ONDSELSOLVER_H)
        message(FATAL_ERROR "FREECAD_USE_EXTERNAL_ONDSELSOLVER is set but the required system includes are not available")
    endif ()
endif ()

add_subdirectory(App)

if(BUILD_GUI)
    add_subdirectory(Gui)
endif(BUILD_GUI)

set(Assembly_Scripts
    Init.py
    CommandCreateAssembly.py
    CommandCreateBom.py
    CommandInsertLink.py
    CommandInsertNewPart.py
    CommandSolveAssembly.py
    CommandCreateJoint.py
    CommandCreateView.py
    CommandCreateSimulation.py
    CommandCreateSnapshot.py
    CommandExportASMT.py
    TestAssemblyApp.py
    JointObject.py
    Preferences.py
    AssemblyImport.py
    SoSwitchMarker.py
    UtilsAssembly.py
    Interference.py
    AssemblyFeature.py
    InterferencePanel.py
    ReplaceComponent.py
    AssemblyConfiguration.py
    AssemblySkeleton.py
    AssemblyMotion.py
    TestAssemblyInterferenceGui.py
    CommandCheckInterference.py
    CommandReplaceComponent.py
    ReplacePanel.py
    TestAssemblyReplaceComponentGui.py
    CommandCreateAssemblyFeature.py
    AssemblyFeaturePanel.py
    ViewProviderAssemblyFeature.py
    TestAssemblyFeatureGui.py
    CommandConfigurations.py
    ConfigurationsPanel.py
    ViewProviderAssemblyConfiguration.py
    TestAssemblyConfigurationsGui.py
    CommandSkeleton.py
    SkeletonPanel.py
    TestAssemblySkeletonGui.py
    CommandMotion.py
    MotionStudyPanel.py
    TestAssemblyMotionGui.py
)

if(BUILD_GUI)
    list (APPEND Assembly_Scripts InitGui.py TestAssemblyGui.py)
endif(BUILD_GUI)

INSTALL(
    FILES
    ${Assembly_Scripts}
    DESTINATION
    Mod/Assembly
)

SET(AssemblyScripts_SRCS
    Assembly/__init__.py
)

# Command icons shipped as files (the compiled icon resource would need a rebuild of the GUI library); referenced by path.
SET(Assembly_Icons
    icons/Assembly_CheckInterference.svg
    icons/Assembly_ReplaceComponent.svg
    icons/Assembly_RepairJointReference.svg
    icons/Assembly_CreateAssemblyCut.svg
    icons/Assembly_CreateAssemblyHole.svg
    icons/Assembly_EditAssemblyFeature.svg
    icons/Assembly_Configurations.svg
    icons/Assembly_PublishSkeletonGeometry.svg
    icons/Assembly_SubscribeSkeleton.svg
    icons/Assembly_CreateMotionStudy.svg
    icons/Assembly_EditMotionStudy.svg
    icons/Assembly_AddMotionGravity.svg
    icons/Assembly_AddMotionForce.svg
    icons/Assembly_AddMotionTorque.svg
    icons/Assembly_AddMotionSpring.svg
    icons/Assembly_AddMotionDamper.svg
    icons/Assembly_AddMotionContact.svg
)


SET(AssemblyTests_SRCS
    AssemblyTests/__init__.py
    AssemblyTests/TestCore.py
    AssemblyTests/TestCommandCreateView.py
    AssemblyTests/TestCommandInsertLink.py
    AssemblyTests/TestSimulationExport.py
    AssemblyTests/TestInterference.py
    AssemblyTests/interference_corpus.py
    AssemblyTests/TestReplaceComponent.py
    AssemblyTests/replace_corpus.py
    AssemblyTests/TestAssemblyFeature.py
    AssemblyTests/feature_corpus.py
    AssemblyTests/TestConfigurations.py
    AssemblyTests/TestConfigurationsOldFile.py
    AssemblyTests/ConfigSuppressGroupRemoval_pre4b.FCStd
    AssemblyTests/configuration_corpus.py
    AssemblyTests/TestSkeleton.py
    AssemblyTests/TestMotion.py
    AssemblyTests/TestBom.py
    AssemblyTests/TestSuppressedLinks.py
    AssemblyTests/motion_corpus.py
    AssemblyTests/skeleton_corpus.py
    AssemblyTests/interference_gui_fixture.py
    AssemblyTests/TestInterferenceGui.py
    AssemblyTests/replace_gui_fixture.py
    AssemblyTests/TestReplaceComponentGui.py
    AssemblyTests/feature_gui_fixture.py
    AssemblyTests/TestFeatureGui.py
    AssemblyTests/configuration_gui_fixture.py
    AssemblyTests/TestConfigurationsGui.py
    AssemblyTests/skeleton_gui_fixture.py
    AssemblyTests/TestSkeletonGui.py
    AssemblyTests/motion_gui_fixture.py
    AssemblyTests/TestMotionGui.py
    AssemblyTests/mocks/__init__.py
    AssemblyTests/mocks/MockGui.py
)


SET(all_files
    ${AssemblyTests_SRCS}
    ${AssemblyScripts_SRCS}
    ${Assembly_Icons}
)

ADD_CUSTOM_TARGET(AssemblyScripts ALL
    SOURCES ${all_files}
)

SET(test_files
    ${Assembly_Scripts}
    ${AssemblyTests_SRCS}
)

ADD_CUSTOM_TARGET(AssemblyTests ALL
    SOURCES ${test_files}
)

# Target AssemblyScripts handles copying AssemblyTests_SRCS and AssemblyScripts_SRCS
fc_copy_sources(AssemblyScripts "${CMAKE_BINARY_DIR}/Mod/Assembly" ${all_files})

# Target AssemblyTests should only handle copying the remaining Assembly_Scripts
# to avoid racing with AssemblyScripts over the same files.
fc_copy_sources(AssemblyTests "${CMAKE_BINARY_DIR}/Mod/Assembly" ${Assembly_Scripts})

# Ensure AssemblyScripts finishes its directory creation and copying before
# AssemblyTests begins.
add_dependencies(AssemblyTests AssemblyScripts)

INSTALL(
    FILES
        ${AssemblyTests_SRCS}
    DESTINATION
        Mod/Assembly/AssemblyTests
)
INSTALL(
    FILES
        ${AssemblyScripts_SRCS}
    DESTINATION
        Mod/Assembly/Assembly
)
INSTALL(
    FILES
        ${Assembly_Icons}
    DESTINATION
        Mod/Assembly/icons
)
