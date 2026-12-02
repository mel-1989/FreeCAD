# SPDX-License-Identifier: LGPL-2.1-or-later
# Routing workbench (cad-fork G17 slices 5c-2a to 6c-1): route, fitted run, fitting, clash check, pipe list, nailboard and export panels. Initialize creates no widget.

import FreeCAD
import FreeCADGui as Gui

FreeCAD.__unit_test__ += ["TestRoutingGui"]


class RoutingWorkbench(Gui.Workbench):
    MenuText = "Routing"
    ToolTip = "Pipe and tube routes, fitted runs and cut lists"
    # InitGui.py is exec()d, so a class body cannot see names imported at module level: import inside the expression
    Icon = __import__("RoutingViewProviders").icon_path("Routing_Workbench")

    def Initialize(self):
        import RoutingCommands  # noqa: F401  (registers the commands)

        self.appendToolbar("Routing", RoutingCommands.TOOLBAR)
        self.appendMenu("Routing", RoutingCommands.MENU)

    def GetClassName(self):
        return "Gui::PythonWorkbench"


Gui.addWorkbench(RoutingWorkbench())
