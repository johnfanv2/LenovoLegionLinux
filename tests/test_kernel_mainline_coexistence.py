"""Check mainline lenovo-wmi coexistence rules in kernel_module/legion-laptop.c.

Compiles the pure coexistence decision helpers directly from legion-laptop.c
against minimal stubs and verifies:
- MODULE_SOFTDEP loads mainline Lenovo WMI/IdeaPad drivers first.
- GameZone method block and fan event WMI block yield to mainline when
  CONFIG_LENOVO_WMI_GAMEZONE / CONFIG_LENOVO_WMI_EVENTS are enabled, while
  preserving legacy behavior on older kernels and honoring bind_gamezone_wmi=1.
- platform_profile registration yields to mainline lenovo-wmi-gamezone on
  GameZone WMI models, stays active on EC-only models and older kernels, and
  honors enable_platformprofile=0 and force_platformprofile=1.
"""

import re
import subprocess
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "kernel_module/legion-laptop.c"


def extract_function(source, name):
    match = re.search(r"^static\s+[\w\s*]+\b" + name + r"\s*\([^;{}]*\)\s*\{", source, re.M)
    assert match is not None, name
    end = source.index("\n}", match.end()) + len("\n}")
    return source[match.start() : end]


HARNESS_C = r"""
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>

enum access_method {
	ACCESS_METHOD_NO_ACCESS = 0,
	ACCESS_METHOD_EC = 1,
	ACCESS_METHOD_ACPI = 2,
	ACCESS_METHOD_WMI = 3,
};

struct model_config {
	bool leave_gamezone_wmi_unbound;
};

__FUNCTIONS__

int main(void)
{
	struct model_config opt_in = { .leave_gamezone_wmi_unbound = true };
	struct model_config normal = { .leave_gamezone_wmi_unbound = false };

	/* Model-level opt-in always leaves GameZone unbound, even on old kernels. */
	assert(legion_should_leave_gamezone_unbound(&opt_in, false, false));
	assert(legion_should_leave_gamezone_unbound(&opt_in, false, true));
	assert(legion_should_leave_gamezone_unbound(&opt_in, true, true));

	/* Normal model: bind on old kernel, yield on mainline unless forced. */
	assert(!legion_should_leave_gamezone_unbound(&normal, false, false));
	assert(legion_should_leave_gamezone_unbound(&normal, true, false));
	assert(!legion_should_leave_gamezone_unbound(&normal, true, true));
	assert(legion_should_leave_gamezone_unbound(NULL, true, false));
	assert(!legion_should_leave_gamezone_unbound(NULL, false, false));

	/* Fan event WMI yields only when mainline lenovo-wmi-events is enabled. */
	assert(!legion_should_leave_fan_event_unbound(false, false));
	assert(legion_should_leave_fan_event_unbound(true, false));
	assert(!legion_should_leave_fan_event_unbound(true, true));

	/* platform_profile registration matrix. */
	/* Explicitly disabled always skips. */
	assert(!legion_should_register_platform_profile(false, false, false, ACCESS_METHOD_WMI, true));
	assert(!legion_should_register_platform_profile(false, true, true, ACCESS_METHOD_WMI, true));

	/* Models with no powermode access never register. */
	assert(!legion_should_register_platform_profile(true, true, false, ACCESS_METHOD_NO_ACCESS, false));

	/* Old kernel (< 6.17, mainline_gamezone=false): always registers on WMI & EC. */
	assert(legion_should_register_platform_profile(true, false, false, ACCESS_METHOD_WMI, true));
	assert(legion_should_register_platform_profile(true, false, false, ACCESS_METHOD_EC, false));

	/* Mainline kernel (>= 6.17, mainline_gamezone=true):
	 * - WMI model with GameZone GUID yields by default.
	 * - force_platformprofile=1 overrides and registers anyway.
	 * - EC-only model (or WMI without GameZone GUID) still registers.
	 */
	assert(!legion_should_register_platform_profile(true, false, true, ACCESS_METHOD_WMI, true));
	assert(legion_should_register_platform_profile(true, true, true, ACCESS_METHOD_WMI, true));
	assert(legion_should_register_platform_profile(true, false, true, ACCESS_METHOD_EC, false));
	assert(legion_should_register_platform_profile(true, false, true, ACCESS_METHOD_EC, true));
	assert(legion_should_register_platform_profile(true, false, true, ACCESS_METHOD_WMI, false));

	return 0;
}
"""


NOTIFY_HARNESS_C = r"""
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>

#define KERNEL_VERSION(a, b, c) (((a) << 16) + ((b) << 8) + (c))
#define LINUX_VERSION_CODE KERNEL_VERSION(6, 14, 0)
#define pr_info(...) do { } while (0)

struct device {
	int unused;
};

static bool enable_platformprofile = true;
static int notified;

static void platform_profile_notify(struct device *dev)
{
	assert(dev != NULL);
	notified++;
}

__FUNCTIONS__

int main(void)
{
	struct device dev = { 0 };

	legion_platform_profile_notify(NULL);
	assert(notified == 0);

	legion_platform_profile_notify(&dev);
	assert(notified == 1);

	enable_platformprofile = false;
	legion_platform_profile_notify(&dev);
	assert(notified == 1);

	return 0;
}
"""


class KernelMainlineCoexistenceTest(unittest.TestCase):
    def test_coexistence_decision_helpers(self):
        source = SOURCE.read_text(encoding="utf-8")
        functions = "\n\n".join(
            extract_function(source, name)
            for name in (
                "legion_should_leave_gamezone_unbound",
                "legion_should_leave_fan_event_unbound",
                "legion_should_register_platform_profile",
            )
        )
        code = HARNESS_C.replace("__FUNCTIONS__", functions)
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "harness.c"
            binary = Path(tmp) / "harness"
            src.write_text(code, encoding="utf-8")
            subprocess.run(
                ["gcc", "-std=gnu11", "-Wall", "-Wextra", "-Werror", str(src), "-o", str(binary)],
                check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_platform_profile_notify_skips_missing_device(self):
        """When registration yields to mainline, priv->ppdev stays NULL.

        powermode_store() still calls legion_platform_profile_notify() with it,
        which must not reach platform_profile_notify(NULL) (kernel oops seen on
        LOQ 15IAX9E with mainline lenovo-wmi-gamezone).
        """
        source = SOURCE.read_text(encoding="utf-8")
        # The signature sits inside #if/#else, so take the body and attach the
        # >= 6.14 signature (the only variant that receives a device).
        marker = "static void legion_platform_profile_notify(void)\n#endif\n{"
        body_start = source.index(marker) + len(marker) - 1
        body_end = source.index("\n}", body_start) + len("\n}")
        function = "static void legion_platform_profile_notify(struct device *dev)\n" + source[body_start:body_end]
        code = NOTIFY_HARNESS_C.replace("__FUNCTIONS__", function)
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "notify_harness.c"
            binary = Path(tmp) / "notify_harness"
            src.write_text(code, encoding="utf-8")
            subprocess.run(
                ["gcc", "-std=gnu11", "-Wall", "-Wextra", "-Werror", str(src), "-o", str(binary)],
                check=True,
            )
            subprocess.run([str(binary)], check=True)

    def test_softdep_and_guards_present(self):
        source = SOURCE.read_text(encoding="utf-8")
        self.assertIn(
            'MODULE_SOFTDEP("pre: ideapad_laptop lenovo_wmi_gamezone '
            'lenovo_wmi_other lenovo_wmi_events lenovo_wmi_capdata");',
            source,
        )
        self.assertIn("IS_ENABLED(CONFIG_LENOVO_WMI_GAMEZONE)", source)
        self.assertIn("IS_ENABLED(CONFIG_LENOVO_WMI_EVENTS)", source)

        pp_exit = extract_function(source, "legion_platform_profile_exit")
        self.assertIn("if (!priv->platform_profile_registered)", pp_exit)

        wmi_notify = extract_function(source, "legion_wmi_notify")
        self.assertIn("if (priv && priv->platform_profile_registered)", wmi_notify)


if __name__ == "__main__":
    unittest.main()
