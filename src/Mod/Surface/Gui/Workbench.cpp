// SPDX-License-Identifier: LGPL-2.1-or-later
// SPDX-FileCopyrightText: 2014 Nathan Miller
// SPDX-FileCopyrightText: 2014 Balázs Bámer
// SPDX-FileNotice: Part of the FreeCAD project.

/******************************************************************************
 *                                                                            *
 *   FreeCAD is free software: you can redistribute it and/or modify          *
 *   it under the terms of the GNU Lesser General Public License as           *
 *   published by the Free Software Foundation, either version 2.1            *
 *   of the License, or (at your option) any later version.                   *
 *                                                                            *
 *   FreeCAD is distributed in the hope that it will be useful,               *
 *   but WITHOUT ANY WARRANTY; without even the implied warranty              *
 *   of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.                  *
 *   See the GNU Lesser General Public License for more details.              *
 *                                                                            *
 *   You should have received a copy of the GNU Lesser General Public         *
 *   License along with FreeCAD. If not, see https://www.gnu.org/licenses     *
 *                                                                            *
 ******************************************************************************/


#include <Gui/MenuManager.h>
#include <Gui/ToolBarManager.h>

#include "Workbench.h"


using namespace SurfaceGui;

/// @namespace SurfaceGui @class Workbench
TYPESYSTEM_SOURCE(SurfaceGui::Workbench, Gui::StdWorkbench)

Workbench::Workbench() = default;

Workbench::~Workbench() = default;

Gui::MenuItem* Workbench::setupMenuBar() const
{
    Gui::MenuItem* root = StdWorkbench::setupMenuBar();
    Gui::MenuItem* item = root->findItem("&Windows");

    Gui::MenuItem* surface = new Gui::MenuItem;
    root->insertItem(item, surface);
    surface->setCommand("S&urface");
    *surface << "Surface_Filling"
             << "Surface_GeomFillSurface"
             << "Surface_Sections"
             << "Surface_ExtendFace"
             << "Surface_CurveOnMesh"
             << "Surface_BlendCurve"
             << "Surface_Gordon"
             << "Surface_TwoRailSweep"
             << "Surface_BlendSurface"
             << "Surface_EditPoles"
             << "Surface_MatchSurface";

    Gui::MenuItem* analysis = new Gui::MenuItem;
    analysis->setCommand("&Analysis");
    *analysis << "Surface_CurvatureAnalysis"
              << "Surface_DraftAnalysis"
              << "Surface_ZebraAnalysis"
              << "Surface_IsophoteAnalysis"
              << "Surface_CurvatureComb"
              << "Surface_ClearAnalysis";
    *surface << analysis;

    Gui::MenuItem* mould = new Gui::MenuItem;
    mould->setCommand("Mould");
    *mould << "Surface_MoldAnalysis"
           << "Surface_PartingSurface"
           << "Surface_Shutoffs"
           << "Surface_CoreCavity"
           << "Surface_SideActions"
           << "Surface_MouldBase";
    *surface << mould;
    /*
     *surface << "Surface_Cut";
     */

    return root;
}

Gui::ToolBarItem* Workbench::setupToolBars() const
{
    Gui::ToolBarItem* root = StdWorkbench::setupToolBars();

    Gui::ToolBarItem* surface = new Gui::ToolBarItem(root);
    surface->setCommand("Surface");
    *surface << "Surface_Filling"
             << "Surface_GeomFillSurface"
             << "Surface_Sections"
             << "Surface_ExtendFace"
             << "Surface_CurveOnMesh"
             << "Surface_BlendCurve"
             << "Surface_Gordon"
             << "Surface_TwoRailSweep"
             << "Surface_BlendSurface"
             << "Surface_EditPoles"
             << "Surface_MatchSurface";
    /*
     *surface << "Surface_Cut";
     */

    Gui::ToolBarItem* analysis = new Gui::ToolBarItem(root);
    analysis->setCommand("Surface analysis");
    *analysis << "Surface_CurvatureAnalysis"
              << "Surface_DraftAnalysis"
              << "Surface_ZebraAnalysis"
              << "Surface_IsophoteAnalysis"
              << "Surface_CurvatureComb"
              << "Surface_ClearAnalysis";

    Gui::ToolBarItem* mould = new Gui::ToolBarItem(root);
    mould->setCommand("Mould tools");
    *mould << "Surface_MoldAnalysis"
           << "Surface_PartingSurface"
           << "Surface_Shutoffs"
           << "Surface_CoreCavity"
           << "Surface_SideActions"
           << "Surface_MouldBase";

    return root;
}
