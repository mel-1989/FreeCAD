# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileNotice: Part of the FreeCAD project.

disable_occt8_deprecation_warnings()

add_subdirectory(App)
if(BUILD_GUI)
    add_subdirectory(Gui)
endif(BUILD_GUI)

set(Surface_Scripts
    Init.py
    SurfaceAnalysis.py
    MoldAnalysis.py
    MoldTooling.py
    MoldSideAction.py
    MoldBase.py
    SurfaceGordon.py
    SurfaceTwoRail.py
    SurfaceBlendSurface.py
    SurfacePoleEdit.py
    SurfaceMatch.py
    TestSurfaceApp.py
)

set(Surface_TestScripts
    SurfaceTests/__init__.py
    SurfaceTests/TestBlendCurve.py
    SurfaceTests/TestGeomFillSurface.py
    SurfaceTests/TestGordon.py
    SurfaceTests/TestGordonGui.py
    SurfaceTests/TestTwoRail.py
    SurfaceTests/TestTwoRailGui.py
    SurfaceTests/TestBlendSurface.py
    SurfaceTests/TestBlendSurfaceGui.py
    SurfaceTests/TestPoleEdit.py
    SurfaceTests/TestPoleEditGui.py
    SurfaceTests/TestPoleEditDragGui.py
    SurfaceTests/TestSurfaceMatch.py
    SurfaceTests/TestMatchSurfaceFeature.py
    SurfaceTests/TestMatchSurfaceGui.py
    SurfaceTests/TestReferenceErrors.py
    SurfaceTests/TestMoldAnalysis.py
    SurfaceTests/TestMoldTooling.py
    SurfaceTests/TestMoldSideAction.py
    SurfaceTests/TestMoldBase.py
    SurfaceTests/TestMoldGui.py
    SurfaceTests/TestSurfaceAnalysis.py
    SurfaceTests/TestSurfaceAnalysisCommands.py
    SurfaceTests/TestSurfaceAnalysisGui.py
)

if(BUILD_GUI)
    list (APPEND Surface_Scripts InitGui.py SurfaceAnalysisGui.py MoldGui.py MoldCommands.py SurfaceAnalysisCommands.py SurfaceGordonCommands.py SurfaceTwoRailCommands.py SurfaceBlendSurfaceCommands.py SurfacePoleEditCommands.py SurfaceMatchCommands.py TestSurfaceGui.py)
endif(BUILD_GUI)

add_custom_target(SurfaceScripts ALL
    SOURCES ${Surface_Scripts} ${Surface_TestScripts}
)

fc_target_copy_resource(SurfaceScripts
    ${CMAKE_CURRENT_SOURCE_DIR}
    ${CMAKE_BINARY_DIR}/Mod/Surface
    ${Surface_Scripts}
    ${Surface_TestScripts}
)

install(
    FILES
        ${Surface_Scripts}
    DESTINATION
        Mod/Surface
)

install(
    FILES
        ${Surface_TestScripts}
    DESTINATION
        Mod/Surface/SurfaceTests
)
