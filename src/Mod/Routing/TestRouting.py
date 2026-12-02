# SPDX-License-Identifier: LGPL-2.1-or-later
"""Routing test suite entry point (FreeCAD.__unit_test__ lists "TestRouting")."""

from RoutingTests.testRoute import (  # noqa: F401
    TestBom,
    TestBuild,
    TestDegenerate,
    TestErrors,
    TestFeature,
    TestHygiene,
    TestKernelErrorsWrapped,
    TestPlan,
    TestTables,
)
from RoutingTests.testRepair import TestR148  # noqa: F401
from RoutingTests.testFitting import (  # noqa: F401
    TestFitBom,
    TestFitFeature,
    TestFitHygiene,
    TestFitMate,
    TestFitRoute,
    TestFitSolids,
    TestFitTables,
)
from RoutingTests.testRepair2 import TestR149  # noqa: F401
from RoutingTests.testRepair3 import TestR156  # noqa: F401
from RoutingTests.testRepair4 import TestR162  # noqa: F401
from RoutingTests.testClash import (  # noqa: F401
    TestClashErrors,
    TestClashHygiene,
    TestClashPurity,
    TestFrames,
    TestOverlaps,
    TestPortsAndMating,
    TestR157,
    TestRandomPoses,
    TestTouchCloseClear,
)
from RoutingTests.testSource import (  # noqa: F401
    TestContainers,
    TestHeadless,
    TestPathFromObject,
    TestPlanRun,
)
from RoutingTests.testMating import (  # noqa: F401
    TestBomCsv,
    TestMatePlacement,
    TestMatingHeadless,
    TestPortsAndSizes,
)
from RoutingTests.testHarness import (  # noqa: F401
    TestBuild as TestHarnessBuild,
    TestBundle,
    TestChecks,
    TestFeature as TestHarnessFeature,
    TestHarnessHygiene,
    TestPlan as TestHarnessPlan,
    TestRows,
    TestTables as TestHarnessTables,
)
from RoutingTests.testNailboard import (  # noqa: F401
    TestDrawing,
    TestLayout,
    TestNailboardHygiene,
    TestRepairR164,
)
from RoutingTests.testHarnessSource import (  # noqa: F401
    TestContainers as TestHarnessContainers,
    TestRefusals as TestHarnessRefusals,
    TestSkeleton,
    TestSourceHeadless,
)
