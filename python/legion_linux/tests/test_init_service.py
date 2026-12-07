import os
import tempfile
import unittest
from unittest.mock import patch

from legion_linux import legion


class DetectInitSystemTest(unittest.TestCase):
    def test_detects_systemd(self):
        with (
            patch("os.path.isdir", side_effect=lambda p: p == "/run/systemd/system"),
            patch("os.path.exists", return_value=False),
            patch("shutil.which", side_effect=lambda c: "/bin/systemctl" if c == "systemctl" else None),
        ):
            self.assertEqual(legion.detect_init_system(), "systemd")

    def test_detects_openrc(self):
        with (
            patch("os.path.isdir", side_effect=lambda p: p == "/run/openrc"),
            patch("os.path.exists", return_value=False),
            patch(
                "shutil.which",
                side_effect=lambda c: f"/sbin/{c}" if c in ("rc-service", "rc-update") else None,
            ),
        ):
            self.assertEqual(legion.detect_init_system(), "openrc")

    def test_detects_runit(self):
        with (
            patch("os.path.isdir", side_effect=lambda p: p == "/var/service"),
            patch("os.path.exists", return_value=False),
            patch("shutil.which", side_effect=lambda c: "/usr/bin/sv" if c == "sv" else None),
        ):
            self.assertEqual(legion.detect_init_system(), "runit")

    def test_detects_dinit(self):
        with (
            patch("os.path.isdir", return_value=False),
            patch("os.path.exists", side_effect=lambda p: p == "/run/dinitctl"),
            patch("shutil.which", side_effect=lambda c: "/usr/bin/dinitctl" if c == "dinitctl" else None),
        ):
            self.assertEqual(legion.detect_init_system(), "dinit")

    def test_returns_none_when_no_init_detected(self):
        with (
            patch("os.path.isdir", return_value=False),
            patch("os.path.exists", return_value=False),
            patch("shutil.which", return_value=None),
        ):
            self.assertIsNone(legion.detect_init_system())


class ServiceFeatureTest(unittest.TestCase):
    def test_unknown_init_does_not_claim_service_exists(self):
        with patch.object(legion.ServiceFeature, "_exec_cmd") as exec_cmd:
            svc = legion.ServiceFeature("legiond", init_system=None)
            self.assertFalse(svc.exists())
            self.assertFalse(svc.get())
            svc.set(True)
            exec_cmd.assert_not_called()

    def test_systemd_missing_binary_exit_127_is_not_treated_as_existing(self):
        with patch.object(legion.ServiceFeature, "_exec_cmd", return_value=("", 127)):
            svc = legion.ServiceFeature("legiond.service", init_system="systemd")
            self.assertFalse(svc.exists())

    def test_systemd_lifecycle(self):
        calls = []

        def fake_exec(_self, cmd, timeout=None):  # pylint: disable=unused-argument
            calls.append(cmd)
            return ("", 0)

        with patch.object(legion.ServiceFeature, "_exec_cmd", fake_exec):
            svc = legion.ServiceFeature("legiond.service", init_system="systemd")
            self.assertTrue(svc.exists())
            self.assertTrue(svc.get())
            svc.set(True)
            svc.set(False)
        self.assertEqual(
            calls,
            [
                "systemctl status legiond.service",
                "systemctl is-active legiond.service",
                "systemctl start legiond.service",
                "systemctl enable legiond.service",
                "systemctl stop legiond.service",
                "systemctl disable legiond.service",
            ],
        )

    def test_openrc_lifecycle(self):
        calls = []

        def fake_exec(_self, cmd, timeout=None):  # pylint: disable=unused-argument
            calls.append(cmd)
            return ("", 0)

        with (
            patch.object(legion, "detect_init_system", return_value="openrc"),
            patch.object(legion.ServiceFeature, "_exec_cmd", fake_exec),
        ):
            svc = legion.LenovoLegionLaptopSupportService()
            self.assertEqual(svc.servicename, "legiond")
            self.assertTrue(svc.exists())
            self.assertTrue(svc.get())
            svc.set(True)
            svc.set(False)
        self.assertEqual(
            calls,
            [
                "rc-service -e legiond",
                "rc-service legiond status",
                "rc-service legiond start",
                "rc-update add legiond default",
                "rc-service legiond stop",
                "rc-update del legiond default",
            ],
        )

    def test_runit_lifecycle_with_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            sv_root = os.path.join(tmp, "etc_sv")
            active_root = os.path.join(tmp, "var_service")
            os.makedirs(os.path.join(sv_root, "legiond"))
            os.makedirs(active_root)

            calls = []
            running = [False]

            def fake_exec(_self, cmd, timeout=None):  # pylint: disable=unused-argument
                calls.append(cmd)
                if cmd.startswith("sv status "):
                    return ("run: legiond: (pid 123) 5s\n" if running[0] else "down: legiond: 1s\n", 0)
                if cmd.startswith("sv up "):
                    running[0] = True
                elif cmd.startswith("sv down "):
                    running[0] = False
                return ("", 0)

            with (
                patch.object(legion, "RUNIT_SV_DIRS", (sv_root,)),
                patch.object(legion, "RUNIT_ACTIVE_DIRS", (active_root,)),
                patch.object(legion, "detect_init_system", return_value="runit"),
                patch.object(legion.ServiceFeature, "_exec_cmd", fake_exec),
            ):
                svc = legion.LenovoLegionLaptopSupportService()
                self.assertTrue(svc.exists())
                self.assertFalse(svc.get())

                svc.set(True)
                link_path = os.path.join(active_root, "legiond")
                self.assertTrue(os.path.islink(link_path))
                self.assertTrue(svc.get())

                svc.set(False)
                self.assertFalse(os.path.exists(link_path))
                self.assertFalse(svc.get())

            self.assertIn(f"sv up {os.path.join(active_root, 'legiond')}", calls)
            self.assertIn(f"sv down {os.path.join(active_root, 'legiond')}", calls)

    def test_dinit_lifecycle(self):
        calls = []

        def fake_exec(_self, cmd, timeout=None):  # pylint: disable=unused-argument
            calls.append(cmd)
            if cmd == "dinitctl status legiond":
                return ("Service: legiond\n    State: STOPPED\n", 1)
            if cmd == "dinitctl is-started legiond":
                return ("", 0)
            return ("", 0)

        with (
            patch.object(legion, "detect_init_system", return_value="dinit"),
            patch.object(legion.ServiceFeature, "_exec_cmd", fake_exec),
        ):
            svc = legion.LenovoLegionLaptopSupportService()
            self.assertEqual(svc.servicename, "legiond")
            self.assertTrue(svc.exists())
            self.assertTrue(svc.get())
            svc.set(True)
            svc.set(False)
        self.assertEqual(
            calls,
            [
                "dinitctl status legiond",
                "dinitctl is-started legiond",
                "dinitctl start legiond",
                "dinitctl enable legiond",
                "dinitctl stop legiond",
                "dinitctl disable legiond",
            ],
        )


if __name__ == "__main__":
    unittest.main()
