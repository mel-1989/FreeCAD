# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2022 Werner Mayer
# SPDX-FileNotice: Part of the FreeCAD project.

################################################################################
#                                                                              #
#   FreeCAD is free software: you can redistribute it and/or modify            #
#   it under the terms of the GNU Lesser General Public License as             #
#   published by the Free Software Foundation, either version 2.1              #
#   of the License, or (at your option) any later version.                     #
#                                                                              #
#   FreeCAD is distributed in the hope that it will be useful,                 #
#   but WITHOUT ANY WARRANTY; without even the implied warranty                #
#   of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.                    #
#   See the GNU Lesser General Public License for more details.                #
#                                                                              #
#   You should have received a copy of the GNU Lesser General Public           #
#   License along with FreeCAD. If not, see https://www.gnu.org/licenses       #
#                                                                              #
################################################################################


# Unit test for the Surface module
from SurfaceTests.TestBlendCurve import TestBlendCurve
from SurfaceTests.TestGeomFillSurface import TestGeomFillSurface
from SurfaceTests.TestGordon import TestGordonApi, TestGordonUsable, TestGordonFeature
from SurfaceTests.TestMoldAnalysis import TestMoldAnalysis
from SurfaceTests.TestMoldTooling import TestMoldTooling
from SurfaceTests.TestMoldSideAction import TestMoldSideAction
from SurfaceTests.TestMoldBase import TestMoldBase
from SurfaceTests.TestSurfaceAnalysis import TestSurfaceAnalysis
from SurfaceTests.TestTwoRail import (
    TestTwoRailApi,
    TestTwoRailUsable,
    TestTwoRailFeature,
    TestDeletedInputs,
)
from SurfaceTests.TestBlendSurface import (
    TestBlendSurfaceApi,
    TestBlendSurfaceUsable,
    TestBlendSurfaceFeature,
    TestCrossDocumentCopy,
    TestCopyOfFailedFeature,
)
from SurfaceTests.TestPoleEdit import (
    TestPoleEditApi,
    TestPoleEditLocks,
    TestPoleEditFeature,
)
from SurfaceTests.TestSurfaceMatch import (
    TestMatchPlane,
    TestMatchCurved,
    TestMatchFold,
    TestMatchRefusals,
    TestMatchUsable,
)
from SurfaceTests.TestMatchSurfaceFeature import (
    TestMatchSurfaceFeature,
    TestAdjacentSideWarning,
    TestRepairR120,
)
from SurfaceTests.TestReferenceErrors import (
    TestReferenceErrors,
    TestFillingFollowsSupportFace,
    TestFillingRescue,
    TestFillingSeam,
    TestFillingInsertThenDelete,
    TestFillingUndoAndEdits,
    TestSectionsSewingReferences,
)

__all__ = [
    "TestBlendCurve",
    "TestGeomFillSurface",
    "TestGordonApi",
    "TestGordonUsable",
    "TestGordonFeature",
    "TestMoldAnalysis",
    "TestMoldTooling",
    "TestMoldSideAction",
    "TestMoldBase",
    "TestSurfaceAnalysis",
    "TestTwoRailApi",
    "TestTwoRailUsable",
    "TestTwoRailFeature",
    "TestDeletedInputs",
    "TestBlendSurfaceApi",
    "TestBlendSurfaceUsable",
    "TestBlendSurfaceFeature",
    "TestCrossDocumentCopy",
    "TestCopyOfFailedFeature",
    "TestPoleEditApi",
    "TestPoleEditLocks",
    "TestPoleEditFeature",
    "TestMatchPlane",
    "TestMatchCurved",
    "TestMatchFold",
    "TestMatchRefusals",
    "TestMatchUsable",
    "TestMatchSurfaceFeature",
    "TestAdjacentSideWarning",
    "TestRepairR120",
    "TestReferenceErrors",
    "TestFillingFollowsSupportFace",
    "TestFillingRescue",
    "TestFillingSeam",
    "TestFillingInsertThenDelete",
    "TestFillingUndoAndEdits",
    "TestSectionsSewingReferences",
]
