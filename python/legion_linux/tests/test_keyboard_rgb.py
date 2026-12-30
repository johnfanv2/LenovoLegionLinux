"""Unit tests for Lenovo Spectrum RGB keyboard library, CLI, and GUI tab.

Uses real golden HID Feature Report 0x07 packets captured from an ITE 8258
(048d:c176) controller plus mocked transports/sysfs trees so no real hardware
is touched.
"""

import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from legion_linux import keyboard_rgb
from legion_linux import legion_cli
from legion_linux.keyboard_rgb import (
    SPECTRUM_DESCRIPTOR_SIGNATURE,
    SPECTRUM_REPORT_ID,
    SPECTRUM_REPORT_SIZE,
    RgbColor,
    SpectrumClockwise,
    SpectrumColorMode,
    SpectrumController,
    SpectrumDirection,
    SpectrumEffectType,
    SpectrumNotFoundError,
    SpectrumOp,
    SpectrumPermissionError,
    SpectrumSpeed,
    build_feature_packet,
    decode_profile_effects,
    discover_spectrum_devices,
    encode_profile_effects,
    group_zone_colors,
    parse_effect_type,
    parse_zone_spec,
)

# Real 0xCC responses captured from ITE 8258 (048d:c176)
PROFILE_1_STATIC_HEX = (
    "07 cc 46 00 01 01 01 01 06 01 0b 02 00 03 00 04 00 05 02 06 00 01 76 00 ff "
    "18 01 00 02 00 03 00 04 00 05 00 06 00 07 00 08 00 09 00 0a 00 0b 00 0c 00 "
    "0d 00 0e 00 0f 00 10 00 11 00 12 00 13 00 14 00 15 00 16 00 17 00 18"
)
PROFILE_2_PULSE_HEX = (
    "07 cc 43 00 02 01 01 01 06 01 04 02 02 03 00 04 04 05 01 06 00 00 "
    "18 01 00 02 00 03 00 04 00 05 00 06 00 07 00 08 00 09 00 0a 00 0b 00 0c 00 "
    "0d 00 0e 00 0f 00 10 00 11 00 12 00 13 00 14 00 15 00 16 00 17 00 18"
)
PROFILE_6_OFF_HEX = (
    "07 cc c0 03 06 01 01 01 06 01 ff 02 00 03 00 04 00 05 00 06 00 00 "
    "1a 01 00 02 00 03 00 04 00 05 00 06 00 07 00 08 00 09 00 0a 00 0b 00 0c 00 "
    "0d 00 0e 00 0f 00 10 00 11 00 12 00 13 00 14 00 15 00 16 00 17 00 18 00 19 00 1a"
)


def _pad_report(hex_str: str) -> bytes:
    raw = bytearray(bytes.fromhex(hex_str))
    raw.extend(b"\x00" * (SPECTRUM_REPORT_SIZE - len(raw)))
    return bytes(raw)


class MockTransport:
    """In-memory fake HidrawTransport for deterministic unit tests."""

    def __init__(self):
        self.path = "/dev/hidraw-mock"
        self.profile = 1
        self.brightness = 5
        self.logo_on = False
        self.compatible = 0
        self.layout_type = 3
        self.profile_reports = {
            1: _pad_report(PROFILE_1_STATIC_HEX),
            2: _pad_report(PROFILE_2_PULSE_HEX),
            6: _pad_report(PROFILE_6_OFF_HEX),
        }
        self.sent_packets = []
        self.closed = False

    def close(self):
        self.closed = True

    def set_feature(self, data: bytes) -> None:
        self.sent_packets.append(bytes(data))
        op = data[1]
        if op == SpectrumOp.SET_BRIGHTNESS:
            self.brightness = data[4]
        elif op == SpectrumOp.SET_PROFILE:
            self.profile = data[4]
        elif op == SpectrumOp.SET_LOGO:
            self.logo_on = data[4] != 0
        elif op == SpectrumOp.SET_EFFECT:
            target_profile = data[4]
            buf = bytearray(SPECTRUM_REPORT_SIZE)
            buf[0] = SPECTRUM_REPORT_ID
            buf[1] = SpectrumOp.GET_EFFECT
            buf[2] = SPECTRUM_REPORT_SIZE & 0xFF
            buf[3] = (SPECTRUM_REPORT_SIZE >> 8) & 0xFF
            buf[4:] = data[4:]
            self.profile_reports[target_profile] = bytes(buf)

    def query(self, op: int, payload: bytes = b"") -> bytes:
        buf = bytearray(SPECTRUM_REPORT_SIZE)
        buf[0] = SPECTRUM_REPORT_ID
        buf[1] = op
        if op == SpectrumOp.COMPATIBILITY:
            buf[2] = 0x01
            buf[4] = self.compatible
            return bytes(buf)
        if op == SpectrumOp.KEY_COUNT:
            buf[2] = self.layout_type
            return bytes(buf)
        if op == SpectrumOp.GET_BRIGHTNESS:
            buf[2] = 0x01
            buf[4] = self.brightness
            return bytes(buf)
        if op == SpectrumOp.GET_PROFILE:
            buf[2] = 0x01
            buf[4] = self.profile
            return bytes(buf)
        if op == SpectrumOp.GET_LOGO:
            buf[2] = 0x01
            buf[4] = 1 if self.logo_on else 0
            return bytes(buf)
        if op == SpectrumOp.GET_EFFECT:
            target = payload[0]
            return self.profile_reports[target]
        raise AssertionError(f"Unexpected query opcode: 0x{op:02x}")


class RgbColorTest(unittest.TestCase):
    def test_hex_parsing_and_formatting(self):
        self.assertEqual(RgbColor.from_hex("#7600ff"), RgbColor(0x76, 0x00, 0xFF))
        self.assertEqual(RgbColor.from_hex("00ff88").to_hex(), "#00FF88")

    def test_invalid_color_inputs(self):
        for bad in ("", "fff", "#zzzzzz", "1234567"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    RgbColor.from_hex(bad)
        with self.assertRaises(ValueError):
            RgbColor(256, 0, 0)
        with self.assertRaises(ValueError):
            RgbColor(-1, 0, 0)
        with self.assertRaises(ValueError):
            RgbColor(True, 0, 0)


class PacketCodecTest(unittest.TestCase):
    def test_decode_golden_profile_1_static(self):
        profile, effects = decode_profile_effects(_pad_report(PROFILE_1_STATIC_HEX))
        self.assertEqual(profile, 1)
        self.assertEqual(len(effects), 1)
        eff = effects[0]
        self.assertEqual(eff.effect_no, 1)
        self.assertEqual(eff.effect_type, SpectrumEffectType.STATIC)
        self.assertEqual(eff.color_mode, SpectrumColorMode.COLOR_LIST)
        self.assertEqual(eff.colors, [RgbColor(0x76, 0x00, 0xFF)])
        self.assertEqual(eff.keycodes, list(range(1, 25)))

    def test_decode_golden_profile_2_pulse(self):
        profile, effects = decode_profile_effects(_pad_report(PROFILE_2_PULSE_HEX))
        self.assertEqual(profile, 2)
        self.assertEqual(len(effects), 1)
        eff = effects[0]
        self.assertEqual(eff.effect_type, SpectrumEffectType.COLOR_PULSE)
        self.assertEqual(eff.speed, SpectrumSpeed.MEDIUM)
        self.assertEqual(eff.direction, SpectrumDirection.LEFT_TO_RIGHT)
        self.assertEqual(eff.color_mode, SpectrumColorMode.RANDOM)
        self.assertEqual(eff.colors, [])
        self.assertEqual(eff.keycodes, list(range(1, 25)))

    def test_decode_golden_profile_6_ignores_0x03c0_header_length(self):
        profile, effects = decode_profile_effects(_pad_report(PROFILE_6_OFF_HEX))
        self.assertEqual(profile, 6)
        self.assertEqual(len(effects), 1)
        self.assertEqual(effects[0].effect_type, SpectrumEffectType.OFF)
        self.assertEqual(effects[0].keycodes, list(range(1, 27)))

    def test_roundtrip_multi_zone_grouping(self):
        zone_colors = {}
        for z in range(1, 13):
            zone_colors[z] = RgbColor(0xFF, 0x00, 0x00)
        for z in range(13, 25):
            zone_colors[z] = RgbColor(0x00, 0x00, 0xFF)
        effects = group_zone_colors(zone_colors)
        self.assertEqual(len(effects), 2)
        payload = encode_profile_effects(5, effects)
        packet = build_feature_packet(SpectrumOp.GET_EFFECT, payload)
        profile, decoded = decode_profile_effects(packet)
        self.assertEqual(profile, 5)
        self.assertEqual(decoded, effects)

    def test_truncated_and_oversized_packets_raise(self):
        with self.assertRaises(ValueError):
            decode_profile_effects(b"\x07\xcc\x00\x00\x01\x01\x01\x01")
        with self.assertRaises(ValueError):
            decode_profile_effects(b"\x01\xcc\x00\x00\x01\x01\x01")
        with self.assertRaises(ValueError):
            build_feature_packet(SpectrumOp.SET_EFFECT, b"\x00" * SPECTRUM_REPORT_SIZE)

    def test_zone_and_effect_parsing(self):
        self.assertEqual(parse_zone_spec("all", 24), list(range(1, 25)))
        self.assertEqual(parse_zone_spec("1,3,5-7,6", 24), [1, 3, 5, 6, 7])
        self.assertEqual(parse_effect_type("Static"), SpectrumEffectType.STATIC)
        for bad in ("", "0", "25", "5-2", "1-3-5", "abc"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    parse_zone_spec(bad, 24)
        with self.assertRaises(ValueError):
            parse_effect_type("unknown-effect")


class DiscoveryTest(unittest.TestCase):
    def test_discover_matches_only_ite_spectrum_descriptor(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Matching Spectrum device
            spec_dir = os.path.join(tmp, "hidraw1", "device")
            os.makedirs(spec_dir)
            with open(os.path.join(spec_dir, "uevent"), "w", encoding="utf-8") as handle:
                handle.write("HID_ID=0003:0000048D:0000C176\nHID_NAME=ITE Tech. Inc. ITE Device(8258)\n")
            with open(os.path.join(spec_dir, "report_descriptor"), "wb") as handle:
                handle.write(b"\x00\x01" + SPECTRUM_DESCRIPTOR_SIGNATURE + b"\x02")

            # Same VID/PID, different descriptor (LampArray)
            lamp_dir = os.path.join(tmp, "hidraw2", "device")
            os.makedirs(lamp_dir)
            with open(os.path.join(lamp_dir, "uevent"), "w", encoding="utf-8") as handle:
                handle.write("HID_ID=0003:0000048D:0000C176\nHID_NAME=ITE Tech. Inc. ITE Device(8258)\n")
            with open(os.path.join(lamp_dir, "report_descriptor"), "wb") as handle:
                handle.write(b"\x05\x59\x09\x01")

            # Different vendor with matching signature
            other_dir = os.path.join(tmp, "hidraw3", "device")
            os.makedirs(other_dir)
            with open(os.path.join(other_dir, "uevent"), "w", encoding="utf-8") as handle:
                handle.write("HID_ID=0003:00001234:00005678\nHID_NAME=Other\n")
            with open(os.path.join(other_dir, "report_descriptor"), "wb") as handle:
                handle.write(SPECTRUM_DESCRIPTOR_SIGNATURE)

            devices = discover_spectrum_devices(tmp)
            self.assertEqual(len(devices), 1)
            self.assertEqual(devices[0].hidraw_path, "/dev/hidraw1")
            self.assertEqual(devices[0].product_id, 0xC176)


class ControllerTest(unittest.TestCase):
    def test_controller_operations(self):
        transport = MockTransport()
        with SpectrumController(transport=transport) as ctrl:
            status = ctrl.get_status()
            self.assertEqual(status.profile, 1)
            self.assertEqual(status.brightness, 5)
            self.assertEqual(status.zone_count, 24)
            self.assertFalse(status.logo_on)

            ctrl.set_brightness(8)
            self.assertEqual(ctrl.get_brightness(), 8)
            ctrl.set_profile(2)
            self.assertEqual(ctrl.get_profile(), 2)
            ctrl.set_logo_status(True)
            self.assertTrue(ctrl.get_logo_status())

            ctrl.set_static_color(RgbColor.from_hex("#112233"), profile=1)
            effects = ctrl.get_profile_effects(1)
            self.assertEqual(len(effects), 1)
            self.assertEqual(effects[0].colors, [RgbColor(0x11, 0x22, 0x33)])

            ctrl.set_effect(
                SpectrumEffectType.COLOR_WAVE,
                profile=2,
                speed=SpectrumSpeed.FAST,
                direction=SpectrumDirection.RIGHT_TO_LEFT,
                clockwise=SpectrumClockwise.NONE,
                color_mode=SpectrumColorMode.RANDOM,
            )
            eff2 = ctrl.get_profile_effects(2)[0]
            self.assertEqual(eff2.effect_type, SpectrumEffectType.COLOR_WAVE)
            self.assertEqual(eff2.speed, SpectrumSpeed.FAST)

            with self.assertRaises(ValueError):
                ctrl.set_brightness(10)
            with self.assertRaises(ValueError):
                ctrl.set_profile(7)
            with self.assertRaises(ValueError):
                ctrl.set_effect(SpectrumEffectType.COLOR_WAVE, color_mode=SpectrumColorMode.COLOR_LIST, colors=[])
        self.assertTrue(transport.closed)


class CliRgbTest(unittest.TestCase):
    def test_cli_status_and_commands_with_mock_controller(self):
        transport = MockTransport()
        controller = SpectrumController(transport=transport)
        with patch.object(legion_cli, "_make_rgb_controller", return_value=controller):
            out = io.StringIO()
            with redirect_stdout(out):
                rc = legion_cli.keyboard_rgb_status(None)
            self.assertEqual(rc, legion_cli.EXIT_OK)
            self.assertIn("Profile: 1", out.getvalue())

            with redirect_stdout(io.StringIO()):
                self.assertEqual(legion_cli.keyboard_rgb_brightness(None, level=7), legion_cli.EXIT_OK)
            self.assertEqual(transport.brightness, 7)

            with redirect_stdout(io.StringIO()):
                self.assertEqual(
                    legion_cli.keyboard_rgb_set_zones(None, assignments=["1-12:ff0000", "13-24:00ff00"], profile=1),
                    legion_cli.EXIT_OK,
                )
            effects = decode_profile_effects(transport.profile_reports[1])[1]
            self.assertEqual(len(effects), 2)

    def test_cli_returns_feature_unavailable_on_missing_or_denied(self):
        for exc in (SpectrumNotFoundError("missing"), SpectrumPermissionError("denied")):
            with self.subTest(exc=type(exc).__name__):
                with patch.object(legion_cli, "_make_rgb_controller", side_effect=exc):
                    err = io.StringIO()
                    with redirect_stderr(err):
                        rc = legion_cli.keyboard_rgb_status(None)
                self.assertEqual(rc, legion_cli.EXIT_FEATURE_UNAVAILABLE)

    def test_cli_does_not_require_hwmon_for_keyboard_rgb(self):
        with patch.object(legion_cli, "_make_rgb_controller", side_effect=SpectrumNotFoundError("missing")):
            with patch.object(legion_cli.sys, "argv", ["legion_cli", "keyboard-rgb", "status"]):
                with patch.object(legion_cli, "LegionModelFacade") as mock_facade:
                    with redirect_stderr(io.StringIO()):
                        rc = legion_cli.main()
                    self.assertEqual(rc, legion_cli.EXIT_FEATURE_UNAVAILABLE)
                    mock_facade.assert_called_once_with(expect_hwmon=False)


class GuiRgbTabTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        # pylint: disable=import-outside-toplevel
        from PyQt6.QtWidgets import QApplication
        from legion_linux.keyboard_rgb_tab import KeyboardRgbTab

        cls.app = QApplication.instance() or QApplication([])
        cls.tab_cls = KeyboardRgbTab

    def test_tab_handles_missing_device_gracefully(self):
        def _missing():
            raise SpectrumNotFoundError("No Spectrum device")

        tab = self.tab_cls(controller_factory=_missing)
        self.assertIn("Unavailable", tab.status_label.text())
        self.assertFalse(tab.hw_group.isEnabled())
        tab.deleteLater()
        self.app.processEvents()

    def test_tab_populates_from_controller(self):
        transport = MockTransport()
        tab = self.tab_cls(controller_factory=lambda: SpectrumController(transport=transport))
        self.assertTrue(tab.hw_group.isEnabled())
        self.assertEqual(tab.brightness_slider.value(), 5)
        self.assertEqual(tab.profile_combo.currentData(), 1)
        self.assertEqual(len(tab._zone_buttons), 24)
        self.assertIsInstance(tab.status_label.text(), str)
        self.assertIn("Connected:", tab.status_label.text())
        tab.close()
        tab.deleteLater()
        self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
