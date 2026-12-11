from __future__ import annotations

import unittest
import xml.etree.ElementTree as ET
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
CORPORATIONS = (
    ROOT
    / "CoreFiles"
    / "Sid Meier's Civilization IV Beyond the Sword"
    / "Beyond the Sword"
    / "Assets"
    / "XML"
    / "GameInfo"
    / "CIV4CorporationInfo.xml"
)


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def child(node: ET.Element, name: str) -> ET.Element:
    return next(item for item in node if local_name(item.tag) == name)


def text(node: ET.Element, name: str) -> str:
    return (child(node, name).text or "").strip()


def values(node: ET.Element, name: str) -> list[int]:
    return [int((item.text or "0").strip()) for item in child(node, name)]


class CorporationContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        entries = [
            node
            for node in ET.parse(CORPORATIONS).getroot().iter()
            if local_name(node.tag) == "CorporationInfo"
        ]
        cls.by_type = {text(node, "Type"): node for node in entries}

    def test_active_corporation_commerce_outputs_are_exact(self) -> None:
        # 2026-12 rebalance: every corporation nets positive Gold after upkeep.
        expected = {
            "CORPORATION_1": [200, 0, 0, 0],
            "CORPORATION_2": [350, 0, 100, 0],
            "CORPORATION_3": [350, 0, 100, 0],
            "CORPORATION_4": [300, 0, 150, 100],
            "CORPORATION_5": [400, 0, 150, 0],
            "CORPORATION_6": [300, 0, 200, 0],
        }
        self.assertEqual(
            {
                corporation: values(self.by_type[corporation], "CommercesProduced")
                for corporation in expected
            },
            expected,
        )

    def test_corporation_techs_cluster_around_corporation(self) -> None:
        expected = {
            "CORPORATION_1": "TECH_BIOLOGY",
            "CORPORATION_2": "TECH_CORPORATION",
            "CORPORATION_3": "TECH_CORPORATION",
            "CORPORATION_4": "TECH_CORPORATION",
            "CORPORATION_5": "TECH_CORPORATION",
            "CORPORATION_6": "TECH_ELECTRICITY",
        }
        self.assertEqual(
            {corporation: text(self.by_type[corporation], "TechPrereq") for corporation in expected},
            expected,
        )
        buildings = ROOT / "CoreFiles" / "Sid Meier's Civilization IV Beyond the Sword" / "Beyond the Sword" / "Assets" / "XML" / "Buildings" / "CIV4BuildingInfos.xml"
        hq = {
            text(node, "Type"): node
            for node in ET.parse(buildings).getroot().iter()
            if local_name(node.tag) == "BuildingInfo" and text(node, "Type").startswith("BUILDING_CORPORATION_")
        }
        for index, tech in enumerate(expected.values(), start=1):
            node = hq["BUILDING_CORPORATION_%d" % index]
            techs = {text(node, "PrereqTech")} | {(t.text or "").strip() for t in child(node, "TechTypes")}
            self.assertEqual(techs - {"NONE"}, {tech, "TECH_CORPORATION"})

    def test_active_corporation_non_gold_outputs_are_preserved(self) -> None:
        expected = {
            "CORPORATION_1": [0, 0, 0],
            "CORPORATION_2": [0, 100, 0],
            "CORPORATION_3": [0, 100, 0],
            "CORPORATION_4": [0, 150, 100],
            "CORPORATION_5": [0, 150, 0],
            "CORPORATION_6": [0, 200, 0],
        }
        self.assertEqual(
            {
                corporation: values(self.by_type[corporation], "CommercesProduced")[1:]
                for corporation in expected
            },
            expected,
        )

    def test_corporation_seven_remains_fully_inert(self) -> None:
        node = self.by_type["CORPORATION_7"]
        self.assertEqual(text(node, "TechPrereq"), "NONE")
        self.assertEqual(text(node, "FreeUnitClass"), "NONE")
        self.assertEqual(text(node, "iSpreadFactor"), "0")
        self.assertEqual(text(node, "iSpreadCost"), "0")
        self.assertEqual(text(node, "iMaintenance"), "0")
        self.assertEqual(len(child(node, "FoundingBuildingClasses")), 0)
        self.assertEqual(len(child(node, "PrereqBonuses")), 0)
        self.assertEqual(values(node, "HeadquarterCommerces"), [0, 0, 0, 0])
        self.assertEqual(text(node, "BonusProduced"), "NONE")
        self.assertEqual(values(node, "CommercesProduced"), [0, 0, 0, 0])
        self.assertEqual(values(node, "YieldsProduced"), [0, 0, 0])
        self.assertEqual(text(node, "iFoundingMinActiveBuildingClasses"), "99")
        self.assertEqual(text(node, "bCountDistinctPrereqBonusesOnly"), "0")
        self.assertEqual(text(node, "iMaxPrereqBonusCountPerType"), "0")

    def test_founding_requires_no_active_composites(self) -> None:
        # Founding is Corporation tech(s) + Great Merchant only (user decision 2026-12-11).
        for index in range(1, 7):
            with self.subTest(corporation=index):
                node = self.by_type["CORPORATION_%d" % index]
                self.assertEqual(text(node, "iFoundingMinActiveBuildingClasses"), "0")


if __name__ == "__main__":
    unittest.main()
