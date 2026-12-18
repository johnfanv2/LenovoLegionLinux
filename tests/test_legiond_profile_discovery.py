"""Verify legiond platform-profile provider discovery and state parsing.

Compiles the real extra/service/legiond/modules/powerstate.c against temporary
sysfs trees to verify that legiond prefers mainline lenovo-wmi-gamezone over
other providers (including ideapad-laptop and lenovo-legion), falls back to
lenovo-legion and /sys/firmware/acpi/platform_profile, and maps custom and
max-power modes cleanly.
"""

import subprocess
import tempfile
import unittest
from pathlib import Path

LEGIOND_DIR = Path(__file__).resolve().parents[1] / "extra/service/legiond"

HARNESS_C = r"""
#include <assert.h>
#include <limits.h>
#include <stdio.h>
#include <string.h>

static char test_ac_path[PATH_MAX];
static char test_ac_alt_path[PATH_MAX];
static char test_profile_path[PATH_MAX];
static char test_class_dir[PATH_MAX];

#define ac_path test_ac_path
#define ac_path_alt test_ac_alt_path
#define profile_path test_profile_path
#define profile_class_dir test_class_dir

#include "modules/powerstate.c"

int main(int argc, char **argv)
{
	if (argc != 5) {
		fprintf(stderr, "usage: %s <class_dir> <fallback_profile> <ac> <ac_alt>\n", argv[0]);
		return 2;
	}
	snprintf(test_class_dir, sizeof(test_class_dir), "%s", argv[1]);
	snprintf(test_profile_path, sizeof(test_profile_path), "%s", argv[2]);
	snprintf(test_ac_path, sizeof(test_ac_path), "%s", argv[3]);
	snprintf(test_ac_alt_path, sizeof(test_ac_alt_path), "%s", argv[4]);

	char resolved[PATH_MAX];
	const char *chosen = resolve_profile_path(resolved, sizeof(resolved));
	POWER_STATE st = get_powerstate();
	printf("chosen=%s\nstate=%d\n", chosen, (int)st);
	return 0;
}
"""


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class LegiondProfileDiscoveryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        src = Path(cls._tmp.name) / "harness.c"
        cls.binary = Path(cls._tmp.name) / "harness"
        src.write_text(HARNESS_C, encoding="utf-8")
        subprocess.run(
            [
                "gcc",
                "-O2",
                "-std=gnu2x",
                "-Wall",
                "-Wextra",
                "-Werror",
                f"-I{LEGIOND_DIR}",
                str(src),
                "-o",
                str(cls.binary),
            ],
            check=True,
        )

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def run_probe(self, class_dir: Path, fallback: Path, ac: Path, ac_alt: Path):
        out = subprocess.check_output(
            [str(self.binary), str(class_dir), str(fallback), str(ac), str(ac_alt)],
            text=True,
        )
        kv = dict(line.split("=", 1) for line in out.strip().splitlines() if "=" in line)
        return kv["chosen"], int(kv["state"])

    def test_prefers_mainline_lenovo_wmi_gamezone_custom_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            class_dir = root / "class"
            _write(class_dir / "platform-profile-0/name", "ideapad-laptop\n")
            _write(class_dir / "platform-profile-0/profile", "balanced\n")
            _write(class_dir / "platform-profile-1/name", "lenovo-legion\n")
            _write(class_dir / "platform-profile-1/profile", "performance\n")
            _write(class_dir / "platform-profile-2/name", "lenovo-wmi-gamezone\n")
            _write(class_dir / "platform-profile-2/profile", "custom\n")
            fallback = _write(root / "acpi/platform_profile", "balanced\n")
            ac = _write(root / "ac/online", "1\n")

            chosen, state = self.run_probe(class_dir, fallback, ac, root / "missing_ac")
            self.assertEqual(chosen, str(class_dir / "platform-profile-2/profile"))
            self.assertEqual(state, 4)  # P_AC_BP (custom on AC)

    def test_falls_back_to_lenovo_legion_then_acpi(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            class_dir = root / "class"
            _write(class_dir / "platform-profile-0/name", "amd-pmf\n")
            _write(class_dir / "platform-profile-0/profile", "balanced\n")
            _write(class_dir / "platform-profile-1/name", "lenovo-legion\n")
            _write(class_dir / "platform-profile-1/profile", "max-power\n")
            fallback = _write(root / "acpi/platform_profile", "balanced\n")
            ac = _write(root / "ac/online", "0\n")

            chosen, state = self.run_probe(class_dir, fallback, ac, root / "missing_ac")
            self.assertEqual(chosen, str(class_dir / "platform-profile-1/profile"))
            self.assertEqual(state, 9)  # P_BAT_E (max-power on battery)

            chosen2, state2 = self.run_probe(root / "empty_class", fallback, ac, root / "missing_ac")
            self.assertEqual(chosen2, str(fallback))
            self.assertEqual(state2, 3)  # P_BAT_B (balanced on battery)


if __name__ == "__main__":
    unittest.main()
