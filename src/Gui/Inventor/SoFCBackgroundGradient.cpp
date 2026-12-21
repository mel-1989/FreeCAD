// SPDX-License-Identifier: LGPL-2.1-or-later
// SPDX-FileCopyrightText: 2005 Werner Mayer <wmayer[at]users.sourceforge.net>
// SPDX-FileCopyrightText: 2026 Joao Matos
// SPDX-FileNotice: Part of the FreeCAD project.

/******************************************************************************
 *                                                                            *
 *   FreeCAD is free software: you can redistribute it and/or modify          *
 *   it under the terms of the GNU Lesser General Public License as           *
 *   published by the Free Software Foundation, either version 2.1 of the     *
 *   License, or (at your option) any later version.                          *
 *                                                                            *
 *   FreeCAD is distributed in the hope that it will be useful, but           *
 *   WITHOUT ANY WARRANTY; without even the implied warranty of               *
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the            *
 *   GNU Lesser General Public License for more details.                      *
 *                                                                            *
 *   You should have received a copy of the GNU Lesser General Public         *
 *   License along with FreeCAD.  If not, see                                *
 *   <https://www.gnu.org/licenses/>.                                         *
 *                                                                            *
 ******************************************************************************/

#include <algorithm>
#include <array>
#include <cmath>
#include <numbers>

#include <QImage>

#include <Inventor/SbVec3f.h>
#include <Inventor/SbVec2f.h>
#include <Inventor/SbVec2s.h>
#include <Inventor/actions/SoAction.h>
#include <Inventor/elements/SoViewportRegionElement.h>
#include <Inventor/nodes/SoMaterial.h>
#include <Inventor/nodes/SoTexture2.h>
#include <Inventor/nodes/SoTransparencyType.h>
#include <Inventor/nodes/SoFaceSet.h>
#include <Inventor/nodes/SoSeparator.h>
#include <Inventor/nodes/SoShapeHints.h>
#include <Inventor/nodes/SoSwitch.h>
#include <Inventor/nodes/SoVertexProperty.h>
#include <Inventor/nodes/SoShaderProgram.h>
#include <Inventor/nodes/SoVertexShader.h>
#include <Inventor/nodes/SoFragmentShader.h>

#include "SoFCBackgroundGradient.h"

using namespace Gui;

SO_NODE_SOURCE(SoFCBackgroundGradient)

namespace
{
// rows of the overlay quad strips in normalised screen space, bottom to top, and their opacity
// as packed RGBA (white; alpha 0 or 255)
constexpr float overlayRowY[4] = {-1.0F, -0.9F, 0.76F, 1.0F};
constexpr uint32_t overlayRowAlpha[4] = {0xffffff00U, 0xffffffffU, 0xffffffffU, 0xffffff00U};
}  // namespace

void SoFCBackgroundGradient::finish()
{
    atexit_cleanup();
}

SoFCBackgroundGradient::SoFCBackgroundGradient()
{
    SO_NODE_CONSTRUCTOR(SoFCBackgroundGradient);
    SO_NODE_ADD_FIELD(gradientMode, (LINEAR));
    SO_NODE_ADD_FIELD(fromColor, (SbColor(0.5f, 0.5f, 0.8f)));
    SO_NODE_ADD_FIELD(toColor, (SbColor(0.7f, 0.7f, 0.9f)));
    SO_NODE_ADD_FIELD(midColor, (SbColor(1.0f, 1.0f, 1.0f)));
    SO_NODE_ADD_FIELD(useMidColor, (TRUE));
    SO_NODE_DEFINE_ENUM_VALUE(Gradient, LINEAR);
    SO_NODE_DEFINE_ENUM_VALUE(Gradient, RADIAL);
    SO_NODE_SET_SF_ENUM_TYPE(gradientMode, Gradient);

    setCoordinateSpace(CoordinateSpace::Normalized);
    setBaseColorLightModel(true);
    setTexturesEnabled(false);
    setMultiTexturesEnabled(false);
    setDepthBuffer(false, false, SoDepthBufferElement::ALWAYS);

    gradientSwitch = new SoSwitch;
    gradientSwitch->whichChild = 0;
    addChild(gradientSwitch);

    // Linear gradient geometry
    linearSeparator = new SoSeparator;
    auto* linearHints = new SoShapeHints;
    linearHints->vertexOrdering = SoShapeHints::COUNTERCLOCKWISE;
    linearHints->shapeType = SoShapeHints::UNKNOWN_SHAPE_TYPE;
    linearSeparator->addChild(linearHints);

    linearVertexProperty = new SoVertexProperty;
    linearVertexProperty->materialBinding = SoVertexProperty::PER_VERTEX;
    linearFaces = new SoFaceSet;
    linearFaces->vertexProperty.setValue(linearVertexProperty);


    static const char* vertexSource = R"(
        #version 120
        varying vec4 vColor;

        void main() {
        gl_Position = ftransform();
        vColor = gl_Color; })";
    static const char* fragmentSource = R"(
        #version 120
        varying vec4 vColor;

        vec3 permute(vec3 x) {
            return mod(((x * 34.0) + 1.0) * x, 289.0); }

        float rand(vec2 co) {
            vec3 p = permute(permute(co.x + vec3(0.0, 1.0, 2.0)) + (co.y * 26.69));
            return fract((p.x + p.y + p.z) * 0.6180339887498949); }

        void main() {
            float triNoise = rand(gl_FragCoord.xy) + rand(gl_FragCoord.yx) - 1.0;
            vec3 ditheredColor = vColor.rgb + vec3(triNoise * 2.0 / 255.0);
            gl_FragColor = vec4(ditheredColor, vColor.a); })";

    auto vertexShader = new SoVertexShader;
    vertexShader->sourceProgram.setValue(vertexSource);
    vertexShader->sourceType.setValue(SoShaderObject::GLSL_PROGRAM);

    auto fragmentShader = new SoFragmentShader;
    fragmentShader->sourceProgram.setValue(fragmentSource);
    fragmentShader->sourceType.setValue(SoShaderObject::GLSL_PROGRAM);

    auto shaderProg = new SoShaderProgram;
    shaderProg->shaderObject.set1Value(0, vertexShader);
    shaderProg->shaderObject.set1Value(1, fragmentShader);
    linearSeparator->addChild(shaderProg);
    linearSeparator->addChild(linearFaces);

    // Radial gradient geometry
    radialSeparator = new SoSeparator;
    auto* radialHints = new SoShapeHints;
    radialHints->vertexOrdering = SoShapeHints::COUNTERCLOCKWISE;
    radialHints->shapeType = SoShapeHints::UNKNOWN_SHAPE_TYPE;
    radialSeparator->addChild(radialHints);

    radialFanVertexProperty = new SoVertexProperty;
    radialFanVertexProperty->materialBinding = SoVertexProperty::PER_VERTEX;
    radialFan = new SoFaceSet;
    radialFan->vertexProperty.setValue(radialFanVertexProperty);
    radialRingVertexProperty = new SoVertexProperty;
    radialRingVertexProperty->materialBinding = SoVertexProperty::PER_VERTEX;
    radialRing = new SoFaceSet;
    radialRing->vertexProperty.setValue(radialRingVertexProperty);
    radialSeparator->addChild(shaderProg);
    radialSeparator->addChild(radialFan);
    radialSeparator->addChild(radialRing);

    gradientSwitch->addChild(linearSeparator);
    gradientSwitch->addChild(radialSeparator);

    // optional picture with transparency over the gradient (clouds)
    overlaySwitch = new SoSwitch;
    overlaySwitch->whichChild = SO_SWITCH_NONE;
    auto* overlay = new SoSeparator;
    auto* transparency = new SoTransparencyType;
    transparency->value = SoTransparencyType::BLEND;
    overlay->addChild(transparency);
    auto* material = new SoMaterial;
    material->diffuseColor.setValue(SbColor(1.0F, 1.0F, 1.0F));
    overlay->addChild(material);
    overlayTexture = new SoTexture2;
    overlayTexture->model = SoTexture2::MODULATE;
    overlayTexture->wrapS = SoTexture2::CLAMP;
    overlayTexture->wrapT = SoTexture2::CLAMP;
    overlay->addChild(overlayTexture);
    overlayVertexProperty = new SoVertexProperty;
    overlayVertexProperty->materialBinding = SoVertexProperty::PER_VERTEX;
    // three strips; the picture fades out over the top 12 % and the bottom 5 % of the view so
    // that it does not end in a visible seam below the toolbars or above the status bar
    SbVec3f quad[12];
    uint32_t colors[12];
    for (int strip = 0; strip < 3; ++strip) {
        const float y0 = overlayRowY[strip];
        const float y1 = overlayRowY[strip + 1];
        const uint32_t c0 = overlayRowAlpha[strip];
        const uint32_t c1 = overlayRowAlpha[strip + 1];
        const SbVec3f v[4] = {
            SbVec3f(-1.0F, y0, 0.0F),
            SbVec3f(1.0F, y0, 0.0F),
            SbVec3f(1.0F, y1, 0.0F),
            SbVec3f(-1.0F, y1, 0.0F)
        };
        const uint32_t c[4] = {c0, c0, c1, c1};
        for (int i = 0; i < 4; ++i) {
            quad[strip * 4 + i] = v[i];
            colors[strip * 4 + i] = c[i];
        }
    }
    overlayVertexProperty->vertex.setValues(0, 12, quad);
    overlayVertexProperty->orderedRGBA.setValues(0, 12, colors);
    auto* overlayFaces = new SoFaceSet;
    overlayFaces->vertexProperty.setValue(overlayVertexProperty);
    overlayFaces->numVertices.set1Value(0, 4);
    overlayFaces->numVertices.set1Value(1, 4);
    overlayFaces->numVertices.set1Value(2, 4);
    overlay->addChild(overlayFaces);
    overlaySwitch->addChild(overlay);
    addChild(overlaySwitch);

    ensureGeometry();
}

SoFCBackgroundGradient::~SoFCBackgroundGradient()
{
    gradientSwitch = nullptr;
    linearSeparator = nullptr;
    linearFaces = nullptr;
    linearVertexProperty = nullptr;
    radialSeparator = nullptr;
    radialFan = nullptr;
    radialFanVertexProperty = nullptr;
    radialRing = nullptr;
    radialRingVertexProperty = nullptr;
    overlaySwitch = nullptr;
    overlayTexture = nullptr;
    overlayVertexProperty = nullptr;
}

void SoFCBackgroundGradient::initClass()
{
    SO_NODE_INIT_CLASS(SoFCBackgroundGradient, SoFCScreenSpaceGroup, "SoFCScreenSpaceGroup");
}

void SoFCBackgroundGradient::prepareScreenSpaceGeometry(SoAction* action)
{
    ensureGeometry();
    if (overlayAspect > 0.0F) {
        updateOverlayCoordinates(action);
    }
}

void SoFCBackgroundGradient::setOverlayImage(const QImage& image)
{
    if (image.isNull() || !overlayTexture) {
        clearOverlayImage();
        return;
    }
    // Inventor wants the rows bottom to top
    const QImage rgba = image.convertToFormat(QImage::Format_RGBA8888).flipped(Qt::Vertical);
    overlayTexture->image.setValue(
        SbVec2s(static_cast<short>(rgba.width()), static_cast<short>(rgba.height())),
        4,
        rgba.constBits()
    );
    overlayAspect = static_cast<float>(rgba.width()) / static_cast<float>(rgba.height());
    appliedViewAspect = 0.0F;
    overlaySwitch->whichChild = 0;
}

void SoFCBackgroundGradient::clearOverlayImage()
{
    overlayAspect = 0.0F;
    if (overlaySwitch) {
        overlaySwitch->whichChild = SO_SWITCH_NONE;
    }
    if (overlayTexture) {
        overlayTexture->image.setValue(SbVec2s(0, 0), 0, nullptr);
    }
}

bool SoFCBackgroundGradient::hasOverlayImage() const
{
    return overlayAspect > 0.0F;
}

void SoFCBackgroundGradient::updateOverlayCoordinates(SoAction* action)
{
    SbVec2s size(0, 0);
    if (action && action->getState()) {
        size = SoViewportRegionElement::get(action->getState()).getViewportSizePixels();
    }
    if (size[0] <= 0 || size[1] <= 0) {
        return;
    }
    const float view = static_cast<float>(size[0]) / static_cast<float>(size[1]);
    if (view == appliedViewAspect) {
        return;
    }
    appliedViewAspect = view;

    // cover: the picture fills the viewport, the excess is cropped evenly
    const float visibleU = std::min(1.0F, view / overlayAspect);
    const float visibleV = std::min(1.0F, overlayAspect / view);
    const float u0 = (1.0F - visibleU) / 2.0F;
    const float v0 = (1.0F - visibleV) / 2.0F;
    SbVec2f coords[12];
    for (int strip = 0; strip < 3; ++strip) {
        const float t0 = (overlayRowY[strip] + 1.0F) / 2.0F;
        const float t1 = (overlayRowY[strip + 1] + 1.0F) / 2.0F;
        const float v0row = v0 + visibleV * t0;
        const float v1row = v0 + visibleV * t1;
        coords[strip * 4 + 0] = SbVec2f(u0, v0row);
        coords[strip * 4 + 1] = SbVec2f(u0 + visibleU, v0row);
        coords[strip * 4 + 2] = SbVec2f(u0 + visibleU, v1row);
        coords[strip * 4 + 3] = SbVec2f(u0, v1row);
    }
    overlayVertexProperty->texCoord.setValues(0, 12, coords);
}

void SoFCBackgroundGradient::setGradient(SoFCBackgroundGradient::Gradient grad)
{
    gradientMode.setValue(static_cast<int>(grad));
}

SoFCBackgroundGradient::Gradient SoFCBackgroundGradient::getGradient() const
{
    return static_cast<Gradient>(gradientMode.getValue());
}

void SoFCBackgroundGradient::setColorGradient(const SbColor& fromColorValue, const SbColor& toColorValue)
{
    fromColor.setValue(fromColorValue);
    toColor.setValue(toColorValue);
    useMidColor.setValue(FALSE);
}

void SoFCBackgroundGradient::setColorGradient(
    const SbColor& fromColorValue,
    const SbColor& toColorValue,
    const SbColor& midColorValue
)
{
    fromColor.setValue(fromColorValue);
    toColor.setValue(toColorValue);
    midColor.setValue(midColorValue);
    useMidColor.setValue(TRUE);
}

void SoFCBackgroundGradient::ensureGeometry()
{
    const GeometryState state = currentGeometryState();
    if (geometryInitialized && state.gradient == appliedGeometryState.gradient
        && state.fromColor == appliedGeometryState.fromColor
        && state.toColor == appliedGeometryState.toColor
        && state.midColor == appliedGeometryState.midColor
        && state.useMidColor == appliedGeometryState.useMidColor) {
        return;
    }

    geometryInitialized = true;
    appliedGeometryState = state;
    if (gradientSwitch) {
        gradientSwitch->whichChild = (state.gradient == Gradient::LINEAR) ? 0 : 1;
    }

    if (state.gradient == Gradient::LINEAR) {
        updateLinearGeometry(state);
    }
    else {
        updateRadialGeometry(state);
    }
}

SoFCBackgroundGradient::GeometryState SoFCBackgroundGradient::currentGeometryState() const
{
    GeometryState state;
    state.gradient = static_cast<Gradient>(gradientMode.getValue());
    state.fromColor = fromColor.getValue().getPackedValue();
    state.toColor = toColor.getValue().getPackedValue();
    state.midColor = midColor.getValue().getPackedValue();
    state.useMidColor = (useMidColor.getValue() != FALSE);
    return state;
}

void SoFCBackgroundGradient::updateLinearGeometry(const GeometryState& state)
{
    if (!linearVertexProperty || !linearFaces) {
        return;
    }

    if (!state.useMidColor) {
        static const SbVec3f quadVertices[4] = {
            SbVec3f(-1.0f, 1.0f, 0.0f),
            SbVec3f(1.0f, 1.0f, 0.0f),
            SbVec3f(1.0f, -1.0f, 0.0f),
            SbVec3f(-1.0f, -1.0f, 0.0f)
        };
        linearVertexProperty->vertex.setValues(0, 4, quadVertices);
        const uint32_t colors[4] = {state.fromColor, state.fromColor, state.toColor, state.toColor};
        linearVertexProperty->orderedRGBA.setValues(0, 4, colors);
        linearFaces->numVertices.setNum(1);
        linearFaces->numVertices.set1Value(0, 4);
    }
    else {
        static const SbVec3f vertices[8] = {
            SbVec3f(-1.0f, 1.0f, 0.0f),
            SbVec3f(1.0f, 1.0f, 0.0f),
            SbVec3f(1.0f, 0.0f, 0.0f),
            SbVec3f(-1.0f, 0.0f, 0.0f),
            SbVec3f(-1.0f, 0.0f, 0.0f),
            SbVec3f(1.0f, 0.0f, 0.0f),
            SbVec3f(1.0f, -1.0f, 0.0f),
            SbVec3f(-1.0f, -1.0f, 0.0f)
        };
        linearVertexProperty->vertex.setValues(0, 8, vertices);
        const uint32_t colors[8] = {
            state.fromColor,
            state.fromColor,
            state.midColor,
            state.midColor,
            state.midColor,
            state.midColor,
            state.toColor,
            state.toColor
        };
        linearVertexProperty->orderedRGBA.setValues(0, 8, colors);
        linearFaces->numVertices.setNum(2);
        linearFaces->numVertices.set1Value(0, 4);
        linearFaces->numVertices.set1Value(1, 4);
    }
}

void SoFCBackgroundGradient::updateRadialGeometry(const GeometryState& state)
{
    if (!radialFan || !radialFanVertexProperty || !radialRing || !radialRingVertexProperty) {
        return;
    }

    constexpr float twoPi = 2.0f * std::numbers::pi_v<float>;
    constexpr float sqrt2 = std::numbers::sqrt2_v<float>;
    const float angleStep = twoPi / CircleSegments;

    std::array<SbVec3f, CircleSegments> outerPoints;
    for (int i = 0; i < CircleSegments; ++i) {
        const float angle = angleStep * i;
        outerPoints[i].setValue(sqrt2 * std::cos(angle), sqrt2 * std::sin(angle), 0.0f);
    }

    std::array<SbVec3f, CircleSegments> innerPoints;
    if (state.useMidColor) {
        const float sqrtHalf = std::sqrt(0.5f);
        for (int i = 0; i < CircleSegments; ++i) {
            const float angle = angleStep * i;
            innerPoints[i].setValue(0.3f * sqrt2 * std::cos(angle), sqrtHalf * std::sin(angle), 0.0f);
        }
    }

    // Build triangle fan (center to inner or outer circle)
    radialFan->numVertices.setNum(CircleSegments);
    const int fanVertexCount = CircleSegments * 3;
    radialFanVertexProperty->vertex.setNum(fanVertexCount);
    radialFanVertexProperty->orderedRGBA.setNum(fanVertexCount);
    for (int i = 0; i < CircleSegments; ++i) {
        const int next = (i + 1) % CircleSegments;
        const int base = i * 3;

        radialFanVertexProperty->vertex.set1Value(base + 0, SbVec3f(0.0f, 0.0f, 0.0f));
        radialFanVertexProperty->orderedRGBA.set1Value(base + 0, state.fromColor);

        const SbVec3f& first = state.useMidColor ? innerPoints[i] : outerPoints[i];
        const SbVec3f& second = state.useMidColor ? innerPoints[next] : outerPoints[next];
        const uint32_t color = state.useMidColor ? state.midColor : state.toColor;

        radialFanVertexProperty->vertex.set1Value(base + 1, first);
        radialFanVertexProperty->orderedRGBA.set1Value(base + 1, color);
        radialFanVertexProperty->vertex.set1Value(base + 2, second);
        radialFanVertexProperty->orderedRGBA.set1Value(base + 2, color);

        radialFan->numVertices.set1Value(i, 3);
    }

    if (state.useMidColor) {
        const int ringTriangles = CircleSegments * 2;
        const int ringVertexCount = ringTriangles * 3;
        radialRing->numVertices.setNum(ringTriangles);
        radialRingVertexProperty->vertex.setNum(ringVertexCount);
        radialRingVertexProperty->orderedRGBA.setNum(ringVertexCount);

        for (int i = 0; i < CircleSegments; ++i) {
            const int next = (i + 1) % CircleSegments;
            const int base = i * 6;

            // Triangle: inner_i, outer_i, outer_next
            radialRingVertexProperty->vertex.set1Value(base + 0, innerPoints[i]);
            radialRingVertexProperty->orderedRGBA.set1Value(base + 0, state.midColor);
            radialRingVertexProperty->vertex.set1Value(base + 1, outerPoints[i]);
            radialRingVertexProperty->orderedRGBA.set1Value(base + 1, state.toColor);
            radialRingVertexProperty->vertex.set1Value(base + 2, outerPoints[next]);
            radialRingVertexProperty->orderedRGBA.set1Value(base + 2, state.toColor);
            radialRing->numVertices.set1Value(i * 2, 3);

            // Triangle: inner_i, outer_next, inner_next
            radialRingVertexProperty->vertex.set1Value(base + 3, innerPoints[i]);
            radialRingVertexProperty->orderedRGBA.set1Value(base + 3, state.midColor);
            radialRingVertexProperty->vertex.set1Value(base + 4, outerPoints[next]);
            radialRingVertexProperty->orderedRGBA.set1Value(base + 4, state.toColor);
            radialRingVertexProperty->vertex.set1Value(base + 5, innerPoints[next]);
            radialRingVertexProperty->orderedRGBA.set1Value(base + 5, state.midColor);
            radialRing->numVertices.set1Value(i * 2 + 1, 3);
        }
    }
    else {
        radialRing->numVertices.setNum(0);
        radialRingVertexProperty->vertex.setNum(0);
        radialRingVertexProperty->orderedRGBA.setNum(0);
    }
}
