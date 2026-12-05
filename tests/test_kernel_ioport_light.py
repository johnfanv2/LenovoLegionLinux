"""Check WMAF lighting byte encoding/decoding and M1CN IO-port config.

On M1CN48WW (Legion Slim 7 16APH8, 82Y4), DSDT GLT1/SLT2 Case 0x05 reads and
writes 1-bit EC0.ICON via Current_State_Type (get byte 0, set byte 1) with
byte 2 ignored, while Case 0x03 (Y-logo) is omitted from LTT0/LTT1/GLT1/SLT2.
Models with ioport_light_uses_state_byte use that state-byte layout instead
of the legacy brightness byte 1/2 layout.

No module is loaded and no WMI calls are made. The decode/encode helpers are
compiled from the driver source against stubs, and model configs and sysfs
callbacks are checked textually.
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
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

typedef uint8_t u8;

#define pr_info(...) ((void)0)
#define clamp(val, lo, hi) ((val) < (lo) ? (lo) : ((val) > (hi) ? (hi) : (val)))

__DEFINES__

struct model_config {
	bool ioport_light_uses_state_byte;
};

__FUNCTIONS__

int main(void) {
	struct model_config state_byte = { .ioport_light_uses_state_byte = true };
	struct model_config legacy = { .ioport_light_uses_state_byte = false };
	u8 out[3];

	/* M1CN state-byte IO-port light: result[0] (0/1) on get, byte 1 on set. */
	assert(legion_wmi_light_decode(&state_byte, LIGHT_ID_IOPORT, 0, 1,
				       (const u8[2]){ 0, 0 }) == 0);
	assert(legion_wmi_light_decode(&state_byte, LIGHT_ID_IOPORT, 0, 1,
				       (const u8[2]){ 1, 0 }) == 1);
	legion_wmi_light_encode(&state_byte, LIGHT_ID_IOPORT, 0, 1, 0, out);
	assert(out[0] == LIGHT_ID_IOPORT && out[1] == 0 && out[2] == 0);
	legion_wmi_light_encode(&state_byte, LIGHT_ID_IOPORT, 0, 1, 1, out);
	assert(out[0] == LIGHT_ID_IOPORT && out[1] == 1 && out[2] == 0);
	legion_wmi_light_encode(&state_byte, LIGHT_ID_IOPORT, 0, 1, 2, out);
	assert(out[0] == LIGHT_ID_IOPORT && out[1] == 1 && out[2] == 0);

	/* Legacy IO-port light keeps result[1] decode and byte 2 encode. */
	assert(legion_wmi_light_decode(&legacy, LIGHT_ID_IOPORT, 0, 2,
				       (const u8[2]){ 0, 1 }) == 1);
	assert(legion_wmi_light_decode(&legacy, LIGHT_ID_IOPORT, 0, 2,
				       (const u8[2]){ 0, 2 }) == 2);
	assert(legion_wmi_light_decode(&legacy, LIGHT_ID_IOPORT, 1, 2,
				       (const u8[2]){ 0, 0 }) == -ENODEV);
	legion_wmi_light_encode(&legacy, LIGHT_ID_IOPORT, 0, 2, 1, out);
	assert(out[0] == LIGHT_ID_IOPORT && out[1] == 1 && out[2] == 1);

	/* Y-logo keeps EC 1 = ON / 2 = OFF convention. */
	assert(legion_wmi_light_decode(&state_byte, LIGHT_ID_YLOGO, 0, 1,
				       (const u8[2]){ 1, 0 }) == 1);
	assert(legion_wmi_light_decode(&state_byte, LIGHT_ID_YLOGO, 0, 1,
				       (const u8[2]){ 2, 0 }) == 0);
	legion_wmi_light_encode(&state_byte, LIGHT_ID_YLOGO, 0, 1, 1, out);
	assert(out[0] == LIGHT_ID_YLOGO && out[1] == 1 && out[2] == 0);
	legion_wmi_light_encode(&state_byte, LIGHT_ID_YLOGO, 0, 1, 0, out);
	assert(out[0] == LIGHT_ID_YLOGO && out[1] == 2 && out[2] == 0);

	/* Keyboard backlight keeps 1..3 brightness offset in result[1]/byte 2. */
	assert(legion_wmi_light_decode(&state_byte, LIGHT_ID_KEYBOARD, 1, 3,
				       (const u8[2]){ 0, 1 }) == 0);
	assert(legion_wmi_light_decode(&state_byte, LIGHT_ID_KEYBOARD, 1, 3,
				       (const u8[2]){ 0, 3 }) == 2);
	legion_wmi_light_encode(&state_byte, LIGHT_ID_KEYBOARD, 1, 3, 2, out);
	assert(out[0] == LIGHT_ID_KEYBOARD && out[1] == 1 && out[2] == 3);

	printf("ok\n");
	return 0;
}
"""


class KernelIoportLightTest(unittest.TestCase):
    def test_wmi_light_encode_decode(self):
        source = SOURCE.read_text()
        defines = "\n".join(
            match.group(0)
            for match in re.finditer(r"^#define LIGHT_ID_\w+ .*$", source, re.M)
        )
        functions = "\n\n".join(
            function(source, name)
            for name in ("legion_wmi_light_decode", "legion_wmi_light_encode")
        )
        code = HARNESS_C.replace("__DEFINES__", defines).replace(
            "__FUNCTIONS__", functions
        )
        with tempfile.TemporaryDirectory() as directory:
            src = Path(directory, "harness.c")
            binary = Path(directory, "harness")
            src.write_text(code)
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

    def test_only_m1cn_uses_state_byte_and_skips_ylogo(self):
        source = SOURCE.read_text()
        configs = re.findall(
            r"^static const struct model_config (\w+) = \{(?:(?!^\};).)*?\.ioport_light_uses_state_byte",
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
        self.assertIn(".ioport_light_uses_state_byte = true,", m1cn[0])
        self.assertIn(".skip_ylogo_light = true,", m1cn[0])
        self.assertNotIn(".skip_ioport_light", m1cn[0])

    def test_cdev_callbacks_use_light_priv(self):
        source = SOURCE.read_text()
        for name in (
            "legion_wmi_cdev_brightness_get",
            "legion_wmi_cdev_brightness_set",
        ):
            fn = function(source, name)
            self.assertIn("light_ins->priv", fn)
            self.assertNotIn("kbd_bl.led", fn)


if __name__ == "__main__":
    unittest.main()
