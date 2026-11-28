# SPDX-License-Identifier: LGPL-2.1-or-later
"""G06 slice 4b, acceptance check 5: a file saved by the pre-4b code (group-removal suppression) still restores.

``ConfigSuppressGroupRemoval_pre4b.FCStd`` (made by ``make_fixture.py`` on fork/main 46ac19ad23, before link-flag
suppression existed) is a small assembly saved with configuration ``S`` ACTIVE: link ``LB`` is out of ``asm.Group``
and its ``Defaults`` record is ``kind: "group"``. The code under test must open it and put everything back.
The expected values below are copied from the fixture's ``fixture_facts.json``, so this module needs nothing else.
"""

import json
import os
import unittest

import FreeCAD as App

import AssemblyConfiguration as AC

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ConfigSuppressGroupRemoval_pre4b.FCStd")

LINK = "LB"
INDEX_BEFORE = 5                      # index of LB in asm.Group before activation
GROUP_BEFORE = ['Joints', 'GL', 'Grounded', 'LA', 'JA', 'LB', 'JB', 'LC', 'JC', 'JCd', 'LD', 'JD', 'Bom', 'BOM', 'Configuration', 'Configuration001']
GROUP_ACTIVE = ['Joints', 'GL', 'Grounded', 'LA', 'JA', 'JB', 'LC', 'JC', 'JCd', 'LD', 'JD', 'Bom', 'BOM', 'Configuration', 'Configuration001']
VISIBILITY_BEFORE = True
OTHER_CONFIG, OTHER_LINK = "T", "LD"
JOINT_SUPPRESSED_BEFORE = {'JA': False, 'JB': False, 'JC': False, 'JCd': False, 'JD': False}
JOINT_SUPPRESSED_ACTIVE = {'JA': False, 'JB': True, 'JC': False, 'JCd': False, 'JD': False}
DEFAULTS_COMPONENT = {'container': 'Assembly', 'index': 5, 'kind': 'group', 'name': 'LB', 'visible': True}
# AC.signature(doc) of the assembly before any configuration was activated, as canonical JSON
DEFAULT_SIGNATURE = json.loads(r"""{"Assembly":{"label":"Assembly","props":{"Color":[1.0,1.0,1.0,0.0],"Group":["@Joints","@GL","@Grounded","@LA","@JA","@LB","@JB","@LC","@JC","@JCd","@LD","@JD","@Bom","@BOM"],"Id":"","Label":"Assembly","Label2":"","License":"","LicenseURL":"","Material":null,"Meta":{},"Origin":"@Origin","Placement":"P(0.0, 0.0, 0.0)(0.0, 0.0, 0.0, 1.0)","Type":"","Uid":"a364af1e-aa38-44f8-9d1e-5127f09b0e02","Visibility":true},"type":"Assembly::AssemblyObject"},"BOM":{"label":"BOM","props":{"Label":"BOM","Label2":"","Visibility":true,"cells":"PropertySheet","columnWidths":"PropertyColumnWidths","columnsNames":["Index","Name","Quantity"],"detailParts":true,"detailSubAssemblies":true,"onlyParts":false,"rowHeights":"PropertyRowHeights"},"type":"Assembly::BomObject"},"Bom":{"label":"Bom","props":{"Group":["@BOM"],"Label":"Bom","Label2":"","Visibility":true},"type":"Assembly::BomGroup"},"CubeSrc":{"label":"CubeSrc","props":{"AttacherEngine":"Engine 3D","AttacherType":"Attacher::AttachEngine3D","AttachmentOffset":"P(0.0, 0.0, 0.0)(0.0, 0.0, 0.0, 1.0)","AttachmentSupport":[],"Height":10.0,"Label":"CubeSrc","Label2":"","Length":10.0,"MapMode":"Deactivated","MapPathParameter":0.0,"MapReversed":false,"Placement":"P(0.0, 0.0, 0.0)(0.0, 0.0, 0.0, 1.0)","ShapeMaterial":"Material","Visibility":false,"Width":10.0},"type":"Part::Box"},"GL":{"label":"GL","props":{"ColoredElements":null,"ElementCount":0,"ElementList":[],"Label":"GL","Label2":"","LinkClaimChild":false,"LinkCopyOnChange":"Disabled","LinkCopyOnChangeGroup":null,"LinkCopyOnChangeSource":null,"LinkCopyOnChangeTouched":false,"LinkExecute":"","LinkPlacement":"P(0.0, 0.0, 0.0)(0.0, 0.0, 0.0, 1.0)","LinkTransform":false,"LinkedObject":"@PlateSrc","Placement":"P(0.0, 0.0, 0.0)(0.0, 0.0, 0.0, 1.0)","PlacementList":[],"Scale":1.0,"ScaleList":[],"ScaleVector":"(1.0, 1.0, 1.0)","ShowElement":true,"Suppressed":false,"Visibility":true,"VisibilityList":[]},"type":"App::Link"},"Grounded":{"label":"Grounded","props":{"Label":"Grounded","Label2":"","ObjectToGround":"@GL","Visibility":true},"type":"App::FeaturePython"},"JA":{"label":"JA","props":{"Angle":0.0,"AngleMax":0.0,"AngleMin":0.0,"Detach1":true,"Detach2":true,"Distance":0.0,"Distance2":0.0,"EnableAngleMax":false,"EnableAngleMin":false,"EnableLengthMax":false,"EnableLengthMin":false,"JointType":"Fixed","Label":"JA","Label2":"","LengthMax":0.0,"LengthMin":0.0,"Offset1":"P(0.0, 0.0, 0.0)(0.0, 0.0, 0.0, 1.0)","Offset2":"P(0.0, 0.0, 0.0)(0.0, 0.0, 0.0, 1.0)","Placement1":"P(20.0, 20.0, 10.0)(0.0, 0.0, 0.0, 1.0)","Placement2":"P(5.0, 5.0, 0.0)(0.0, 0.0, 0.0, 1.0)","Reference1":["@GL",["Face1"]],"Reference2":["@LA",["Face1"]],"Suppressed":false,"Visibility":true},"type":"App::FeaturePython"},"JB":{"label":"JB","props":{"Angle":0.0,"AngleMax":0.0,"AngleMin":0.0,"Detach1":true,"Detach2":true,"Distance":0.0,"Distance2":0.0,"EnableAngleMax":false,"EnableAngleMin":false,"EnableLengthMax":false,"EnableLengthMin":false,"JointType":"Fixed","Label":"JB","Label2":"","LengthMax":0.0,"LengthMin":0.0,"Offset1":"P(0.0, 0.0, 0.0)(0.0, 0.0, 0.0, 1.0)","Offset2":"P(0.0, 0.0, 0.0)(0.0, 0.0, 0.0, 1.0)","Placement1":"P(50.0, 20.0, 10.0)(0.0, 0.0, 0.0, 1.0)","Placement2":"P(5.0, 5.0, 0.0)(0.0, 0.0, 0.0, 1.0)","Reference1":["@GL",["Face1"]],"Reference2":["@LB",["Face1"]],"Suppressed":false,"Visibility":true},"type":"App::FeaturePython"},"JC":{"label":"JC","props":{"Angle":0.0,"AngleMax":0.0,"AngleMin":0.0,"Detach1":true,"Detach2":true,"Distance":0.0,"Distance2":0.0,"EnableAngleMax":false,"EnableAngleMin":false,"EnableLengthMax":false,"EnableLengthMin":false,"JointType":"Slider","Label":"JC","Label2":"","LengthMax":0.0,"LengthMin":0.0,"Offset1":"P(0.0, 0.0, 0.0)(0.0, 0.0, 0.0, 1.0)","Offset2":"P(0.0, 0.0, 0.0)(0.0, 0.0, 0.0, 1.0)","Placement1":"P(0.0, 80.0, 15.0)(0.0, 0.707106781, 0.0, 0.707106781)","Placement2":"P(0.0, 5.0, 5.0)(0.0, 0.707106781, 0.0, 0.707106781)","Reference1":["@GL",["Face1"]],"Reference2":["@LC",["Face1"]],"Suppressed":false,"Visibility":true},"type":"App::FeaturePython"},"JCd":{"label":"JCd","props":{"Angle":0.0,"AngleMax":0.0,"AngleMin":0.0,"Detach1":true,"Detach2":true,"Distance":70.0,"Distance2":0.0,"EnableAngleMax":false,"EnableAngleMin":false,"EnableLengthMax":false,"EnableLengthMin":false,"JointType":"Distance","Label":"JCd","Label2":"","LengthMax":0.0,"LengthMin":0.0,"Offset1":"P(0.0, 0.0, 0.0)(0.0, 0.0, 0.0, 1.0)","Offset2":"P(0.0, 0.0, 0.0)(0.0, 0.0, 0.0, 1.0)","Placement1":"P(0.0, 80.0, 15.0)(0.0, 0.707106781, 0.0, 0.707106781)","Placement2":"P(0.0, 5.0, 5.0)(0.0, 0.707106781, 0.0, 0.707106781)","Reference1":["@GL",["Face1"]],"Reference2":["@LC",["Face1"]],"Suppressed":false,"Visibility":true},"type":"App::FeaturePython"},"JD":{"label":"JD","props":{"Angle":0.0,"AngleMax":0.0,"AngleMin":0.0,"Detach1":true,"Detach2":true,"Distance":0.0,"Distance2":0.0,"EnableAngleMax":false,"EnableAngleMin":false,"EnableLengthMax":false,"EnableLengthMin":false,"JointType":"Fixed","Label":"JD","Label2":"","LengthMax":0.0,"LengthMin":0.0,"Offset1":"P(0.0, 0.0, 0.0)(0.0, 0.0, 0.0, 1.0)","Offset2":"P(0.0, 0.0, 0.0)(0.0, 0.0, 0.0, 1.0)","Placement1":"P(5.0, 5.0, 10.0)(0.0, 0.0, 0.0, 1.0)","Placement2":"P(3.0, 3.0, 0.0)(0.0, 0.0, 0.0, 1.0)","Reference1":["@LA",["Face1"]],"Reference2":["@LD",["Face1"]],"Suppressed":false,"Visibility":true},"type":"App::FeaturePython"},"Joints":{"label":"Joints","props":{"Group":["@Grounded","@JA","@JB","@JC","@JCd","@JD"],"Label":"Joints","Label2":"","Visibility":true},"type":"Assembly::JointGroup"},"LA":{"label":"LA","props":{"ColoredElements":null,"ElementCount":0,"ElementList":[],"Label":"LA","Label2":"","LinkClaimChild":false,"LinkCopyOnChange":"Disabled","LinkCopyOnChangeGroup":null,"LinkCopyOnChangeSource":null,"LinkCopyOnChangeTouched":false,"LinkExecute":"","LinkPlacement":"P(15.0, 15.0, 10.0)(0.0, 0.0, 0.0, 1.0)","LinkTransform":false,"LinkedObject":"@CubeSrc","Placement":"P(15.0, 15.0, 10.0)(0.0, 0.0, 0.0, 1.0)","PlacementList":[],"Scale":1.0,"ScaleList":[],"ScaleVector":"(1.0, 1.0, 1.0)","ShowElement":true,"Suppressed":false,"Visibility":true,"VisibilityList":[]},"type":"App::Link"},"LB":{"label":"LB","props":{"ColoredElements":null,"ElementCount":0,"ElementList":[],"Label":"LB","Label2":"","LinkClaimChild":false,"LinkCopyOnChange":"Disabled","LinkCopyOnChangeGroup":null,"LinkCopyOnChangeSource":null,"LinkCopyOnChangeTouched":false,"LinkExecute":"","LinkPlacement":"P(45.0, 15.0, 10.0)(0.0, 0.0, 0.0, 1.0)","LinkTransform":false,"LinkedObject":"@CubeSrc","Placement":"P(45.0, 15.0, 10.0)(0.0, 0.0, 0.0, 1.0)","PlacementList":[],"Scale":1.0,"ScaleList":[],"ScaleVector":"(1.0, 1.0, 1.0)","ShowElement":true,"Suppressed":false,"Visibility":true,"VisibilityList":[]},"type":"App::Link"},"LC":{"label":"LC","props":{"ColoredElements":null,"ElementCount":0,"ElementList":[],"Label":"LC","Label2":"","LinkClaimChild":false,"LinkCopyOnChange":"Disabled","LinkCopyOnChangeGroup":null,"LinkCopyOnChangeSource":null,"LinkCopyOnChangeTouched":false,"LinkExecute":"","LinkPlacement":"P(70.0, 75.0, 10.0)(0.0, 0.0, 0.0, 1.0)","LinkTransform":false,"LinkedObject":"@CubeSrc","Placement":"P(70.0, 75.0, 10.0)(0.0, 0.0, 0.0, 1.0)","PlacementList":[],"Scale":1.0,"ScaleList":[],"ScaleVector":"(1.0, 1.0, 1.0)","ShowElement":true,"Suppressed":false,"Visibility":true,"VisibilityList":[]},"type":"App::Link"},"LD":{"label":"LD","props":{"ColoredElements":null,"ElementCount":0,"ElementList":[],"Label":"LD","Label2":"","LinkClaimChild":false,"LinkCopyOnChange":"Disabled","LinkCopyOnChangeGroup":null,"LinkCopyOnChangeSource":null,"LinkCopyOnChangeTouched":false,"LinkExecute":"","LinkPlacement":"P(17.0, 17.0, 20.0)(0.0, 0.0, 0.0, 1.0)","LinkTransform":false,"LinkedObject":"@SmallSrc","Placement":"P(17.0, 17.0, 20.0)(0.0, 0.0, 0.0, 1.0)","PlacementList":[],"Scale":1.0,"ScaleList":[],"ScaleVector":"(1.0, 1.0, 1.0)","ShowElement":true,"Suppressed":false,"Visibility":true,"VisibilityList":[]},"type":"App::Link"},"Origin":{"label":"Origin","props":{"Group":[],"Label":"Origin","Label2":"","OriginFeatures":["@X_Axis","@Y_Axis","@Z_Axis","@XY_Plane","@XZ_Plane","@YZ_Plane","@Origin001"],"Placement":"P(0.0, 0.0, 0.0)(0.0, 0.0, 0.0, 1.0)","Visibility":true},"type":"App::Origin"},"Origin001":{"label":"Origin-Point","props":{"Label":"Origin-Point","Label2":"","Placement":"P(0.0, 0.0, 0.0)(0.0, 0.0, 0.0, 1.0)","Role":"Origin","Visibility":true},"type":"App::Point"},"PlateSrc":{"label":"PlateSrc","props":{"AttacherEngine":"Engine 3D","AttacherType":"Attacher::AttachEngine3D","AttachmentOffset":"P(0.0, 0.0, 0.0)(0.0, 0.0, 0.0, 1.0)","AttachmentSupport":[],"Height":10.0,"Label":"PlateSrc","Label2":"","Length":100.0,"MapMode":"Deactivated","MapPathParameter":0.0,"MapReversed":false,"Placement":"P(0.0, 0.0, 0.0)(0.0, 0.0, 0.0, 1.0)","ShapeMaterial":"Material","Visibility":false,"Width":100.0},"type":"Part::Box"},"SmallSrc":{"label":"SmallSrc","props":{"AttacherEngine":"Engine 3D","AttacherType":"Attacher::AttachEngine3D","AttachmentOffset":"P(0.0, 0.0, 0.0)(0.0, 0.0, 0.0, 1.0)","AttachmentSupport":[],"Height":6.0,"Label":"SmallSrc","Label2":"","Length":6.0,"MapMode":"Deactivated","MapPathParameter":0.0,"MapReversed":false,"Placement":"P(0.0, 0.0, 0.0)(0.0, 0.0, 0.0, 1.0)","ShapeMaterial":"Material","Visibility":false,"Width":6.0},"type":"Part::Box"},"XY_Plane":{"label":"XY-plane","props":{"Label":"XY-plane","Label2":"","Placement":"P(0.0, 0.0, 0.0)(0.0, 0.0, 0.0, 1.0)","Role":"XY_Plane","Visibility":true},"type":"App::Plane"},"XZ_Plane":{"label":"XZ-plane","props":{"Label":"XZ-plane","Label2":"","Placement":"P(0.0, 0.0, 0.0)(0.707106781, 0.0, 0.0, 0.707106781)","Role":"XZ_Plane","Visibility":true},"type":"App::Plane"},"X_Axis":{"label":"X-axis","props":{"Label":"X-axis","Label2":"","Placement":"P(0.0, 0.0, 0.0)(0.0, 0.0, 0.0, 1.0)","Role":"X_Axis","Visibility":true},"type":"App::Line"},"YZ_Plane":{"label":"YZ-plane","props":{"Label":"YZ-plane","Label2":"","Placement":"P(0.0, 0.0, 0.0)(0.5, 0.5, 0.5, 0.5)","Role":"YZ_Plane","Visibility":true},"type":"App::Plane"},"Y_Axis":{"label":"Y-axis","props":{"Label":"Y-axis","Label2":"","Placement":"P(0.0, 0.0, 0.0)(0.5, 0.5, 0.5, 0.5)","Role":"Y_Axis","Visibility":true},"type":"App::Line"},"Z_Axis":{"label":"Z-axis","props":{"Label":"Z-axis","Label2":"","Placement":"P(0.0, 0.0, 0.0)(0.5, -0.5, 0.5, 0.5)","Role":"Z_Axis","Visibility":true},"type":"App::Line"}}""")


def _canon(sig):
    return json.loads(json.dumps(sig, sort_keys=True, default=str))


class TestConfigurationsOldFile(unittest.TestCase):
    def setUp(self):
        self.doc = App.openDocument(FIXTURE)
        self.asm = self.doc.getObject("Assembly")
        self.link = self.doc.getObject(LINK)

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def _check_precondition(self):
        msg = "fixture was not made by pre-4b code (group-removal record expected): "
        self.assertIsNotNone(self.asm, msg + "no Assembly")
        self.assertIsNotNone(self.link, msg + "no link " + LINK)
        self.assertNotIn(self.link, self.asm.Group, msg + "%s is still in asm.Group" % LINK)
        self.assertEqual([o.Name for o in self.asm.Group], GROUP_ACTIVE, msg + "unexpected Group")
        cfg = AC.active(self.asm)
        self.assertIsNotNone(cfg, msg + "no active configuration")
        self.assertEqual(cfg.Name, "Configuration", msg + "active configuration is not S")
        rec = json.loads(cfg.Defaults)["components"].get(LINK)
        self.assertIsNotNone(rec, msg + "no Defaults record for " + LINK)
        self.assertEqual(rec.get("kind"), "group", msg + "record kind is %r" % rec.get("kind"))
        self.assertEqual(rec, DEFAULTS_COMPONENT, msg + "record differs")
        self.assertEqual(AC.suppressed(self.asm), [LINK])
        return cfg

    def _joint_flags(self):
        return {j.Name: bool(j.Suppressed) for j, _o, _g, gr in AC._joints(self.asm) if not gr}

    def test_precondition(self):
        self._check_precondition()
        self.assertEqual(self._joint_flags(), JOINT_SUPPRESSED_ACTIVE)

    def test_deactivate_restores_old_group_record(self):
        self._check_precondition()
        AC.activate(self.asm, None)
        self.assertIsNone(AC.active(self.asm))
        names = [o.Name for o in self.asm.Group]
        self.assertIn(self.link, self.asm.Group, "link not back in asm.Group")
        self.assertEqual(names.index(LINK), INDEX_BEFORE, "link not back at its recorded index: %s" % names)
        self.assertEqual(names, GROUP_BEFORE)
        self.assertEqual(bool(self.link.Visibility), VISIBILITY_BEFORE)
        self.assertEqual(self._joint_flags(), JOINT_SUPPRESSED_BEFORE)
        self.assertEqual(AC.suppressed(self.asm), [])
        self.assertEqual(_canon(AC.signature(self.doc)), DEFAULT_SIGNATURE, "signature differs from the default")

    def test_switch_directly_to_other_configuration_then_default(self):
        self._check_precondition()
        AC.activate(self.asm, OTHER_CONFIG)    # S -> T straight from the saved active state
        self.assertEqual(AC.active(self.asm).Name, "Configuration001")
        self.assertEqual(AC.suppressed(self.asm), [OTHER_LINK])
        names = [o.Name for o in self.asm.Group]
        self.assertEqual(names.index(LINK), INDEX_BEFORE, "S's link not restored on the switch: %s" % names)
        self.assertTrue(self.link.Visibility)
        other = self.doc.getObject(OTHER_LINK)
        rec = json.loads(AC.active(self.asm).Defaults)["components"].get(OTHER_LINK)
        self.assertIsNotNone(rec, "no Defaults record for %s under %s" % (OTHER_LINK, OTHER_CONFIG))
        kind = rec.get("kind")
        if kind == "link-flag":      # slice 4b: new activations suppress a plain link by the flag, Group untouched
            self.assertIn(other, self.asm.Group, "link-flag record but %s left asm.Group" % OTHER_LINK)
            self.assertIs(other.Suppressed, True, "link-flag record but %s.Suppressed is not True" % OTHER_LINK)
        elif kind == "group":        # pre-4b behaviour
            self.assertNotIn(other, self.asm.Group, "group record but %s is still in asm.Group" % OTHER_LINK)
        else:
            self.fail("unexpected Defaults record kind %r for %s" % (kind, OTHER_LINK))
        AC.activate(self.asm, None)
        self.assertEqual([o.Name for o in self.asm.Group], GROUP_BEFORE)
        self.assertEqual(self._joint_flags(), JOINT_SUPPRESSED_BEFORE)
        self.assertEqual(_canon(AC.signature(self.doc)), DEFAULT_SIGNATURE, "signature differs from the default")


if __name__ == "__main__":
    unittest.main()
