# SPDX-License-Identifier: LGPL-2.1-or-later
"""Run the Routing GUI tests: FreeCAD -t TestRoutingGui (needs the GUI binary; Qt's offscreen platform is enough)."""

import unittest

from RoutingGuiTests import load_tests  # noqa: F401  (unittest protocol)
