# SPDX-License-Identifier: LGPL-2.1-or-later
"""GUI commands of the Routing workbench (cad-fork G17 slices 5c-2a, 5c-2b, 6c-1 and 6c-2). Imported only from ``InitGui``.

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
COMMANDS.update({
    "Routing_Fitting": (
        "Pipe fitting",
        "Add an elbow, tee, reducer or flange, free or docked at a port of a pipe or fitting",
        "Open the pipe fitting panel",
        "Routing_Fitting",
    ),
    "Routing_Clash": (
        "Clash check",
        "Find pipes and fittings that overlap, touch or come too close",
        "Open the clash check panel",
        "Routing_Clash",
    ),
    "Routing_Bom": (
        "Pipe list",
        "List the pipes and fittings with cut lengths and masses, and save it as CSV",
        "Open the pipe list panel",
        "Routing_Bom",
    ),
    "Routing_Harness": (
        "Wire harness",
        "Build a wire harness from selected sketches or Draft wires, or edit a selected harness",
        "Open the wire harness panel for the selected paths or harness",
        "Routing_Harness",
    ),
    "Routing_Nailboard": (
        "Nailboard drawing",
        "Lay a wire harness flat at full size on a drawing sheet with lengths, node names and a wire list",
        "Open the nailboard drawing panel for the selected harness",
        "Routing_Nailboard",
    ),
    "Routing_ExportNailboard": (
        "Export nailboard",
        "Save a nailboard drawing or its wire list as SVG, PDF or DXF",
        "Open the export nailboard panel",
        "Routing_ExportNailboard",
    ),
})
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


class _Fitting(_Command):
    name = "Routing_Fitting"

    def IsActive(self):
        return Gui.ActiveDocument is not None and not Gui.Control.activeDialog()

    def _panel(self):
        return self._panels().FittingPanel()


class _Clash(_Command):
    name = "Routing_Clash"

    def IsActive(self):
        return not Gui.Control.activeDialog() and len(S.active_features()) >= 2

    def _panel(self):
        return self._panels().ClashPanel()


class _Bom(_Command):
    name = "Routing_Bom"

    def IsActive(self):
        return not Gui.Control.activeDialog() and len(S.active_features()) >= 1

    def _panel(self):
        return self._panels().BomPanel()


class _Harness(_Command):
    name = "Routing_Harness"

    def IsActive(self):
        return Gui.ActiveDocument is not None and not Gui.Control.activeDialog() and S.harness_command_active()

    def _panel(self):
        return self._panels().HarnessPanel()


class _Nailboard(_Command):
    name = "Routing_Nailboard"

    def IsActive(self):
        return Gui.ActiveDocument is not None and not Gui.Control.activeDialog() and S.resolve_harness() is not None

    def _panel(self):
        return self._panels().NailboardPanel()


class _ExportNailboard(_Command):
    name = "Routing_ExportNailboard"

    def IsActive(self):
        return not Gui.Control.activeDialog() and len(S.active_nailboards()) >= 1

    def _panel(self):
        return self._panels().ExportPanel()


for _cls in (_Route, _Run, _Fitting, _Clash, _Bom, _Harness, _Nailboard, _ExportNailboard):
    Gui.addCommand(_cls.name, _cls())
