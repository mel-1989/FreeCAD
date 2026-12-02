# SPDX-License-Identifier: LGPL-2.1-or-later
"""Docking of fittings at ports, port sizes and size mismatches of mated pairs (cad-fork G17 slice 5c-2b). Headless: nothing
here imports PySide or a GUI module.

``object_ports`` and ``port_od`` read a route or fitting feature in the frame of its container. ``mate_placement`` gives the
placement of a new fitting whose port lands on a target point with its axis opposite to the target axis. ``size_mismatches``
lists mated port pairs whose pipes have different outside diameters (``clash_check`` does not report them).
Clean room: written from the FreeCAD Python API.
"""

import math

import FreeCAD

import FitSpec
import Fitting
from Clash import _number, _require, is_mated, route_ports
from RouteSpec import RoutingError, spec_from_size

V = FreeCAD.Vector

#: two outside diameters closer than this (mm) count as equal
OD_TOL = 1e-6


def _label(obj):
    return getattr(obj, "Label", None) or repr(obj)


def _kind(obj):
    proxy = getattr(obj, "Proxy", None)
    name = type(proxy).__name__
    return name.lower() if name in ("Route", "Fitting") else None


def object_ports(obj):
    """Ports of a route or fitting feature in the frame of its container: ``{"name", "position", "axis"}`` dicts."""
    kind = _kind(obj)
    if kind == "route":
        return route_ports(obj)
    if kind == "fitting":
        return Fitting.fitting_ports(obj)
    raise RoutingError("%s: not a pipe route or fitting" % _label(obj))


def _port_name_check(obj, port_name):
    names = [p["name"] for p in object_ports(obj)]
    if port_name not in names:
        raise RoutingError("%s: unknown port %r; valid ports: %s" % (_label(obj), port_name, ", ".join(names)))


def _pipe_of_port(obj, port_name):
    """The pipe spec (a ``pipe_spec`` dict, or a tube spec) the port takes."""
    _port_name_check(obj, port_name)
    if _kind(obj) == "route":
        return spec_from_size(obj.Spec)
    spec = Fitting.feature_spec(obj)
    big, small = FitSpec.pipe_keys_of(spec)
    if spec["variant"] == "reducer" and port_name == "small":
        return small
    return big


def port_od(obj, port_name):
    """The outside diameter in mm of the pipe the port takes (a reducer's ``small`` port takes its second size)."""
    return float(_pipe_of_port(obj, port_name)["od"])


def port_size(obj, port_name):
    """The pipe key such as ``DN50 Sch 40`` of the pipe the port takes, or ``None`` for a tube route."""
    spec = _pipe_of_port(obj, port_name)
    return spec["size"] if spec["kind"] == "pipe" else None


def _vector(v, what):
    try:
        if isinstance(v, FreeCAD.Vector):
            x, y, z = v.x, v.y, v.z
        else:
            x, y, z = v
    except (TypeError, ValueError):
        raise RoutingError("%s must be a 3D vector, got %r" % (what, v))
    return V(_number(x, what), _number(y, what), _number(z, what))


def mate_placement(kind, size, size2, port, target_position, target_axis, roll_deg=0.0):
    """The ``App.Placement`` of a new fitting whose port ``port`` lands at ``target_position`` with its axis opposite to
    ``target_axis``, turned by ``roll_deg`` degrees about that axis.

    ``R = App.Rotation(t, roll_deg) * App.Rotation(a, -t)`` with ``t`` the unit target axis and ``a`` the port axis; the
    placement is ``App.Placement(target_position - R.multVec(p), R)`` with ``p`` the port position."""
    spec = FitSpec.fitting_spec(kind, size, size2)
    ports = {p["name"]: p for p in spec["ports"]}
    if port not in ports:
        raise RoutingError("unknown port %r for %s; valid ports: %s" % (port, kind, ", ".join(ports)))
    position = _vector(target_position, "target_position")
    axis = _vector(target_axis, "target_axis")
    roll = _number(roll_deg, "roll_deg")
    if abs(roll) > 360.0:
        raise RoutingError("roll_deg must be between -360 and 360 degrees")
    if axis.Length == 0.0 or not math.isfinite(axis.Length):
        raise RoutingError("target_axis must not be zero")
    t = V(axis)
    t.normalize()
    p = V(*ports[port]["position"])
    a = V(*ports[port]["axis"])
    rotation = FreeCAD.Rotation(t, roll) * FreeCAD.Rotation(a, -t)
    return FreeCAD.Placement(position - rotation.multVec(p), rotation)


def size_mismatches(features, mate_tol=1e-6):
    """Mated port pairs of different outside diameter: ``{"a", "b", "port_a", "port_b", "od_a", "od_b"}`` for every pair
    ``i < j`` of ``features`` in input order that ``is_mated`` reports, when the two ``port_od`` values differ by more than
    1e-6 mm."""
    try:
        feats = list(features)
    except TypeError:
        raise RoutingError("features must be a sequence of route and fitting features, got %r" % (features,))
    mate_tol = _number(mate_tol, "mate_tol")
    if mate_tol <= 0.0:
        raise RoutingError("mate_tol must be above 0, got %.6g" % mate_tol)
    if len(feats) < 2:
        raise RoutingError("a clash check needs at least two features, got %d" % len(feats))
    seen = set()
    for f in feats:
        _require(f)
        key = (f.Document.Name, f.Name)
        if key in seen:
            raise RoutingError("feature %s is listed twice" % _label(f))
        seen.add(key)
    out = []
    for i in range(len(feats)):
        for j in range(i + 1, len(feats)):
            for port_a, port_b in is_mated(feats[i], feats[j], mate_tol):
                od_a, od_b = port_od(feats[i], port_a), port_od(feats[j], port_b)
                if abs(od_a - od_b) > OD_TOL:
                    out.append({"a": feats[i].Name, "b": feats[j].Name, "port_a": port_a, "port_b": port_b,
                                "od_a": od_a, "od_b": od_b})
    return out
