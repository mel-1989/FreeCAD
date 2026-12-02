# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2023 Ondsel
# SPDX-FileNotice: Part of the FreeCAD project.

################################################################################
#                                                                              #
#   FreeCAD is free software: you can redistribute it and/or modify            #
#   it under the terms of the GNU Lesser General Public License as             #
#   published by the Free Software Foundation, either version 2.1              #
#   of the License, or (at your option) any later version.                     #
#                                                                              #
#   FreeCAD is distributed in the hope that it will be useful,                 #
#   but WITHOUT ANY WARRANTY; without even the implied warranty                #
#   of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.                    #
#   See the GNU Lesser General Public License for more details.                #
#                                                                              #
#   You should have received a copy of the GNU Lesser General Public           #
#   License along with FreeCAD. If not, see https://www.gnu.org/licenses       #
#                                                                              #
################################################################################

import TestApp

from AssemblyTests.TestCore import TestCore
from AssemblyTests.TestInterference import TestInterference, TestInterferenceTorus
from AssemblyTests.TestReplaceComponent import TestReplaceComponent
from AssemblyTests.TestAssemblyFeature import TestAssemblyFeature
from AssemblyTests.TestConfigurations import TestConfigurations
from AssemblyTests.TestConfigurationsOldFile import TestConfigurationsOldFile
from AssemblyTests.TestSkeleton import TestSkeleton
from AssemblyTests.TestMotion import TestMotion
from AssemblyTests.TestBom import TestBom
from AssemblyTests.TestSuppressedLinks import TestSuppressedLinks

# Use the modules so that code checkers don't complain (flake8)
True if TestCore else False
True if TestInterference else False
True if TestInterferenceTorus else False
True if TestReplaceComponent else False
True if TestAssemblyFeature else False
True if TestConfigurations else False
True if TestConfigurationsOldFile else False
True if TestSkeleton else False
True if TestMotion else False
True if TestBom else False
True if TestSuppressedLinks else False
