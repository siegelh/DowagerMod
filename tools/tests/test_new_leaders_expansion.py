from __future__ import annotations

import copy
import json
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from add_expansion_packages import ASSETS, XML, FILES, MANIFEST, append_record, baseline, canonical, parse, trait_scalar, retarget_kfm_model, resize_portrait_button, dds_to_tga, replace_reviewed_record, append_plot_node, publish_manifest_record
from flags.flag_pipeline import validate_manifest_against_live

# Industry processors appended after the expansion (issue #155); not expansion records.
NON_EXPANSION_BUILDINGS = {
    "BUILDING_INDUSTRY_FOUNDRY",
    "BUILDING_INDUSTRY_COPPERSMITHS_HALL",
    "BUILDING_INDUSTRY_STONECUTTERS_YARD",
}

# Byzantium's non-Christian unique missionaries were restored after the expansion
# (issue #157), without their unusable Mobility/Sentry promotions.
RESTORED_JUSTINIAN_MISSIONARIES = {
    "UNIT_JUSTINIAN_%s_MISSIONARY" % religion
    for religion in ("JEWISH", "ISLAMIC", "HINDU", "BUDDHIST", "CONFUCIAN", "TAOIST")
}
CORPORATION_HQ_TECHS = {
    "BUILDING_CORPORATION_1": "TECH_BIOLOGY",
    "BUILDING_CORPORATION_2": "TECH_CORPORATION",
    "BUILDING_CORPORATION_3": "TECH_CORPORATION",
    "BUILDING_CORPORATION_4": "TECH_CORPORATION",
    "BUILDING_CORPORATION_5": "TECH_CORPORATION",
    "BUILDING_CORPORATION_6": "TECH_ELECTRICITY",
}


class ExpansionWriterTests(unittest.TestCase):
    def test_reviewed_worker_edit_rejects_unrelated_drift(self):
        old = parse("<UnitInfo><Type>WORKER</Type><Builds/><Cost>10</Cost></UnitInfo>")
        new = copy.deepcopy(old)
        new.find("Builds").append(parse("<Build><BuildType>CANAL</BuildType></Build>"))
        raw = b"<Root>" + ET.tostring(old) + b"</Root>"
        changed = replace_reviewed_record(raw, old, new)
        self.assertEqual(replace_reviewed_record(changed, old, new), changed)
        with self.assertRaisesRegex(ValueError, "unreviewed"):
            replace_reviewed_record(raw.replace(b">10<", b">11<"), old, new)

    def test_plot_node_append_preserves_old_content_and_node_order(self):
        raw = b'<LSystemInfos xmlns="x-schema:CIV4LSystemSchema.xml"><LNode Name="OLD"/><LProduction From="PLOT_ROOT" Name="OldRoute"/></LSystemInfos>'
        leaf = parse('<LNode Name="NEW"><Width>4</Width></LNode>')
        route = parse('<LProduction From="PLOT_ROOT" Name="NewRoute"><To Name="NEW"/></LProduction>')
        output = append_plot_node(append_plot_node(raw, leaf), route)
        self.assertEqual(append_plot_node(output, leaf), output)
        self.assertEqual(append_plot_node(output, route), output)
        self.assertLess(output.index(b'Name="NEW"'), output.index(b"<LProduction "))
        self.assertIn(b'<LNode Name="OLD"/>', output)

    def test_background_transcode_preserves_every_decoded_rgba_pixel(self):
        import io
        from PIL import Image
        image = Image.new("RGBA", (8, 4))
        image.putdata([(x * 7, x * 3, x * 5, x * 8) for x in range(32)])
        source = io.BytesIO()
        image.save(source, format="DDS")
        payload = dds_to_tga(source.getvalue())
        with Image.open(io.BytesIO(payload)) as result:
            self.assertEqual(result.format, "TGA")
            self.assertEqual(result.size, image.size)
            self.assertEqual(result.convert("RGBA").tobytes(), image.tobytes())
        with self.assertRaisesRegex(ValueError, "DDS source"):
            dds_to_tga(payload)

    def test_reviewed_model_repairs_change_only_one_length_prefixed_filename(self):
        import struct
        from prepare_expansion_texture_paths import ART, SPECS
        for spec in SPECS:
            original = (ART / spec["folder"] / spec["source"]).read_bytes()
            output = (ART / spec["folder"] / spec["target"]).read_bytes()
            old = struct.pack("<I", len(spec["old"])) + spec["old"]
            new = struct.pack("<I", len(spec["new"])) + spec["new"]
            matches = 0
            offset = original.find(old)
            while offset >= 0:
                matches += output == original[:offset] + new + original[offset + len(old):]
                offset = original.find(old, offset + len(old))
            self.assertEqual(matches, 1, spec["folder"])

    def test_portrait_resize_retains_rgba_content_without_crop(self):
        import io
        from PIL import Image
        image = Image.new("RGBA", (61, 61), (120, 60, 200, 128))
        image.putpixel((0, 0), (255, 255, 255, 255))
        source = io.BytesIO()
        image.save(source, format="DDS")
        output = resize_portrait_button(source.getvalue(), [61, 61], [64, 64])
        decoded = Image.open(io.BytesIO(output))
        self.assertEqual(decoded.size, (64, 64))
        self.assertEqual(decoded.tobytes(), image.resize((64, 64), Image.Resampling.LANCZOS).tobytes())
        with self.assertRaisesRegex(ValueError, "input dimensions"):
            resize_portrait_button(source.getvalue(), [60, 60], [64, 64])
        with self.assertRaisesRegex(ValueError, "powers of two"):
            resize_portrait_button(source.getvalue(), [61, 61], [63, 63])

    def test_optional_trait_scalar_is_schema_checked(self):
        schema = parse((XML / "Civilizations/CIV4CivilizationsSchema.xml").read_bytes())
        node = parse("<TraitInfo><Type>TEST</Type><iHealth>0</iHealth></TraitInfo>")
        trait_scalar(node, "iOpenBordersKnownTechResearchModifier", 20, schema)
        trait_scalar(node, "iHealth", 1, schema)
        self.assertEqual(node.findtext("iOpenBordersKnownTechResearchModifier"), "20")
        self.assertEqual(node.findtext("iHealth"), "1")
        for tag, value in (("iOpenBorderKnownTechResearchModifier", 20), ("FreePromotions", 1),
                           ("Description", 1), ("iHealth", "bad"), ("iHealth", True)):
            with self.subTest(tag=tag, value=value), self.assertRaisesRegex(ValueError, "declared integer"):
                trait_scalar(node, tag, value, schema)
        with self.assertRaisesRegex(ValueError, "Missing required"):
            trait_scalar(node, "iHappiness", 1, schema)

    def test_kfm_retarget_preserves_every_animation_byte(self):
        import struct
        header = b";Gamebryo KFM File Version 1.2.4b\n"
        old, new = "alexander.nif", "Bolivar.nif"
        suffix = b"\x0c\x00\x00\x00_alex_parent\x00animation-payload"
        source = header + struct.pack("<I", len(old)) + old.encode() + suffix
        expected = header + struct.pack("<I", len(new)) + new.encode() + suffix
        self.assertEqual(retarget_kfm_model(source, old, new), expected)
        with self.assertRaisesRegex(ValueError, "binding differs"):
            retarget_kfm_model(source, "incorrect.nif", new)
        with self.assertRaisesRegex(ValueError, "version"):
            retarget_kfm_model(b"unreviewed", old, new)
        newer = b";Gamebryo KFM File Version 2.0.0.0b\n\x01"
        source2 = newer + struct.pack("<I", len(old)) + old.encode() + suffix
        self.assertEqual(retarget_kfm_model(source2, old, new),
                         newer + struct.pack("<I", len(new)) + new.encode() + suffix)
        with self.assertRaisesRegex(ValueError, "version"):
            retarget_kfm_model(source2.replace(b"\n\x01", b"\n\x00", 1), old, new)

    def test_all_reviewed_fragments_are_well_formed(self):
        for package in json.loads(MANIFEST.read_bytes())["packages"]:
            fragments = [("trait", package["trait_xml"]), ("unit", package["unit"]["xml"])]
            fragments.extend(("building", spec["xml"]) for spec in [package["building"], *package.get("extra_buildings", [])])
            for label, fragment in fragments:
                with self.subTest(package=package["id"], fragment=label):
                    parse("<Root>" + fragment + "</Root>")

    def test_append_preserves_existing_bytes_and_is_idempotent(self):
        data = b'<?xml version="1.0"?><Root><Infos><Info><Type>OLD</Type></Info></Infos></Root>'
        addition = parse("<Info><Type>NEW</Type><Value>1</Value></Info>")
        output = append_record(data, addition, "Infos")
        self.assertEqual(output.count(b"<?xml"), 1)
        self.assertEqual([n.text for n in parse(output).iter("Type")], ["OLD", "NEW"])
        self.assertIn(b"<Info><Type>OLD</Type></Info>", output)
        self.assertEqual(append_record(output, addition, "Infos"), output)
        addition.find("Value").text = "2"
        with self.assertRaisesRegex(ValueError, "differs"):
            append_record(output, addition, "Infos")

    def test_manifest_publication_replaces_only_the_exact_owned_record(self):
        data = (
            b'<?xml version="1.0"?><Root><Infos>'
            b'<Info><Type>OLD</Type><Value>1</Value></Info>'
            b'<Info><Type>KEEP</Type><Value>9</Value></Info>'
            b'</Infos></Root>'
        )
        updated = parse("<Info><Type>OLD</Type><Value>2</Value></Info>")
        output = publish_manifest_record(data, updated, "Infos")
        self.assertIn(b"<Info><Type>KEEP</Type><Value>9</Value></Info>", output)
        self.assertEqual([n.findtext("Value") for n in parse(output).iter("Info")], ["2", "9"])
        self.assertEqual(publish_manifest_record(output, updated, "Infos"), output)
        duplicate = data.replace(b"</Infos>", b"<Info><Type>OLD</Type><Value>1</Value></Info></Infos>")
        with self.assertRaisesRegex(ValueError, "Expected one manifest record"):
            publish_manifest_record(duplicate, updated, "Infos")


class ExpansionContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.document = json.loads(MANIFEST.read_bytes())
        cls.live = {kind: parse((XML / row[0]).read_bytes()) for kind, row in FILES.items()}
        cls.original = {kind: baseline(XML / row[0], cls.document["baseline_commit"]) for kind, row in FILES.items()}

    def entry(self, kind, identifier, original=False):
        root = (self.original if original else self.live)[kind]
        matches = [n for n in root.iter(FILES[kind][1]) if n.findtext("Type") == identifier]
        self.assertEqual(len(matches), 1, identifier)
        return matches[0]

    def test_selected_scope_and_old_prefix_are_exact(self):
        self.assertEqual(set(self.document["approved_leaders"]), {
            "SENNACHERIB", "HIRAM", "PIYE", "MATTHIAS", "RAMKHAMHAENG", "MONGKUT",
            "HO_CHI_MINH", "ASKIA", "DUSAN", "PEDRO_II", "BOLIVAR", "ZENOBIA", "DAVID",
        })
        packages = self.document["packages"]
        self.assertEqual(set(self.document["worker_units"]), {"UNIT_WORKER", "UNIT_INDIAN_FAST_WORKER", "UNIT_HUAYNA_WORKER"})
        self.assertEqual(len({p["id"] for p in packages}), len(packages))
        self.assertTrue({p["id"] for p in packages} <= set(self.document["approved_leaders"]))
        for kind, (_, entry_tag, _) in FILES.items():
            with self.subTest(kind=kind):
                old = list(self.original[kind].iter(entry_tag))
                new = copy.deepcopy(list(self.live[kind].iter(entry_tag)))
                if kind == "building":
                    new = [n for n in new if n.findtext("Type") not in NON_EXPANSION_BUILDINGS]
                improvements = [p["improvement"] for p in packages if "improvement" in p]
                if kind == "unit":
                    builds = ["BUILD_EXP_" + spec["id"] for spec in improvements]
                    for before, after in zip(old, new):
                        if before.findtext("Type") in self.document["worker_units"] and builds:
                            expected = copy.deepcopy(before.find("Builds"))
                            for identifier in builds:
                                expected.append(parse(f"<Build><BuildType>{identifier}</BuildType><bBuild>1</bBuild></Build>"))
                            self.assertEqual(canonical(after.find("Builds")), canonical(expected))
                            after.remove(after.find("Builds"))
                            index = list(before).index(before.find("Builds"))
                            after.insert(index, copy.deepcopy(before.find("Builds")))
                if kind == "improvement":
                    for before, after in zip(old, new):
                        if before.findtext("Type") == "IMPROVEMENT_RESEARCH_CAMPUS_BTG":
                            after.find("iLandmarkMinDistance").text = before.findtext("iLandmarkMinDistance")
                if kind == "building":
                    for before, after in zip(old, new):
                        if before.findtext("Type") in CORPORATION_HQ_TECHS:
                            self.assertEqual(after.findtext("PrereqTech"), CORPORATION_HQ_TECHS[before.findtext("Type")])
                            for tag in ("PrereqTech", "TechTypes"):
                                index = list(after).index(after.find(tag))
                                after.remove(after.find(tag))
                                after.insert(index, copy.deepcopy(before.find(tag)))
                if kind == "civ":
                    for after in new:
                        if after.findtext("Type") == "CIVILIZATION_BYZANTIUM":
                            units = after.find("Units")
                            for unit in list(units):
                                if unit.findtext("UnitType") in RESTORED_JUSTINIAN_MISSIONARIES:
                                    units.remove(unit)
                if kind == "unit":
                    for before, after in zip(old, new):
                        if before.findtext("Type") in RESTORED_JUSTINIAN_MISSIONARIES:
                            self.assertEqual(len(after.find("FreePromotions")), 0)
                            index = list(after).index(after.find("FreePromotions"))
                            after.remove(after.find("FreePromotions"))
                            after.insert(index, copy.deepcopy(before.find("FreePromotions")))
                self.assertEqual([canonical(n) for n in new[:len(old)]], [canonical(n) for n in old])
                added_count = sum("promotion" in p for p in packages) if kind == "promotion" else len(packages)
                if kind == "building":
                    added_count += sum(len(p.get("extra_buildings", [])) for p in packages)
                if kind in ("improvement", "build", "improvement_art"):
                    added_count = len(improvements) * (2 if kind == "improvement" else 1)
                self.assertEqual(len(new), len(old) + added_count)

    def test_expansion_text_uses_its_distinct_primary_color(self):
        for package in self.document["packages"]:
            with self.subTest(package=package["id"]):
                primary = "COLOR_PLAYER_EXP_" + package["id"]
                self.assertEqual(package["colors"][0], primary)
                self.assertEqual(package["colors"][2], primary)
                color = self.entry("color", "PLAYERCOLOR_EXP_" + package["id"])
                self.assertEqual(color.findtext("ColorTypePrimary"), primary)
                self.assertEqual(color.findtext("TextColorType"), primary)
                value = self.entry("color_value", primary)
                rgba = tuple(float(value.findtext(tag)) for tag in ("fRed", "fGreen", "fBlue", "fAlpha"))
                self.assertEqual(rgba[:3], tuple(package["primary_rgb"]))
                self.assertEqual(rgba[3], 1.0)
                self.assertNotEqual(rgba[:3], (1.0, 1.0, 1.0))
        playable_colors = []
        for civ in self.live["civ"].iter("CivilizationInfo"):
            if civ.findtext("bPlayable") == "1":
                color = self.entry("color", civ.findtext("DefaultPlayerColor"))
                value = self.entry("color_value", color.findtext("ColorTypePrimary"))
                playable_colors.append(tuple(float(value.findtext(tag)) for tag in ("fRed", "fGreen", "fBlue")))
        self.assertEqual(len(playable_colors), len(set(playable_colors)))

    def test_last_packages_have_exact_siege_cavalry_and_worked_rule_contracts(self):
        siege = self.entry("unit", "UNIT_EXP_ASSYRIAN_SIEGE_TOWER")
        self.assertEqual([siege.findtext(tag) for tag in ("iCost", "iCombat", "iBombardRate", "iCityAttack", "iCollateralDamage")],
                         ["60", "5", "12", "25", "50"])
        cavalry = self.entry("unit", "UNIT_EXP_PALMYRENE_CLIBANARIUS")
        self.assertEqual([cavalry.findtext(tag) for tag in ("iCost", "iCombat", "iMoves", "iWithdrawalProb", "BonusType")],
                         ["70", "8", "2", "10", "BONUS_HORSE"])
        self.assertEqual([n.text for n in cavalry.findall("PrereqBonuses/BonusType")],
                         ["BONUS_IRON", "NONE", "NONE", "NONE"])
        sennacherib = self.entry("trait", "TRAIT_EXP_SENNACHERIB")
        self.assertEqual(sennacherib.findtext("WorkedPlotPrereqBuilding"), "BUILDING_EXP_ROYAL_WATERWORKS")
        self.assertEqual([sennacherib.findtext(t) for t in ("iWorkedPlotProduction", "iWorkedPlotCap")], ["1", "3"])
        self.assertEqual([n.text for n in sennacherib.findall("WorkedPlotImprovements/ImprovementType")],
                         ["IMPROVEMENT_FARM", "IMPROVEMENT_EXP_ROYAL_CANAL"])
        zenobia = self.entry("trait", "TRAIT_EXP_ZENOBIA")
        self.assertEqual(zenobia.findtext("WorkedPlotCondition"), "DESERT_ROAD_IMPROVEMENT")
        self.assertEqual([zenobia.findtext(t) for t in ("iWorkedPlotGold", "iWorkedPlotCap")], ["2", "6"])
        self.assertEqual([n.text for n in zenobia.findall("WorkedPlotExcludedImprovements/ImprovementType")],
                         ["IMPROVEMENT_EXP_ROYAL_CANAL_PILLAGED", "IMPROVEMENT_EXP_CARAVAN_STATION_PILLAGED"])

    def test_unit_and_building_deltas_retain_all_unmodified_parent_fields(self):
        for package in self.document["packages"]:
            specs = [("unit", package["unit"])]
            specs.extend(("building", spec) for spec in [package["building"], *package.get("extra_buildings", [])])
            for kind, spec in specs:
                current = copy.deepcopy(self.entry(kind, kind.upper() + "_EXP_" + spec["id"]))
                parent = self.entry(kind, spec["parent"], original=True)
                fragment = parse("<Root>" + spec["xml"] + "</Root>")
                changed = set(spec["scalars"]) | {n.tag for n in fragment}
                with self.subTest(package=package["id"], kind=kind):
                    for tag, expected in spec["scalars"].items():
                        self.assertEqual(current.findtext(tag), str(expected))
                    for expected in fragment:
                        self.assertEqual(canonical(current.find(expected.tag)), canonical(expected))
                    for node in parent:
                        if node.tag not in changed | {"Type", "Description", "Civilopedia", "Strategy", "Help"}:
                            self.assertEqual(canonical(current.find(node.tag)), canonical(node), node.tag)

    def test_pilot_numeric_contracts(self):
        priest = "SPECIALIST_PRIEST"
        piye = self.entry("trait", "TRAIT_EXP_PIYE")
        self.assertEqual(piye.findtext("iDomesticGreatGeneralRateModifier"), "25")
        self.assertEqual(piye.findtext("SpecialistYieldChanges/SpecialistYieldChange/SpecialistType"), priest)
        self.assertEqual([n.text for n in piye.findall("SpecialistYieldChanges/SpecialistYieldChange/SpecialistYields/iYield")], ["1", "0", "0"])
        dusan = self.entry("trait", "TRAIT_EXP_DUSAN")
        self.assertEqual(dusan.findtext("ImprovementYieldChanges/ImprovementYieldChange/ImprovementType"), "IMPROVEMENT_MINE")
        self.assertEqual([n.text for n in dusan.findall("ImprovementYieldChanges/ImprovementYieldChange/ImprovementYields/iYield")], ["0", "0", "1"])
        self.assertEqual([n.text for n in dusan.findall("SpecialistCommerceChanges/SpecialistCommerceChange/SpecialistCommerces/iCommerce")], ["0", "0", "0", "1"])
        archer = self.entry("unit", "UNIT_EXP_KUSHITE_ARCHER")
        self.assertEqual((archer.findtext("iCost"), archer.findtext("iCombat"), archer.findtext("iFirstStrikes"), archer.findtext("iHillsAttack")), ("25", "3", "2", "25"))
        chapel = self.entry("building", "BUILDING_EXP_NAPATAN_CULT_CHAPEL")
        self.assertEqual(chapel.findtext("ObsoleteTech"), "TECH_ASTRONOMY")
        self.assertEqual(chapel.findtext("SpecialistCounts/SpecialistCount/iSpecialistCount"), "1")

    def test_one_selected_leader_and_only_own_unique_content(self):
        civs = list(self.live["civ"].iter("CivilizationInfo"))
        self.assertEqual(sum(n.findtext("bPlayable") == "1" for n in civs), 59 + len(self.document["packages"]))
        for package in self.document["packages"]:
            civ = self.entry("civ", "CIVILIZATION_EXP_" + package["civilization"])
            self.assertEqual([n.text for n in civ.findall("Leaders/Leader/LeaderName")], ["LEADER_EXP_" + package["id"]])
            self.assertEqual([n.text for n in civ.findall("Units/Unit/UnitType")], ["UNIT_EXP_" + package["unit"]["id"]])
            building_specs = [package["building"], *package.get("extra_buildings", [])]
            self.assertEqual(
                [n.text for n in civ.findall("Buildings/Building/BuildingType")],
                ["BUILDING_EXP_" + spec["id"] for spec in building_specs],
            )
            self.assertEqual([n.text for n in civ.findall("FreeTechs/FreeTech/TechType")], package["techs"])
            leader = self.entry("leader", "LEADER_EXP_" + package["id"])
            self.assertEqual([n.text for n in leader.findall("Traits/Trait/TraitType")], ["TRAIT_EXP_" + package["id"]])

    def test_worked_plot_packages_have_exact_conditions_caps_and_tradeoffs(self):
        ram = self.entry("trait", "TRAIT_EXP_RAMKHAMHAENG")
        self.assertIsNone(ram.find("WorkedPlotCondition"))
        self.assertEqual(
            (ram.findtext("ConditionalImprovementType"), ram.findtext("ConditionalBonusType")),
            ("IMPROVEMENT_FARM", "BONUS_RICE"),
        )
        self.assertEqual(
            tuple(ram.findtext(tag) for tag in (
                "iConditionalImprovementBonusFood",
                "iConditionalImprovementBonusProduction",
                "iConditionalImprovementBonusCommerce",
            )),
            ("-2", "1", "4"),
        )
        farm = ram.find("ImprovementYieldChanges/ImprovementYieldChange")
        self.assertEqual(farm.findtext("ImprovementType"), "IMPROVEMENT_FARM")
        self.assertEqual([n.text for n in farm.findall("ImprovementYields/iYield")], ["0", "1", "1"])
        ho = self.entry("trait", "TRAIT_EXP_HO_CHI_MINH")
        self.assertEqual(ho.findtext("WorkedPlotCondition"), "WOODLAND")
        self.assertEqual((ho.findtext("iWorkedPlotProduction"), ho.findtext("iWorkedPlotCap"),
                          ho.findtext("iDomesticGreatGeneralRateModifier")), ("1", "3", "50"))
        self.assertIsNone(ho.find("WorkedPlotImprovements"))
        askia = self.entry("trait", "TRAIT_EXP_ASKIA")
        self.assertEqual(askia.findtext("WorkedPlotCondition"), "RIVERSIDE_IMPROVEMENT")
        self.assertEqual(
            (askia.findtext("iWorkedPlotGold"), askia.findtext("iWorkedPlotResearch"),
             askia.findtext("iWorkedPlotCap")),
            ("1", "1", "6"),
        )
        self.assertEqual([n.text for n in askia.findall("WorkedPlotImprovements/ImprovementType")],
                         ["IMPROVEMENT_COTTAGE", "IMPROVEMENT_HAMLET", "IMPROVEMENT_VILLAGE", "IMPROVEMENT_TOWN"])
        escort = self.entry("unit", "UNIT_EXP_SAHELIAN_ESCORT_CAVALRY")
        self.assertEqual((escort.findtext("iCost"), escort.findtext("BonusType"),
                          escort.findtext("iWithdrawalProb")), ("80", "BONUS_HORSE", "20"))
        self.assertFalse(escort.findall("PrereqBonuses/BonusType"))
        college = self.entry("building", "BUILDING_EXP_TIMBUKTU_SCHOLARLY_COLLEGE")
        self.assertEqual((college.findtext("iCost"), college.findtext("CommerceModifiers/iCommerce[2]")),
                         ("160", "35"))
        self.assertEqual(
            (college.findtext("SpecialistCounts/SpecialistCount/SpecialistType"),
             college.findtext("SpecialistCounts/SpecialistCount/iSpecialistCount")),
            ("SPECIALIST_PRIEST", "1"),
        )
        infantry = self.entry("unit", "UNIT_EXP_VIET_MINH_INFANTRY")
        self.assertEqual((infantry.findtext("iCost"), infantry.findtext("iCombat")), ("120", "18"))
        self.assertEqual([n.text for n in infantry.findall("FreePromotions/FreePromotion/PromotionType")],
                         ["PROMOTION_WOODSMAN1", "PROMOTION_WOODSMAN2"])
        headquarters = self.entry("building", "BUILDING_EXP_RESISTANCE_HEADQUARTERS")
        self.assertEqual((headquarters.findtext("PrereqTech"), headquarters.findtext("iMilitaryProductionModifier")),
                         ("TECH_UTOPIA", "15"))
        library = self.entry("building", "BUILDING_EXP_HO_TRAI")
        self.assertEqual([n.text for n in library.findall("CommerceChanges/iCommerce")], ["0", "0", "2", "0"])
        self.assertEqual([n.text for n in library.findall("ObsoleteSafeCommerceChanges/iCommerce")], ["0", "0", "2"])
        self.assertEqual([(n.findtext("SpecialistType"), n.findtext("iSpecialistCount"))
                          for n in library.findall("SpecialistCounts/SpecialistCount")],
                         [("SPECIALIST_SCIENTIST", "2"), ("SPECIALIST_PRIEST", "1")])

    def test_flags_preserve_every_original_record_and_validate_new_outputs(self):
        import hashlib
        import subprocess
        from flags.dxt3_fullcolor import alpha_block_summary, validate_dds
        path = ROOT / "tools/flags/manifest.json"
        old = json.loads(subprocess.check_output(["git", "show", self.document["baseline_commit"] + ":tools/flags/manifest.json"], cwd=ROOT))
        current = json.loads(path.read_bytes())
        self.assertEqual(current["records"][:59], old["records"])
        self.assertEqual(len(current["records"]), 59 + len(self.document["packages"]))
        validate_manifest_against_live(require_fixed_color=True)
        for record in current["records"][59:]:
            self.assertNotIn(b"\r", (ROOT / record["master_path"]).read_bytes(), "SVG digest must survive Git's LF normalization")
            data = (ASSETS / record["runtime_dds_path"]).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), record["production_dds_sha256"])
            validate_dds(data)
            self.assertEqual(sum(m["nonzero_alpha_texel_count"] for m in alpha_block_summary(data)), 0)

    def test_matthias_sword_and_codex_contract(self):
        trait = self.entry("trait", "TRAIT_EXP_MATTHIAS")
        specialist = trait.find("SpecialistCommerceChanges/SpecialistCommerceChange")
        self.assertEqual(specialist.findtext("SpecialistType"), "SPECIALIST_SCIENTIST")
        self.assertEqual(
            [n.text for n in specialist.findall("SpecialistCommerces/iCommerce")],
            ["0", "0", "1", "0"],
        )
        self.assertFalse(trait.findall("FreePromotions/FreePromotion"))
        self.assertFalse(trait.findall("FreePromotionUnitCombats/FreePromotionUnitCombat"))
        promo = self.entry("promotion", "PROMOTION_EXP_PAID_PROFESSIONALS")
        self.assertEqual(promo.findtext("iUpgradeDiscount"), "0")
        self.assertEqual(promo.findtext("bLeader"), "1", "Legacy record remains non-selectable for save compatibility")
        self.assertEqual(promo.findtext("iCombatPercent"), "0")
        for building_type, experience in (
            ("BUILDING_EXP_BIBLIOTHECA_CORVINIANA", "2"),
            ("BUILDING_EXP_CORVINIAN_COLLEGE", "3"),
        ):
            building = self.entry("building", building_type)
            self.assertEqual(
                {
                    node.findtext("UnitCombatType"): node.findtext("iExperience")
                    for node in building.findall("UnitCombatFreeExperiences/UnitCombatFreeExperience")
                },
                {"UNITCOMBAT_ARCHER": experience, "UNITCOMBAT_GUN": experience},
            )
        text_root = parse((XML / "Text/ZZZ_CIV4GameText_Expansion.xml").read_bytes())
        text = {
            node.findtext("Tag"): node.findtext("English")
            for node in text_root.iter("TEXT")
        }
        self.assertIn(
            "royal library assembled at Buda",
            text["TXT_KEY_BUILDING_EXP_BIBLIOTHECA_CORVINIANA_PEDIA"],
        )
        self.assertIn(
            "wider scholarly institutions",
            text["TXT_KEY_BUILDING_EXP_CORVINIAN_COLLEGE_PEDIA"],
        )
        black_army = self.entry("unit", "UNIT_EXP_BLACK_ARMY_ARQUEBUSIER")
        self.assertEqual(
            (black_army.findtext("iCost"), black_army.findtext("iCombat"), black_army.findtext("iExtraCost")),
            ("100", "10", "1"),
        )
        self.assertEqual(
            [n.text for n in black_army.findall("FreePromotions/FreePromotion/PromotionType")],
            ["PROMOTION_DRILL1"],
        )

    def test_diplomatic_and_conquest_packages_match_approved_numbers(self):
        mongkut = self.entry("trait", "TRAIT_EXP_MONGKUT")
        bolivar = self.entry("trait", "TRAIT_EXP_BOLIVAR")
        self.assertEqual(mongkut.findtext("iOpenBordersKnownTechResearchModifier"), "30")
        self.assertEqual(bolivar.findtext("iConquestOccupationReductionPercent"), "50")
        self.assertEqual(bolivar.findtext("iGreatGeneralRateModifier"), "50")
        for trait in self.live["trait"].iter("TraitInfo"):
            name = trait.findtext("Type")
            self.assertEqual(int(trait.findtext("iOpenBordersKnownTechResearchModifier", "0")),
                             30 if name == "TRAIT_EXP_MONGKUT" else 0)
            self.assertEqual(int(trait.findtext("iConquestOccupationReductionPercent", "0")),
                             50 if name == "TRAIT_EXP_BOLIVAR" else 0)
        rifle = self.entry("unit", "UNIT_EXP_SIAMESE_ROYAL_RIFLE")
        self.assertEqual((rifle.findtext("iCost"), rifle.findtext("iCombat"), rifle.findtext("iCityDefense")),
                         ("100", "14", "25"))
        llanero = self.entry("unit", "UNIT_EXP_LLANERO")
        self.assertEqual(tuple(llanero.findtext(tag) for tag in ("iCost", "iCombat", "iMoves", "iWithdrawalProb")),
                         ("140", "15", "3", "40"))
        observatory = self.entry("building", "BUILDING_EXP_ROYAL_OBSERVATORY")
        self.assertEqual((observatory.findtext("iCost"),
                          observatory.findtext("CommerceModifiers/iCommerce[2]"),
                          observatory.findtext("CommerceChanges/iCommerce[3]")),
                         ("120", "35", "2"))
        self.assertEqual(observatory.findtext("SpecialistCounts/SpecialistCount/iSpecialistCount"), "2")
        cabildo = self.entry("building", "BUILDING_EXP_REPUBLICAN_CABILDO")
        experience = cabildo.find("DomainFreeExperiences/DomainFreeExperience")
        self.assertEqual((experience.findtext("DomainType"), experience.findtext("iExperience")), ("DOMAIN_LAND", "2"))

    def test_reviewed_art_repairs_match_exact_inputs_and_outputs(self):
        import hashlib
        for package in self.document["packages"]:
            for repair in package.get("repairs", []):
                with self.subTest(package=package["id"], target=repair["target"]):
                    source = (ASSETS / repair["source"]).read_bytes()
                    current = (ASSETS / repair["target"]).read_bytes()
                    self.assertEqual(hashlib.sha256(source).hexdigest(), repair["sha256"])
                    if "prepared_sha256" in repair:
                        self.assertEqual(hashlib.sha256(current).hexdigest(), repair["prepared_sha256"])
                    else:
                        expected = source
                        if "kfm_model" in repair:
                            expected = retarget_kfm_model(source, **repair["kfm_model"])
                        if "portrait_resize" in repair:
                            expected = resize_portrait_button(source, **repair["portrait_resize"])
                        if repair.get("dds_to_tga"):
                            expected = dds_to_tga(source)
                        self.assertEqual(current, expected)

    def test_david_package_is_a_single_veteran_bonus_with_copper_or_iron(self):
        trait = self.entry("trait", "TRAIT_EXP_DAVID")
        self.assertEqual((trait.findtext("iVeteranGarrisonCulture"), trait.findtext("iVeteranGarrisonHappiness"),
                          trait.findtext("iVeteranGarrisonProductionModifier"),
                          trait.findtext("iVeteranGarrisonMinLevel"),
                          trait.findtext("iDomesticGreatGeneralRateModifier")), ("3", "2", "25", "3", "50"))
        unit = self.entry("unit", "UNIT_EXP_GIBBOR_ROYAL_RETAINER")
        self.assertEqual((unit.findtext("iCost"), unit.findtext("iCityAttack"), unit.findtext("iHillsDefense")),
                         ("40", "25", "25"))
        self.assertEqual(unit.findtext("BonusType"), "NONE")
        self.assertEqual([n.text for n in unit.findall("PrereqBonuses/BonusType")],
                         ["BONUS_COPPER", "BONUS_IRON", "NONE", "NONE"])
        citadel = self.entry("building", "BUILDING_EXP_ROYAL_CITADEL")
        self.assertEqual((citadel.findtext("iCost"), citadel.findtext("ObsoleteTech")), ("50", "TECH_RIFLING"))
        self.assertFalse(citadel.findall("SpecialistCounts/SpecialistCount"))
        experience = citadel.find("DomainFreeExperiences/DomainFreeExperience")
        self.assertEqual((experience.findtext("DomainType"), experience.findtext("iExperience")),
                         ("DOMAIN_LAND", "2"))

    def test_coastal_trade_package_is_capped_and_preserves_transport_role(self):
        trait = self.entry("trait", "TRAIT_EXP_HIRAM")
        self.assertEqual(trait.findtext("iCoastalForeignRouteGold"), "2")
        self.assertEqual(trait.findtext("iCoastalForeignRouteGoldCap"), "8")
        for current in self.live["trait"].iter("TraitInfo"):
            if current.findtext("Type") != "TRAIT_EXP_HIRAM":
                self.assertEqual(current.findtext("iCoastalForeignRouteGold", "0"), "0")
                self.assertEqual(current.findtext("iCoastalForeignRouteGoldCap", "0"), "0")
        ship = self.entry("unit", "UNIT_EXP_TYRIAN_MERCHANT_GALLEY")
        self.assertEqual(tuple(ship.findtext(tag) for tag in ("iCost", "iMoves", "iCombat", "iCargo")),
                         ("45", "3", "2", "3"))
        parent = self.entry("unit", "UNIT_GALLEY", original=True)
        for tag in ("SpecialCargo", "DomainCargo", "TerrainImpassables"):
            self.assertEqual(canonical(ship.find(tag)), canonical(parent.find(tag)))
        house = self.entry("building", "BUILDING_EXP_TYRIAN_COUNTING_HOUSE")
        self.assertEqual((house.findtext("iCost"), house.findtext("iTradeRoutes"),
                          house.findtext("iForeignTradeRouteModifier")), ("120", "1", "25"))


if __name__ == "__main__":
    unittest.main()
