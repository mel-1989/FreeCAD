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
