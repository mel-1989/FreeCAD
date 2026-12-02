# SPDX-License-Identifier: LGPL-2.1-or-later
"""View providers of the Routing features (cad-fork G17 slices 5c-2a and 6c-1): an icon and, above all, a proxy.

A route or fitting made in a live GUI session draws nothing until a view provider proxy is set, so ``makeRoute``, ``makeFitting``,
``makeHarness`` and ``makeNailboard`` call ``attach`` when the GUI is up. The proxies keep no state (``dumps`` and ``loads`` return nothing), so a
saved document restores them from the class name alone, and a build without this module opens the document with the default
provider. No Qt widget and no PySide import here: the workbench icon is read from this module while ``InitGui.py`` runs.

Clean room: written from the FreeCAD Python view provider API.
"""

import os

ICON_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons")


def icon_path(name):
    return os.path.join(ICON_DIR, name + ".svg")


class _Base:
    icon = "Routing_Route"

    def __init__(self, vobj=None):
        if vobj is not None:
            vobj.Proxy = self

    def attach(self, vobj):
        return

    def getIcon(self):
        return icon_path(self.icon)

    def dumps(self):
        return None

    def loads(self, state):
        return None


class VPRoute(_Base):
    icon = "Routing_Route"


class VPFitting(_Base):
    icon = "Routing_Run"


class VPHarness(_Base):
    icon = "Routing_Harness"


class VPNailboard(_Base):
    icon = "Routing_Nailboard"


#: object proxy class name -> view provider class
BY_TYPE = {"Route": VPRoute, "Fitting": VPFitting, "Harness": VPHarness, "Nailboard": VPNailboard}


def attach(obj):
    """Set the matching view provider proxy on a new feature (only with the GUI up)."""
    cls = BY_TYPE.get(type(obj.Proxy).__name__)
    obj.ViewObject.Proxy = cls() if cls else 0
