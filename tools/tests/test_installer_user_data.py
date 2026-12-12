from __future__ import annotations

import stat
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "CoreFiles"))

import install  # noqa: E402


class InstallerUserDataTests(unittest.TestCase):
    def test_cleanup_removes_readonly_tree_and_preserves_user_state(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            user_data = Path(temp_dir)
            saves = user_data / "Saves"
            saves.mkdir()
            save = saves / "campaign.CivBeyondSwordSave"
            save.write_bytes(b"save")
            ini = user_data / "CivilizationIV.ini"
            ini.write_text("DisableCaching = 1\n", encoding="utf-8")

            cache = user_data / "CustomAssets" / "xml"
            cache.mkdir(parents=True)
            stale = cache / "stale.xml"
            stale.write_text("<stale />\n", encoding="utf-8")
            stale.chmod(stat.S_IREAD)
            cache.chmod(stat.S_IREAD)

            install.clean_user_data(user_data)

            self.assertFalse((user_data / "CustomAssets").exists())
            self.assertEqual(save.read_bytes(), b"save")
            self.assertEqual(
                ini.read_text(encoding="utf-8"),
                "DisableCaching = 1\n",
            )

    def test_log_settings_turn_off_slow_logs_and_keep_python_errors(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            user_data = Path(temp_dir)
            ini = user_data / "CivilizationIV.ini"
            ini.write_text(
                "[DEBUG]\nLoggingEnabled = 0\nSynchLog = 1\nRandLog = 1\nMessageLog = 0\nAutorun = 0\n",
                encoding="utf-8",
            )

            install.ensure_log_settings(user_data)

            self.assertEqual(
                ini.read_text(encoding="utf-8"),
                "[DEBUG]\nLoggingEnabled = 1\nSynchLog = 0\nRandLog = 0\nMessageLog = 0\nAutorun = 0\n",
            )

    def test_log_settings_leave_missing_keys_alone(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            user_data = Path(temp_dir)
            ini = user_data / "CivilizationIV.ini"
            ini.write_text("[CONFIG]\nDisableCaching = 1\n", encoding="utf-8")

            install.ensure_log_settings(user_data)

            self.assertEqual(ini.read_text(encoding="utf-8"), "[CONFIG]\nDisableCaching = 1\n")


if __name__ == "__main__":
    unittest.main()
