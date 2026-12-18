import tempfile
import unittest
from pathlib import Path
from unittest import mock

from legion_linux import legion


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class MainlineBackendDiscoveryTest(unittest.TestCase):
    def test_platform_profile_prefers_mainline_gamezone_over_others(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            class_dir = root / "class"
            # Put ideapad-laptop first alphabetically to prove selection is by name, not order.
            _write(class_dir / "platform-profile-0" / "name", "ideapad-laptop\n")
            _write(class_dir / "platform-profile-0" / "profile", "balanced\n")
            _write(class_dir / "platform-profile-0" / "choices", "low-power balanced performance\n")

            _write(class_dir / "platform-profile-1" / "name", "lenovo-legion\n")
            _write(class_dir / "platform-profile-1" / "profile", "balanced\n")
            _write(class_dir / "platform-profile-1" / "choices", "low-power balanced performance custom\n")

            _write(class_dir / "platform-profile-2" / "name", "lenovo-wmi-gamezone\n")
            _write(class_dir / "platform-profile-2" / "profile", "custom\n")
            _write(
                class_dir / "platform-profile-2" / "choices",
                "low-power balanced performance max-power custom\n",
            )

            acpi_prof = _write(root / "acpi/platform_profile", "balanced\n")
            acpi_choices = _write(root / "acpi/platform_profile_choices", "balanced performance\n")

            with (
                mock.patch.object(legion, "PLATFORM_PROFILE_CLASS_DIR", str(class_dir)),
                mock.patch.object(legion, "LEGION_SYS_BASEPATH", str(root / "legion")),
                mock.patch.object(legion, "PLATFORM_PROFILE_ACPI_PATH", str(acpi_prof)),
                mock.patch.object(legion, "PLATFORM_PROFILE_ACPI_CHOICES_PATH", str(acpi_choices)),
            ):
                feat = legion.PlatformProfileFeature()
                self.assertEqual(feat.filename, str(class_dir / "platform-profile-2" / "profile"))
                self.assertEqual(feat.choices.filename, str(class_dir / "platform-profile-2" / "choices"))
                self.assertEqual(feat.get(), "custom")
                self.assertEqual(
                    [v.value for v in feat.get_values()],
                    ["low-power", "balanced", "performance", "custom", "max-power"],
                )

    def test_platform_profile_falls_back_to_legion_then_other_then_acpi(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            class_dir = root / "class"
            _write(class_dir / "platform-profile-0" / "name", "amd-pmf\n")
            _write(class_dir / "platform-profile-0" / "profile", "balanced\n")
            _write(class_dir / "platform-profile-0" / "choices", "low-power balanced performance\n")

            _write(class_dir / "platform-profile-1" / "name", "lenovo-legion\n")
            _write(class_dir / "platform-profile-1" / "profile", "performance\n")
            _write(class_dir / "platform-profile-1" / "choices", "low-power balanced performance custom\n")

            acpi_prof = _write(root / "acpi/platform_profile", "balanced\n")
            acpi_choices = _write(root / "acpi/platform_profile_choices", "balanced performance\n")

            prof, choices = legion.find_platform_profile_paths(
                class_dir=str(class_dir),
                legion_basepath=str(root / "legion"),
                acpi_profile_path=str(acpi_prof),
                acpi_choices_path=str(acpi_choices),
            )
            self.assertEqual(prof, str(class_dir / "platform-profile-1" / "profile"))
            self.assertEqual(choices, str(class_dir / "platform-profile-1" / "choices"))

            # When class_dir has no providers at all, falls back to legacy /sys/firmware/acpi.
            prof2, choices2 = legion.find_platform_profile_paths(
                class_dir=str(root / "empty_class"),
                legion_basepath=str(root / "legion"),
                acpi_profile_path=str(acpi_prof),
                acpi_choices_path=str(acpi_choices),
            )
            self.assertEqual(prof2, str(acpi_prof))
            self.assertEqual(choices2, str(acpi_choices))

    def test_powerlimit_prefers_mainline_firmware_attributes_with_dynamic_bounds(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fw_dir = root / "firmware-attributes"
            attr_dir = fw_dir / "lenovo-wmi-other-0" / "attributes" / "ppt_pl1_spl"
            _write(attr_dir / "current_value", "90\n")
            _write(attr_dir / "min_value", "35\n")
            _write(attr_dir / "max_value", "160\n")
            _write(attr_dir / "scalar_increment", "5\n")

            legion_dir = root / "legion"
            _write(legion_dir / "cpu_longterm_powerlimit", "75\n")

            with (
                mock.patch.object(legion, "FIRMWARE_ATTRIBUTES_DIR", str(fw_dir)),
                mock.patch.object(legion, "LEGION_SYS_BASEPATH", str(legion_dir)),
            ):
                pl1 = legion.CPULongtermPowerLimit()
                self.assertTrue(pl1.exists())
                self.assertEqual(pl1.filename, str(attr_dir / "current_value"))
                self.assertEqual(pl1.get(), 90)
                self.assertEqual(pl1.get_limits_and_step(), (35, 160, 5))
                pl1.set(110)
                self.assertEqual((attr_dir / "current_value").read_text(encoding="utf-8"), "110")

    def test_powerlimit_falls_back_to_legion_sysfs_when_mainline_unreadable_or_absent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fw_dir = root / "firmware-attributes"
            # Simulate a mainline attribute whose read fails (non-int or OSError)
            attr_dir = fw_dir / "lenovo-wmi-other-0" / "attributes" / "gpu_nv_ctgp"
            _write(attr_dir / "current_value", "invalid\n")

            legion_dir = root / "legion"
            _write(legion_dir / "gpu_ctgp_powerlimit", "115\n")

            with (
                mock.patch.object(legion, "FIRMWARE_ATTRIBUTES_DIR", str(fw_dir)),
                mock.patch.object(legion, "LEGION_SYS_BASEPATH", str(legion_dir)),
            ):
                ctgp = legion.GPUCTGPPowerLimit()
                self.assertTrue(ctgp.exists())
                self.assertEqual(ctgp.filename, str(legion_dir / "gpu_ctgp_powerlimit"))
                self.assertEqual(ctgp.get(), 115)
                self.assertEqual(ctgp.get_limits_and_step(), (0, 200, 1))

    def test_battery_conservation_and_fnlock_fallback_from_ideapad_to_legion(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ideapad_dir = root / "ideapad"
            legion_dir = root / "legion"
            _write(legion_dir / "battery_conservation", "1\n")
            _write(legion_dir / "fn_lock", "0\n")

            with (
                mock.patch.object(legion, "IDEAPAD_SYS_BASEPATH", str(ideapad_dir)),
                mock.patch.object(legion, "LEGION_SYS_BASEPATH", str(legion_dir)),
            ):
                bc = legion.BatteryConservation(None)
                fn = legion.FnLockFeature()
                self.assertEqual(bc.filename, str(legion_dir / "battery_conservation"))
                self.assertTrue(bc.get())
                self.assertEqual(fn.filename, str(legion_dir / "fn_lock"))
                self.assertFalse(fn.get())

            # Once ideapad_acpi exists, it takes precedence over legion_laptop.
            _write(ideapad_dir / "conservation_mode", "0\n")
            with (
                mock.patch.object(legion, "IDEAPAD_SYS_BASEPATH", str(ideapad_dir)),
                mock.patch.object(legion, "LEGION_SYS_BASEPATH", str(legion_dir)),
            ):
                bc2 = legion.BatteryConservation(None)
                self.assertEqual(bc2.filename, str(ideapad_dir / "conservation_mode"))
                self.assertFalse(bc2.get())


if __name__ == "__main__":
    unittest.main()
