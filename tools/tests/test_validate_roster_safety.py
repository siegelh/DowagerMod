from __future__ import annotations

import importlib.util
import hashlib
import shutil
import struct
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "validate_roster_safety.py"
SPEC = importlib.util.spec_from_file_location("roster_validator", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class RosterValidatorTests(unittest.TestCase):
    def test_city_build_condition_is_a_typed_enum_not_a_global_reference_exception(self) -> None:
        validator = object.__new__(MODULE.Validator)
        validator.root = SCRIPT.parent.parent
        path = validator.root / "fixture.xml"
        validator.xml_files = [path]
        validator.changed = {"fixture.xml"}
        validator.definitions = lambda: ({"RIVER_NORTH"}, {})
        validator.old_leaf_values = lambda _: set()
        validator.old_info_types = lambda _: set()
        for value in ("NONE", "RIVER_OR_IRRIGATED", "DESERT_WITH_ROAD", "RIVER_BAD"):
            with self.subTest(value=value):
                validator.errors = []
                validator.parse = lambda _: ET.fromstring(
                    f"<Root><CityBuildCondition>{value}</CityBuildCondition></Root>")
                validator.validate_references()
                self.assertEqual(len(validator.errors), int(value == "RIVER_BAD"))
        validator.errors = []
        validator.parse = lambda _: ET.fromstring("<Root><RiverType>RIVER_OR_IRRIGATED</RiverType></Root>")
        validator.validate_references()
        self.assertEqual(len(validator.errors), 1)
        self.assertIn("undefined InfoType", validator.errors[0])

    def test_only_newly_added_text_keys_can_introduce_duplicates(self) -> None:
        validator = object.__new__(MODULE.Validator)
        validator.root = SCRIPT.parent.parent
        stock = validator.root / "stock.xml"
        override = validator.root / "override.xml"

        def entry(key: str) -> ET.Element:
            return ET.fromstring(f"<TEXT><Tag>{key}</Tag><English>text</English></TEXT>")

        catalog = {
            "TXT_KEY_INHERITED": [(stock, entry("TXT_KEY_INHERITED")), (override, entry("TXT_KEY_INHERITED"))],
            "TXT_KEY_NEW": [(stock, entry("TXT_KEY_NEW")), (override, entry("TXT_KEY_NEW"))],
        }
        validator.text_catalog = lambda: (catalog, {stock, override})
        validator.changed = {"override.xml"}
        validator.old_text_keys = lambda path: {"TXT_KEY_INHERITED"} if path == "override.xml" else set()
        validator.old_leaf_values = lambda _: set()
        validator.xml_files = []
        validator.parse = lambda _: None
        validator.errors = []
        validator.validate_localization()
        self.assertEqual(len(validator.errors), 1)
        self.assertIn("TXT_KEY_NEW is duplicated", validator.errors[0])

    def test_reviewed_names_do_not_skip_real_dependencies_or_changed_models(self) -> None:
        validator = object.__new__(MODULE.Validator)
        payload = b"DP_N5.nif\x00real.dds\x00real.tga\x00missing.nif\x00"
        validator._reviewed_internal_names = {hashlib.sha256(payload).hexdigest(): {"DP_N5.nif"}}
        self.assertEqual(validator.embedded_dependencies(payload), ["real.dds", "real.tga", "missing.nif"])
        self.assertIn("DP_N5.nif", validator.embedded_dependencies(payload + b"changed"))

    def test_button_atlas_is_split_without_empty_sentinel(self) -> None:
        self.assertEqual(
            MODULE.Validator.button_parts(",Art/a.dds,Art/atlas.dds,2,3"),
            ["Art/a.dds", "Art/atlas.dds", "2", "3"],
        )

    def test_malformed_standalone_button_is_rejected(self) -> None:
        self.assertTrue(
            MODULE.Validator.is_malformed_standalone_button(",Art/a.dds")
        )
        self.assertFalse(
            MODULE.Validator.is_malformed_standalone_button("Art/a.dds")
        )
        self.assertFalse(
            MODULE.Validator.is_malformed_standalone_button(
                ",Art/a.dds,Art/atlas.dds,2,3"
            )
        )

    def test_format_token_pattern_handles_civ4_tokens(self) -> None:
        text = "%s1 founded %D2_Change%% cities for {player}"
        self.assertEqual(
            MODULE.TOKEN_RE.findall(text),
            ["%s1", "%D2_Change", "%%", "{player}"],
        )

    def test_dds_header_rejects_non_power_of_two_dimensions(self) -> None:
        scratch = Path(__file__).resolve().parent / ".validator-test.dds"
        data = bytearray(128)
        data[:4] = b"DDS "
        struct.pack_into("<I", data, 4, 124)
        struct.pack_into("<II", data, 12, 63, 64)
        struct.pack_into("<II", data, 76, 32, 0x4)
        data[84:88] = b"DXT5"
        scratch.write_bytes(data)
        try:
            validator = object.__new__(MODULE.Validator)
            validator.root = Path(__file__).resolve().parents[2]
            validator.errors = []
            validator.validate_dds(scratch)
            self.assertTrue(any("powers of two" in error for error in validator.errors))
        finally:
            scratch.unlink(missing_ok=True)

    def test_art_resolver_includes_inherited_base_assets(self) -> None:
        scratch = Path(__file__).resolve().parent / ".resolver-fixture"
        inherited = scratch / "Assets"
        target = inherited / "Art" / "Interface" / "StockAtlas.dds"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"stock")
        try:
            validator = object.__new__(MODULE.Validator)
            validator.asset_layers = (scratch / "BTS", inherited)
            validator._case_maps = {}
            self.assertEqual(
                validator.resolve_art("Art/Interface/StockAtlas.dds"),
                target,
            )
        finally:
            shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
