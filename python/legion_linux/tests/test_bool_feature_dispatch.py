"""Regression tests for BoolFileFeature.set_str_value dispatch (#687)."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from legion_linux import legion


class BoolFileFeatureSetStrValueTest(unittest.TestCase):
    def _make_linked_battery_features(self, root: Path, conservation_init: str, rapid_init: str):
        ideapad_dir = root / "ideapad"
        legion_dir = root / "legion"
        ideapad_dir.mkdir(parents=True, exist_ok=True)
        legion_dir.mkdir(parents=True, exist_ok=True)
        conservation_file = ideapad_dir / "conservation_mode"
        rapid_file = legion_dir / "rapidcharge"
        conservation_file.write_text(conservation_init, encoding="utf-8")
        rapid_file.write_text(rapid_init, encoding="utf-8")

        with (
            mock.patch.object(legion, "IDEAPAD_SYS_BASEPATH", str(ideapad_dir)),
            mock.patch.object(legion, "LEGION_SYS_BASEPATH", str(legion_dir)),
        ):
            rapid = legion.RapidChargingFeature(None)
            conservation = legion.BatteryConservation(None)
            rapid.batterconservation_feature = conservation
            conservation.rapidcharging_feature = rapid
        return conservation, rapid, conservation_file, rapid_file

    def test_set_feature_enables_conservation_and_disables_rapid_charging(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(legion.Feature, "features", []):
            _, _, conservation_file, rapid_file = self._make_linked_battery_features(Path(tmp), "0", "1")
            self.assertTrue(legion.Feature.set_feature_to_str_value("BatteryConservation", ["1"]))
            self.assertEqual(conservation_file.read_text(encoding="utf-8"), "1")
            self.assertEqual(rapid_file.read_text(encoding="utf-8"), "0")

    def test_set_feature_enables_rapid_charging_and_disables_conservation(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(legion.Feature, "features", []):
            _, _, conservation_file, rapid_file = self._make_linked_battery_features(Path(tmp), "1", "0")
            self.assertTrue(legion.Feature.set_feature_to_str_value("RapidChargingFeature", ["1"]))
            self.assertEqual(conservation_file.read_text(encoding="utf-8"), "0")
            self.assertEqual(rapid_file.read_text(encoding="utf-8"), "1")

    def test_set_feature_accepts_bool_strings_and_rejects_invalid_values(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(legion.Feature, "features", []):
            _, _, conservation_file, rapid_file = self._make_linked_battery_features(Path(tmp), "0", "1")

            with self.assertRaises(ValueError):
                legion.Feature.set_feature_to_str_value("BatteryConservation", ["2"])
            self.assertEqual(conservation_file.read_text(encoding="utf-8"), "0")
            self.assertEqual(rapid_file.read_text(encoding="utf-8"), "1")

            self.assertTrue(legion.Feature.set_feature_to_str_value("BatteryConservation", ["true"]))
            self.assertEqual(conservation_file.read_text(encoding="utf-8"), "1")
            self.assertEqual(rapid_file.read_text(encoding="utf-8"), "0")

            self.assertTrue(legion.Feature.set_feature_to_str_value("BatteryConservation", ["off"]))
            self.assertEqual(conservation_file.read_text(encoding="utf-8"), "0")


if __name__ == "__main__":
    unittest.main()
