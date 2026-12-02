# SPDX-License-Identifier: LGPL-2.1-or-later
"""Routing: pipe and tube routes, bend table, fittings, BOM and wire harness model (cad-fork G17 slices 5a to 6a). Public API."""

from RouteSpec import (  # noqa: F401
    DENSITY_KG_MM3,
    ELBOW_3R,
    ELBOW_LR,
    PIPE_SIZES,
    RoutingError,
    bend_radius,
    pipe_keys,
    pipe_spec,
    tube_spec,
)
from RouteGeom import build_route, plan_route  # noqa: F401
from Route import KEYS, Route, bend_table, bom_csv, bom_rows, is_route, makeRoute  # noqa: F401
from FitSpec import (  # noqa: F401
    ELBOW_A90,
    ELBOW_B45,
    FLANGE_150,
    REDUCER_L,
    RF_HEIGHT,
    TEE_C,
    fitting_spec,
)
from FitGeom import build_fitting  # noqa: F401
from Fitting import fit_route, fitting_ports, is_fitting, makeFitting, plan_run  # noqa: F401
from RouteSource import path_from_object, target_container, to_container_frame  # noqa: F401
from HarnessSource import harness_container, harness_from_paths  # noqa: F401
from Clash import clash_check, global_shape, is_mated, route_ports  # noqa: F401
from Mating import mate_placement, object_ports, port_od, port_size, size_mismatches  # noqa: F401
from Harness import (  # noqa: F401
    WIRE_OD_THIN,
    awg_diameter,
    build_harness,
    bundle_od,
    check_harness,
    harness_rows,
    is_harness,
    makeHarness,
    plan_harness,
    wire_list,
    wire_od,
)
from Nailboard import (  # noqa: F401
    Nailboard,
    export_nailboard_dxf,
    export_nailboard_pdf,
    export_nailboard_svg,
    flatten,
    is_nailboard,
    makeNailboard,
    nailboard_shape,
)
