# SPDX-License-Identifier: LGPL-2.1-or-later

"""GUI test suite of the Surface module: ``FreeCAD -t TestSurfaceGui``."""

from SurfaceTests.TestSurfaceAnalysisGui import TestSurfaceAnalysisGui  # noqa: F401
from SurfaceTests.TestSurfaceAnalysisCommands import TestSurfaceAnalysisCommands  # noqa: F401
from SurfaceTests.TestGordonGui import TestGordonGui  # noqa: F401
from SurfaceTests.TestTwoRailGui import TestTwoRailGui  # noqa: F401
from SurfaceTests.TestBlendSurfaceGui import TestBlendSurfaceGui  # noqa: F401
from SurfaceTests.TestPoleEditGui import TestPoleEditGui  # noqa: F401
from SurfaceTests.TestPoleEditDragGui import TestPoleEditDragGui, TestPoleEditDragTallViewGui, TestPoleEditTwoViewsGui  # noqa: F401
from SurfaceTests.TestMatchSurfaceGui import TestMatchSurfaceGui  # noqa: F401
from SurfaceTests.TestMoldGui import TestMoldGuiCommands, TestMoldGuiOverlays, TestMoldGuiSideActionsAndBase  # noqa: F401
