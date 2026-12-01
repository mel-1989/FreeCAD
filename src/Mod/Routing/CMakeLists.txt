# SPDX-License-Identifier: LGPL-2.1-or-later
# Routing: pipe and tube routes, bend table, cut list BOM (cad-fork G17 slice 5a).
# Python only. Every .py, .csv and .md file under this directory is copied, which covers RoutingTests/ without listing it.

file(GLOB_RECURSE ROUTING_SRCS RELATIVE "${CMAKE_CURRENT_SOURCE_DIR}" CONFIGURE_DEPENDS
    "${CMAKE_CURRENT_SOURCE_DIR}/*.py"
    "${CMAKE_CURRENT_SOURCE_DIR}/*.csv"
    "${CMAKE_CURRENT_SOURCE_DIR}/*.md"
    "${CMAKE_CURRENT_SOURCE_DIR}/*.svg"
)
SOURCE_GROUP("" FILES ${ROUTING_SRCS})

ADD_CUSTOM_TARGET(Routing ALL
    SOURCES ${ROUTING_SRCS}
)

fc_copy_sources(Routing "${CMAKE_BINARY_DIR}/Mod/Routing" ${ROUTING_SRCS})

foreach(_f ${ROUTING_SRCS})
    get_filename_component(_d "${_f}" DIRECTORY)
    INSTALL(FILES "${_f}" DESTINATION "Mod/Routing/${_d}")
endforeach()
