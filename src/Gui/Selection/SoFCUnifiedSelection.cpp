// SPDX-License-Identifier: LGPL-2.1-or-later
/***************************************************************************
 *   Copyright (c) 2005 Jürgen Riegel <juergen.riegel@web.de>              *
 *                                                                         *
 *   This file is part of the FreeCAD CAx development system.              *
 *                                                                         *
 *   This library is free software; you can redistribute it and/or         *
 *   modify it under the terms of the GNU Library General Public           *
 *   License as published by the Free Software Foundation; either          *
 *   version 2 of the License, or (at your option) any later version.      *
 *                                                                         *
 *   This library  is distributed in the hope that it will be useful,      *
 *   but WITHOUT ANY WARRANTY; without even the implied warranty of        *
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the         *
 *   GNU Library General Public License for more details.                  *
 *                                                                         *
 *   You should have received a copy of the GNU Library General Public     *
 *   License along with this library; see the file COPYING.LIB. If not,    *
 *   write to the Free Software Foundation, Inc., 59 Temple Place,         *
 *   Suite 330, Boston, MA  02111-1307, USA                                *
 *                                                                         *
 ***************************************************************************/

#include <FCConfig.h>

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <limits>

#include <Inventor/SoFullPath.h>
#include <Inventor/SoPickedPoint.h>

#include "SoFullPathHelper.h"
#include <Inventor/actions/SoCallbackAction.h>
#include <Inventor/actions/SoGetBoundingBoxAction.h>
#include <Inventor/actions/SoGetPrimitiveCountAction.h>
#include <Inventor/actions/SoGLRenderAction.h>
#include <Inventor/actions/SoHandleEventAction.h>
#include <Inventor/actions/SoWriteAction.h>
#include <Inventor/bundles/SoMaterialBundle.h>
#include <Inventor/details/SoFaceDetail.h>
#include <Inventor/details/SoLineDetail.h>
#include <Inventor/elements/SoCacheElement.h>
#include <Inventor/caches/SoCache.h>
#include <Inventor/elements/SoGLLazyElement.h>
#include <Inventor/elements/SoLinePatternElement.h>
#include <Inventor/elements/SoPointSizeElement.h>
#include <Inventor/elements/SoPolygonOffsetElement.h>
#include <Inventor/elements/SoShapeHintsElement.h>
#include <Inventor/misc/SoContextHandler.h>
#include <Inventor/nodes/SoAnnotation.h>
#include <Inventor/nodes/SoAsciiText.h>
#include <Inventor/nodes/SoCallback.h>
#include <Inventor/nodes/SoCamera.h>
#include <Inventor/nodes/SoClipPlane.h>
#include <Inventor/nodes/SoImage.h>
#include <Inventor/nodes/SoLight.h>
#include <Inventor/nodes/SoMarkerSet.h>
#include <Inventor/nodes/SoPickStyle.h>
#include <Inventor/nodes/SoSeparator.h>
#include <Inventor/nodes/SoShapeHints.h>
#include <Inventor/nodes/SoText2.h>
#include <Inventor/nodes/SoText3.h>
#include <Inventor/nodes/SoTexture2.h>
#include <Inventor/nodes/SoTexture3.h>
#include <Inventor/nodes/SoTransparencyType.h>
#include <Inventor/elements/SoCoordinateElement.h>
#include <Inventor/elements/SoDrawStyleElement.h>
#include <Inventor/elements/SoGLCacheContextElement.h>
#include <Inventor/elements/SoLazyElement.h>
#include <Inventor/elements/SoLightModelElement.h>
#include <Inventor/elements/SoLineWidthElement.h>
#include <Inventor/elements/SoMaterialBindingElement.h>
#include <Inventor/elements/SoModelMatrixElement.h>
#include <Inventor/elements/SoProjectionMatrixElement.h>
#include <Inventor/elements/SoViewingMatrixElement.h>
#include <Inventor/elements/SoViewportRegionElement.h>
#include <Inventor/nodekits/SoBaseKit.h>
#include <Inventor/nodes/SoGroup.h>
#include <Inventor/elements/SoOverrideElement.h>
#include <Inventor/elements/SoShapeStyleElement.h>
#include <Inventor/elements/SoSwitchElement.h>
#include <Inventor/elements/SoTextureEnabledElement.h>
#include <Inventor/events/SoLocation2Event.h>
#include <Inventor/events/SoMouseButtonEvent.h>
#include <Inventor/misc/SoChildList.h>
#include <Inventor/misc/SoState.h>
#include <Inventor/nodes/SoCoordinate3.h>
#include <Inventor/nodes/SoCube.h>
#include <Inventor/nodes/SoIndexedFaceSet.h>
#include <Inventor/nodes/SoIndexedLineSet.h>
#include <Inventor/nodes/SoMaterial.h>
#include <Inventor/nodes/SoMaterialBinding.h>
#include <Inventor/nodes/SoNormalBinding.h>
#include <Inventor/nodes/SoPointSet.h>
#include <Inventor/nodes/SoSwitch.h>
#include <Inventor/nodes/SoTransform.h>
#include <Inventor/threads/SbStorage.h>


#ifdef FC_OS_MACOSX
# include <OpenGL/gl.h>
#else
# ifdef FC_OS_WIN32
#  include <windows.h>
# endif
# include <GL/gl.h>
#endif

#include <QOpenGLWidget>

#include <App/Document.h>
#include <App/GeoFeature.h>
#include <App/ElementNamingUtils.h>
#include <Base/Tools.h>
#include <Base/UnitsApi.h>

#include "SoFCUnifiedSelection.h"
#include "SelectionColors.h"
#include "Inventor/So3DAnnotation.h"
#include "Inventor/SoAutoZoomTranslation.h"
#include "Inventor/SoFCBoundingBox.h"
#include "Inventor/SoFCScreenSpaceGroup.h"
#include "Application.h"
#include "Document.h"
#include "DocumentObserver.h"
#include "MainWindow.h"
#include "SoFCInteractiveElement.h"
#include "SoFCSelectionAction.h"
#include "ViewParams.h"
#include "ViewProvider.h"
#include "ViewProviderDocumentObject.h"


FC_LOG_LEVEL_INIT("SoFCUnifiedSelection", false, true, true)

using namespace Gui;

namespace
{
void replayForget(const SoFCSelectionRoot* root);
}

namespace Gui
{
void printPreselectionInfo(
    const char* documentName,
    const char* objectName,
    const char* subElementName,
    float x,
    float y,
    float z,
    double precision
);
}

SoFullPath* Gui::SoFCUnifiedSelection::currentHighlightPath = nullptr;

namespace Gui::SelectionPickPolicy
{

bool canFinalizeSinglePick(const std::vector<Candidate>& picked)
{
    bool foundSelectionGate = false;
    for (const auto& info : picked) {
        if (!info.hasGate) {
            continue;
        }

        foundSelectionGate = true;
        if (info.passesGate) {
            return true;
        }
    }

    // Preserve the existing first-object behavior unless an active gate rejected every pick so far.
    return !foundSelectionGate;
}

std::size_t choosePreferredPick(const std::vector<Candidate>& picked)
{
    if (picked.empty()) {
        return 0;
    }

    std::size_t preferred = 0;
    int pickedPriority = picked.front().priority;
    const void* firstOwner = picked.front().owner;
    bool preferredIsAnnotation = picked.front().isAnnotation;

    for (std::size_t i = 1; i < picked.size(); ++i) {
        const auto& info = picked[i];
        if (info.owner != firstOwner) {
            break;
        }

        if (!info.closeToFirst) {
            continue;
        }

        if (info.priority > pickedPriority) {
            preferred = i;
            pickedPriority = info.priority;
            preferredIsAnnotation = info.isAnnotation;
        }
        else if (info.priority == pickedPriority && info.isAnnotation && !preferredIsAnnotation) {
            preferred = i;
            preferredIsAnnotation = true;
        }
    }

    if (!picked[preferred].passesGate) {
        for (std::size_t i = 0; i < picked.size(); ++i) {
            if (picked[i].passesGate) {
                preferred = i;
                break;
            }
        }
    }

    return preferred;
}

}  // namespace Gui::SelectionPickPolicy

// *************************************************************************

SO_NODE_SOURCE(SoFCUnifiedSelection)

/*!
  Constructor.
*/
SoFCUnifiedSelection::SoFCUnifiedSelection()
{
    SO_NODE_CONSTRUCTOR(SoFCUnifiedSelection);

    SO_NODE_ADD_FIELD(colorHighlight, (SelectionColors::highlightFallbackColor()));
    SO_NODE_ADD_FIELD(colorSelection, (SelectionColors::selectionFallbackColor()));
    SO_NODE_ADD_FIELD(preselectionMode, (AUTO));
    SO_NODE_ADD_FIELD(selectionMode, (ON));
    SO_NODE_ADD_FIELD(selectionEnabled, (true));
    SO_NODE_ADD_FIELD(useNewSelection, (true));

    SO_NODE_DEFINE_ENUM_VALUE(PreselectionModes, AUTO);
    SO_NODE_DEFINE_ENUM_VALUE(PreselectionModes, ON);
    SO_NODE_DEFINE_ENUM_VALUE(PreselectionModes, OFF);
    SO_NODE_SET_SF_ENUM_TYPE(preselectionMode, PreselectionModes);

    // Documentation of SoFullPath:
    // Since the SoFullPath is derived from SoPath and contains no private data, you can cast SoPath
    // instances to the SoFullPath type. This will allow you to examine hidden children. Actually,
    // you are not supposed to allocate instances of this class at all. It is only available as an
    // "extended interface" into the superclass SoPath.
    detailPath = Gui::toFullPath(new SoPath(20));
    detailPath->ref();

    setPreSelection = false;
    selectAll = false;
    preSelection = -1;
    useNewSelection = ViewParams::instance()->getUseNewSelection();
}

/*!
  Destructor.
*/
SoFCUnifiedSelection::~SoFCUnifiedSelection()
{
    // If we're being deleted and we're the current highlight,
    // NULL out that variable
    if (currentHighlightPath) {
        currentHighlightPath->unref();
        currentHighlightPath = nullptr;
    }
    if (detailPath) {
        detailPath->unref();
        detailPath = nullptr;
    }
}

// doc from parent
void SoFCUnifiedSelection::initClass()
{
    SO_NODE_INIT_CLASS(SoFCUnifiedSelection, SoSeparator, "Separator");
}

void SoFCUnifiedSelection::finish()
{
    atexit_cleanup();
}

bool SoFCUnifiedSelection::hasHighlight()
{
    return currentHighlightPath != nullptr;
}

void SoFCUnifiedSelection::applySettings()
{
    ParameterGrp::handle hGrp = Gui::WindowParameter::getDefaultParameter()->GetGroup("View");
    bool enablePreselection = hGrp->GetBool("EnablePreselection", true);
    if (!enablePreselection) {
        this->preselectionMode = SoFCUnifiedSelection::OFF;
    }
    else {
        this->colorHighlight.setValue(SelectionColors::defaultHighlightColor());
    }

    bool enableSelection = hGrp->GetBool("EnableSelection", true);
    if (!enableSelection) {
        this->selectionMode = SoFCUnifiedSelection::OFF;
    }
    else {
        this->colorSelection.setValue(SelectionColors::defaultSelectionColor());
    }
}

const char* SoFCUnifiedSelection::getFileFormatName() const
{
    return "Separator";
}

void SoFCUnifiedSelection::write(SoWriteAction* action)
{
    SoOutput* out = action->getOutput();
    if (out->getStage() == SoOutput::WRITE) {
        // Do not write out the fields of this class
        if (this->writeHeader(out, true, false)) {
            return;
        }
        SoGroup::doAction(static_cast<SoAction*>(action));
        this->writeFooter(out);
    }
    else {
        inherited::write(action);
    }
}

// Returns true if the pick path goes through any view provider's annotation root.
static bool isAnnotationPick(const SoPickedPoint* pp, const Document* doc)
{
    auto path = Gui::toFullPath(pp->getPath());
    if (!path) {
        return false;
    }
    auto vps = doc->getViewProvidersByPath(path);
    for (auto& [vp, idx] : vps) {
        auto* annot = vp->getAnnotation();
        if (annot && path->containsNode(annot)) {
            return true;
        }
    }
    return false;
}

int SoFCUnifiedSelection::getPriority(const SoPickedPoint* p)
{
    const SoDetail* detail = p->getDetail();
    if (!detail) {
        return 0;
    }
    if (detail->isOfType(SoFaceDetail::getClassTypeId())) {
        return 1;
    }
    if (detail->isOfType(SoLineDetail::getClassTypeId())) {
        return 2;
    }
    if (detail->isOfType(SoPointDetail::getClassTypeId())) {
        return 3;
    }
    return 0;
}

bool SoFCUnifiedSelection::passesSelectionGate(const PickedInfo& info)
{
    if (!info.vpd) {
        return false;
    }

    App::DocumentObject* obj = info.vpd->getObject();
    if (!obj) {
        return false;
    }

    return Selection().testSelection(obj->getDocument(), obj, info.element.c_str());
}

bool SoFCUnifiedSelection::hasSelectionGate(const PickedInfo& info)
{
    if (!info.vpd) {
        return false;
    }

    App::DocumentObject* obj = info.vpd->getObject();
    if (!obj) {
        return false;
    }

    return Selection().hasSelectionGate(obj->getDocument());
}

SelectionPickPolicy::Candidate SoFCUnifiedSelection::getPickCandidate(
    const PickedInfo& info,
    const Document* doc,
    const PickedInfo* firstPicked
)
{
    SelectionPickPolicy::Candidate candidate;
    candidate.owner = info.vpd;
    candidate.priority = getPriority(info.pp);
    candidate.isAnnotation = doc && info.pp && isAnnotationPick(info.pp, doc);
    candidate.hasGate = hasSelectionGate(info);
    candidate.passesGate = passesSelectionGate(info);

    if (firstPicked && info.pp && firstPicked->pp) {
        candidate.closeToFirst = info.pp->getPoint().equals(firstPicked->pp->getPoint(), 0.2F);
    }

    return candidate;
}

std::vector<SelectionPickPolicy::Candidate> SoFCUnifiedSelection::getPickCandidates(
    const std::vector<PickedInfo>& picked,
    const Document* doc
)
{
    std::vector<SelectionPickPolicy::Candidate> candidates;
    candidates.reserve(picked.size());
    const PickedInfo* firstPicked = picked.empty() ? nullptr : &picked.front();
    for (const auto& info : picked) {
        candidates.push_back(getPickCandidate(info, doc, firstPicked));
    }

    return candidates;
}

bool SoFCUnifiedSelection::canFinalizeSinglePick(const std::vector<PickedInfo>& picked)
{
    return SelectionPickPolicy::canFinalizeSinglePick(getPickCandidates(picked, nullptr));
}

std::vector<SoFCUnifiedSelection::PickedInfo> SoFCUnifiedSelection::getPickedList(
    SoHandleEventAction* action,
    bool singlePick
) const
{
    ViewProvider* last_vp = nullptr;
    std::vector<PickedInfo> ret;
    const SoPickedPointList& points = action->getPickedPointList();
    for (int i = 0, count = points.getLength(); i < count; ++i) {
        PickedInfo info;
        info.pp = points[i];
        info.vpd = nullptr;
        ViewProvider* vp = nullptr;
        auto path = Gui::toFullPath(info.pp->getPath());
        if (this->pcDocument && path && path->containsPath(action->getCurPath())) {
            vp = this->pcDocument->getViewProviderByPathFromHead(path);
            if (singlePick && last_vp && last_vp != vp && canFinalizeSinglePick(ret)) {
                break;
            }
        }
        if (!vp || !vp->isDerivedFrom(ViewProviderDocumentObject::getClassTypeId())) {
            if (!singlePick) {
                continue;
            }
            if (ret.empty()) {
                ret.push_back(info);
            }
            break;
        }
        info.vpd = static_cast<ViewProviderDocumentObject*>(vp);
        if (!(useNewSelection.getValue() || info.vpd->useNewSelectionModel())
            || !info.vpd->isSelectable()) {
            if (!singlePick) {
                continue;
            }
            if (ret.empty()) {
                info.vpd = nullptr;
                ret.push_back(info);
            }
            break;
        }
        if (!info.vpd->getElementPicked(info.pp, info.element)) {
            continue;
        }

        if (singlePick) {
            last_vp = vp;
        }
        ret.push_back(info);
    }

    // A selection gate rejected every hit. Treat this like an empty pick so the event can reach
    // the active view provider without a rejected-selection notification.
    if (!canFinalizeSinglePick(ret)) {
        return {};
    }

    if (ret.size() <= 1) {
        return ret;
    }

    // To identify the picking of lines in a concave area we have to get all intersection points.
    // If the preferred point is rejected by the active selection gate, choose the first allowed
    // candidate still inside the viewer pick radius.
    auto pickedIndex = SelectionPickPolicy::choosePreferredPick(
        getPickCandidates(ret, this->pcDocument)
    );
    auto itPicked = ret.begin() + pickedIndex;

    if (singlePick) {
        std::vector<PickedInfo> sret(itPicked, itPicked + 1);
        return sret;
    }
    if (itPicked != ret.begin()) {
        std::swap(*itPicked, *ret.begin());
    }
    return ret;
}

void SoFCUnifiedSelection::doAction(SoAction* action)
{
    if (action->getTypeId() == SoFCEnablePreselectionAction::getClassTypeId()) {
        auto enablePreselectionAction = static_cast<SoFCEnablePreselectionAction*>(action);
        if (enablePreselectionAction->enabled) {
            this->preselectionMode = SoFCUnifiedSelection::AUTO;
        }
        else {
            this->preselectionMode = SoFCUnifiedSelection::OFF;
        }
    }

    if (action->getTypeId() == SoFCEnableSelectionAction::getClassTypeId()) {
        auto enableSelectionAction = static_cast<SoFCEnableSelectionAction*>(action);
        if (enableSelectionAction->enabled) {
            this->selectionMode = SoFCUnifiedSelection::ON;
        }
        else {
            this->selectionMode = SoFCUnifiedSelection::OFF;
        }
    }

    if (action->getTypeId() == SoFCSelectionColorAction::getClassTypeId()) {
        auto selectionColorAction = static_cast<SoFCSelectionColorAction*>(action);
        this->colorSelection = selectionColorAction->selectionColor;
    }

    if (action->getTypeId() == SoFCHighlightColorAction::getClassTypeId()) {
        auto highlightColorAction = static_cast<SoFCHighlightColorAction*>(action);
        this->colorHighlight = highlightColorAction->highlightColor;
    }

    if (action->getTypeId() == SoFCPreselectionAction::getClassTypeId()) {
        auto preselectAction = static_cast<SoFCPreselectionAction*>(action);
        // Do not clear currently preselected object when setting new preselection
        if (!setPreSelection && preselectAction->SelChange.Type == SelectionChanges::RmvPreselect) {
            if (currentHighlightPath) {
                SoHighlightElementAction highlightAction;
                highlightAction.apply(currentHighlightPath);
                currentHighlightPath->unref();
                currentHighlightPath = nullptr;
            }
        }
        else if (
            preselectionMode.getValue() != OFF
            && preselectAction->SelChange.Type == SelectionChanges::SetPreselect
        ) {
            if (currentHighlightPath) {
                SoHighlightElementAction highlightAction;
                highlightAction.apply(currentHighlightPath);
                currentHighlightPath->unref();
                currentHighlightPath = nullptr;
            }

            App::Document* doc = App::GetApplication().getDocument(preselectAction->SelChange.pDocName);
            App::DocumentObject* obj = doc->getObject(preselectAction->SelChange.pObjectName);
            ViewProvider* vp = Application::Instance->getViewProvider(obj);

            // use getDetailPath() like selection does, instead of just getDetail()
            SoDetail* detail = nullptr;
            detailPath->truncate(0);
            auto subName = preselectAction->SelChange.pSubName;

            SoFullPath* pathToHighlight = nullptr;
            if (vp && vp->isDerivedFrom(ViewProviderDocumentObject::getClassTypeId())
                && (useNewSelection.getValue() || vp->useNewSelectionModel()) && vp->isSelectable()) {

                // get proper detail path for sub-objects (like Assembly parts)
                if (!subName || !subName[0] || vp->getDetailPath(subName, detailPath, true, detail)) {
                    if (detailPath->getLength()) {
                        pathToHighlight = detailPath;
                    }
                    else {
                        // fallback to ViewProvider root if no specific path
                        pathToHighlight = Gui::toFullPath(new SoPath(2));
                        pathToHighlight->ref();
                        pathToHighlight->append(vp->getRoot());
                    }
                }
            }
            else {
                detail = vp->getDetail(subName);
                pathToHighlight = Gui::toFullPath(new SoPath(2));
                pathToHighlight->ref();
                pathToHighlight->append(vp->getRoot());
            }

            if (pathToHighlight) {
                SoHighlightElementAction highlightAction;
                highlightAction.setHighlighted(true);
                highlightAction.setColor(this->colorHighlight.getValue());
                highlightAction.setElement(detail);
                highlightAction.apply(pathToHighlight);

                currentHighlightPath = Gui::toFullPath(pathToHighlight->copy());
                currentHighlightPath->ref();

                // clean up temporary path if we created one
                if (pathToHighlight != detailPath) {
                    pathToHighlight->unref();
                }
            }

            delete detail;
        }

        if (useNewSelection.getValue()) {
            return;
        }
    }

    if (action->getTypeId() == SoFCSelectionAction::getClassTypeId()) {
        auto selectionAction = static_cast<SoFCSelectionAction*>(action);
        if (selectionMode.getValue() == ON
            && (selectionAction->SelChange.Type == SelectionChanges::AddSelection
                || selectionAction->SelChange.Type == SelectionChanges::RmvSelection)) {
            // selection changes inside the 3d view are handled in handleEvent()
            App::Document* doc = App::GetApplication().getDocument(selectionAction->SelChange.pDocName);
            App::DocumentObject* obj = doc->getObject(selectionAction->SelChange.pObjectName);
            ViewProvider* vp = Application::Instance->getViewProvider(obj);

            // check if the subobject and all its parent containers are selectable
            bool isSelectable = false;
            if (vp) {
                if (selectionAction->SelChange.pSubName && selectionAction->SelChange.pSubName[0]) {
                    // get the entire object hierarchy from root to leaf
                    auto objList = obj->getSubObjectList(selectionAction->SelChange.pSubName);

                    isSelectable = true;
                    for (auto* checkObj : objList) {
                        if (auto checkVp = Application::Instance->getViewProvider(checkObj)) {
                            if (!checkVp->isSelectable()) {
                                isSelectable = false;
                                break;
                            }
                        }
                    }
                }
                else {
                    isSelectable = vp->isSelectable();
                }
            }

            if (vp && (useNewSelection.getValue() || vp->useNewSelectionModel()) && isSelectable) {
                SoDetail* detail = nullptr;
                detailPath->truncate(0);
                auto subName = selectionAction->SelChange.pSubName;
                App::ElementNamePair elementName;
                ;
                App::GeoFeature::resolveElement(obj, subName, elementName);
                if (Data::isMappedElement(subName)
                    && !elementName.oldName.empty()) {      // If we have a shortened element name
                    subName = elementName.oldName.c_str();  // use it.
                }
                if (!selectionAction->SelChange.pSubName || !selectionAction->SelChange.pSubName[0]
                    || vp->getDetailPath(subName, detailPath, true, detail)) {
                    SoSelectionElementAction::Type type = SoSelectionElementAction::None;
                    if (selectionAction->SelChange.Type == SelectionChanges::AddSelection) {
                        if (detail) {
                            type = SoSelectionElementAction::Append;
                        }
                        else {
                            type = SoSelectionElementAction::All;
                        }
                    }
                    else {
                        if (detail) {
                            type = SoSelectionElementAction::Remove;
                        }
                        else {
                            type = SoSelectionElementAction::None;
                        }
                    }

                    SoSelectionElementAction selectionAction(type);
                    selectionAction.setColor(this->colorSelection.getValue());
                    selectionAction.setElement(detail);
                    if (detailPath->getLength()) {
                        selectionAction.apply(detailPath);
                    }
                    else {
                        selectionAction.apply(vp->getRoot());
                    }
                }
                detailPath->truncate(0);
                delete detail;
            }
        }
        else if (selectionAction->SelChange.Type == SelectionChanges::ClrSelection) {
            SoSelectionElementAction selectionAction(SoSelectionElementAction::None);
            for (int i = 0; i < this->getNumChildren(); ++i) {
                selectionAction.apply(this->getChild(i));
            }
        }
        else if (
            selectionMode.getValue() == ON
            && selectionAction->SelChange.Type == SelectionChanges::SetSelection
        ) {
            std::vector<ViewProvider*> vps;
            if (this->pcDocument) {
                vps = this->pcDocument->getViewProvidersOfType(
                    ViewProviderDocumentObject::getClassTypeId()
                );
            }
            for (const auto& vp : vps) {
                auto vpd = static_cast<ViewProviderDocumentObject*>(vp);
                if (useNewSelection.getValue() || vpd->useNewSelectionModel()) {
                    SoSelectionElementAction::Type type;
                    if (Selection().isSelected(vpd->getObject()) && vpd->isSelectable()) {
                        type = SoSelectionElementAction::All;
                    }
                    else {
                        type = SoSelectionElementAction::None;
                    }

                    SoSelectionElementAction selectionAction(type);
                    selectionAction.setColor(this->colorSelection.getValue());
                    selectionAction.apply(vpd->getRoot());
                }
            }
        }
        else if (selectionAction->SelChange.Type == SelectionChanges::SetPreselectSignal) {
            // selection changes inside the 3d view are handled in handleEvent()
            App::Document* doc = App::GetApplication().getDocument(selectionAction->SelChange.pDocName);
            App::DocumentObject* obj = doc->getObject(selectionAction->SelChange.pObjectName);
            ViewProvider* vp = Application::Instance->getViewProvider(obj);
            if (vp && vp->isDerivedFrom(ViewProviderDocumentObject::getClassTypeId())
                && (useNewSelection.getValue() || vp->useNewSelectionModel()) && vp->isSelectable()) {
                detailPath->truncate(0);
                SoDetail* det = nullptr;
                if (vp->getDetailPath(selectionAction->SelChange.pSubName, detailPath, true, det)) {
                    setPreselect(
                        detailPath,
                        det,
                        static_cast<ViewProviderDocumentObject*>(vp),
                        selectionAction->SelChange.pSubName,
                        selectionAction->SelChange.x,
                        selectionAction->SelChange.y,
                        selectionAction->SelChange.z
                    );
                }
                delete det;
            }
        }

        if (useNewSelection.getValue()) {
            return;
        }
    }

    inherited::doAction(action);
}

bool SoFCUnifiedSelection::setPreselect(const PickedInfo& info)
{
    if (!info.pp) {
        return setPreselect(nullptr, nullptr, nullptr, nullptr, 0.0, 0.0, 0.0);
    }

    const auto& pt = info.pp->getPoint();
    return setPreselect(
        Gui::toFullPath(info.pp->getPath()),
        info.pp->getDetail(),
        info.vpd,
        info.element.c_str(),
        pt[0],
        pt[1],
        pt[2]
    );
}

bool SoFCUnifiedSelection::setPreselect(
    SoFullPath* path,
    const SoDetail* det,
    ViewProviderDocumentObject* vpd,
    const char* element,
    float x,
    float y,
    float z
)
{
    Base::FlagToggler<SbBool> flag(setPreSelection);

    bool highlighted = false;
    if (path && path->getLength() && vpd && vpd->getObject()
        && vpd->getObject()->isAttachedToDocument()) {
        const char* docname = vpd->getObject()->getDocument()->getName();
        const char* objname = vpd->getObject()->getNameInDocument();

        this->preSelection = 1;

        printPreselectionInfo(docname, objname, element, x, y, z, 1e-7);


        int ret = Gui::Selection().setPreselect(
            docname,
            objname,
            element,
            x,
            y,
            z,
            SelectionChanges::MsgSource::Any,
            SelectionChanges::PickedPoint::Valid
        );
        if (ret < 0 && currentHighlightPath) {
            return true;
        }

        if (ret) {
            if (currentHighlightPath) {
                SoHighlightElementAction action;
                action.setHighlighted(false);
                action.apply(currentHighlightPath);
                currentHighlightPath->unref();
                currentHighlightPath = nullptr;
            }
            currentHighlightPath = Gui::toFullPath(path->copy());
            currentHighlightPath->ref();
            highlighted = true;
        }
    }

    if (currentHighlightPath) {
        SoHighlightElementAction action;
        action.setHighlighted(highlighted);
        action.setColor(this->colorHighlight.getValue());
        action.setElement(det);
        action.apply(currentHighlightPath);
        if (!highlighted) {
            currentHighlightPath->unref();
            currentHighlightPath = nullptr;
            Selection().rmvPreselect();
        }
        this->touch();
    }
    return highlighted;
}

bool SoFCUnifiedSelection::setSelection(const std::vector<PickedInfo>& infos, bool ctrlDown)
{
    if (infos.empty() || !infos[0].vpd) {
        return false;
    }

    std::vector<SelectionSingleton::SelObj> sels;
    if (infos.size() > 1) {
        for (auto& info : infos) {
            if (!info.vpd) {
                continue;
            }

            SelectionSingleton::SelObj sel;
            sel.pResolvedObject = nullptr;
            sel.pObject = info.vpd->getObject();
            sel.pDoc = sel.pObject->getDocument();
            sel.DocName = sel.pDoc->getName();
            sel.FeatName = sel.pObject->getNameInDocument();
            sel.TypeName = sel.pObject->getTypeId().getName();
            sel.SubName = info.element.c_str();
            const auto& pt = info.pp->getPoint();
            sel.x = pt[0];
            sel.y = pt[1];
            sel.z = pt[2];
            sels.push_back(sel);
        }
    }

    const auto& info = infos[0];
    auto vpd = info.vpd;
    if (!vpd) {
        return false;
    }
    if (!vpd->getObject()->isAttachedToDocument()) {
        return false;
    }
    const char* objname = vpd->getObject()->getNameInDocument();
    const char* docname = vpd->getObject()->getDocument()->getName();

    auto getFullSubElementName = [vpd](std::string& subName) {
        App::ElementNamePair elementName;
        App::GeoFeature::resolveElement(vpd->getObject(), subName.c_str(), elementName);
        if (!elementName.newName.empty()) {  // If we have a mapped name use it
            auto elementNameSuffix = Data::findElementName(subName.c_str());  // Only suffix
            subName.erase(subName.find(elementNameSuffix));  // Everything except original suffix
            subName = subName.append(elementName.newName);   // Add the mapped name suffix,
        }
    };

    const SoPickedPoint* pp = info.pp;
    const SoDetail* det = pp->getDetail();
    SoDetail* detNext = nullptr;
    auto pPath = Gui::toFullPath(pp->getPath());
    const auto& pt = pp->getPoint();
    SoSelectionElementAction::Type type = SoSelectionElementAction::None;
    auto preselectionMode = static_cast<SelectionModes>(this->preselectionMode.getValue());
    static char buf[513];
    auto subName = info.element;
    if (ctrlDown) {
        if (Gui::Selection().isSelected(docname, objname, info.element.c_str(), ResolveMode::NoResolve)) {
            Gui::Selection().rmvSelection(docname, objname, info.element.c_str(), &sels);
            return true;
        }
        else {
            // Changing the selection may result in destroying this view provider.
            // So, make sure that the object still exists afterwards (#17965)
            ViewProviderWeakPtrT guard(vpd);
            getFullSubElementName(subName);
            bool ok = Gui::Selection().addSelection(
                docname,
                objname,
                subName.c_str(),
                pt[0],
                pt[1],
                pt[2],
                &sels,
                true,
                Gui::SelectionChanges::PickedPoint::Valid
            );
            if (guard.expired()) {
                return false;
            }
            if (ok && preselectionMode == OFF) {
                snprintf(
                    buf,
                    512,
                    "Selected: %s.%s.%s (%g, %g, %g)",
                    docname,
                    objname,
                    info.element.c_str(),
                    fabs(pt[0]) > 1e-7 ? pt[0] : 0.0,
                    fabs(pt[1]) > 1e-7 ? pt[1] : 0.0,
                    fabs(pt[2]) > 1e-7 ? pt[2] : 0.0
                );

                getMainWindow()->showMessage(QString::fromLatin1(buf));
            }
            detailPath->truncate(0);
            if (vpd->getDetailPath(info.element.c_str(), detailPath, true, detNext)
                && detailPath->getLength()) {
                pPath = detailPath;
                det = detNext;
                FC_TRACE("select " << objname << ", " << subName);
                if (ok) {
                    type = SoSelectionElementAction::Append;
                }
                else {
                    // don't apply any visual action when selection fails -
                    // in a case when we press ctrl and select a geometry that should be
                    // filtered out, we don't want to apply any visual action
                    pPath = nullptr;
                }
            }
        }
    }
    else {
        getFullSubElementName(subName);

        FC_TRACE("clearing selection");
        Gui::Selection().clearSelection();
        FC_TRACE("add selection");
        bool ok = Gui::Selection().addSelection(
            docname,
            objname,
            subName.c_str(),
            pt[0],
            pt[1],
            pt[2],
            &sels,
            true,
            Gui::SelectionChanges::PickedPoint::Valid
        );
        if (ok) {
            type = SoSelectionElementAction::Append;
        }

        if (preselectionMode == OFF) {
            snprintf(
                buf,
                512,
                "Selected: %s.%s.%s (%g, %g, %g)",
                docname,
                objname,
                subName.c_str(),
                fabs(pt[0]) > 1e-7 ? pt[0] : 0.0,
                fabs(pt[1]) > 1e-7 ? pt[1] : 0.0,
                fabs(pt[2]) > 1e-7 ? pt[2] : 0.0
            );

            getMainWindow()->showMessage(QString::fromLatin1(buf));
        }
    }

    if (pPath) {
        FC_TRACE("applying action");
        SoSelectionElementAction action(type);
        action.setColor(this->colorSelection.getValue());
        action.setElement(det);
        action.apply(pPath);
        FC_TRACE("applied action");
        this->touch();
    }

    if (detNext) {
        delete detNext;
    }
    return true;
}

// doc from parent
void SoFCUnifiedSelection::handleEvent(SoHandleEventAction* action)
{
    // If off then don't handle this event
    if (!selectionEnabled.getValue()) {
        inherited::handleEvent(action);
        return;
    }

    auto preselectionMode = static_cast<SelectionModes>(this->preselectionMode.getValue());
    const SoEvent* event = action->getEvent();

    //
    // If this is a mouseMotion event, then check for preselected entities.
    //
    bool isMouseMotionEvent = event->isOfType(SoLocation2Event::getClassTypeId());
    if (isMouseMotionEvent) {
        // NOTE: If preselection is off then we do not check for a picked point because otherwise
        // this search may slow down extremely the system on really big data sets. In this case we
        // just check for a picked point if the data set has been selected.
        if (preselectionMode == AUTO || preselectionMode == ON) {
            // check to see if the mouse is over our geometry...
            auto infos = this->getPickedList(action, true);
            if (!infos.empty()) {
                setPreselect(infos[0]);
            }
            else {
                setPreselect(PickedInfo());
                if (this->preSelection > 0) {
                    this->preSelection = 0;
                    // touch() makes sure to call GLRenderBelowPath so that the cursor can be updated
                    // because only from there the SoGLWidgetElement delivers the OpenGL window
                    this->touch();
                }
            }
        }
    }
    // mouse press events for (de)selection
    else if (
        event->isOfType(SoMouseButtonEvent::getClassTypeId())
        && selectionMode.getValue() == SoFCUnifiedSelection::ON
    ) {
        const auto e = static_cast<const SoMouseButtonEvent*>(event);
        if (SoMouseButtonEvent::isButtonReleaseEvent(e, SoMouseButtonEvent::BUTTON1)) {
            // check to see if the mouse is over a geometry...
            auto infos = this->getPickedList(action, !Selection().needPickedList());
            bool greedySel = Gui::Selection().getSelectionStyle()
                == Gui::SelectionSingleton::SelectionStyle::GreedySelection;
            greedySel = greedySel || event->wasCtrlDown();
            if (setSelection(infos, greedySel) || greedySel) {
                action->setHandled();
            }
        }  // mouse release
    }

    inherited::handleEvent(action);
}

static thread_local bool _ShowBoundBox;

bool SoFCUnifiedSelection::getShowSelectionBoundingBox()
{
    return ViewParams::instance()->getShowSelectionBoundingBox() || _ShowBoundBox;
}

void SoFCUnifiedSelection::GLRenderBelowPath(SoGLRenderAction* action)
{
    bool bbox = _ShowBoundBox;
    if (this->selectAll) {
        _ShowBoundBox = true;
    }

    {
        SoFCSelectionRoot::SmallCullFrameScope frame(action->getState());
        inherited::GLRenderBelowPath(action);
    }

    _ShowBoundBox = bbox;

    // nothing picked, so restore the arrow cursor if needed
    if (this->preSelection == 0) {
        // this is called when a selection gate forbade to select an object
        // and the user moved the mouse to an empty area
        this->preSelection = -1;
        QOpenGLWidget* window;
        SoState* state = action->getState();
        SoGLWidgetElement::get(state, window);
        QWidget* parent = window ? window->parentWidget() : nullptr;
        if (parent) {
            QCursor c = parent->cursor();
            if (c.shape() == Qt::ForbiddenCursor) {
                c.setShape(Qt::ArrowCursor);
                parent->setCursor(c);
            }
        }
    }
}

// ---------------------------------------------------------------

SO_ACTION_SOURCE(SoHighlightElementAction)

void SoHighlightElementAction::initClass()
{
    SO_ACTION_INIT_CLASS(SoHighlightElementAction, SoAction);

    SO_ENABLE(SoHighlightElementAction, SoSwitchElement);
    SO_ENABLE(SoHighlightElementAction, SoModelMatrixElement);

    SO_ACTION_ADD_METHOD(SoNode, nullAction);

    SO_ENABLE(SoHighlightElementAction, SoCoordinateElement);

    SO_ACTION_ADD_METHOD(SoGroup, callDoAction);
    SO_ACTION_ADD_METHOD(SoIndexedLineSet, callDoAction);
    SO_ACTION_ADD_METHOD(SoIndexedFaceSet, callDoAction);
    SO_ACTION_ADD_METHOD(SoPointSet, callDoAction);
}

SoHighlightElementAction::SoHighlightElementAction()
{
    SO_ACTION_CONSTRUCTOR(SoHighlightElementAction);
}

SoHighlightElementAction::~SoHighlightElementAction() = default;

void SoHighlightElementAction::beginTraversal(SoNode* node)
{
    traverse(node);
}

void SoHighlightElementAction::callDoAction(SoAction* action, SoNode* node)
{
    node->doAction(action);
}

void SoHighlightElementAction::setHighlighted(SbBool ok)
{
    this->_highlight = ok;
}

SbBool SoHighlightElementAction::isHighlighted() const
{
    return this->_highlight;
}

void SoHighlightElementAction::setColor(const SbColor& c)
{
    this->_color = c;
}

const SbColor& SoHighlightElementAction::getColor() const
{
    return this->_color;
}

void SoHighlightElementAction::setElement(const SoDetail* det)
{
    this->_det = det;
}

const SoDetail* SoHighlightElementAction::getElement() const
{
    return this->_det;
}

// ---------------------------------------------------------------

SO_ACTION_SOURCE(SoSelectionElementAction)

void SoSelectionElementAction::initClass()
{
    SO_ACTION_INIT_CLASS(SoSelectionElementAction, SoAction);

    SO_ENABLE(SoSelectionElementAction, SoSwitchElement);
    SO_ENABLE(SoSelectionElementAction, SoModelMatrixElement);

    SO_ACTION_ADD_METHOD(SoNode, nullAction);

    SO_ENABLE(SoSelectionElementAction, SoCoordinateElement);

    SO_ACTION_ADD_METHOD(SoCoordinate3, callDoAction);
    SO_ACTION_ADD_METHOD(SoGroup, callDoAction);
    SO_ACTION_ADD_METHOD(SoIndexedLineSet, callDoAction);
    SO_ACTION_ADD_METHOD(SoIndexedFaceSet, callDoAction);
    SO_ACTION_ADD_METHOD(SoPointSet, callDoAction);
}

SoSelectionElementAction::SoSelectionElementAction(Type t, bool secondary)
    : _type(t)
    , _secondary(secondary)
{
    SO_ACTION_CONSTRUCTOR(SoSelectionElementAction);
}

SoSelectionElementAction::~SoSelectionElementAction() = default;

void SoSelectionElementAction::beginTraversal(SoNode* node)
{
    traverse(node);
}

void SoSelectionElementAction::callDoAction(SoAction* action, SoNode* node)
{
    node->doAction(action);
}

SoSelectionElementAction::Type SoSelectionElementAction::getType() const
{
    return this->_type;
}

void SoSelectionElementAction::setColor(const SbColor& c)
{
    this->_color = c;
}

const SbColor& SoSelectionElementAction::getColor() const
{
    return this->_color;
}

void SoSelectionElementAction::setElement(const SoDetail* det)
{
    this->_det = det;
}

const SoDetail* SoSelectionElementAction::getElement() const
{
    return this->_det;
}

// ---------------------------------------------------------------

SO_ACTION_SOURCE(SoVRMLAction)

void SoVRMLAction::initClass()
{
    SO_ACTION_INIT_CLASS(SoVRMLAction, SoAction);

    SO_ENABLE(SoVRMLAction, SoSwitchElement);

    SO_ACTION_ADD_METHOD(SoNode, nullAction);

    SO_ENABLE(SoVRMLAction, SoCoordinateElement);
    SO_ENABLE(SoVRMLAction, SoMaterialBindingElement);
    SO_ENABLE(SoVRMLAction, SoLazyElement);
    SO_ENABLE(SoVRMLAction, SoShapeStyleElement);

    SO_ACTION_ADD_METHOD(SoCoordinate3, callDoAction);
    SO_ACTION_ADD_METHOD(SoMaterialBinding, callDoAction);
    SO_ACTION_ADD_METHOD(SoMaterial, callDoAction);
    SO_ACTION_ADD_METHOD(SoNormalBinding, callDoAction);
    SO_ACTION_ADD_METHOD(SoGroup, callDoAction);
    SO_ACTION_ADD_METHOD(SoIndexedLineSet, callDoAction);
    SO_ACTION_ADD_METHOD(SoIndexedFaceSet, callDoAction);
    SO_ACTION_ADD_METHOD(SoPointSet, callDoAction);
}

SoVRMLAction::SoVRMLAction()
{
    SO_ACTION_CONSTRUCTOR(SoVRMLAction);
}

SoVRMLAction::~SoVRMLAction() = default;

void SoVRMLAction::setOverrideMode(SbBool on)
{
    overrideMode = on;
}

SbBool SoVRMLAction::isOverrideMode() const
{
    return overrideMode;
}

void SoVRMLAction::callDoAction(SoAction* action, SoNode* node)
{
    if (node->getTypeId().isDerivedFrom(SoNormalBinding::getClassTypeId())
        && action->isOfType(SoVRMLAction::getClassTypeId())) {
        auto vrmlAction = static_cast<SoVRMLAction*>(action);
        if (vrmlAction->overrideMode) {
            auto bind = static_cast<SoNormalBinding*>(node);
            vrmlAction->bindList.push_back(bind->value.getValue());
            // this normal binding causes some problems for the part view provider
            // See also #0002222: Number of normals in exported VRML is wrong
            if (bind->value.getValue() == static_cast<int>(SoNormalBinding::PER_VERTEX_INDEXED)) {
                bind->value = SoNormalBinding::OVERALL;
            }
        }
        else if (!vrmlAction->bindList.empty()) {
            static_cast<SoNormalBinding*>(node)->value = static_cast<SoNormalBinding::Binding>(
                vrmlAction->bindList.front()
            );
            vrmlAction->bindList.pop_front();
        }
    }

    node->doAction(action);
}

// ---------------------------------------------------------------------------------

bool SoFCSelectionRoot::StackComp::operator()(const Stack& a, const Stack& b) const
{
    if (a.size() - a.offset < b.size() - b.offset) {
        return true;
    }
    if (a.size() - a.offset > b.size() - b.offset) {
        return false;
    }
    auto it1 = a.rbegin(), end1 = a.rend() - a.offset;
    auto it2 = b.rbegin();
    for (; it1 != end1; ++it1, ++it2) {
        if (*it1 < *it2) {
            return true;
        }
        if (*it1 > *it2) {
            return false;
        }
    }
    return false;
}
// ---------------------------------------------------------------------------------
SoSeparator::CacheEnabled SoFCSeparator::CacheMode = SoSeparator::AUTO;
SO_NODE_SOURCE(SoFCSeparator)

SoFCSeparator::SoFCSeparator(bool trackCacheMode)
    : trackCacheMode(trackCacheMode)
{
    SO_NODE_CONSTRUCTOR(SoFCSeparator);
    if (!trackCacheMode) {
        renderCaching = SoSeparator::OFF;
        boundingBoxCaching = SoSeparator::OFF;
    }
}

void SoFCSeparator::GLRenderBelowPath(SoGLRenderAction* action)
{
    if (trackCacheMode && renderCaching.getValue() != CacheMode) {
        renderCaching = CacheMode;
        boundingBoxCaching = CacheMode;
    }
    inherited::GLRenderBelowPath(action);
}

void SoFCSeparator::initClass()
{
    SO_NODE_INIT_CLASS(SoFCSeparator, SoSeparator, "FCSeparator");
}

void SoFCSeparator::finish()
{
    atexit_cleanup();
}

// ---------------------------------------------------------------------------------
// Thread local data for bounding box rendering
//
// The code is inspred by Coin SoLevelOfDetails.cpp.
using SoFCBBoxRenderInfo = struct
{
    SoGetBoundingBoxAction* bboxaction;
    SoCube* cube;
    SoColorPacker* packer;
};

static void so_bbox_construct_data(void* closure)
{
    auto data = static_cast<SoFCBBoxRenderInfo*>(closure);
    data->bboxaction = nullptr;
    data->cube = nullptr;
    data->packer = nullptr;
}

static void so_bbox_destruct_data(void* closure)
{
    auto data = static_cast<SoFCBBoxRenderInfo*>(closure);
    delete data->bboxaction;
    if (data->cube) {
        data->cube->unref();
    }
    delete data->packer;
}

static SbStorage* so_bbox_storage = nullptr;

// called from atexit
static void so_bbox_cleanup()
{
    delete so_bbox_storage;
}

// ---------------------------------------------------------------------------------

SoFCSelectionRoot::Stack SoFCSelectionRoot::SelStack;
std::unordered_map<SoAction*, SoFCSelectionRoot::Stack> SoFCSelectionRoot::ActionStacks;
SoFCSelectionRoot::ColorStack SoFCSelectionRoot::SelColorStack;
SoFCSelectionRoot::ColorStack SoFCSelectionRoot::HlColorStack;
SoFCSelectionRoot* SoFCSelectionRoot::ShapeColorNode;

SO_NODE_SOURCE(SoFCSelectionRoot)

// G05 slice 5a small-component cull state, see smallCullTest()
SoFCSelectionRoot::SoFCSelectionRoot(bool trackCacheMode, ViewProvider* vp)
    : SoFCSeparator(trackCacheMode)
    , viewProvider(vp)
{
    SO_NODE_CONSTRUCTOR(SoFCSelectionRoot);
    SO_NODE_ADD_FIELD(selectionStyle, (Full));
    SO_NODE_DEFINE_ENUM_VALUE(SelectStyles, Full);
    SO_NODE_DEFINE_ENUM_VALUE(SelectStyles, Box);
    SO_NODE_DEFINE_ENUM_VALUE(SelectStyles, PassThrough);
    SO_NODE_SET_SF_ENUM_TYPE(selectionStyle, SelectStyles);
    smallCullCandidate = vp != nullptr;
}

SoFCSelectionRoot::~SoFCSelectionRoot()
{
    if (replayPrototype) {
        replayForget(this);
    }
    freeReplayLink();
}

void SoFCSelectionRoot::initClass()
{
    SO_NODE_INIT_CLASS(SoFCSelectionRoot, SoFCSeparator, "FCSelectionRoot");

    so_bbox_storage
        = new SbStorage(sizeof(SoFCBBoxRenderInfo), so_bbox_construct_data, so_bbox_destruct_data);

    // cc_coin_atexit((coin_atexit_f*) so_bbox_cleanup);
}

void SoFCSelectionRoot::finish()
{
    so_bbox_cleanup();
    atexit_cleanup();
}

void SoFCSelectionRoot::setViewProvider(ViewProvider* vp)
{
    viewProvider = vp;
    smallCullCandidate = vp != nullptr;
}

SoNode* SoFCSelectionRoot::getCurrentRoot(bool front, SoNode* def)
{
    if (!SelStack.empty()) {
        return front ? SelStack.front() : SelStack.back();
    }
    return def;
}

SoFCSelectionContextBasePtr SoFCSelectionRoot::getNodeContext(
    Stack& stack,
    SoNode* node,
    SoFCSelectionContextBasePtr def
)
{
    if (stack.empty()) {
        return def;
    }

    auto front = dynamic_cast<SoFCSelectionRoot*>(stack.front());
    if (!front) {
        return SoFCSelectionContextBasePtr();
    }

    stack.front() = node;

    auto it = front->contextMap.find(stack);
    stack.front() = front;
    if (it != front->contextMap.end()) {
        return it->second;
    }
    return {};
}

SoFCSelectionContextBasePtr SoFCSelectionRoot::getNodeContext2(
    Stack& stack,
    SoNode* node,
    SoFCSelectionContextBase::MergeFunc* merge
)
{
    SoFCSelectionContextBasePtr ret;
    if (stack.empty()) {
        return ret;
    }

    auto* back = dynamic_cast<SoFCSelectionRoot*>(stack.back());
    if (!back || back->contextMap2.empty()) {
        return ret;
    }

    int status = 0;
    auto& map = back->contextMap2;
    stack.back() = node;
    for (stack.offset = 0; stack.offset < stack.size(); ++stack.offset) {
        auto it = map.find(stack);
        SoFCSelectionContextBasePtr ctx;
        if (it != map.end()) {
            ctx = it->second;
        }
        status
            = merge(status, ret, ctx, stack.offset == stack.size() - 1 ? nullptr : stack[stack.offset]);
        if (status < 0) {
            break;
        }
    }
    stack.offset = 0;
    stack.back() = back;
    return ret;
}

std::pair<bool, SoFCSelectionContextBasePtr*> SoFCSelectionRoot::findActionContext(
    SoAction* action,
    SoNode* _node,
    bool create,
    bool erase
)
{
    std::pair<bool, SoFCSelectionContextBasePtr*> res(false, 0);

    if (action->isOfType(SoSelectionElementAction::getClassTypeId())) {
        res.first = static_cast<SoSelectionElementAction*>(action)->isSecondary();
    }

    auto it = ActionStacks.find(action);
    if (it == ActionStacks.end() || it->second.empty()) {
        return res;
    }

    auto& stack = it->second;

    if (res.first) {
        auto back = dynamic_cast<SoFCSelectionRoot*>(stack.back());
        if (back) {
            stack.back() = _node;
            if (create) {
                res.second = &back->contextMap2[stack];
            }
            else {
                auto it = back->contextMap2.find(stack);
                if (it != back->contextMap2.end()) {
                    res.second = &it->second;
                    if (erase) {
                        back->contextMap2.erase(it);
                    }
                }
            }
            stack.back() = back;
        }
    }
    else {
        auto front = dynamic_cast<SoFCSelectionRoot*>(stack.front());
        if (front) {
            stack.front() = _node;
            if (create) {
                res.second = &front->contextMap[stack];
            }
            else {
                auto it = front->contextMap.find(stack);
                if (it != front->contextMap.end()) {
                    res.second = &it->second;
                    if (erase) {
                        front->contextMap.erase(it);
                    }
                }
            }
            stack.front() = front;
        }
    }
    return res;
}

void SoFCSelectionRoot::setupSelectionLineRendering(
    SoState* state,
    SoNode* node,
    const uint32_t* color,
    bool changeWidth
)
{
    if (changeWidth) {
        float width = SoLineWidthElement::get(state);
        if (width < 1.0) {
            width = 1.0;
        }
        if (Gui::ViewParams::instance()->getSelectionLineThicken() > 1.0) {
            float w = width * Gui::ViewParams::instance()->getSelectionLineThicken();
            if (Gui::ViewParams::instance()->getSelectionLineMaxWidth() > 1.0) {
                w = std::min<float>(
                    w,
                    std::max<float>(width, Gui::ViewParams::instance()->getSelectionLineMaxWidth())
                );
            }
            width = w;
        }
        SoLineWidthElement::set(state, width);
    }

    // SoShadowStyleElement::set(state, SoShadowStyleElement::NO_SHADOWING);

    SoLightModelElement::set(state, SoLightModelElement::BASE_COLOR);
    SoOverrideElement::setLightModelOverride(state, node, TRUE);
    SoMaterialBindingElement::set(state, SoMaterialBindingElement::OVERALL);
    SoOverrideElement::setMaterialBindingOverride(state, node, TRUE);

    SoLazyElement::setPacked(state, node, 1, color, false);
}

bool SoFCSelectionRoot::renderBBox(
    SoGLRenderAction* action,
    SoNode* node,
    const SbColor& color,
    const SbMatrix* mat
)
{
    auto data = static_cast<SoFCBBoxRenderInfo*>(so_bbox_storage->get());
    if (!data->bboxaction) {
        // The viewport region will be replaced every time the action is
        // used, so we can just feed it a dummy here.
        data->bboxaction = new SoGetBoundingBoxAction(SbViewportRegion());
    }

    auto state = action->getState();

    data->bboxaction->setViewportRegion(action->getViewportRegion());
    SoSwitchElement::set(data->bboxaction->getState(), SoSwitchElement::get(action->getState()));

    bool project = !mat && ViewParams::instance()->getRenderProjectedBBox();
    if (project || !node->isOfType(SoGroup::getClassTypeId())) {
        data->bboxaction->apply(node);
    }
    else {
        SoTempPath resetPath(2);
        resetPath.ref();
        auto group = static_cast<SoGroup*>(node);
        for (int i = 0, count = group->getNumChildren(); i < count; ++i) {
            auto child = group->getChild(i);
            if (child->isOfType(SoTransform::getClassTypeId())) {
                resetPath.append(group);
                resetPath.append(child);
                data->bboxaction->setResetPath(&resetPath, false);
                break;
            }
        }
        data->bboxaction->apply(node);
        data->bboxaction->setResetPath(0);
        resetPath.unrefNoDelete();
    }

    SbXfBox3f xbbox = data->bboxaction->getXfBoundingBox();
    if (xbbox.isEmpty()) {
        return false;
    }

    if (project) {
        xbbox.transform(SoModelMatrixElement::get(state));
    }
    renderBBox(action, node, xbbox.project(), color, mat);
    return true;
}

bool SoFCSelectionRoot::renderBBox(
    SoGLRenderAction* action,
    SoNode* node,
    const SbBox3f& bbox,
    SbColor color,
    const SbMatrix* mat
)
{
    auto data = (SoFCBBoxRenderInfo*)so_bbox_storage->get();
    if (data->cube == NULL) {
        data->cube = new SoCube;
        data->cube->ref();
    }

    SoState* state = action->getState();
    state->push();

    if (mat) {
        SoModelMatrixElement::mult(state, node, *mat);
    }
    else if (ViewParams::instance()->getRenderProjectedBBox()) {
        // reset model matrix, since we will transform and project the bounding box
        // by ourself, so that it is always rendered to be aligned with the global
        // axes regardless of the current model matrix.
        SoModelMatrixElement::makeIdentity(state, node);
    }
    else if (node->isOfType(SoGroup::getClassTypeId())) {
        // if not, then search for the transform node and setup the model matrix
        auto group = static_cast<SoGroup*>(node);
        for (int i = 0, count = group->getNumChildren(); i < count; ++i) {
            auto child = group->getChild(i);
            if (child->isOfType(SoTransform::getClassTypeId())) {
                SbMatrix matrix;
                auto transform = static_cast<SoTransform*>(child);
                matrix.setTransform(
                    transform->translation.getValue(),
                    transform->rotation.getValue(),
                    transform->scaleFactor.getValue(),
                    transform->scaleOrientation.getValue(),
                    transform->center.getValue()
                );
                SoModelMatrixElement::mult(state, node, matrix);
                break;
            }
        }
    }

    uint32_t packed = color.getPackedValue(0.0);
    setupSelectionLineRendering(state, node, &packed, false);

    SoDrawStyleElement::set(state, SoDrawStyleElement::LINES);
    SoLineWidthElement::set(state, ViewParams::instance()->getSelectionBBoxLineWidth());

    float x, y, z;
    bbox.getSize(x, y, z);
    data->cube->width = x;
    data->cube->height = y;
    data->cube->depth = z;

    SoModelMatrixElement::translateBy(state, node, bbox.getCenter());

    SoMaterialBundle mb(action);
    mb.sendFirst();

    FCDepthFunc guard;
    GLboolean clamped = true;

    clamped = glIsEnabled(GL_DEPTH_CLAMP);
    if (!clamped) {
        glEnable(GL_DEPTH_CLAMP);
    }

    if (!action->isRenderingDelayedPaths()) {
        guard.set(GL_LEQUAL);
    }

    data->cube->GLRender(action);

    if (!clamped) {
        glDisable(GL_DEPTH_CLAMP);
    }

    state->pop();
    return true;
}

static std::time_t _CyclicLastReported;

// ---------------------------------------------------------------------------------
// G05 slice 5a: small-component culling.
//
// Level-of-detail practice (compare Coin's SoSeparator frustum culling and SoLevelOfDetail):
// a component whose bounding box projects to fewer than N screen pixels is not drawn. The test
// is done in the render path only, so picking, preselection, bounding box and fit actions are
// untouched.

namespace
{

}  // namespace

// Scan one node below a cull candidate. Returns true when view dependent content is owned by
// the candidate (outside every nested candidate). A nested candidate is not entered here: its own
// cached scan says whether it holds view dependent content, which only makes the outer root
// "nested only" (set in nested). A SoSwitch is followed by its own whichChild field, so hidden
// content does not count; INHERIT and ALL scan every child, which keeps the result independent of
// the traversal state.
bool SoFCSelectionRoot::scanNode(SoNode* node, std::unordered_set<SoNode*>& seen, bool& nested)
{
    if (!seen.insert(node).second) {
        return false;
    }
    if (node->isOfType(SoAutoZoomTranslation::getClassTypeId())
        || node->isOfType(So3DAnnotation::getClassTypeId())
        || node->isOfType(Inventor::SoFCScreenSpaceGroup::getClassTypeId())
        || node->isOfType(SoSkipBoundingGroup::getClassTypeId())
        || node->isOfType(SoBaseKit::getClassTypeId())) {
        return true;
    }
    if (node->isOfType(SoFCSelectionRoot::getClassTypeId())) {
        auto* root = static_cast<SoFCSelectionRoot*>(node);
        if (root != this && root->isSmallCullCandidate()) {
            if (root->scanViewDependence() != ViewDependence::None) {
                nested = true;
            }
            return false;
        }
    }
    if (node->isOfType(SoGroup::getClassTypeId())) {
        SoChildList* children = node->getChildren();
        const int n = children ? children->getLength() : 0;
        int first = 0;
        int last = n - 1;
        if (node->isOfType(SoSwitch::getClassTypeId())) {
            const int which = static_cast<SoSwitch*>(node)->whichChild.getValue();
            if (which == SO_SWITCH_NONE) {
                return false;
            }
            if (which >= 0) {
                if (which >= n) {
                    return false;
                }
                first = last = which;
            }
        }
        for (int i = first; i <= last; ++i) {
            if (scanNode((*children)[i], seen, nested)) {
                return true;
            }
        }
    }
    return false;
}

// The scan result is cached on the node id: a change anywhere below (child, placement, shape,
// whichChild of a switch) notifies the root and gives it a new id.
SoFCSelectionRoot::ViewDependence SoFCSelectionRoot::scanViewDependence()
{
    CullInfo& info = cullInfo;
    if (info.scanValid && info.scanId == getNodeId()) {
        return info.scan;
    }
    if (info.scanning) {
        return ViewDependence::None;  // cyclic scene graph
    }
    info.scanning = true;
    std::unordered_set<SoNode*> seen;
    bool nested = false;
    ViewDependence result = ViewDependence::None;
    // start from the children: the root itself is no view dependent type
    SoChildList* children = getChildren();
    for (int i = 0, n = children ? children->getLength() : 0; i < n; ++i) {
        if (scanNode((*children)[i], seen, nested)) {
            result = ViewDependence::Owned;
            break;
        }
    }
    if (result == ViewDependence::None && nested) {
        result = ViewDependence::NestedOnly;
    }
    info.scanning = false;
    info.scan = result;
    info.scanId = getNodeId();
    info.scanValid = true;
    return result;
}

// Number of enclosing roots that are exempt from the small-component cull because their subtree
// holds view dependent content: a link with ShowPlacement on is drawn as a whole, including the
// roots of the objects it links to.
static int smallCullExemptDepth = 0;

namespace
{
struct SmallCullExemptScope
{
    bool active;
    explicit SmallCullExemptScope(bool on)
        : active(on)
    {
        if (active) {
            ++smallCullExemptDepth;
        }
    }
    ~SmallCullExemptScope()
    {
        if (active) {
            --smallCullExemptDepth;
        }
    }
    SmallCullExemptScope(const SmallCullExemptScope&) = delete;
    SmallCullExemptScope& operator=(const SmallCullExemptScope&) = delete;
};
}  // namespace

struct SoFCSelectionRoot::SmallCullFrame
{
    bool active = false;  // true while the viewer root traversal that filled it is running
    bool init = false;
    float v[16];
    float p[16];
    SbMatrix vp;
    bool affine = false;
    SbVec2s size;
};

SoFCSelectionRoot::SmallCullFrame SoFCSelectionRoot::smallCullFrame;

void SoFCSelectionRoot::refreshSmallCullFrame(SoState* state)
{
    SmallCullFrame& cache = smallCullFrame;
    const SbMatrix& view = SoViewingMatrixElement::get(state);
    const SbMatrix& proj = SoProjectionMatrixElement::get(state);
    if (!cache.init || std::memcmp(view[0], cache.v, sizeof(cache.v)) != 0
        || std::memcmp(proj[0], cache.p, sizeof(cache.p)) != 0) {
        cache.init = true;
        std::memcpy(cache.v, view[0], sizeof(cache.v));
        std::memcpy(cache.p, proj[0], sizeof(cache.p));
        cache.vp = view;
        cache.vp.multRight(proj);
        cache.affine = cache.vp[0][3] == 0.0f && cache.vp[1][3] == 0.0f && cache.vp[2][3] == 0.0f
            && cache.vp[3][3] > 1e-6f;
    }
    cache.size = SoViewportRegionElement::get(state).getViewportSizePixels();
}

SoFCSelectionRoot::SmallCullFrameScope::SmallCullFrameScope(SoState* state)
    : active(ViewParams::smallComponentCullPixels() > 0 && !smallCullFrame.active)
{
    if (active) {
        refreshSmallCullFrame(state);
        smallCullFrame.active = true;
    }
}

SoFCSelectionRoot::SmallCullFrameScope::~SmallCullFrameScope()
{
    if (active) {
        smallCullFrame.active = false;
    }
}

bool SoFCSelectionRoot::hasLiveSelection() const
{
    // Selection, preselection and sub-element highlight contexts are all stored in the first
    // root of the path, so asking the front root covers every component below it. Contexts
    // stay in the map after they are cleared, so look at their content.
    for (const auto& it : contextMap) {
        const auto* ctx = it.second.get();
        if (!ctx) {
            continue;
        }
        if (const auto* sel = dynamic_cast<const SelContext*>(ctx)) {
            if (sel->selAll || sel->hlAll) {
                return true;
            }
        }
        else if (const auto* elem = dynamic_cast<const SoFCSelectionContext*>(ctx)) {
            if (elem->isSelected() || elem->isHighlighted()) {
                return true;
            }
        }
    }
    return false;
}

bool SoFCSelectionRoot::smallCullTest(SoGLRenderAction* action, long pixels, bool& exemptBelow)
{
    SoState* state = action->getState();
    exemptBelow = false;

    // inside a view dependent component that is drawn whole
    if (smallCullExemptDepth > 0) {
        return false;
    }
    CullInfo& info = cullInfo;
    // Any change below this node (placement, shape, switch, new child) notifies it and gives
    // it a new node id, so the box below always follows a placement change.
    if (!info.valid || info.nodeId != getNodeId()) {
        info.valid = true;
        info.nodeId = getNodeId();
        info.noCull = false;
        info.viewDependent = false;
        // A view provider with ShowPlacement on builds a So3DAnnotation holding a
        // SoFCPlacementIndicatorKit under its root, so it is caught here as well.
        const ViewDependence dependence = scanViewDependence();
        if (dependence != ViewDependence::None) {
            // Owned content: never culled and everything below drawn whole. Nested only: not
            // culled as a whole, but each nested candidate is tested on its own.
            info.noCull = true;
            info.viewDependent = dependence == ViewDependence::Owned;
        }
        else {
            auto data = static_cast<SoFCBBoxRenderInfo*>(so_bbox_storage->get());
            if (!data->bboxaction) {
                data->bboxaction = new SoGetBoundingBoxAction(SbViewportRegion());
            }
            data->bboxaction->setViewportRegion(action->getViewportRegion());
            SoSwitchElement::set(data->bboxaction->getState(), SoSwitchElement::get(state));
            // Camera space (the viewing matrix of this action is the identity) switches off the
            // bounding box caches of every separator below: a normal action would replace the
            // caches that Coin's own render culling reads, and those caches are valid only for
            // the state they were built in.
            data->bboxaction->setInCameraSpace(true);
            data->bboxaction->apply(this);
            data->bboxaction->setInCameraSpace(false);
            SbXfBox3f xbbox = data->bboxaction->getXfBoundingBox();
            if (xbbox.isEmpty()) {
                info.noCull = true;
            }
            else {
                info.box = xbbox.project();
                SbVec3f size = info.box.getSize();
                // a lone point or marker has no size to compare, never cull it
                info.noCull = !(size.length() > 0.0f);
            }
        }
    }
    if (info.noCull) {
        exemptBelow = info.viewDependent;
        return false;
    }

    // View times projection and viewport size: taken once per frame by the viewer root
    // (SoFCUnifiedSelection::GLRenderBelowPath), looked up here only for a render that did not
    // start there.
    SmallCullFrame& cache = smallCullFrame;
    if (!cache.active) {
        refreshSmallCullFrame(state);
    }
    const SbMatrix& model = SoModelMatrixElement::get(state);
    const SbVec2s vp = cache.size;

    const SbVec3f lo = info.box.getMin();
    const SbVec3f hi = info.box.getMax();
    float extentX;
    float extentY;
    if (cache.affine && model[0][3] == 0.0f && model[1][3] == 0.0f && model[2][3] == 0.0f) {
        // Affine (orthographic) projection: the screen extent of a box is the sum of its
        // half sizes times the absolute entries of the first two columns of model * view *
        // projection (the translation does not matter), no corner loop needed.
        const SbMatrix& m = cache.vp;
        const float w = m[3][3];
        const float hx = 0.5f * (hi[0] - lo[0]);
        const float hy = 0.5f * (hi[1] - lo[1]);
        const float hz = 0.5f * (hi[2] - lo[2]);
        float ex = 0.0f;
        float ey = 0.0f;
        const float h[3] = {hx, hy, hz};
        for (int i = 0; i < 3; ++i) {
            const float cx = model[i][0] * m[0][0] + model[i][1] * m[1][0] + model[i][2] * m[2][0];
            const float cy = model[i][0] * m[0][1] + model[i][1] * m[1][1] + model[i][2] * m[2][1];
            ex += std::abs(h[i] * cx);
            ey += std::abs(h[i] * cy);
        }
        extentX = ex * (vp[0] / w);
        extentY = ey * (vp[1] / w);
    }
    else {
        SbMatrix mvp = model;
        mvp.multRight(cache.vp);
        float minX = std::numeric_limits<float>::max();
        float minY = minX;
        float maxX = -minX;
        float maxY = -minX;
        for (int i = 0; i < 8; ++i) {
            const float p[3] = {
                (i & 1) ? hi[0] : lo[0],
                (i & 2) ? hi[1] : lo[1],
                (i & 4) ? hi[2] : lo[2],
            };
            // row vector times matrix, as Coin does
            const float w = p[0] * mvp[0][3] + p[1] * mvp[1][3] + p[2] * mvp[2][3] + mvp[3][3];
            if (!(w > 1e-6f)) {
                return false;  // at or behind the eye plane: the projection is meaningless
            }
            const float x
                = (p[0] * mvp[0][0] + p[1] * mvp[1][0] + p[2] * mvp[2][0] + mvp[3][0]) / w;
            const float y
                = (p[0] * mvp[0][1] + p[1] * mvp[1][1] + p[2] * mvp[2][1] + mvp[3][1]) / w;
            minX = std::min(minX, x);
            maxX = std::max(maxX, x);
            minY = std::min(minY, y);
            maxY = std::max(maxY, y);
        }
        extentX = (maxX - minX) * 0.5f * vp[0];
        extentY = (maxY - minY) * 0.5f * vp[1];
    }
    if (!(std::max(extentX, extentY) < static_cast<float>(pixels))) {
        return false;
    }

    // The component is small. The exemptions are checked only now, so a root that is large or
    // off screen pays for none of them.
    // A render cache above us would bake the decision into a display list.
    if (SoCacheElement::anyOpen(state)) {
        return false;
    }
    // Under a whole-object selection or highlight colour.
    if (!SelColorStack.empty() || !HlColorStack.empty()) {
        return false;
    }
    const SoFCSelectionRoot* front
        = SelStack.empty() ? this : static_cast<const SoFCSelectionRoot*>(SelStack.front());
    if (front->hasLiveSelection()) {
        return false;
    }
    if ((front->viewProvider && front->viewProvider->isEditing())
        || (viewProvider && viewProvider->isEditing())) {
        return false;
    }

    return true;
}

// ---------------------------------------------------------------------------------
// G05 slice 5b: shared-draw replay (preference View/SharedDrawReplay, default off).
//
// A link snapshot (the shared prototype root of a linked object) is traversed once per link
// instance and every traversal issues the same GL commands under a different model matrix. With
// the preference on, the commands of one traversal are compiled into an OpenGL display list (the
// generic technique of OpenGL 2.1, section 5.4, and of Coin's own SoSeparator render caching) and
// the list is called for every later instance: the matrix of the link is already current when the
// prototype root is reached, so the list only holds what the prototype draws.
//
// One recording belongs to one prototype root, one GL cache context and one variant of the
// state the links above it set (shape hints, draw style, polygon offset and the like). It is
// compiled again when the node id of the prototype root changes (anything below it changed) or
// when the environment the commands depend on changes (the preference, a colour override
// anywhere, the lighting model, the transparency type, the render cache mode, the small cull). A
// context that is destroyed takes its recordings with it. Everything that draws a link
// differently from its siblings (selection, highlight, colour override, hidden sub-elements,
// editing, view dependent content, transparency, VBOs, an open render cache above) is drawn by
// the stock traversal, so the output is the same pixels as with the preference off.
namespace
{
struct ReplayRec
{
    uint32_t ctx = 0;
    uint64_t sig = 0;    // state set by the links above the prototype root
    uint64_t env = 0;    // viewer wide environment the recording was made in
    SbUniqueId stamp = 0;  // node id of the prototype root
    GLuint list = 0;
    bool unsafe = false;  // recording failed or is not repeatable: always the stock traversal
};

std::unordered_map<const SoFCSelectionRoot*, std::vector<ReplayRec>> replayRecs;
std::vector<std::pair<uint32_t, GLuint>> replayPendingDelete;
int replayRecordDepth = 0;
int replayNestedCandidates = 0;
bool replayContextCallback = false;
uint32_t replayLastCtx = 0;
unsigned replayLastGen = ~0u;
bool replayLastValid = false;

enum ReplayCounter
{
    RcReplayed,
    RcRecorded,
    RcUnsafe,
    RcUnsafeNested,
    RcFbDepth,
    RcFbShared,
    RcFbCache,
    RcFbVbo,
    RcFbColor,
    RcFbSelection,
    RcFbEditing,
    RcFbViewDependent,
    RcFbContent,
    RcFbNoLists,
    RcContextsDestroyed,
    RcRerecordEnv,
    RcRerecordStamp,
    RcNewRecord,
    RcReplayedLink,
    RcFbLayout,
    RcCount
};
const char* const replayCounterNames[RcCount] = {
    "replayed",
    "recorded",
    "unsafe",
    "unsafe_nested",
    "fb_exempt_depth",
    "fb_not_shared",
    "fb_cache_open",
    "fb_vbo",
    "fb_color_override",
    "fb_selection",
    "fb_editing",
    "fb_view_dependent",
    "fb_content",
    "fb_no_lists",
    "contexts_destroyed",
    "rerecord_env",
    "rerecord_stamp",
    "new_record",
    "replayed_link",
    "fb_link_layout",
};
long replayCounters[RcCount] = {};

inline uint64_t replayMix(uint64_t h, uint64_t v)
{
    return (h ^ v) * 1099511628211ULL;
}

inline uint64_t replayBits(float f)
{
    uint32_t u;
    std::memcpy(&u, &f, sizeof(u));
    return u;
}

void replayDeleteCtx(uint32_t ctx)
{
    for (auto it = replayRecs.begin(); it != replayRecs.end();) {
        auto& v = it->second;
        for (auto r = v.begin(); r != v.end();) {
            if (r->ctx == ctx) {
                if (r->list) {
                    glDeleteLists(r->list, 1);
                }
                r = v.erase(r);
            }
            else {
                ++r;
            }
        }
        it = v.empty() ? replayRecs.erase(it) : std::next(it);
    }
    for (auto it = replayPendingDelete.begin(); it != replayPendingDelete.end();) {
        if (it->first == ctx) {
            glDeleteLists(it->second, 1);
            it = replayPendingDelete.erase(it);
        }
        else {
            ++it;
        }
    }
    replayLastValid = false;
}

void replayContextDestroyed(uint32_t ctx, void*)
{
    // Quarter makes the context current while it calls this
    replayDeleteCtx(ctx);
    ++replayCounters[RcContextsDestroyed];
}

void replayForget(const SoFCSelectionRoot* root)
{
    auto it = replayRecs.find(root);
    if (it == replayRecs.end()) {
        return;
    }
    // no GL context is current in a node destructor: the lists go at the next replay in their context
    for (auto& r : it->second) {
        if (r.list) {
            replayPendingDelete.emplace_back(r.ctx, r.list);
        }
    }
    replayRecs.erase(it);
}

}  // namespace

// What a plain link looks like to the link level replay (see tryReplay): the link root holds, in
// this order, optional pick styles, one placement, a switch that shows the link's own root and
// optionally an empty hidden separator; the link's own root holds the shape hints and the shared
// prototype root and nothing else.
struct SoFCSelectionRoot::ReplayLinkInfo
{
    SbUniqueId id = 0;
    bool ok = false;
    SoNode* node = nullptr;  // what the recording renders: the link's switch or the shared root
    int nodeIndex = 0;
    SoFCSelectionRoot* linkRoot = nullptr;
    SoShapeHints* hints = nullptr;
    SoFCSelectionRoot* proto = nullptr;
    SbMatrix matrix;
};

namespace
{
struct ReplayRecordScope
{
    ReplayRecordScope()
    {
        ++replayRecordDepth;
        replayNestedCandidates = 0;
    }
    ~ReplayRecordScope()
    {
        --replayRecordDepth;
    }
    ReplayRecordScope(const ReplayRecordScope&) = delete;
    ReplayRecordScope& operator=(const ReplayRecordScope&) = delete;
};
}  // namespace

std::atomic<unsigned> SoFCSelectionRoot::overrideEpoch {0};

std::vector<std::pair<std::string, long>> SoFCSelectionRoot::replayStats()
{
    std::vector<std::pair<std::string, long>> out;
    for (int i = 0; i < RcCount; ++i) {
        out.emplace_back(replayCounterNames[i], replayCounters[i]);
    }
    return out;
}

// Any context of the first root of the path that could change how a node below is drawn: whole
// object or element selection, preselection, and the hidden or coloured sub-elements kept in the
// secondary map. They are keyed by the path of the link, so a recording made under one link
// must never be replayed under another while any of them exists.
bool SoFCSelectionRoot::hasReplayBlockingContext() const
{
    for (const ContextMap* map : {&contextMap, &contextMap2}) {
        for (const auto& it : *map) {
            const auto* ctx = it.second.get();
            if (!ctx) {
                continue;
            }
            if (const auto* sel = dynamic_cast<const SelContext*>(ctx)) {
                if (sel->selAll || sel->hlAll || sel->hideAll) {
                    return true;
                }
            }
            else if (const auto* elem = dynamic_cast<const SoFCSelectionContext*>(ctx)) {
                if (elem->isSelected() || elem->isHighlighted()) {
                    return true;
                }
                if (const auto* ex = dynamic_cast<const SoFCSelectionContextEx*>(elem)) {
                    if (!ex->colors.empty()) {
                        return true;
                    }
                }
            }
            else {
                return true;
            }
        }
    }
    return false;
}

// Content that a recording cannot repeat: it is drawn by the stock traversal. Transparent
// materials are drawn in a delayed pass by the render action, textures, lights, clip planes and
// callbacks change state outside the commands of the shapes, text and markers depend on the view,
// and a switch that inherits its child depends on the state above.
bool SoFCSelectionRoot::scanReplayNode(SoNode* node, std::unordered_set<SoNode*>& seen)
{
    if (!seen.insert(node).second) {
        return true;
    }
    if (node->isOfType(SoLight::getClassTypeId()) || node->isOfType(SoCamera::getClassTypeId())
        || node->isOfType(SoClipPlane::getClassTypeId())
        || node->isOfType(SoCallback::getClassTypeId())
        || node->isOfType(SoTexture2::getClassTypeId())
        || node->isOfType(SoTexture3::getClassTypeId())
        || node->isOfType(SoTransparencyType::getClassTypeId())
        || node->isOfType(SoText2::getClassTypeId()) || node->isOfType(SoText3::getClassTypeId())
        || node->isOfType(SoAsciiText::getClassTypeId())
        || node->isOfType(SoImage::getClassTypeId())
        || node->isOfType(SoMarkerSet::getClassTypeId())
        || node->isOfType(SoAnnotation::getClassTypeId())) {
        return false;
    }
    if (node->isOfType(SoFCSelectionRoot::getClassTypeId())) {
        // secondary contexts (an override material of one link, hidden sub-elements) are kept
        // in the roots below the prototype, keyed by the path of the link they belong to
        if (static_cast<SoFCSelectionRoot*>(node)->hasReplayBlockingContext()) {
            return false;
        }
    }
    if (node->isOfType(SoMaterial::getClassTypeId())) {
        auto* mat = static_cast<SoMaterial*>(node);
        for (int i = 0, n = mat->transparency.getNum(); i < n; ++i) {
            if (mat->transparency[i] > 0.0f) {
                return false;
            }
        }
        return true;
    }
    if (node->isOfType(SoGroup::getClassTypeId())) {
        SoChildList* children = node->getChildren();
        const int n = children ? children->getLength() : 0;
        int first = 0;
        int last = n - 1;
        if (node->isOfType(SoSwitch::getClassTypeId())) {
            const int which = static_cast<SoSwitch*>(node)->whichChild.getValue();
            if (which == SO_SWITCH_NONE) {
                return true;
            }
            if (which == SO_SWITCH_INHERIT) {
                return false;
            }
            if (which >= 0) {
                if (which >= n) {
                    return true;
                }
                first = last = which;
            }
        }
        for (int i = first; i <= last; ++i) {
            if (!scanReplayNode((*children)[i], seen)) {
                return false;
            }
        }
    }
    return true;
}

bool SoFCSelectionRoot::replayContentOk()
{
    if (replayScanId == getNodeId()) {
        return replayScanOk;
    }
    std::unordered_set<SoNode*> seen;
    bool ok = !hasReplayBlockingContext();
    SoChildList* children = getChildren();
    for (int i = 0, n = children ? children->getLength() : 0; i < n && ok; ++i) {
        ok = scanReplayNode((*children)[i], seen);
    }
    replayScanOk = ok;
    replayScanId = getNodeId();
    return ok;
}

bool SoFCSelectionRoot::tryReplay(SoGLRenderAction* action, bool link)
{
    auto fall = [](ReplayCounter c) {
        ++replayCounters[c];
        return false;
    };
    if (replayRecordDepth > 0 || smallCullExemptDepth > 0) {
        // inside a recording (a list cannot hold a list) or inside view dependent content
        return fall(RcFbDepth);
    }
    ReplayLinkInfo* li = nullptr;
    SoFCSelectionRoot* proto = this;
    if (link) {
        li = replayLink;
        if (!li || li->id != getNodeId()) {
            if (!li) {
                li = replayLink = new ReplayLinkInfo;
            }
            li->id = getNodeId();
            li->ok = scanReplayLink(*li);
        }
        if (!li->ok) {
            return fall(RcFbLayout);
        }
        proto = li->proto;
    }
    auto callList = [](GLuint list, ReplayLinkInfo* l) {
        if (l) {
            glPushMatrix();
            glMultMatrixf(l->matrix[0]);
            glCallList(list);
            glPopMatrix();
        }
        else {
            glCallList(list);
        }
    };
    if (proto->getRefCount() < 7) {
        // fewer than three instances: a recording would not pay for itself
        return fall(RcFbShared);
    }
    SoState* st = action->getState();
    if (SoCacheElement::anyOpen(st)) {
        return fall(RcFbCache);
    }
    if (ViewParams::useVBO()) {
        return fall(RcFbVbo);
    }
    const SoFCSelectionRoot* front
        = SelStack.empty() ? this : static_cast<const SoFCSelectionRoot*>(SelStack.front());
    if (front->hasReplayBlockingContext() || !SelColorStack.empty() || !HlColorStack.empty()) {
        return fall(RcFbSelection);
    }
    if (ShapeColorNode) {
        return fall(RcFbColor);
    }
    if (link) {
        // the nodes the link level replay does not walk: their own contexts and overrides
        if (overrideColor || (li->linkRoot && li->linkRoot->overrideColor)) {
            return fall(RcFbColor);
        }
        if (hasReplayBlockingContext()) {
            return fall(RcFbSelection);
        }
    }
    if ((front->viewProvider && front->viewProvider->isEditing())
        || (viewProvider && viewProvider->isEditing())) {
        return fall(RcFbEditing);
    }
    if (scanViewDependence() != ViewDependence::None) {
        return fall(RcFbViewDependent);
    }
    if (!replayContentOk()) {
        return fall(RcFbContent);
    }

    if (li) {
        // the link root's own frustum test, which the stock walk does before its children: a link
        // outside the view draws nothing (not even the slivers of wide lines a clipped list would give)
        st->push();
        const bool outside = cullTest(st);
        st->pop();
        if (outside) {
            return true;
        }
    }

    const uint32_t ctx = SoGLCacheContextElement::get(st);
    const unsigned generation = ViewParams::sharedDrawReplayGeneration();
    if (!replayLastValid || replayLastCtx != ctx || replayLastGen != generation) {
        // first call in this context or the preference changed since the last one
        if (!replayContextCallback) {
            SoContextHandler::addContextDestructionCallback(replayContextDestroyed, nullptr);
            replayContextCallback = true;
        }
        if (replayLastValid && replayLastCtx == ctx && replayLastGen != generation) {
            replayDeleteCtx(ctx);
        }
        for (auto it = replayPendingDelete.begin(); it != replayPendingDelete.end();) {
            if (it->first == ctx) {
                glDeleteLists(it->second, 1);
                it = replayPendingDelete.erase(it);
            }
            else {
                ++it;
            }
        }
        replayLastCtx = ctx;
        replayLastGen = generation;
        replayLastValid = true;
    }

    // What the links above set and the recording reads: one recording per variant.
    uint64_t sig = link ? (li->hints ? 7809847782465536322ULL : 4611686018427387904ULL) : 1469598103934665603ULL;
    if (link && li->hints) {
        const SoShapeHints* h = li->hints;
        sig = replayMix(sig, h->vertexOrdering.getValue());
        sig = replayMix(sig, h->shapeType.getValue());
        sig = replayMix(sig, h->faceType.getValue());
        sig = replayMix(sig, replayBits(h->creaseAngle.getValue()));
        sig = replayMix(sig, h->isOverride());
        sig = replayMix(sig, h->vertexOrdering.isIgnored());
        sig = replayMix(sig, h->shapeType.isIgnored());
        sig = replayMix(sig, h->faceType.isIgnored());
        sig = replayMix(sig, h->creaseAngle.isIgnored());
    }
    {
        SoShapeHintsElement::VertexOrdering vo;
        SoShapeHintsElement::ShapeType shapeType;
        SoShapeHintsElement::FaceType faceType;
        SoShapeHintsElement::get(st, vo, shapeType, faceType);
        sig = replayMix(sig, vo);
        sig = replayMix(sig, shapeType);
        sig = replayMix(sig, faceType);
        float factor;
        float units;
        SoPolygonOffsetElement::Style styles;
        SbBool on;
        SoPolygonOffsetElement::get(st, factor, units, styles, on);
        sig = replayMix(sig, replayBits(factor));
        sig = replayMix(sig, replayBits(units));
        sig = replayMix(sig, styles);
        sig = replayMix(sig, on);
        sig = replayMix(sig, SoDrawStyleElement::get(st));
        sig = replayMix(sig, replayBits(SoLineWidthElement::get(st)));
        sig = replayMix(sig, replayBits(SoPointSizeElement::get(st)));
        sig = replayMix(sig, static_cast<uint32_t>(SoLinePatternElement::get(st)));
        sig = replayMix(sig, SoMaterialBindingElement::get(st));
        sig = replayMix(sig, SoOverrideElement::getFlags(st));
    }
    // What the viewer sets for every link alike: a change drops the recordings.
    uint64_t env = 1469598103934665603ULL;
    env = replayMix(env, generation);
    env = replayMix(env, overrideEpoch.load(std::memory_order_relaxed));
    env = replayMix(env, ViewParams::smallComponentCullPixels() > 0);
    env = replayMix(env, action->getTransparencyType());
    env = replayMix(env, SoLightModelElement::get(st));
    env = replayMix(env, SoFCSeparator::getCacheMode());

    std::vector<ReplayRec>& recs = replayRecs[proto];
    ReplayRec* rec = nullptr;
    for (auto& r : recs) {
        if (r.ctx == ctx && r.sig == sig && r.env == env) {
            rec = &r;
            break;
        }
    }
    const SbUniqueId stamp = proto->getNodeId();
    if (rec && rec->stamp == stamp) {
        if (rec->unsafe) {
            return false;
        }
        callList(rec->list, li);
        SoGLLazyElement::getInstance(st)->reset(st, SoLazyElement::ALL_MASK);
        ++replayCounters[RcReplayed];
        if (li) {
            ++replayCounters[RcReplayedLink];
        }
        return true;
    }

    // Record. The commands of one stock traversal go into a list that is not executed here, so a
    // recording that turns out not to be repeatable costs nothing but the traversal.
    if (!rec) {
        // one recording per variant of the environment (the viewer and an offscreen render
        // differ in it); at most eight per prototype, the oldest one is dropped
        if (recs.size() >= 8) {
            for (auto& r : recs) {
                if (r.list && r.ctx == ctx) {
                    glDeleteLists(r.list, 1);
                }
                else if (r.list) {
                    replayPendingDelete.emplace_back(r.ctx, r.list);
                }
            }
            recs.clear();
        }
        recs.emplace_back();
        rec = &recs.back();
        rec->ctx = ctx;
        rec->sig = sig;
        rec->env = env;
        ++replayCounters[RcNewRecord];
    }
    else {
        ++replayCounters[RcRerecordStamp];
    }
    rec->stamp = stamp;
    rec->unsafe = false;
    if (!rec->list) {
        rec->list = glGenLists(1);
        if (!rec->list) {
            rec->unsafe = true;
            return fall(RcFbNoLists);
        }
    }
    bool repeatable = false;
    st->push();
    {
        // An open cache keeps every node below from compiling a list of its own (a list cannot
        // be compiled inside a list), switches Coin's culling off, and is invalidated by any node
        // that cannot be repeated.
        SoCache* guard = new SoCache(st);
        guard->ref();
        SoCacheElement::set(st, guard);
        SoGLLazyElement::getInstance(st)->reset(st, SoLazyElement::ALL_MASK);
        glNewList(rec->list, GL_COMPILE);
        {
            ReplayRecordScope scope;
            SmallCullExemptScope exempt(true);
            if (li) {
                SelStack.push_back(this);
                action->pushCurPath();
                action->popPushCurPath(li->nodeIndex, li->node);
                li->node->GLRenderBelowPath(action);
                action->popCurPath();
                SelStack.pop_back();
            }
            else {
                renderStock(action, false);
            }
        }
        glEndList();
        // Not isValid(): the selection counters of the shapes invalidate every open cache while
        // any link of the shared shape holds a selection or colour context, and the contexts of
        // this link have been ruled out above (they live in the first root of its path).
        repeatable = guard->getInvalidElement(st) == nullptr && !action->hasTerminated();
        guard->unref(st);
    }
    st->pop();
    SoGLLazyElement::getInstance(st)->reset(st, SoLazyElement::ALL_MASK);
    if (ViewParams::smallComponentCullPixels() > 0 && replayNestedCandidates > (li ? 1 : 0)) {
        // the small cull decides per instance for the candidates below; one recording cannot
        repeatable = false;
        ++replayCounters[RcUnsafeNested];
    }
    if (!repeatable) {
        glDeleteLists(rec->list, 1);
        rec->list = 0;
        rec->unsafe = true;
        return fall(RcUnsafe);
    }
    ++replayCounters[RcRecorded];
    callList(rec->list, li);
    SoGLLazyElement::getInstance(st)->reset(st, SoLazyElement::ALL_MASK);
    ++replayCounters[RcReplayed];
        if (li) {
            ++replayCounters[RcReplayedLink];
        }
    return true;
}

void SoFCSelectionRoot::freeReplayLink()
{
    delete replayLink;
    replayLink = nullptr;
}

// The link level layout test (cached on the node id of the link root by the caller).
bool SoFCSelectionRoot::scanReplayLink(ReplayLinkInfo& li)
{
    li.node = nullptr;
    li.linkRoot = nullptr;
    li.hints = nullptr;
    li.proto = nullptr;
    SoTransform* xf = nullptr;
    SoSwitch* sw = nullptr;
    // an element of a link array or of a linked container: the placement and the shared root
    if (getNumChildren() == 2 && getChild(0)->isOfType(SoTransform::getClassTypeId())
        && getChild(1)->isOfType(SoFCSelectionRoot::getClassTypeId())
        && static_cast<SoFCSelectionRoot*>(getChild(1))->replayPrototype) {
        xf = static_cast<SoTransform*>(getChild(0));
        li.proto = static_cast<SoFCSelectionRoot*>(getChild(1));
        li.node = li.proto;
        li.nodeIndex = 1;
        li.matrix.setTransform(
            xf->translation.getValue(),
            xf->rotation.getValue(),
            xf->scaleFactor.getValue(),
            xf->scaleOrientation.getValue(),
            xf->center.getValue()
        );
        return true;
    }
    for (int i = 0, n = getNumChildren(); i < n; ++i) {
        SoNode* c = getChild(i);
        if (c->isOfType(SoPickStyle::getClassTypeId())) {
            continue;
        }
        if (c->isOfType(SoTransform::getClassTypeId()) && !xf && !sw) {
            xf = static_cast<SoTransform*>(c);
        }
        else if (c->isOfType(SoSwitch::getClassTypeId()) && !sw) {
            sw = static_cast<SoSwitch*>(c);
            li.nodeIndex = i;
        }
        else if (sw && c->isOfType(SoSeparator::getClassTypeId()) && c->getChildren()
                 && c->getChildren()->getLength() == 1
                 && (*c->getChildren())[0]->isOfType(SoSwitch::getClassTypeId())
                 && static_cast<SoSwitch*>((*c->getChildren())[0])->whichChild.getValue()
                     == SO_SWITCH_NONE) {
            continue;
        }
        else {
            return false;
        }
    }
    if (!xf || !sw || sw->whichChild.getValue() != 0 || sw->getNumChildren() < 1) {
        return false;
    }
    li.node = sw;
    SoNode* c0 = sw->getChild(0);
    if (!c0->isOfType(SoFCSelectionRoot::getClassTypeId())) {
        return false;
    }
    li.linkRoot = static_cast<SoFCSelectionRoot*>(c0);
    if (li.linkRoot->smallCullCandidate || li.linkRoot->replayPrototype
        || li.linkRoot->getNumChildren() != 2
        || !li.linkRoot->getChild(0)->isOfType(SoShapeHints::getClassTypeId())
        || !li.linkRoot->getChild(1)->isOfType(SoFCSelectionRoot::getClassTypeId())) {
        return false;
    }
    li.hints = static_cast<SoShapeHints*>(li.linkRoot->getChild(0));
    li.proto = static_cast<SoFCSelectionRoot*>(li.linkRoot->getChild(1));
    if (!li.proto->replayPrototype) {
        return false;
    }
    li.matrix.setTransform(
        xf->translation.getValue(),
        xf->rotation.getValue(),
        xf->scaleFactor.getValue(),
        xf->scaleOrientation.getValue(),
        xf->center.getValue()
    );
    return true;
}

// The stock traversal of this root: selection stack, the context aware children render.
void SoFCSelectionRoot::renderStock(SoGLRenderAction* action, bool inPath)
{
    if (ViewParams::instance()->getCoinCycleCheck() && !SelStack.nodeSet.insert(this).second) {
        std::time_t t = std::time(nullptr);
        if (_CyclicLastReported < t) {
            _CyclicLastReported = t + 5;
            FC_ERR("Cyclic scene graph: " << getName());
        }
        return;
    }
    SelStack.push_back(this);
    if (_renderPrivate(action, inPath)) {
        if (inPath) {
            SoSeparator::GLRenderInPath(action);
        }
        else {
            SoSeparator::GLRenderBelowPath(action);
        }
    }
    SelStack.pop_back();
    SelStack.nodeSet.erase(this);
}

void SoFCSelectionRoot::renderPrivate(SoGLRenderAction* action, bool inPath)
{
    bool exemptBelow = false;
    if (!inPath && smallCullCandidate) {
        if (replayRecordDepth > 0) {
            ++replayNestedCandidates;
        }
        const long pixels = ViewParams::smallComponentCullPixels();
        if (pixels > 0 && smallCullTest(action, pixels, exemptBelow)) {
            return;
        }
    }
    SmallCullExemptScope exemptScope(exemptBelow);
    if (!inPath && (replayPrototype || smallCullCandidate) && ViewParams::sharedDrawReplay()) {
        // a plain link is replayed as a whole (its prototype root is not reached), any other
        // instance of a prototype root is replayed below its own walk
        // a snapshot of a link object (a child of a linked container) is a link root itself:
        // when it is not shared, the link level replay applies to it
        if ((replayPrototype && tryReplay(action, false)) || tryReplay(action, true)) {
            return;
        }
    }
    renderStock(action, inPath);
}

bool SoFCSelectionRoot::_renderPrivate(SoGLRenderAction* action, bool inPath)
{
    auto ctx2 = std::static_pointer_cast<SelContext>(
        getNodeContext2(SelStack, this, SelContext::merge)
    );
    if (ctx2 && ctx2->hideAll) {
        return false;
    }

    auto state = action->getState();
    SelContextPtr ctx = getRenderContext<SelContext>(this);
    int style = selectionStyle.getValue();
    if ((style == SoFCSelectionRoot::Box || SoFCUnifiedSelection::getShowSelectionBoundingBox())
        && ctx && !ctx->hideAll && (ctx->selAll || ctx->hlAll)) {
        if (style == SoFCSelectionRoot::PassThrough) {
            style = SoFCSelectionRoot::Box;
        }
        else {
            const SbColor& color = (ctx->hlAll && !ctx->selAll) ? ctx->hlColor : ctx->selColor;
            if (SoFCUnifiedSelection::getShowSelectionBoundingBox()) {
                SoCacheElement::invalidate(state);
                if (ViewParams::instance()->getUseTightBoundingBox() && viewProvider) {
                    Base::Matrix4D mat;
                    bool project = ViewParams::instance()->getRenderProjectedBBox();
                    if (project) {
                        mat = ViewProvider::convert(SoModelMatrixElement::get(state));
                    }
                    auto fcbox = viewProvider->getBoundingBox(nullptr, &mat, project);
                    SbBox3f bbox(fcbox.MinX, fcbox.MinY, fcbox.MinZ, fcbox.MaxX, fcbox.MaxY, fcbox.MaxZ);
                    renderBBox(action, this, bbox, color);
                }
                else {
                    renderBBox(action, this, color);
                }
            }
            else {
                renderBBox(action, this, color);
            }
            return true;
        }
    }

    // Here, we are not setting (pre)selection color override here.
    // Instead, we are checking and setting up for any secondary context
    // color override.
    //
    // When the current selection style is full highlight, we should ignore any
    // secondary override. If the style is bounding box, however, we should
    // honour the secondary color override.

    bool colorPushed = false;
    if (!ShapeColorNode && overrideColor && !SoOverrideElement::getDiffuseColorOverride(state)
        && (style == SoFCSelectionRoot::Box || !ctx || (!ctx->selAll && !ctx->hideAll))) {
        ShapeColorNode = this;
        colorPushed = true;
        state->push();
        auto& packer = ShapeColorNode->shapeColorPacker;
        auto& trans = ShapeColorNode->transOverride;
        auto& color = ShapeColorNode->colorOverride;
        if (!SoOverrideElement::getTransparencyOverride(state)) {
            SoLazyElement::setTransparency(state, ShapeColorNode, 1, &trans, &packer);
            SoOverrideElement::setTransparencyOverride(state, ShapeColorNode, true);
        }
        SoLazyElement::setDiffuse(state, ShapeColorNode, 1, &color, &packer);
        SoOverrideElement::setDiffuseColorOverride(state, ShapeColorNode, true);
        SoMaterialBindingElement::set(state, ShapeColorNode, SoMaterialBindingElement::OVERALL);
        SoOverrideElement::setMaterialBindingOverride(state, ShapeColorNode, true);

        SoTextureEnabledElement::set(state, ShapeColorNode, false);
    }

    if (!ctx) {
        if (inPath) {
            SoSeparator::GLRenderInPath(action);
        }
        else {
            SoSeparator::GLRenderBelowPath(action);
        }
    }
    else {
        bool selPushed;
        bool hlPushed;
        if ((selPushed = ctx->selAll)) {
            SelColorStack.push_back(ctx->selColor);

            if (style != SoFCSelectionRoot::Box) {
                state->push();
                auto& color = SelColorStack.back();
                SoLazyElement::setEmissive(state, &color);
                SoOverrideElement::setEmissiveColorOverride(state, this, true);
                if (SoLazyElement::getLightModel(state) == SoLazyElement::BASE_COLOR) {
                    auto& packer = shapeColorPacker;
                    SoLazyElement::setDiffuse(state, this, 1, &color, &packer);
                    SoOverrideElement::setDiffuseColorOverride(state, this, true);
                    SoMaterialBindingElement::set(state, this, SoMaterialBindingElement::OVERALL);
                    SoOverrideElement::setMaterialBindingOverride(state, this, true);
                }
            }
        }

        if ((hlPushed = ctx->hlAll)) {
            HlColorStack.push_back(ctx->hlColor);
        }

        if (inPath) {
            SoSeparator::GLRenderInPath(action);
        }
        else {
            SoSeparator::GLRenderBelowPath(action);
        }

        if (selPushed) {
            SelColorStack.pop_back();

            if (style != SoFCSelectionRoot::Box) {
                state->pop();
            }
        }
        if (hlPushed) {
            HlColorStack.pop_back();
        }
    }

    if (colorPushed) {
        ShapeColorNode = nullptr;
        state->pop();
    }

    return false;
}

void SoFCSelectionRoot::GLRenderBelowPath(SoGLRenderAction* action)
{
    renderPrivate(action, false);
}

void SoFCSelectionRoot::GLRenderInPath(SoGLRenderAction* action)
{
    if (action->getCurPathCode() == SoAction::BELOW_PATH) {
        return GLRenderBelowPath(action);
    }
    renderPrivate(action, true);
}

bool SoFCSelectionRoot::checkColorOverride(SoState* state)
{
    if (ShapeColorNode) {
        if (!SoOverrideElement::getDiffuseColorOverride(state)) {
            state->push();
            auto& packer = ShapeColorNode->shapeColorPacker;
            auto& trans = ShapeColorNode->transOverride;
            auto& color = ShapeColorNode->colorOverride;
            if (!SoOverrideElement::getTransparencyOverride(state)) {
                SoLazyElement::setTransparency(state, ShapeColorNode, 1, &trans, &packer);
                SoOverrideElement::setTransparencyOverride(state, ShapeColorNode, true);
            }
            SoLazyElement::setDiffuse(state, ShapeColorNode, 1, &color, &packer);
            SoOverrideElement::setDiffuseColorOverride(state, ShapeColorNode, true);
            SoMaterialBindingElement::set(state, ShapeColorNode, SoMaterialBindingElement::OVERALL);
            SoOverrideElement::setMaterialBindingOverride(state, ShapeColorNode, true);

            SoTextureEnabledElement::set(state, ShapeColorNode, false);
            return true;
        }
    }
    return false;
}

void SoFCSelectionRoot::checkSelection(bool& sel, SbColor& selColor, bool& hl, SbColor& hlColor)
{
    sel = false;
    hl = false;
    if ((sel = !SelColorStack.empty())) {
        selColor = SelColorStack.back();
    }
    if ((hl = !HlColorStack.empty())) {
        hlColor = HlColorStack.back();
    }
}

void SoFCSelectionRoot::resetContext()
{
    contextMap.clear();
}

void SoFCSelectionRoot::moveActionStack(SoAction* from, SoAction* to, bool erase)
{
    auto it = ActionStacks.find(from);
    if (it == ActionStacks.end()) {
        return;
    }
    auto& stack = ActionStacks[to];
    assert(stack.empty());
    stack.swap(it->second);
    if (erase) {
        ActionStacks.erase(it);
    }
}

#define BEGIN_ACTION \
    auto& stack = ActionStacks[action]; \
    if (ViewParams::instance()->getCoinCycleCheck() && !stack.nodeSet.insert(this).second) { \
        std::time_t t = std::time(0); \
        if (_CyclicLastReported < t) { \
            _CyclicLastReported = t + 5; \
            FC_ERR("Cyclic scene graph: " << getName()); \
        } \
        return; \
    } \
    stack.push_back(this); \
    auto size = stack.size();

#define END_ACTION \
    if (stack.size() != size || stack.back() != this) \
        FC_ERR("action stack fault"); \
    else { \
        stack.nodeSet.erase(this); \
        stack.pop_back(); \
        if (stack.empty()) \
            ActionStacks.erase(action); \
    }

void SoFCSelectionRoot::pick(SoPickAction* action)
{
    BEGIN_ACTION;
    if (doActionPrivate(stack, action)) {
        inherited::pick(action);
    }
    END_ACTION;
}

void SoFCSelectionRoot::rayPick(SoRayPickAction* action)
{
    BEGIN_ACTION;
    if (doActionPrivate(stack, action)) {
        inherited::rayPick(action);
    }
    END_ACTION;
}

void SoFCSelectionRoot::handleEvent(SoHandleEventAction* action)
{
    BEGIN_ACTION;
    inherited::handleEvent(action);
    END_ACTION;
}

void SoFCSelectionRoot::search(SoSearchAction* action)
{
    BEGIN_ACTION;
    inherited::search(action);
    END_ACTION;
}

void SoFCSelectionRoot::getPrimitiveCount(SoGetPrimitiveCountAction* action)
{
    BEGIN_ACTION;
    inherited::getPrimitiveCount(action);
    END_ACTION;
}

void SoFCSelectionRoot::getBoundingBox(SoGetBoundingBoxAction* action)
{
    BEGIN_ACTION;
    if (doActionPrivate(stack, action)) {
        inherited::getBoundingBox(action);
    }
    END_ACTION;
}

void SoFCSelectionRoot::getMatrix(SoGetMatrixAction* action)
{
    BEGIN_ACTION;
    if (doActionPrivate(stack, action)) {
        inherited::getMatrix(action);
    }
    END_ACTION;
}

void SoFCSelectionRoot::callback(SoCallbackAction* action)
{
    BEGIN_ACTION;
    inherited::callback(action);
    END_ACTION;
}

void SoFCSelectionRoot::doAction(SoAction* action)
{
    BEGIN_ACTION
    if (doActionPrivate(stack, action)) {
        inherited::doAction(action);
    }
    END_ACTION
}

bool SoFCSelectionRoot::doActionPrivate(Stack& stack, SoAction* action)
{
    // Selection action short-circuit optimization. In case of whole object
    // selection/preselection, we shall store a SelContext keyed by ourself.
    // And the action traversal can be short-curcuited once the first targeted
    // SoFCSelectionRoot is found here. New function checkSelection() is exposed
    // to check for whole object selection. This greatly improve performance on
    // large group.

    SelContextPtr ctx2;
    bool ctx2Searched = false;
    bool isTail = false;
    if (action->getCurPathCode() == SoAction::IN_PATH) {
        auto path = action->getPathAppliedTo();
        if (path) {
            isTail = path->getTail() == this
                || (path->getLength() > 1 && path->getNodeFromTail(1) == this
                    && path->getTail()->isOfType(SoSwitch::getClassTypeId()));
        }

        if (!action->isOfType(SoSelectionElementAction::getClassTypeId())) {
            ctx2Searched = true;
            ctx2 = std::static_pointer_cast<SelContext>(
                getNodeContext2(stack, this, SelContext::merge)
            );
            if (ctx2 && ctx2->hideAll) {
                return false;
            }
        }
        if (!isTail) {
            return true;
        }
    }
    else if (
        action->getWhatAppliedTo() != SoAction::NODE && action->getCurPathCode() != SoAction::BELOW_PATH
    ) {
        return true;
    }

    if (action->isOfType(SoSelectionElementAction::getClassTypeId())) {
        auto selAction = static_cast<SoSelectionElementAction*>(action);
        if (selAction->isSecondary()) {
            if (selAction->getType() == SoSelectionElementAction::Show
                || (selAction->getType() == SoSelectionElementAction::Color
                    && selAction->getColors().empty()
                    && action->getWhatAppliedTo() == SoAction::NODE)) {
                auto ctx = getActionContext(action, this, SelContextPtr(), false);
                if (ctx && ctx->hideAll) {
                    ctx->hideAll = false;
                    if (!ctx->hlAll && !ctx->selAll) {
                        removeActionContext(action, this);
                    }
                    touch();
                }
                // applied to a node means clear all visibility setting, so
                // return true to propagate the action
                return selAction->getType() == SoSelectionElementAction::Color
                    || action->getWhatAppliedTo() == SoAction::NODE;
            }
            else if (selAction->getType() == SoSelectionElementAction::Hide) {
                if (action->getCurPathCode() == SoAction::BELOW_PATH || isTail) {
                    auto ctx = getActionContext(action, this, SelContextPtr());
                    if (ctx && !ctx->hideAll) {
                        ctx->hideAll = true;
                        touch();
                    }
                    return false;
                }
            }
            return true;
        }

        if (selAction->getType() == SoSelectionElementAction::None) {
            if (action->getWhatAppliedTo() == SoAction::NODE) {
                // Here the 'select none' action is applied to a node, and we
                // are the first SoFCSelectionRoot encountered (which means all
                // children stores selection context here, both whole object
                // and element selection), then we can simply perform the
                // action by clearing the selection context here, and save the
                // time for traversing a potentially large amount of children
                // nodes.
                resetContext();
                touch();
                return false;
            }

            auto ctx = getActionContext(action, this, SelContextPtr(), false);
            if (ctx && ctx->selAll) {
                ctx->selAll = false;
                touch();
                return false;
            }
        }
        else if (selAction->getType() == SoSelectionElementAction::All) {
            auto ctx = getActionContext(action, this, SelContextPtr());
            assert(ctx);
            ctx->selAll = true;
            ctx->selColor = selAction->getColor();
            touch();
            return false;
        }
        return true;
    }

    if (action->isOfType(SoHighlightElementAction::getClassTypeId())) {
        auto highlightAction = static_cast<SoHighlightElementAction*>(action);
        if (highlightAction->isHighlighted()) {
            if (highlightAction->getElement()) {
                auto ctx = getActionContext(action, this, SelContextPtr(), false);
                if (ctx && ctx->hlAll) {
                    ctx->hlAll = false;
                    touch();
                }
            }
            else {
                auto ctx = getActionContext(action, this, SelContextPtr());
                assert(ctx);
                ctx->hlAll = true;
                ctx->hlColor = highlightAction->getColor();
                touch();
                return false;
            }
        }
        else {
            auto ctx = getActionContext(action, this, SelContextPtr(), false);
            if (ctx && ctx->hlAll) {
                ctx->hlAll = false;
                touch();
                return false;
            }
        }
        return true;
    }

    if (!ctx2Searched) {
        ctx2 = std::static_pointer_cast<SelContext>(getNodeContext2(stack, this, SelContext::merge));
        if (ctx2 && ctx2->hideAll) {
            return false;
        }
    }
    return true;
}

int SoFCSelectionRoot::SelContext::merge(
    int status,
    SoFCSelectionContextBasePtr& output,
    SoFCSelectionContextBasePtr input,
    SoNode*
)
{
    auto ctx = std::dynamic_pointer_cast<SelContext>(input);
    if (ctx && ctx->hideAll) {
        output = ctx;
        return -1;
    }
    return status;
}

/////////////////////////////////////////////////////////////////////////////

FCDepthFunc::FCDepthFunc(int32_t f)
    : func(0)
    , changed(false)
    , dtest(false)
{
    set(f);
}

FCDepthFunc::FCDepthFunc()
    : func(0)
    , changed(false)
    , dtest(false)
{}

FCDepthFunc::~FCDepthFunc()
{
    restore();
}

void FCDepthFunc::restore()
{
    if (func && changed) {
        changed = false;
        glDepthFunc(func);
    }
    if (dtest) {
        dtest = false;
        glDisable(GL_DEPTH_TEST);
    }
}

void FCDepthFunc::set(int32_t f)
{
    int32_t oldFunc;
    glGetIntegerv(GL_DEPTH_FUNC, &oldFunc);
    if (!func) {
        func = oldFunc;
    }
    if (oldFunc != f) {
        changed = true;
        glDepthFunc(f);
    }
    if (!dtest && !glIsEnabled(GL_DEPTH_TEST)) {
        dtest = true;
        glEnable(GL_DEPTH_TEST);
    }
}

/////////////////////////////////////////////////////////////////////////////

SO_NODE_SOURCE(SoFCPathAnnotation)

SoFCPathAnnotation::SoFCPathAnnotation(ViewProvider* vp, const char* sub, View3DInventorViewer* viewer)
    : viewProvider(vp)
    , subname(sub ? sub : "")
    , viewer(viewer)
{
    SO_NODE_CONSTRUCTOR(SoFCPathAnnotation);
    path = nullptr;
    tmpPath = nullptr;
    det = nullptr;
}

SoFCPathAnnotation::~SoFCPathAnnotation()
{
    if (path) {
        path->unref();
    }
    if (tmpPath) {
        tmpPath->unref();
    }
    delete det;
}

void SoFCPathAnnotation::finish()
{
    atexit_cleanup();
}

void SoFCPathAnnotation::initClass()
{
    SO_NODE_INIT_CLASS(SoFCPathAnnotation, SoSeparator, "Separator");
}

void SoFCPathAnnotation::GLRender(SoGLRenderAction* action)
{
    switch (action->getCurPathCode()) {
        case SoAction::NO_PATH:
        case SoAction::BELOW_PATH:
            this->GLRenderBelowPath(action);
            break;
        case SoAction::OFF_PATH:
            break;
        case SoAction::IN_PATH:
            this->GLRenderInPath(action);
            break;
    }
}

void SoFCPathAnnotation::GLRenderBelowPath(SoGLRenderAction* action)
{
    if (!path || !path->getLength() || !tmpPath || !tmpPath->getLength()) {
        return;
    }

    if (path->getLength() != tmpPath->getLength()) {
        // The auditing SoPath may be truncated due to harmless things such as
        // flipping a SoSwitch sibling node. So we keep an unauditing SoTempPath
        // around to try to restore the path.
        for (int i = path->getLength() - 1; i < tmpPath->getLength() - 1; ++i) {
            auto children = path->getNode(i)->getChildren();
            if (children) {
                int idx = children->find(tmpPath->getNode(i + 1));
                if (idx >= 0) {
                    path->append(idx);
                    continue;
                }
            }
            tmpPath->unref();
            tmpPath = nullptr;
            return;
        }
    }

    SoState* state = action->getState();
    SoGLCacheContextElement::shouldAutoCache(state, SoGLCacheContextElement::DONT_AUTO_CACHE);

    if (action->isRenderingDelayedPaths()) {
        SbBool zbenabled = glIsEnabled(GL_DEPTH_TEST);
        if (zbenabled) {
            glDisable(GL_DEPTH_TEST);
        }

        if (det) {
            inherited::GLRenderInPath(action);
        }
        else {
            bool bbox = SoFCUnifiedSelection::getShowSelectionBoundingBox();
            if (!bbox) {
                for (int i = 0, count = path->getLength(); i < count; ++i) {
                    if (!path->getNode(i)->isOfType(SoFCSelectionRoot::getClassTypeId())) {
                        continue;
                    }
                    auto node = dynamic_cast<SoFCSelectionRoot*>(path->getNode(i));
                    if (node && node->selectionStyle.getValue() == SoFCSelectionRoot::Box) {
                        bbox = true;
                        break;
                    }
                }
            }
            if (!bbox) {
                inherited::GLRenderInPath(action);
            }
            else {
                bool sel = false;
                bool hl = false;
                float trans = 0.0F;
                SbColor selColor, hlColor;
                SoFCSelectionRoot::checkSelection(sel, selColor, hl, hlColor);
                if (!sel && !hl) {
                    selColor.setPackedValue(ViewParams::instance()->getSelectionColor(), trans);
                }

                // SoFCSwitch not ported from RealThunder's linkstage.
                // push a null entry to skip SoFCSwitch manipulation in
                // case ViewProvider::getBoundingBox() needs to use SoGetBoundingBoxAction()
                // SoFCSwitch::pushSwitchPath(nullptr);

                if (!viewProvider || det) {
                    SoFCSelectionRoot::renderBBox(action, this, hl ? hlColor : selColor);
                }
                else {
                    auto state = action->getState();

                    if (ViewParams::instance()->getRenderProjectedBBox()) {
                        if (!ViewParams::instance()->getUseTightBoundingBox()) {
                            SoFCSelectionRoot::renderBBox(action, this, hl ? hlColor : selColor);
                        }
                        else {
                            Base::Matrix4D mat = ViewProvider::convert(
                                SoModelMatrixElement::get(state)
                            );
                            auto fcbox
                                = viewProvider->getBoundingBox(subname.c_str(), &mat, true, viewer);
                            SbBox3f bbox(
                                fcbox.MinX,
                                fcbox.MinY,
                                fcbox.MinZ,
                                fcbox.MaxX,
                                fcbox.MaxY,
                                fcbox.MaxZ
                            );
                            SoFCSelectionRoot::renderBBox(action, this, bbox, hl ? hlColor : selColor);
                        }
                    }
                    else {
                        auto vpd = Base::freecad_cast<ViewProviderDocumentObject*>(viewProvider);
                        if (vpd && vpd->getObject() && vpd->getObject()->getNameInDocument()) {
                            Base::Matrix4D mat;
                            auto vp = Application::Instance->getViewProvider(
                                vpd->getObject()->getSubObject(subname.c_str(), 0, &mat)
                            );
                            if (vp) {
                                SbMatrix matrix = ViewProvider::convert(mat);
                                if (!ViewParams::instance()->getUseTightBoundingBox()) {
                                    SoFCSelectionRoot::renderBBox(
                                        action,
                                        vp->getRoot(),
                                        hl ? hlColor : selColor,
                                        &matrix
                                    );
                                }
                                else {
                                    auto fcbox = vp->getBoundingBox(nullptr, nullptr, false, viewer);
                                    SbBox3f bbox(
                                        fcbox.MinX,
                                        fcbox.MinY,
                                        fcbox.MinZ,
                                        fcbox.MaxX,
                                        fcbox.MaxY,
                                        fcbox.MaxZ
                                    );
                                    SoFCSelectionRoot::renderBBox(
                                        action,
                                        this,
                                        bbox,
                                        hl ? hlColor : selColor,
                                        &matrix
                                    );
                                }
                            }
                        }
                    }
                }
            }
        }

        if (zbenabled) {
            glEnable(GL_DEPTH_TEST);
        }
    }
    else {
        SoCacheElement::invalidate(action->getState());
        auto curPath = action->getCurPath();
        auto newPath = new SoPath(curPath->getLength() + path->getLength());
        newPath->append(curPath);
        newPath->append(path);
        action->addDelayedPath(newPath);
    }
}

void SoFCPathAnnotation::GLRenderInPath(SoGLRenderAction* action)
{
    GLRenderBelowPath(action);
}

void SoFCPathAnnotation::setDetail(SoDetail* d)
{
    if (d != det) {
        delete det;
        det = d;
    }
}

void SoFCPathAnnotation::setPath(SoPath* newPath)
{
    if (path) {
        path->unref();
        coinRemoveAllChildren(this);
        path = nullptr;
        if (tmpPath) {
            tmpPath->unref();
            tmpPath = nullptr;
        }
    }
    if (!newPath || !newPath->getLength()) {
        return;
    }

    tmpPath = new SoTempPath(newPath->getLength());
    tmpPath->ref();
    for (int i = 0; i < newPath->getLength(); ++i) {
        tmpPath->append(newPath->getNode(i));
    }
    path = newPath->copy();
    path->ref();
    addChild(path->getNode(0));
}

void SoFCPathAnnotation::getBoundingBox(SoGetBoundingBoxAction* action)
{
    if (path) {
        SoGetBoundingBoxAction bboxAction(action->getViewportRegion());
        SoFCSelectionRoot::moveActionStack(action, &bboxAction, false);
        bboxAction.apply(path);
        SoFCSelectionRoot::moveActionStack(&bboxAction, action, true);
        auto bbox = bboxAction.getBoundingBox();
        if (!bbox.isEmpty()) {
            action->extendBy(bbox);
        }
    }
}
