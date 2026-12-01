# SPDX-License-Identifier: LGPL-2.1-or-later
"""Fitting size tables and specs (cad-fork G17 slice 5b): long radius elbows, equal tees, concentric reducers, weld-neck flanges.

Public sources (values only, in mm; no standard text and no software was read). Each table was read from two public
transcriptions of the fitting and flange standards, which share one origin, so agreement is a transcription check:

- Source T, inch tables to two decimals, one page per fitting:
  https://texasflange.com/butt-weld-fittings/elbow-long-radius/
  https://texasflange.com/butt-weld-fittings/elbow-45-long-radius/
  https://texasflange.com/butt-weld-fittings/tee-straight/
  https://texasflange.com/butt-weld-fittings/reducers/
  https://texasflange.com/products/flange-dims-weights/ansi-b16-5-forged-flanges/class-150/
- Source W, millimetres to the integer (flanges to 0.1):
  https://www.wermac.org/fittings/dim_elbows_a.html
  https://www.wermac.org/fittings/dim_tees_eq.html
  https://www.wermac.org/fittings/dim_reducers.html
  https://www.wermac.org/flanges/dim_wnflg_b16-5_<size>.html (one page per size)

Elbow, tee and reducer values are multiples of 1/8 in (source T prints them rounded to two decimals), so each is
the exact 1/8 in multiple times 25.4; every one lies within 0.5 mm of source W. The flange table takes every column from
the inch edition (source T) times 25.4, without snapping; its outside diameter differs from the SI edition by up to 2.4 mm.
Dimensions depend on the nominal size only; the schedule sets the wall. Derived, not read: the stub of the 45 degree
elbow (B minus R tan 22.5 degrees), the raised face height of 1.6 mm (the SI page's tolerance line) and the bolt-hole
phase (holes straddle the axes).

Clean room: no Quetzal, dodo or other piping workbench code was opened.
"""

import math
import re

from RouteSpec import ELBOW_LR, PIPE_SIZES, RoutingError, pipe_spec

# DN -> centre to end of a long radius 90 degree elbow, mm; the same numbers as the 5a radius table.
ELBOW_A90 = dict(ELBOW_LR)
assert ELBOW_A90 == ELBOW_LR

# DN -> centre to end of a long radius 45 degree elbow, mm (source T snapped to 1/8 in, times 25.4).
ELBOW_B45 = {
    15: 15.875,
    20: 19.05,
    25: 22.225,
    32: 25.4,
    40: 28.575,
    50: 34.925,
    65: 44.45,
    80: 50.8,
    100: 63.5,
}

# DN -> centre to end of an equal tee, run and outlet alike, mm.
TEE_C = {
    15: 25.4,
    20: 28.575,
    25: 38.1,
    32: 47.625,
    40: 57.15,
    50: 63.5,
    65: 76.2,
    80: 85.725,
    100: 104.775,
}

# (large DN, small DN) -> end to end length of a concentric reducer, mm. The 26 pairs both sources print.
REDUCER_L = {}
for _large, _smalls, _length in (
    (100, (80, 65, 50, 40), 101.6),
    (80, (65, 50, 40, 32), 88.9),
    (65, (50, 40, 32, 25), 88.9),
    (50, (40, 32, 25, 20), 76.2),
    (40, (32, 25, 20, 15), 63.5),
    (32, (25, 20, 15), 50.8),
    (25, (20, 15), 50.8),
    (20, (15,), 38.1),
):
    for _small in _smalls:
        REDUCER_L[(_large, _small)] = _length
# Only source T prints these three pairs: they are single-source and left out on purpose.
REDUCER_SINGLE_SOURCE = ((100, 32), (100, 25), (80, 25))

# Height of the raised face, mm (derived: the SI page's tolerance line, no table prints it).
RF_HEIGHT = 1.6

# DN -> (O disc diameter, T disc thickness without the raised face, RF raised face diameter, X hub diameter at the disc,
# L2 length through the hub without the raised face, bolt circle, hole count, hole diameter), mm, source T times 25.4.
FLANGE_150 = {
    15: (88.9, 9.652, 35.052, 30.226, 45.974, 60.452, 4, 15.748),
    20: (98.552, 11.176, 42.926, 38.1, 50.8, 69.85, 4, 15.748),
    25: (107.95, 12.7, 50.8, 49.276, 53.848, 79.248, 4, 15.748),
    32: (117.348, 14.224, 63.5, 58.674, 55.626, 88.9, 4, 15.748),
    40: (127.0, 15.748, 73.152, 65.024, 60.452, 98.552, 4, 15.748),
    50: (152.4, 17.526, 91.948, 77.724, 61.976, 120.65, 4, 19.05),
    65: (177.8, 20.574, 104.648, 90.424, 68.326, 139.7, 4, 19.05),
    80: (190.5, 22.352, 127.0, 107.95, 68.326, 152.4, 4, 19.05),
    100: (228.6, 22.352, 157.226, 134.874, 74.676, 190.5, 8, 19.05),
}

KINDS = ("elbow90", "elbow45", "tee", "reducer", "flange")

_PIPE_KEY = re.compile(r"^DN(\d+) Sch (40|80)$")
_REDUCER_SIZE = re.compile(r"^DN(\d+) x DN(\d+) Sch (40|80)$")
_FLANGE_SUFFIX = " Class 150"


def _pipe(key, what):
    m = _PIPE_KEY.match(key) if isinstance(key, str) else None
    if m is None:
        raise RoutingError("%s %r is not a pipe size such as 'DN50 Sch 40' (tubes take no fittings)" % (what, key))
    return pipe_spec(key)


def _port(name, position, axis):
    return {"name": name, "position": tuple(float(v) for v in position), "axis": tuple(float(v) for v in axis)}


def _elbow_ports(variant, dn):
    if variant == "elbow90":
        a = ELBOW_A90[dn]
        return [_port("in", (-a, 0, 0), (-1, 0, 0)), _port("out", (0, a, 0), (0, 1, 0))]
    b = ELBOW_B45[dn]
    c = math.cos(math.radians(45.0))
    return [_port("in", (-b, 0, 0), (-1, 0, 0)), _port("out", (b * c, b * c, 0), (c, c, 0))]


def fitting_spec(kind, size, size2=None):
    """Spec of a fitting: ``kind`` is ``"elbow90"``, ``"elbow45"``, ``"tee"``, ``"reducer"`` or ``"flange"``.

    ``size`` is a pipe key such as ``"DN50 Sch 40"``; ``size2`` is the small end of a reducer (a pipe key of the same
    schedule). The ports are in the local frame of the fitting."""
    if kind not in KINDS:
        raise RoutingError("unknown fitting kind %r; valid kinds: %s" % (kind, ", ".join(KINDS)))
    big = _pipe(size, "fitting size")
    dn, sch = big["dn"], int(big["size"].rsplit(" ", 1)[1])
    if kind != "reducer" and size2 is not None:
        raise RoutingError("size2 is only for a reducer, not for %s" % kind)
    dn2 = None
    if kind in ("elbow90", "elbow45"):
        deg = 90 if kind == "elbow90" else 45
        a = ELBOW_A90[dn] if deg == 90 else ELBOW_B45[dn]
        family = "Steel elbow %d deg" % deg
        shown = big["size"]
        tail = "long radius, centre to end %.3f mm" % a
        ports = _elbow_ports(kind, dn)
        out_kind = "elbow"
    elif kind == "tee":
        c = TEE_C[dn]
        family = "Steel tee"
        shown = big["size"]
        tail = "equal, centre to end %.3f mm" % c
        ports = [
            _port("run-", (-c, 0, 0), (-1, 0, 0)),
            _port("run+", (c, 0, 0), (1, 0, 0)),
            _port("branch", (0, c, 0), (0, 1, 0)),
        ]
        out_kind = "tee"
    elif kind == "reducer":
        if size2 is None:
            raise RoutingError("a reducer needs size2, the pipe size of its small end")
        small = _pipe(size2, "reducer small size")
        dn2 = small["dn"]
        if small["size"].rsplit(" ", 1)[1] != str(sch):
            raise RoutingError(
                "a reducer joins pipes of one schedule, got %s and %s" % (big["size"], small["size"])
            )
        if dn2 >= dn:
            raise RoutingError("the small end DN%d must be smaller than the large end DN%d" % (dn2, dn))
        if (dn, dn2) in REDUCER_SINGLE_SOURCE:
            raise RoutingError(
                "reducer DN%d x DN%d is printed by one source only and is not offered (single-source)" % (dn, dn2)
            )
        if (dn, dn2) not in REDUCER_L:
            raise RoutingError("reducer DN%d x DN%d is not in the table" % (dn, dn2))
        length = REDUCER_L[(dn, dn2)]
        family = "Steel reducer"
        shown = "DN%d x DN%d Sch %d" % (dn, dn2, sch)
        tail = "concentric, length %.3f mm" % length
        ports = [_port("large", (0, 0, 0), (-1, 0, 0)), _port("small", (length, 0, 0), (1, 0, 0))]
        out_kind = "reducer"
    else:
        l2 = FLANGE_150[dn][4]
        family = "Steel weld-neck flange"
        shown = big["size"] + _FLANGE_SUFFIX
        tail = "raised face"
        ports = [_port("face", (0, 0, 0), (0, 0, -1)), _port("weld", (0, 0, RF_HEIGHT + l2), (0, 0, 1))]
        out_kind = "flange"
    return {
        "kind": out_kind,
        "variant": kind,
        "family": family,
        "size": shown,
        "description": "%s %s, %s" % (family, shown, tail),
        "od": big["od"],
        "wall": big["wall"],
        "dn": dn,
        "dn2": dn2,
        "ports": ports,
    }


def spec_from_dict(spec):
    """Validate and rebuild a fitting spec dict from ``fitting_spec`` (the table values win)."""
    if not isinstance(spec, dict) or "variant" not in spec or "size" not in spec:
        raise RoutingError("spec must come from fitting_spec, got %r" % (spec,))
    variant, size = spec["variant"], spec["size"]
    if not isinstance(size, str):
        raise RoutingError("spec must come from fitting_spec, got %r" % (spec,))
    if variant == "reducer":
        m = _REDUCER_SIZE.match(size)
        if m is None:
            raise RoutingError("unknown reducer size %r" % (size,))
        return fitting_spec(variant, "DN%s Sch %s" % (m.group(1), m.group(3)), "DN%s Sch %s" % (m.group(2), m.group(3)))
    if variant == "flange":
        if not size.endswith(_FLANGE_SUFFIX):
            raise RoutingError("unknown flange size %r" % (size,))
        size = size[: -len(_FLANGE_SUFFIX)]
    return fitting_spec(variant, size)


def pipe_keys_of(spec):
    """The pipe spec(s) of a fitting spec: ``(large, small or None)``, ends of the same schedule."""
    sch = spec["size"].rsplit(" ", 1)[1] if spec["variant"] != "flange" else spec["size"].split(" ")[2]
    big = pipe_spec("DN%d Sch %s" % (spec["dn"], sch))
    small = pipe_spec("DN%d Sch %s" % (spec["dn2"], sch)) if spec["dn2"] is not None else None
    return big, small
