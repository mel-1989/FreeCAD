# SPDX-License-Identifier: LGPL-2.1-or-later
"""Pipe and tube size tables, specs and bend radii (cad-fork G17 slice 5a).

Public sources (tables are values only, no standard text and no software was read):

- Steel pipe, outside diameter and wall at two schedules, by nominal size: the schedule 40 and
  schedule 80 pages of Engineers Edge (inches, three decimals, converted at 25.4)
  https://engineersedge.com/fluid_flow/steel-pipe-schedule-40.htm and
  https://engineersedge.com/fluid_flow/steel-pipe-schedule-80.htm, and the metric table of
  Engineering ToolBox https://www.engineeringtoolbox.com/asme-steel-pipes-sizes-d_42.html. The two
  agree to the printed precision; both reproduce the pipe dimension standard, so they share one
  origin. DN90 and the other schedules are left out on purpose.
- Pipe elbow centreline radius: long radius is 1.5 times the nominal size in inches (centre to end
  distance of a 90 degree elbow), floored at 1.5 in for the small sizes, per
  https://texasflange.com/butt-weld-fittings/elbow-long-radius/ and
  https://www.wermac.org/fittings/dim_elbows_c.html; the 3R elbow is three times the nominal size,
  https://texasflange.com/butt-weld-fittings/elbow-90-3r/ (a rule, not a table of rows).
- Tube bends are named by the centreline radius over the outside diameter ("2.5D"): the tube
  bending glossary of The Fabricator https://www.thefabricator.com/glossary/centerline-radius.
- Handbook mass of carbon steel tube, (D - T) * T * 0.0246615 kg/m, is density times the annulus
  area (7.85e-6 kg/mm^3), which is the density used here.

Honest limits: no metric tube table exists here, so a tube is a free ``(od, wall)`` pair; the
elbow radius rule rests on two reference pages, not on the standard.

Clean room: no Quetzal, dodo or other piping workbench code was opened.
"""

import math
import re

# Density of carbon steel, kg per cubic millimetre.
DENSITY_KG_MM3 = 7.85e-6

MATERIAL = "Steel"

# DN -> (NPS text, outside diameter, schedule 40 wall, schedule 80 wall), all mm.
PIPE_SIZES = {
    15: ("1/2", 21.336, 2.769, 3.734),
    20: ("3/4", 26.670, 2.870, 3.912),
    25: ("1", 33.401, 3.378, 4.547),
    32: ("1 1/4", 42.164, 3.556, 4.851),
    40: ("1 1/2", 48.260, 3.683, 5.080),
    50: ("2", 60.325, 3.912, 5.537),
    65: ("2 1/2", 73.025, 5.156, 7.010),
    80: ("3", 88.900, 5.486, 7.620),
    100: ("4", 114.300, 6.020, 8.560),
}

# DN -> centreline radius of a long radius elbow, mm: 1.5 x NPS inches x 25.4, floored at 38.1.
ELBOW_LR = {
    15: 38.1,
    20: 38.1,
    25: 38.1,
    32: 47.625,
    40: 57.15,
    50: 76.2,
    65: 95.25,
    80: 114.3,
    100: 152.4,
}

# DN -> centreline radius of a 3R elbow, mm: 3 x NPS inches x 25.4, no floor.
ELBOW_3R = {
    15: 38.1,
    20: 57.15,
    25: 76.2,
    32: 95.25,
    40: 114.3,
    50: 152.4,
    65: 190.5,
    80: 228.6,
    100: 304.8,
}

TUBE_OD_RANGE = (3.0, 150.0)
TUBE_MIN_WALL = 0.3

# A bend must clear the tube by this much: radius > od/2 + RADIUS_MARGIN.
RADIUS_MARGIN = 0.01


class RoutingError(ValueError):
    """A route, spec or radius that cannot be built; the message names the cause."""


def pipe_keys():
    """The 18 spec keys, ``"DN15 Sch 40"`` ... ``"DN100 Sch 80"``."""
    return ["DN%d Sch %d" % (dn, sch) for dn in sorted(PIPE_SIZES) for sch in (40, 80)]


_PIPE_KEY = re.compile(r"^DN(\d+) Sch (40|80)$")
_TUBE_SIZE = re.compile(r"^(\S+) x (\S+) mm$")
_MULTIPLE = re.compile(r"^(\S+)D$")


def _finite(x, what):
    if isinstance(x, bool):
        raise RoutingError("%s must be a number, not a boolean" % what)
    if not isinstance(x, (int, float)):
        try:
            x = float(x)
        except (TypeError, ValueError):
            raise RoutingError("%s must be a number, got %r" % (what, x))
    x = float(x)
    if not math.isfinite(x):
        raise RoutingError("%s must be finite, got %r" % (what, x))
    return x


def pipe_spec(key):
    """Spec of a steel pipe from its key such as ``"DN50 Sch 40"``."""
    m = _PIPE_KEY.match(key) if isinstance(key, str) else None
    if m is None or int(m.group(1)) not in PIPE_SIZES:
        raise RoutingError("unknown pipe spec %r; valid keys: %s" % (key, ", ".join(pipe_keys())))
    dn, sch = int(m.group(1)), int(m.group(2))
    _nps, od, w40, w80 = PIPE_SIZES[dn]
    return {
        "kind": "pipe",
        "family": "Steel pipe",
        "size": "DN%d Sch %d" % (dn, sch),
        "od": od,
        "wall": w40 if sch == 40 else w80,
        "dn": dn,
    }


def tube_spec(od, wall):
    """Spec of a steel tube, ``od`` and ``wall`` in mm (3 <= od <= 150, wall >= 0.3, wall < od/2 - 0.1)."""
    od = _finite(od, "tube od")
    wall = _finite(wall, "tube wall")
    if not (TUBE_OD_RANGE[0] <= od <= TUBE_OD_RANGE[1]):
        raise RoutingError("tube od %.6g mm is outside the range %g to %g mm" % ((od,) + TUBE_OD_RANGE))
    if wall < TUBE_MIN_WALL:
        raise RoutingError("tube wall %.6g mm is below the minimum %g mm" % (wall, TUBE_MIN_WALL))
    if not wall < od / 2.0 - 0.1:
        raise RoutingError("tube wall %.6g mm must be below od/2 - 0.1 = %.6g mm" % (wall, od / 2.0 - 0.1))
    return {
        "kind": "tube",
        "family": "Steel tube",
        "size": "%.6g x %.6g mm" % (od, wall),
        "od": od,
        "wall": wall,
    }


def spec_from_size(size):
    """Spec from its size string: a pipe key, or ``"<od> x <wall> mm"`` for a tube."""
    if isinstance(size, dict):
        return spec_from_dict(size)
    if not isinstance(size, str):
        raise RoutingError("spec must be a spec dict or a size string, got %r" % (size,))
    if size.startswith("DN"):
        return pipe_spec(size)
    m = _TUBE_SIZE.match(size)
    if m is None:
        raise RoutingError("unknown spec %r; use a pipe key such as 'DN50 Sch 40' or a tube '<od> x <wall> mm'" % size)
    try:
        return tube_spec(float(m.group(1)), float(m.group(2)))
    except ValueError:
        raise RoutingError("unknown spec %r; tube sizes read '<od> x <wall> mm'" % size)


def spec_from_dict(spec):
    """Validate and rebuild a spec dict from ``pipe_spec`` or ``tube_spec`` (the table values win)."""
    kind = spec.get("kind") if isinstance(spec, dict) else None
    if kind == "pipe":
        return pipe_spec(spec.get("size"))
    if kind == "tube":
        return tube_spec(spec.get("od"), spec.get("wall"))
    raise RoutingError("spec must come from pipe_spec or tube_spec, got %r" % (spec,))


def bend_radius(spec, how):
    """Centreline radius in mm.

    ``how`` is a number of mm; for a pipe also ``"LR"`` or ``"3R"``; for a tube a multiple of the
    outside diameter such as ``"2.5D"``."""
    spec = spec_from_dict(spec)
    if isinstance(how, str):
        if spec["kind"] == "pipe":
            if how == "LR":
                return float(ELBOW_LR[spec["dn"]])
            if how == "3R":
                return float(ELBOW_3R[spec["dn"]])
            raise RoutingError("unknown pipe bend %r; use 'LR', '3R' or a radius in mm" % how)
        if how in ("LR", "3R"):
            raise RoutingError("bend %r is for pipe elbows; a tube takes a multiple of its diameter such as '2.5D'" % how)
        m = _MULTIPLE.match(how)
        if m is not None:
            try:
                mult = float(m.group(1))
            except ValueError:
                mult = None
            if mult is not None and math.isfinite(mult) and mult > 0.0:
                return mult * spec["od"]
        raise RoutingError("unknown tube bend %r; use a multiple of the diameter such as '2.5D' or a radius in mm" % how)
    r = _finite(how, "radius")
    if r <= 0.0:
        raise RoutingError("radius must be positive, got %.6g mm" % r)
    return r


def check_target(doc, name, container):
    """Validate the ``doc``, ``name`` and ``container`` arguments of a feature maker before anything is added.

    Returns the document to use (``doc``, the container's, or the active one)."""
    import FreeCAD

    if doc is not None and not isinstance(doc, FreeCAD.Document):
        raise RoutingError("doc must be a document or None, got %r" % (doc,))
    if not isinstance(name, str) or not name:
        raise RoutingError("name must be a non-empty string, got %r" % (name,))
    if container is not None:
        if not (hasattr(container, "addObject") and hasattr(container, "Document")):
            raise RoutingError("container must be a group object such as an App::Part or None, got %r" % (container,))
        if hasattr(container, "isDerivedFrom") and container.isDerivedFrom("PartDesign::Body"):
            raise RoutingError(
                "container %s is a Body, which cannot hold a routing feature: use the App::Part or document that contains it"
                % getattr(container, "Label", container)
            )
        if doc is not None and container.Document != doc:
            raise RoutingError("container belongs to another document than doc")
    if doc is None:
        doc = (container.Document if container is not None else None) or FreeCAD.ActiveDocument
        if doc is None:
            raise RoutingError("no document: open one or pass doc")
    return doc


def attach_view_provider(obj):
    """Give a new route or fitting feature its view provider when the GUI is up (``RoutingViewProviders``).

    A feature made in a live GUI session draws nothing until a view provider proxy is set. Without the GUI, or when
    the GUI modules are missing, nothing is attached (the second case sets the default provider)."""
    import FreeCAD

    if not FreeCAD.GuiUp:
        return
    try:
        import RoutingViewProviders
    except ImportError:
        obj.ViewObject.Proxy = 0
        return
    RoutingViewProviders.attach(obj)
