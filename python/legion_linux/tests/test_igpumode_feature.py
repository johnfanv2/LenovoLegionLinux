"""Unit tests for IGPUModeFeature and CLI igpu-mode subcommands."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from legion_linux import legion, legion_cli


class IGPUModeFeatureTest(unittest.TestCase):
    def _make_feature(self, root: Path, support: str | None = "3", mode: str | None = "0"):
        if support is not None:
            (root / "issupportigpumode").write_text(support, encoding="utf-8")
        if mode is not None:
            (root / "igpumode").write_text(mode, encoding="utf-8")
        with mock.patch.object(legion, "LEGION_SYS_BASEPATH", str(root)):
            return legion.IGPUModeFeature()

    def test_exists_requires_positive_issupportigpumode(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(legion.Feature, "features", []):
            root = Path(tmp)
            self.assertFalse(self._make_feature(root, support=None, mode=None).exists())
            self.assertFalse(self._make_feature(root, support=None, mode="0").exists())
            self.assertFalse(self._make_feature(root, support="0", mode="0").exists())
            self.assertFalse(self._make_feature(root, support="invalid", mode="0").exists())
            feat = self._make_feature(root, support="3", mode="0")
            self.assertTrue(feat.exists())
            self.assertEqual([v.value for v in feat.get_values()], ["default", "igpu-only", "auto"])

    def test_get_and_set_translate_modes_and_validate_inputs(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(legion.Feature, "features", []):
            root = Path(tmp)
            feat = self._make_feature(root, support="1", mode="0")
            self.assertEqual(feat.get(), "default")

            feat.set("igpu-only")
            self.assertEqual((root / "igpumode").read_text(encoding="utf-8"), "1")
            self.assertEqual(feat.get(), "igpu-only")

            self.assertTrue(legion.Feature.set_feature_to_str_value("IGPUModeFeature", ["auto"]))
            self.assertEqual((root / "igpumode").read_text(encoding="utf-8"), "2")
            self.assertEqual(feat.get(), "auto")

            self.assertTrue(legion.Feature.set_feature_to_str_value("IGPUModeFeature", ["0"]))
            self.assertEqual((root / "igpumode").read_text(encoding="utf-8"), "0")
            self.assertEqual(feat.get(), "default")

            with self.assertRaises(ValueError):
                feat.set("discrete")
            self.assertEqual((root / "igpumode").read_text(encoding="utf-8"), "0")

    def test_set_rejects_writes_when_firmware_reports_unsupported(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(legion.Feature, "features", []):
            root = Path(tmp)
            feat = self._make_feature(root, support="0", mode="0")
            with self.assertRaises(OSError):
                feat.set("igpu-only")
            self.assertEqual((root / "igpumode").read_text(encoding="utf-8"), "0")

    def test_cli_status_and_set_commands(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(legion.Feature, "features", []):
            root = Path(tmp)
            (root / "issupportigpumode").write_text("3\n", encoding="utf-8")
            (root / "igpumode").write_text("0\n", encoding="utf-8")

            with (
                mock.patch.object(legion, "LEGION_SYS_BASEPATH", str(root)),
                mock.patch("sys.argv", ["legion_cli", "--donotexpecthwmon", "igpu-mode-status"]),
                contextlib.redirect_stdout(io.StringIO()) as out,
            ):
                rc = legion_cli.main()
            self.assertEqual(rc, legion_cli.EXIT_OK)
            self.assertEqual(out.getvalue().strip(), "default")

            with (
                mock.patch.object(legion, "LEGION_SYS_BASEPATH", str(root)),
                mock.patch("sys.argv", ["legion_cli", "--donotexpecthwmon", "igpu-mode-set", "igpu-only"]),
            ):
                rc = legion_cli.main()
            self.assertEqual(rc, legion_cli.EXIT_OK)
            self.assertEqual((root / "igpumode").read_text(encoding="utf-8"), "1")

            (root / "issupportigpumode").write_text("0\n", encoding="utf-8")
            with (
                mock.patch.object(legion, "LEGION_SYS_BASEPATH", str(root)),
                mock.patch("sys.argv", ["legion_cli", "--donotexpecthwmon", "igpu-mode-status"]),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                rc = legion_cli.main()
            self.assertEqual(rc, legion_cli.EXIT_FEATURE_UNAVAILABLE)


if __name__ == "__main__":
    unittest.main()
