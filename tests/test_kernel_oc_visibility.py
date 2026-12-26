"""Check CPU/GPU overclock sysfs toggle visibility rules.

On M1CN48WW (Legion Slim 7 16APH8, 82Y4), the legacy WMAC/WMAD overclock
methods are firmware stubs that always return 0, while GameZone
IsSupportGpuOC returns 5 for userspace NVIDIA clock offsets. Models can set
skip_oc_toggles to hide cpu_oc and gpu_oc while keeping power-limit
attributes visible, and unflagged models hide OC toggles when GameZone
explicitly reports 0.

No module is loaded and no WMI calls are made. The decision helper is
compiled from the driver source against stubs, and model configs and callers
are checked textually.
"""

import re
import subprocess
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "kernel_module/legion-laptop.c"


def function(source, name):
    """Return one top-level C function, brace matched."""
    match = re.search(
        r"^static\s+[\w\s*]+\b" + name + r"\s*\([^;{}]*\)\s*\{", source, re.M
    )
    if not match:
        raise AssertionError(f"could not find {name}()")
    depth = 0
    for index in range(source.index("{", match.end() - 1), len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[match.start() : index + 1]
    raise AssertionError(f"unbalanced braces in {name}()")


HARNESS_C = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdio.h>

struct model_config {
	bool skip_oc_toggles;
};

__FUNCTIONS__

int main(void) {
	struct model_config flagged = { .skip_oc_toggles = true };
	struct model_config unflagged = { .skip_oc_toggles = false };

	/* Flagged models hide both toggles even when IsSupportGpuOC is nonzero. */
	assert(legion_oc_toggle_hidden(&flagged, 0, 1));
	assert(legion_oc_toggle_hidden(&flagged, 0, 5));
	assert(legion_oc_toggle_hidden(&flagged, -19, 0));

	/* Unflagged models hide a toggle only when GameZone succeeds with 0. */
	assert(legion_oc_toggle_hidden(&unflagged, 0, 0));
	assert(!legion_oc_toggle_hidden(&unflagged, 0, 1));
	assert(!legion_oc_toggle_hidden(&unflagged, 0, 5));
	assert(!legion_oc_toggle_hidden(&unflagged, -5, 0));
	assert(!legion_oc_toggle_hidden(&unflagged, -19, 0));

	printf("ok\n");
	return 0;
}
"""


class KernelOcVisibilityTest(unittest.TestCase):
    def test_oc_toggle_hidden_logic(self):
        source = SOURCE.read_text()
        body = function(source, "legion_oc_toggle_hidden")
        with tempfile.TemporaryDirectory() as directory:
            src = Path(directory, "harness.c")
            binary = Path(directory, "harness")
            src.write_text(HARNESS_C.replace("__FUNCTIONS__", body))
            subprocess.run(
                [
                    "gcc",
                    "-std=gnu11",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    str(src),
                    "-o",
                    str(binary),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            result = subprocess.run(
                [str(binary)], check=True, capture_output=True, text=True
            )
        self.assertEqual(result.stdout.strip(), "ok")

    def test_only_m1cn_opts_in_and_keeps_power_limits(self):
        source = SOURCE.read_text()
        configs = re.findall(
            r"^static const struct model_config (\w+) = \{(?:(?!^\};).)*?\.skip_oc_toggles",
            source,
            re.M | re.S,
        )
        self.assertEqual(configs, ["model_m1cn"])

        m1cn = re.search(
            r"^static const struct model_config model_m1cn = \{.*?^\};",
            source,
            re.M | re.S,
        )
        self.assertIsNotNone(m1cn)
        assert m1cn is not None
        self.assertIn(".skip_oc_toggles = true,", m1cn[0])
        self.assertNotIn(".skip_oc_controls", m1cn[0])
        self.assertNotIn(".skip_unusable_oc_attrs", m1cn[0])

    def test_visibility_callback_checks_oc_toggles_and_queries(self):
        source = SOURCE.read_text()
        visibility = function(source, "legion_sysfs_is_visible")
        self.assertIn("legion_oc_toggle_hidden(", visibility)
        self.assertIn("WMI_METHOD_ID_ISSUPPORTCPUOC", visibility)
        self.assertIn("WMI_METHOD_ID_ISSUPPORTGPUOC", visibility)


if __name__ == "__main__":
    unittest.main()
