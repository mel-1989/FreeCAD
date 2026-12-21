
SET(Stylesheets_Files
    "FreeCAD.qss"
    "Open Sky.qss"
    "defaults.qss"
)

SET(Parameters_Files
    "parameters/FreeCAD Dark.yaml"
    "parameters/FreeCAD Light.yaml"
    "parameters/Open Sky.yaml"
    "parameters/Open Sky Dusk.yaml"
)

SET(Overlay_Stylesheets_Files
    "overlay/Freecad Overlay.qss"
    "overlay/Open Sky Overlay.qss"
)

# Find all the image files
FILE(GLOB Images_Files RELATIVE "${CMAKE_CURRENT_SOURCE_DIR}"
    "${CMAKE_CURRENT_SOURCE_DIR}/images_dark-light/*.svg")

SOURCE_GROUP("Images_dark-light" FILES ${Images_Files})

FILE(GLOB Images_Files2 RELATIVE "${CMAKE_CURRENT_SOURCE_DIR}"
    "${CMAKE_CURRENT_SOURCE_DIR}/images_classic/*.svg"
    "${CMAKE_CURRENT_SOURCE_DIR}/images_classic/*.png"
)

SOURCE_GROUP("images_classic" FILES ${Images_Files2})

FILE(GLOB Overlay_icons RELATIVE "${CMAKE_CURRENT_SOURCE_DIR}"
    "${CMAKE_CURRENT_SOURCE_DIR}/overlay/icons/*.svg")

SOURCE_GROUP("overlay_icons" FILES ${Overlay_icons})

# Theme icon sets and fonts, selected by IconThemeFolderName and ApplicationFontsFolderName
FILE(GLOB Open_Sky_icons RELATIVE "${CMAKE_CURRENT_SOURCE_DIR}" CONFIGURE_DEPENDS
    "${CMAKE_CURRENT_SOURCE_DIR}/icons_open_sky/*.svg")

SOURCE_GROUP("icons_open_sky" FILES ${Open_Sky_icons})

FILE(GLOB Theme_fonts RELATIVE "${CMAKE_CURRENT_SOURCE_DIR}" CONFIGURE_DEPENDS
    "${CMAKE_CURRENT_SOURCE_DIR}/fonts/*.ttf"
    "${CMAKE_CURRENT_SOURCE_DIR}/fonts/*.otf"
    "${CMAKE_CURRENT_SOURCE_DIR}/fonts/*.txt")

SOURCE_GROUP("fonts" FILES ${Theme_fonts})

FILE(GLOB Theme_images RELATIVE "${CMAKE_CURRENT_SOURCE_DIR}" CONFIGURE_DEPENDS
    "${CMAKE_CURRENT_SOURCE_DIR}/sky_clouds_*.png")

SOURCE_GROUP("theme_images" FILES ${Theme_images})


ADD_CUSTOM_TARGET(Stylesheets_data ALL
    SOURCES ${Stylesheets_Files} ${Parameters_Files} ${Images_Files} ${Images_Files2} ${Overlay_Stylesheets_Files} ${Overlay_icons} ${Open_Sky_icons} ${Theme_fonts} ${Theme_images}
)

fc_copy_sources(Stylesheets_data "${CMAKE_BINARY_DIR}/${CMAKE_INSTALL_DATADIR}/Gui/Stylesheets"
                                  ${Stylesheets_Files}
                                  ${Parameters_Files}
                                  ${Images_Files}
                                  ${Images_Files2}
                                  ${Overlay_Stylesheets_Files}
                                  ${Overlay_icons}
                                  ${Open_Sky_icons}
                                  ${Theme_fonts}
                                  ${Theme_images})

INSTALL(
    FILES
        ${Stylesheets_Files}
    DESTINATION
        ${CMAKE_INSTALL_DATADIR}/Gui/Stylesheets
)
INSTALL(
        FILES
        ${Parameters_Files}
        DESTINATION
        ${CMAKE_INSTALL_DATADIR}/Gui/Stylesheets/parameters
)
INSTALL(
    FILES
        ${Overlay_Stylesheets_Files}
    DESTINATION
        ${CMAKE_INSTALL_DATADIR}/Gui/Stylesheets/overlay
)
INSTALL(
    FILES
        ${Overlay_icons}
    DESTINATION
        ${CMAKE_INSTALL_DATADIR}/Gui/Stylesheets/overlay/icons
)
INSTALL(
    FILES
         ${Images_Files}
    DESTINATION
        ${CMAKE_INSTALL_DATADIR}/Gui/Stylesheets/images_dark-light
)
INSTALL(
    FILES
         ${Images_Files2}
    DESTINATION
        ${CMAKE_INSTALL_DATADIR}/Gui/Stylesheets/images_classic
)
INSTALL(
    FILES
        ${Open_Sky_icons}
    DESTINATION
        ${CMAKE_INSTALL_DATADIR}/Gui/Stylesheets/icons_open_sky
)
INSTALL(
    FILES
        ${Theme_fonts}
    DESTINATION
        ${CMAKE_INSTALL_DATADIR}/Gui/Stylesheets/fonts
)
INSTALL(
    FILES
        ${Theme_images}
    DESTINATION
        ${CMAKE_INSTALL_DATADIR}/Gui/Stylesheets
)
