# SPDX-License-Identifier: LGPL-2.1-or-later
"""GUI commands of the Routing workbench (cad-fork G17 slice 5c-2a). Imported only from ``InitGui``.

``Routing_Route`` opens the Pipe route panel and ``Routing_Run`` the Fitted run panel, both on the selected sketch, Draft wire
or picked vertices (``RoutingPanels.resolve_source``). A command is active with a document, no open task dialog and a usable
selection; an invalid sketch still activates it, so the panel can say why it is refused.
"""

import FreeCAD
import FreeCADGui as Gui

import RoutingSelection as S
import RoutingViewProviders as VP

#: command name -> (menu text, tool tip, status tip, icon name); the order is the toolbar and menu order
COMMANDS = {
    "Routing_Route": (
        "Pipe route",
        "Build a bent pipe or tube along a sketch, Draft wire or picked points",
        "Open the pipe route panel for the selected path",
        "Routing_Route",
    ),
    "Routing_Run": (
        "Fitted run",
        "Build straight pipes and welded elbows along a sketch, Draft wire or picked points",
        "Open the fitted run panel for the selected path",
        "Routing_Run",
    ),
}
TOOLBAR = list(COMMANDS)
MENU = list(COMMANDS)


class _Command:
    name = ""

    def GetResources(self):
        text, tip, status, icon = COMMANDS[self.name]
        return {"Pixmap": VP.icon_path(icon), "MenuText": text, "ToolTip": tip, "StatusTip": status}

    def IsActive(self):
        return Gui.ActiveDocument is not None and not Gui.Control.activeDialog() and S.source_is_active()

    def _panel(self):
        raise NotImplementedError

    @staticmethod
    def _panels():
        import RoutingPanels  # the panels import PySide: only when one opens

        return RoutingPanels

    def Activated(self):
        if Gui.Control.activeDialog():
            FreeCAD.Console.PrintWarning("Routing: close the open task panel first\n")
            return
        try:
            self._panels().show(self._panel())
        except Exception as e:  # noqa: BLE001  (never a traceback in the report view)
            FreeCAD.Console.PrintError("Routing: %s\n" % (e.args[0] if e.args else e))


class _Route(_Command):
    name = "Routing_Route"

    def _panel(self):
        return self._panels().RoutePanel()


class _Run(_Command):
    name = "Routing_Run"

    def _panel(self):
        return self._panels().RunPanel()


for _cls in (_Route, _Run):
    Gui.addCommand(_cls.name, _cls())
