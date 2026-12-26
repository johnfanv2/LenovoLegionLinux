from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import os
from pathlib import Path
import shutil
import stat
import subprocess
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from legion_linux import legion_cli
from legion_linux.graphics import BootDefault, GraphicsMode, LiveSwitchBlocked, LiveSwitchIncomplete, Mode
from legion_linux.graphics_boot import BootSupportAction, GraphicsBoot, LEGACY_OWNER, OWNER, UNIT_NAME


class GraphicsModeTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.legion = self.root / "legion"
        self.pci = self.root / "bus/pci/devices"
        self.pci.mkdir(parents=True)
        self.graphics = GraphicsMode(
            legion=self.legion,
            sysfs=self.root,
            state=self.root / "state",
            mounts=self.root / "mounts",
        )
        self.vendor_units = self.root / "vendor"
        self.graphics.boot = GraphicsBoot(
            local=self.root / "local",
            system=(self.vendor_units,),
            sleep_hooks=self.root / "system-sleep",
        )
        root_user = patch("legion_linux.graphics.os.geteuid", return_value=0)
        root_user.start()
        self.addCleanup(root_user.stop)
        for attribute, value in {
            "issupportgsync": 2,
            "gsync": 1,
            "issupportigpumode": 3,
            "igpumode": 1,
            "notify_dgpu": 0,
        }.items():
            self.write(self.legion / attribute, value)
        dmi = self.root / "class/dmi/id"
        self.write(dmi / "product_name", "82Y4")
        self.write(dmi / "bios_version", "M1CN48WW")

    @staticmethod
    def write(path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(value), encoding="ascii")

    def add_nvidia(self, attached=True):
        gpu = self.pci / "0000:01:00.0"
        audio = self.pci / "0000:01:00.1"
        for path, device_class in ((gpu, "0x030000"), (audio, "0x040300")):
            self.write(path / "vendor", "0x10de")
            self.write(path / "class", device_class)
            if attached:
                (path / "driver").symlink_to("driver-name")
        self.write(gpu / "power_state", "D3cold")
        self.write(gpu / "power/runtime_status", "suspended")
        self.write(gpu / "power/runtime_usage", "0")
        return gpu, audio

    def prepare_live_switch(self):
        lsof = patch("legion_linux.graphics.shutil.which", return_value="/usr/bin/lsof")
        lsof.start()
        self.addCleanup(lsof.stop)
        self.write(self.legion / "igpumode", 0)
        unit = self.vendor_units / UNIT_NAME
        self.write(unit, "")
        link = self.vendor_units / "display-manager.service.wants" / UNIT_NAME
        link.parent.mkdir()
        link.symlink_to(unit)
        gpu, audio = self.add_nvidia()
        self.graphics.devices = self.root / "dev"
        dri = self.graphics.devices / "dri"
        dri.mkdir(parents=True)
        for name, device in (("card4", Path("/dev/null")), ("renderD133", Path("/dev/zero"))):
            (dri / name).symlink_to(device)
            number = device.stat().st_rdev
            self.write(gpu / "drm" / name / "dev", f"{os.major(number)}:{os.minor(number)}")
            self.write(gpu / "drm" / name / "uevent", "")
        control = audio / "sound/card7/controlC7"
        self.write(control.parent / "uevent", "")
        self.write(control / "uevent", "")
        sound = self.root / "class/sound"
        sound.mkdir(parents=True)
        (sound / control.name).symlink_to(control)
        snd = self.graphics.devices / "snd"
        snd.mkdir()
        (snd / control.name).symlink_to("/dev/full")
        outputs = self.root / "class/drm"
        self.write(outputs / "card2-eDP-1/enabled", "enabled")
        other = self.pci / "0000:65:00.0"
        self.write(other / "class", "0x030000")
        for card, device in (("card2", other), ("card4", gpu)):
            (outputs / card).mkdir()
            (outputs / card / "device").symlink_to(device)
        connector = gpu / "drm/card4/card4-HDMI-A-1"
        self.write(connector / "enabled", "disabled")
        (outputs / connector.name).symlink_to(connector)
        return gpu, audio

    def test_retry_with_startup_support(self):
        self.check_live_retry(startup=True)

    def test_retry_without_startup_support(self):
        self.check_live_retry(startup=False)

    def check_live_retry(self, startup):
        gpu, audio = self.prepare_live_switch()
        if not startup:
            (self.vendor_units / "display-manager.service.wants" / UNIT_NAME).unlink()
            self.write(self.graphics.pending, "old-boot")
        events = [gpu / "drm" / name / "uevent" for name in ("card4", "renderD133")]
        card = audio / "sound/card7"
        other_card = self.pci / "0000:65:00.1/sound/card0/uevent"
        self.write(other_card, "")
        actual_write = self.graphics._write

        def disconnect(attribute, value):
            self.assertEqual((card / "uevent").read_text().strip(), "remove")
            self.assertEqual((card / "controlC7/uevent").read_text(), "")
            self.assertEqual(other_card.read_text(), "")
            self.assertEqual([event.read_text().strip() for event in events], ["remove", "remove"])
            actual_write(attribute, value)
            gpu.rename(self.root / "removed-gpu")
            audio.rename(self.root / "removed-audio")

        with patch("legion_linux.graphics.time.sleep"), patch("legion_linux.graphics.subprocess.run") as inspect:
            control = self.graphics.devices / "snd/controlC7"
            inspect.return_value = CompletedProcess([], 0, f"sound-service 123 {control}", "")
            with (
                patch("sys.argv", ["legion_cli", "graphics-mode", "switch-integrated-live"]),
                patch.object(legion_cli, "GraphicsMode", return_value=self.graphics),
                redirect_stderr(StringIO()) as output,
            ):
                self.assertEqual(legion_cli.main(), 2)
                self.assertEqual("scheduled for restart" in output.getvalue(), startup)
                self.assertIn(f"sound-service 123 {control}", output.getvalue())
                self.assertIn(str(control), inspect.call_args.args[0])
            self.assertEqual((card / "uevent").read_text().strip(), "change")
            self.assertEqual(self.graphics.selected(), Mode.HYBRID)
            self.assertEqual(self.graphics.pending.exists(), startup)
            self.assertEqual([event.read_text().strip() for event in events], ["add", "add"])
            inspect.return_value = CompletedProcess([], 1, "", "")
            with patch.object(self.graphics, "_write", side_effect=disconnect):
                self.graphics.switch_integrated_live()
        self.assertFalse(self.graphics.pending.exists())
        self.assertEqual(self.graphics.status()["dgpu_state"], "detached")

    def test_live_helper_lsof_does_not_imply_boot_can_inspect_clients(self):
        self.prepare_live_switch()

        def find_lsof(_name, path=None):
            return "/nix/store/packaged/bin/lsof" if path is None else None

        with (
            patch("legion_linux.graphics.shutil.which", side_effect=find_lsof),
            patch("legion_linux.graphics.time.sleep"),
            patch.object(self.graphics, "_check_clients", side_effect=RuntimeError("NVIDIA is in use")),
            self.assertRaises(LiveSwitchBlocked) as failure,
        ):
            self.graphics.switch_integrated_live()
        self.assertNotIn("scheduled", str(failure.exception))
        self.assertFalse(self.graphics.pending.exists())

    def test_enabled_boot_unit_with_custom_path_lsof_is_supported_and_schedules_restart(self):
        self.prepare_live_switch()
        self.write(
            self.vendor_units / UNIT_NAME,
            '[Unit]\nDescription=Test\n\n[Service]\nEnvironment="PATH=/nix/store/custom-lsof/bin:/usr/bin"\n',
        )

        def find_lsof(_name, path=None):
            if path is None or "/nix/store/custom-lsof/bin" in path.split(":"):
                return "/nix/store/custom-lsof/bin/lsof"
            return None

        with (
            patch("legion_linux.graphics.shutil.which", side_effect=find_lsof),
            patch("legion_linux.graphics_boot.Path.is_dir", return_value=True),
            patch("legion_linux.graphics.time.sleep"),
            patch.object(self.graphics, "_check_clients", side_effect=RuntimeError("NVIDIA is in use")),
        ):
            status = self.graphics.status()
            self.assertTrue(status["boot_support"]["enabled"])
            self.assertIsNone(status["boot_support"]["setup_unavailable"])
            with self.assertRaises(LiveSwitchBlocked) as failure:
                self.graphics.switch_integrated_live()
        self.assertIn("scheduled", str(failure.exception))
        self.assertTrue(self.graphics.pending.exists())

    def test_enabled_boot_unit_without_lsof_in_unit_path_reports_missing_lsof(self):
        self.prepare_live_switch()
        self.write(
            self.vendor_units / UNIT_NAME,
            '[Service]\nEnvironment="PATH=/empty/bin"\n',
        )

        def find_lsof(_name, path=None):
            if path is None:
                return "/nix/store/packaged/bin/lsof"
            return None

        with (
            patch("legion_linux.graphics.shutil.which", side_effect=find_lsof),
            patch("legion_linux.graphics_boot.Path.is_dir", return_value=True),
            patch("legion_linux.graphics.time.sleep"),
            patch.object(self.graphics, "_check_clients", side_effect=RuntimeError("NVIDIA is in use")),
        ):
            status = self.graphics.status()
            self.assertEqual(status["boot_support"]["setup_unavailable"], "missing-lsof")
            with self.assertRaises(LiveSwitchBlocked) as failure:
                self.graphics.switch_integrated_live()
        self.assertNotIn("scheduled", str(failure.exception))
        self.assertFalse(self.graphics.pending.exists())

    def test_managed_boot_enable_requires_system_boot_path_lsof(self):
        self.prepare_live_switch()
        self.write(
            self.vendor_units / UNIT_NAME,
            '[Service]\nEnvironment="PATH=/nix/store/custom-lsof/bin"\n',
        )

        def find_lsof(_name, path=None):
            if path is not None and "/nix/store/custom-lsof/bin" in path.split(":"):
                return "/nix/store/custom-lsof/bin/lsof"
            return None

        with (
            patch("legion_linux.graphics.shutil.which", side_effect=find_lsof),
            patch("legion_linux.graphics_boot.Path.is_dir", return_value=True),
            self.assertRaisesRegex(RuntimeError, "lsof"),
        ):
            self.graphics.configure_boot_support(BootSupportAction.ENABLE)

    def test_missing_lsof_leaves_the_desktop_and_firmware_alone(self):
        gpu, _ = self.prepare_live_switch()
        with patch("legion_linux.graphics.shutil.which", return_value=None), self.assertRaisesRegex(
            RuntimeError, "lsof"
        ):
            self.graphics.switch_integrated_live()
        self.assertEqual((gpu / "drm/card4/uevent").read_text(), "")
        self.assertEqual(self.graphics.selected(), Mode.HYBRID)
        self.assertFalse(self.graphics.pending.exists())

    def test_live_switch_keeps_an_active_nvidia_display_available(self):
        gpu, _ = self.prepare_live_switch()
        self.write(gpu / "drm/card4/card4-HDMI-A-1/enabled", "enabled")
        with self.assertRaisesRegex(LiveSwitchBlocked, "Disconnect displays"):
            self.graphics.switch_integrated_live()
        self.assertEqual((gpu / "drm/card4/uevent").read_text(), "")
        self.assertEqual(self.graphics.selected(), Mode.HYBRID)
        self.assertTrue(self.graphics.pending.exists())

    def test_disappearing_render_node_blocks_firmware_and_retains_restart(self):
        self.prepare_live_switch()
        node = self.graphics.devices / "dri/renderD133"
        with (
            patch("legion_linux.graphics.time.sleep", side_effect=lambda _: node.unlink(missing_ok=True)),
            self.assertRaises(LiveSwitchBlocked),
        ):
            self.graphics.switch_integrated_live()
        self.assertEqual(self.graphics.selected(), Mode.HYBRID)
        self.assertTrue(self.graphics.pending.exists())

    def test_firmware_write_with_partial_detach_leaves_recovery_to_startup(self):
        _, audio = self.prepare_live_switch()
        actual_write = self.graphics._write

        def disconnect_audio(attribute, value):
            actual_write(attribute, value)
            audio.rename(self.root / "removed-audio")

        with (
            patch("legion_linux.graphics.time.sleep"),
            patch.object(self.graphics, "_check_clients"),
            patch.object(self.graphics, "_write", side_effect=disconnect_audio) as write,
            self.assertRaises(LiveSwitchIncomplete),
        ):
            self.graphics.switch_integrated_live()
        write.assert_called_once_with("igpumode", 1)
        self.assertTrue(self.graphics.pending.exists())

    def test_firmware_modes_and_pci_state_are_separate(self):
        self.add_nvidia()
        self.assertEqual(self.graphics.choices(), list(Mode))
        status = self.graphics.status()
        self.assertTrue(status["live_igpu_switch"])
        self.assertEqual(status["selected_mode"], "hybrid-igpu-only")
        self.assertEqual(status["dgpu_state"], "attached")
        self.assertEqual(status["available_modes"], [mode.value for mode in Mode])

    def test_desktop_request_disconnects_at_next_boot(self):
        self.write(self.legion / "igpumode", 0)
        gpu, audio = self.add_nvidia()
        self.write(gpu / "power_state", "D0")
        command = ["legion_cli", "graphics-mode", "set", "hybrid-igpu-only"]
        with (
            patch("sys.argv", command),
            patch.object(legion_cli, "GraphicsMode", return_value=self.graphics),
            patch.object(self.graphics, "_boot_id", return_value="desktop-boot"),
            patch.object(self.graphics, "_write") as write,
            patch.object(self.graphics, "_check_clients") as check_clients,
            redirect_stdout(StringIO()) as output,
        ):
            self.assertEqual(legion_cli.main(), 0)
            self.assertIn("Restart to disconnect NVIDIA", output.getvalue())
            self.assertEqual(self.graphics.status()["pending_mode"], "hybrid-igpu-only")
            self.assertEqual(self.graphics.selected(), Mode.HYBRID)
            self.graphics.apply()
        write.assert_not_called()
        check_clients.assert_not_called()

        self.write(gpu / "power_state", "D3cold")
        actual_write = self.graphics._write

        def firmware_write(attribute, value):
            actual_write(attribute, value)
            os.rename(gpu, self.root / "removed-gpu")
            os.rename(audio, self.root / "removed-audio")

        with (
            patch.object(self.graphics, "_boot_id", return_value="next-boot"),
            patch("legion_linux.graphics.time.sleep"),
            patch.object(self.graphics, "_check_clients"),
            patch.object(self.graphics, "_write", side_effect=firmware_write) as write,
        ):
            self.graphics.apply()
        write.assert_called_once_with("igpumode", 1)
        status = self.graphics.status()
        self.assertEqual(status["selected_mode"], "hybrid-igpu-only")
        self.assertEqual(status["dgpu_state"], "detached")
        self.assertIsNone(status["pending_mode"])

    def test_removing_last_boot_installation_clears_the_request(self):
        vendor_link = self.vendor_units / "display-manager.service.wants" / UNIT_NAME
        self.write(self.vendor_units / UNIT_NAME, "[Unit]\n")
        vendor_link.parent.mkdir()
        vendor_link.symlink_to(Path("..", UNIT_NAME))
        boot = self.graphics.boot
        with (
            patch.object(boot, "_check_local_paths"),
            patch.object(boot, "status", return_value={"setup_unavailable": None}),
            patch.object(boot, "reload"),
        ):
            self.graphics.configure_boot_support(BootSupportAction.ENABLE)
            self.assertTrue(boot.unit.is_file())
            self.assertTrue(boot.link.is_symlink())
            self.graphics.set(Mode.IGPU_ONLY)
            self.graphics.configure_boot_support(BootSupportAction.DISABLE)
            self.assertFalse(boot.unit.exists())
            self.assertFalse(boot.link.is_symlink())
            self.assertTrue(vendor_link.is_file())
            self.assertTrue(self.graphics.pending.is_file())
            vendor_link.unlink()
            self.graphics.configure_boot_support(BootSupportAction.CLEANUP)
            self.assertFalse(self.graphics.pending.exists())
        self.assertEqual(self.graphics.selected(), Mode.IGPU_ONLY)

    def test_package_cleanup_preserves_managed_switch(self):
        boot = self.graphics.boot
        with (
            patch.object(boot, "_check_local_paths"),
            patch.object(boot, "status", return_value={"setup_unavailable": None}),
            patch.object(boot, "reload"),
        ):
            self.graphics.configure_boot_support(BootSupportAction.ENABLE)
            self.graphics.set(Mode.IGPU_ONLY)
            self.graphics.configure_boot_support(BootSupportAction.CLEANUP)
        self.assertTrue(boot.link.is_file())
        self.assertTrue(self.graphics.pending.is_file())

    def test_failed_startup_keeps_request_until_it_is_canceled(self):
        self.write(self.legion / "igpumode", 0)
        self.add_nvidia()
        with patch.object(self.graphics, "_boot_id", return_value="desktop-boot"):
            self.graphics.set(Mode.IGPU_ONLY)
        with (
            patch.object(self.graphics, "_boot_id", return_value="next-boot"),
            patch.object(self.graphics, "_check_clients", side_effect=RuntimeError("Processes are using NVIDIA.")),
            patch.object(self.graphics, "_write") as write,
        ):
            with self.assertRaisesRegex(RuntimeError, "Processes are using NVIDIA"):
                self.graphics.apply()
            self.assertEqual(self.graphics.status()["pending_mode"], "hybrid-igpu-only")
            self.graphics.set(Mode.HYBRID)
            self.assertIsNone(self.graphics.status()["pending_mode"])
        write.assert_not_called()

    def test_unprivileged_user_cannot_queue_switch(self):
        with (
            patch("legion_linux.graphics.os.geteuid", return_value=1000),
            self.assertRaisesRegex(RuntimeError, "as root"),
        ):
            self.graphics.set(Mode.IGPU_ONLY)
        self.assertIsNone(self.graphics.status()["pending_mode"])

    def test_apply_retries_presence_notification(self):
        gpu, audio = self.add_nvidia()
        writes = []

        def firmware_write(attribute, value):
            writes.append((attribute, value))
            if len(writes) == 2:
                os.rename(gpu, self.root / "removed-gpu")
                os.rename(audio, self.root / "removed-audio")

        with (
            patch("legion_linux.graphics.time.sleep"),
            patch.object(self.graphics, "_check_clients"),
            patch.object(self.graphics, "_write", side_effect=firmware_write),
        ):
            self.graphics.apply()
        self.assertEqual(writes, [("notify_dgpu", 1), ("notify_dgpu", 1)])
        self.assertEqual(self.graphics.status()["dgpu_state"], "detached")

    def test_busy_gpu_leaves_firmware_alone(self):
        self.add_nvidia()
        with (
            patch.object(self.graphics, "_check_clients", side_effect=RuntimeError("Processes are using NVIDIA.")),
            patch.object(self.graphics, "_write") as write,
        ):
            with self.assertRaisesRegex(RuntimeError, "Processes are using NVIDIA"):
                self.graphics.apply()
        write.assert_not_called()

    def test_empty_lsof_result_and_inspection_failure(self):
        gpu, audio = self.add_nvidia()
        self.write(self.root / "dev/nvidia0", "")
        self.graphics.devices = self.root / "dev"
        with (
            patch.object(Path, "is_char_device", return_value=True),
            patch("legion_linux.graphics.subprocess.run") as run,
        ):
            run.return_value = CompletedProcess([], 1, "", "")
            self.graphics._check_clients(gpu, audio)
            run.return_value = CompletedProcess([], 1, "", "Permission denied")
            with self.assertRaisesRegex(RuntimeError, "Permission denied"):
                self.graphics._check_clients(gpu, audio)

    def test_no_retry_after_a_partial_removal(self):
        _, audio = self.add_nvidia()

        def firmware_write(*_):
            os.rename(audio, self.root / "removed-audio")

        with (
            patch("legion_linux.graphics.time.sleep"),
            patch.object(self.graphics, "_check_clients"),
            patch.object(self.graphics, "_write", side_effect=firmware_write) as write,
        ):
            with self.assertRaisesRegex(RuntimeError, "incomplete switch"):
                self.graphics.apply()
        write.assert_called_once_with("notify_dgpu", 1)

    def test_unverified_model_cannot_request_disconnection(self):
        self.add_nvidia()
        self.write(self.root / "class/dmi/id/product_name", "other")
        with self.assertRaisesRegex(RuntimeError, "verified on the Legion Slim 7"):
            self.graphics.apply()

    def test_hybrid_skips_the_startup_disconnect(self):
        self.write(self.legion / "igpumode", 0)
        with patch.object(self.graphics, "_write") as write:
            self.graphics.apply()
        write.assert_not_called()

    def test_wait_for_idle_waits_for_second_nvidia_function(self):
        gpu = self.pci / "0000:01:00.0"
        audio = self.pci / "0000:01:00.1"
        self.write(gpu / "vendor", "0x10de")
        self.write(gpu / "class", "0x030000")
        (gpu / "driver").symlink_to("driver-name")
        self.write(gpu / "power_state", "D3cold")
        self.write(gpu / "power/runtime_status", "suspended")
        self.write(gpu / "power/runtime_usage", "0")

        def finish_hotplug(_seconds):
            self.write(audio / "vendor", "0x10de")
            self.write(audio / "class", "0x040300")
            (audio / "driver").symlink_to("driver-name")

        with patch("legion_linux.graphics.time.sleep", side_effect=finish_hotplug) as sleep:
            functions = self.graphics._wait_for_idle()
        sleep.assert_called_once_with(1)
        self.assertEqual(sorted(device.name for device in functions), ["0000:01:00.0", "0000:01:00.1"])

    def test_boot_support_installs_and_removes_sleep_hook_and_rejects_foreign_hook(self):
        boot = self.graphics.boot
        with (
            patch.object(boot, "_check_local_paths"),
            patch.object(boot, "status", return_value={"setup_unavailable": None}),
            patch.object(boot, "reload"),
        ):
            self.graphics.configure_boot_support(BootSupportAction.ENABLE)
            self.assertTrue(boot.sleep_hook.is_file())
            self.assertFalse(boot.sleep_hook.is_symlink())
            self.assertEqual(stat.S_IMODE(boot.sleep_hook.stat().st_mode), 0o755)
            lines = boot.sleep_hook.read_text(encoding="ascii").splitlines(keepends=True)
            self.assertEqual(lines[0], "#!/bin/sh\n")
            self.assertEqual(lines[1], OWNER)

            self.graphics.configure_boot_support(BootSupportAction.DISABLE)
            self.assertFalse(boot.sleep_hook.exists())

        self.write(boot.sleep_hook, "#!/bin/sh\necho foreign\n")
        real_lstat = Path.lstat
        root_dir_stat = os.stat_result((stat.S_IFDIR | 0o755, 0, 0, 0, 0, 0, 0, 0, 0, 0))

        def admin_dirs_lstat(path):
            info = real_lstat(path)
            if stat.S_ISDIR(info.st_mode):
                return root_dir_stat
            return info

        with (
            patch.object(Path, "lstat", admin_dirs_lstat),
            patch.object(boot, "status", return_value={"setup_unavailable": None}),
            patch.object(boot, "reload"),
            self.assertRaisesRegex(RuntimeError, "Another installation owns"),
        ):
            self.graphics.configure_boot_support(BootSupportAction.ENABLE)

    def test_sleep_hook_filters_actions_and_invokes_apply_on_hibernate(self):
        boot = self.graphics.boot
        with (
            patch.object(boot, "_check_local_paths"),
            patch.object(boot, "status", return_value={"setup_unavailable": None}),
            patch.object(boot, "reload"),
        ):
            self.graphics.configure_boot_support(BootSupportAction.ENABLE)

        for args, action in (
            (["pre", "suspend"], "suspend"),
            (["post", "suspend"], "suspend"),
            (["post", "suspend-then-hibernate"], "suspend"),
        ):
            result = subprocess.run(
                ["sh", "-x", str(boot.sleep_hook), *args],
                env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "SYSTEMD_SLEEP_ACTION": action},
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0)
            self.assertNotIn("igpumode", result.stderr)

        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        log = self.root / "cli.log"
        marker = self.root / "igpumode"
        marker.write_text("1\n", encoding="ascii")
        fake_cli = bin_dir / "legion_cli"
        fake_cli.write_text(
            f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{log}"\n',
            encoding="ascii",
        )
        fake_cli.chmod(0o755)
        timeout_dir = str(Path(shutil.which("timeout")).parent)
        sleep_path = f"{bin_dir}:{timeout_dir}:/usr/bin:/bin"

        for args, action in (
            (["post", "hibernate"], ""),
            (["post", "suspend-then-hibernate"], "hibernate"),
        ):
            result = subprocess.run(
                [str(boot.sleep_hook), *args],
                env={
                    "PATH": sleep_path,
                    "LEGION_SLEEP_PATH": sleep_path,
                    "LEGION_IGPUMODE_PATH": str(marker),
                    "SYSTEMD_SLEEP_ACTION": action,
                    "LEGION_SLEEP_VT_STATE": str(self.root / "pre-sleep-vt"),
                },
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, msg=result.stderr)

        self.assertEqual(
            log.read_text(encoding="ascii").splitlines(),
            [
                "graphics-mode apply --help",
                "graphics-mode apply",
                "graphics-mode apply --help",
                "graphics-mode apply",
            ],
        )

    def test_client_nodes_ignores_global_nvidiactl_control_device(self):
        gpu, audio = self.add_nvidia()
        self.graphics.devices = self.root / "dev"
        for name in ("nvidiactl", "nvidia0", "nvidia-modeset"):
            self.write(self.graphics.devices / name, "")
        with patch.object(Path, "is_char_device", return_value=True):
            nodes = self.graphics._client_nodes(gpu, audio)
        self.assertEqual(
            nodes,
            sorted(
                [
                    self.graphics.devices / "nvidia0",
                    self.graphics.devices / "nvidia-modeset",
                ]
            ),
        )

    def test_check_clients_exempts_fuse_mounts_and_suppresses_lsof_warnings(self):
        gpu, audio = self.add_nvidia()
        self.graphics.devices = self.root / "dev"
        self.write(self.graphics.devices / "nvidia0", "")
        self.graphics.mounts.write_text(
            "\n".join(
                [
                    "portal /run/user/1000/doc fuse.portal rw,nosuid,nodev,relatime,user_id=1000,group_id=100 0 0",
                    r"sshfs /mnt/my\040drive fuse.sshfs rw 0 0",
                    "fusectl /sys/fs/fuse/connections fusectl rw 0 0",
                    "/dev/nvme0n1p2 / ext4 rw 0 0",
                    "devtmpfs /dev devtmpfs rw 0 0",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        with (
            patch.object(Path, "is_char_device", return_value=True),
            patch("legion_linux.graphics.subprocess.run") as run,
        ):
            run.return_value = CompletedProcess([], 1, "", "")
            self.graphics._check_clients(gpu, audio)
        command = run.call_args.args[0]
        self.assertEqual(
            command[:6],
            ["lsof", "-w", "-e", "/mnt/my drive", "-e", "/run/user/1000/doc"],
        )
        self.assertNotIn("/sys/fs/fuse/connections", command)
        self.assertNotIn("/", command)
        self.assertNotIn("/dev", command)

    def test_apply_resyncs_gpu_power_and_accepts_deferred_eject(self):
        gpu, audio = self.add_nvidia()
        control = gpu / "power/control"
        self.write(control, "auto\n")
        control_writes = []
        original_write_text = Path.write_text
        writes = []

        def track_write_text(path, data, *args, **kwargs):
            if path == control:
                control_writes.append(data)
            return original_write_text(path, data, *args, **kwargs)

        def firmware_write(attribute, value):
            writes.append((attribute, value))

        def wait_for_idle():
            if control_writes:
                os.rename(gpu, self.root / "removed-gpu")
                os.rename(audio, self.root / "removed-audio")
                return []
            return [gpu, audio]

        with (
            patch("legion_linux.graphics.time.sleep"),
            patch.object(Path, "write_text", track_write_text),
            patch.object(self.graphics, "_wait_for_idle", side_effect=wait_for_idle),
            patch.object(self.graphics, "_check_clients"),
            patch.object(self.graphics, "_write", side_effect=firmware_write),
        ):
            self.graphics.apply()

        self.assertEqual(writes, [("notify_dgpu", 1)])
        self.assertEqual(control_writes, ["on\n", "auto\n"])
        self.assertEqual((self.root / "removed-gpu/power/control").read_text(encoding="ascii").strip(), "auto")
        self.assertEqual(self.graphics.status()["dgpu_state"], "detached")

    def test_apply_resyncs_gpu_power_once_and_retries_notify(self):
        gpu, audio = self.add_nvidia()
        control = gpu / "power/control"
        self.write(control, "auto\n")
        control_writes = []
        original_write_text = Path.write_text
        writes = []

        def track_write_text(path, data, *args, **kwargs):
            if path == control:
                control_writes.append(data)
            return original_write_text(path, data, *args, **kwargs)

        def firmware_write(attribute, value):
            writes.append((attribute, value))
            if len(writes) == 2:
                os.rename(gpu, self.root / "removed-gpu")
                os.rename(audio, self.root / "removed-audio")

        with (
            patch("legion_linux.graphics.time.sleep"),
            patch.object(Path, "write_text", track_write_text),
            patch.object(self.graphics, "_resync_power", wraps=self.graphics._resync_power) as resync,
            patch.object(self.graphics, "_check_clients"),
            patch.object(self.graphics, "_write", side_effect=firmware_write),
        ):
            self.graphics.apply()

        resync.assert_called_once_with(gpu)
        self.assertEqual(control_writes, ["on\n", "auto\n"])
        self.assertEqual((self.root / "removed-gpu/power/control").read_text(encoding="ascii").strip(), "auto")
        self.assertEqual(writes, [("notify_dgpu", 1), ("notify_dgpu", 1)])
        self.assertEqual(self.graphics.status()["dgpu_state"], "detached")

    def test_resync_power_skips_non_auto_and_live_switch_does_not_resync(self):
        gpu, audio = self.prepare_live_switch()
        control = gpu / "power/control"
        self.write(control, "on\n")
        self.assertFalse(self.graphics._resync_power(gpu))
        self.assertEqual(control.read_text(encoding="ascii").strip(), "on")

        self.write(control, "auto\n")
        actual_write = self.graphics._write
        writes = []

        def disconnect_on_retry(attribute, value):
            writes.append((attribute, value))
            actual_write(attribute, value)
            if len(writes) == 2:
                gpu.rename(self.root / "removed-gpu")
                audio.rename(self.root / "removed-audio")

        with (
            patch("legion_linux.graphics.time.sleep"),
            patch.object(self.graphics, "_resync_power") as resync,
            patch.object(self.graphics, "_check_clients"),
            patch.object(self.graphics, "_write", side_effect=disconnect_on_retry),
        ):
            self.graphics.switch_integrated_live()

        resync.assert_not_called()
        self.assertEqual(writes, [("igpumode", 1), ("notify_dgpu", 1)])
        self.assertEqual(self.graphics.status()["dgpu_state"], "detached")

    def test_boot_default_status_and_cli_roundtrip(self):
        self.assertFalse(self.graphics.status()["boot_support"]["always_start_igpu_only"])
        for policy, expected in (("hybrid-igpu-only", True), ("keep", False)):
            with (
                patch("sys.argv", ["legion_cli", "graphics-mode", "boot-default", policy]),
                patch.object(legion_cli, "GraphicsMode", return_value=self.graphics),
                redirect_stdout(StringIO()),
            ):
                self.assertEqual(legion_cli.main(), 0)
            self.assertEqual(self.graphics.status()["boot_support"]["always_start_igpu_only"], expected)

    def test_boot_default_requires_root_and_verified_model(self):
        with (
            patch("legion_linux.graphics.os.geteuid", return_value=1000),
            self.assertRaisesRegex(RuntimeError, "as root"),
        ):
            self.graphics.set_boot_default(BootDefault.IGPU_ONLY)
        self.assertFalse(self.graphics.status()["boot_support"]["always_start_igpu_only"])

        self.write(self.root / "class/dmi/id/product_name", "other")
        with self.assertRaisesRegex(RuntimeError, "verified on the Legion Slim 7"):
            self.graphics.set_boot_default(BootDefault.IGPU_ONLY)

    def test_apply_enforces_boot_default_only_on_boot_trigger(self):
        self.write(self.legion / "igpumode", 0)
        gpu, audio = self.add_nvidia()
        self.graphics.set_boot_default(BootDefault.IGPU_ONLY)

        with (
            patch.dict(os.environ, {"LEGION_GRAPHICS_APPLY_TRIGGER": "resume"}, clear=False),
            patch.object(self.graphics, "_write") as write,
        ):
            self.assertEqual(self.graphics.apply(), "The selected graphics mode does not need a startup disconnect.")
        write.assert_not_called()

        with (
            patch.dict(os.environ, {}, clear=False),
            patch.object(self.graphics, "_write") as write,
        ):
            os.environ.pop("LEGION_GRAPHICS_APPLY_TRIGGER", None)
            self.assertEqual(self.graphics.apply(), "The selected graphics mode does not need a startup disconnect.")
        write.assert_not_called()

        actual_write = self.graphics._write

        def firmware_write(attribute, value):
            actual_write(attribute, value)
            os.rename(gpu, self.root / "removed-gpu")
            os.rename(audio, self.root / "removed-audio")

        with (
            patch.dict(os.environ, {"LEGION_GRAPHICS_APPLY_TRIGGER": "boot"}, clear=False),
            patch("legion_linux.graphics.time.sleep"),
            patch.object(self.graphics, "_check_clients"),
            patch.object(self.graphics, "_write", side_effect=firmware_write) as write,
        ):
            self.assertEqual(self.graphics.apply(), "NVIDIA graphics and audio are disconnected.")
        write.assert_called_once_with("igpumode", 1)
        self.assertEqual(self.graphics.selected(), Mode.IGPU_ONLY)
        self.assertEqual(self.graphics.status()["dgpu_state"], "detached")

    def test_apply_boot_trigger_skips_discrete_mode(self):
        self.write(self.legion / "gsync", 0)
        self.write(self.legion / "igpumode", 0)
        self.graphics.set_boot_default(BootDefault.IGPU_ONLY)

        with (
            patch.dict(os.environ, {"LEGION_GRAPHICS_APPLY_TRIGGER": "boot"}, clear=False),
            patch.object(self.graphics, "_write") as write,
        ):
            self.assertEqual(self.graphics.apply(), "The selected graphics mode does not need a startup disconnect.")
        write.assert_not_called()

    def test_removing_last_boot_installation_clears_boot_default(self):
        boot = self.graphics.boot
        with (
            patch.object(boot, "_check_local_paths"),
            patch.object(boot, "status", return_value={"setup_unavailable": None}),
            patch.object(boot, "reload"),
        ):
            self.graphics.configure_boot_support(BootSupportAction.ENABLE)
            self.graphics.set_boot_default(BootDefault.IGPU_ONLY)
            self.assertTrue(self.graphics.status()["boot_support"]["always_start_igpu_only"])
            self.graphics.configure_boot_support(BootSupportAction.DISABLE)
        self.assertFalse(self.graphics.boot_default.exists())
        self.assertFalse(self.graphics.status()["boot_support"]["always_start_igpu_only"])

    def test_boot_support_enable_upgrades_legacy_owned_unit_and_sleep_hook(self):
        boot = self.graphics.boot
        self.write(boot.unit, f"{LEGACY_OWNER}[Unit]\nDescription=Old\n")
        self.write(boot.sleep_hook, f"#!/bin/sh\n{LEGACY_OWNER}echo old\n")
        with (
            patch.object(boot, "_check_local_paths"),
            patch.object(boot, "status", return_value={"setup_unavailable": None}),
            patch.object(boot, "reload"),
        ):
            self.graphics.configure_boot_support(BootSupportAction.ENABLE)
        unit_text = boot.unit.read_text(encoding="ascii")
        hook_text = boot.sleep_hook.read_text(encoding="ascii")
        self.assertTrue(unit_text.startswith(OWNER))
        self.assertIn("Environment=LEGION_GRAPHICS_APPLY_TRIGGER=boot", unit_text)
        self.assertIn(
            "ConditionPathExists=|/sys/module/legion_laptop/drivers/platform:legion/PNP0C09:00/igpumode", unit_text
        )
        self.assertTrue(hook_text.startswith(f"#!/bin/sh\n{OWNER}"))
        self.assertIn("LEGION_GRAPHICS_APPLY_TRIGGER=resume", hook_text)


class SleepHookTest(unittest.TestCase):
    HOOK_PATH = Path(__file__).resolve().parents[1] / "legion_linux/legion-graphics-sleep"

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.bin_dir = self.root / "bin"
        self.bin_dir.mkdir()
        for tool in ("rm", "timeout"):
            resolved = shutil.which(tool)
            if resolved is None:
                self.fail(f"Required system utility {tool!r} not found in PATH")
            (self.bin_dir / tool).symlink_to(resolved)
        self.igpumode = self.root / "igpumode"
        self.igpumode.write_text("1\n", encoding="ascii")
        self.pci_devices = self.root / "pci_devices"
        self.pci_devices.mkdir()
        self.power_disk = self.root / "power_disk"
        self.power_disk.write_text("platform\n", encoding="ascii")
        self.tty_active = self.root / "tty_active"
        self.tty_active.write_text("tty2\n", encoding="ascii")
        self.state_file = self.root / "pre-sleep-vt"
        self.log_file = self.root / "calls.log"

    def install_stub(self, name, body):
        path = self.bin_dir / name
        path.write_text(f"#!/bin/sh\n{body}\n", encoding="ascii")
        path.chmod(0o755)

    def run_hook(self, phase, action="hibernate", sleep_action="hibernate"):
        env = {
            "PATH": str(self.bin_dir),
            "LEGION_SLEEP_PATH": str(self.bin_dir),
            "LEGION_IGPUMODE_PATH": str(self.igpumode),
            "LEGION_PCI_DEVICES_DIR": str(self.pci_devices),
            "LEGION_POWER_DISK_PATH": str(self.power_disk),
            "LEGION_TTY_ACTIVE": str(self.tty_active),
            "LEGION_SLEEP_VT_STATE": str(self.state_file),
            "TEST_LOG": str(self.log_file),
        }
        if sleep_action is not None:
            env["SYSTEMD_SLEEP_ACTION"] = sleep_action
        return subprocess.run(
            ["/bin/sh", str(self.HOOK_PATH), phase, action],
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )

    def test_pre_and_post_restore_vt_with_chvt_after_apply(self):
        self.install_stub(
            "legion_cli",
            'printf "legion_cli %s\\n" "$*" >> "$TEST_LOG"\n'
            'if [ "$*" = "graphics-mode apply --help" ] || [ "$*" = "graphics-mode apply" ]; then exit 0; fi\n'
            "exit 1",
        )
        self.install_stub("chvt", 'printf "chvt %s\\n" "$*" >> "$TEST_LOG"')
        self.install_stub("busctl", 'printf "busctl %s\\n" "$*" >> "$TEST_LOG"')

        pre = self.run_hook("pre")
        self.assertEqual(pre.returncode, 0, pre.stderr)
        self.assertEqual(self.state_file.read_text(encoding="ascii"), "2\n")

        self.tty_active.write_text("tty1\n", encoding="ascii")
        post = self.run_hook("post")
        self.assertEqual(post.returncode, 0, post.stderr)
        self.assertFalse(self.state_file.exists())
        self.assertEqual(
            self.log_file.read_text(encoding="ascii").splitlines(),
            [
                "legion_cli graphics-mode apply --help",
                "legion_cli graphics-mode apply",
                "chvt 2",
            ],
        )

    def test_post_skips_vt_switch_when_active_vt_unchanged(self):
        self.install_stub("legion_cli", 'printf "legion_cli %s\\n" "$*" >> "$TEST_LOG"')
        self.install_stub("chvt", 'printf "chvt %s\\n" "$*" >> "$TEST_LOG"')

        self.assertEqual(self.run_hook("pre").returncode, 0)
        post = self.run_hook("post")
        self.assertEqual(post.returncode, 0, post.stderr)
        self.assertFalse(self.state_file.exists())
        self.assertEqual(
            self.log_file.read_text(encoding="ascii").splitlines(),
            [
                "legion_cli graphics-mode apply --help",
                "legion_cli graphics-mode apply",
            ],
        )

    def test_post_falls_back_to_busctl_when_chvt_unavailable_or_fails(self):
        self.install_stub("legion_cli", 'printf "legion_cli %s\\n" "$*" >> "$TEST_LOG"')
        self.install_stub("busctl", 'printf "busctl %s\\n" "$*" >> "$TEST_LOG"')

        self.assertEqual(self.run_hook("pre").returncode, 0)
        self.tty_active.write_text("tty1\n", encoding="ascii")
        post = self.run_hook("post")
        self.assertEqual(post.returncode, 0, post.stderr)
        self.assertFalse(self.state_file.exists())
        self.assertEqual(
            self.log_file.read_text(encoding="ascii").splitlines()[-1],
            "busctl call org.freedesktop.login1 /org/freedesktop/login1/seat/seat0 org.freedesktop.login1.Seat SwitchTo u 2",
        )

        self.log_file.unlink()
        self.install_stub("chvt", 'printf "chvt %s\\n" "$*" >> "$TEST_LOG"\nexit 1')
        self.tty_active.write_text("tty3", encoding="ascii")
        self.assertEqual(self.run_hook("pre").returncode, 0)
        self.assertEqual(self.state_file.read_text(encoding="ascii"), "3\n")
        self.tty_active.write_text("tty1", encoding="ascii")
        post = self.run_hook("post")
        self.assertEqual(post.returncode, 0, post.stderr)
        self.assertEqual(
            self.log_file.read_text(encoding="ascii").splitlines()[-2:],
            [
                "chvt 3",
                "busctl call org.freedesktop.login1 /org/freedesktop/login1/seat/seat0 org.freedesktop.login1.Seat SwitchTo u 3",
            ],
        )

    def test_post_restores_vt_and_propagates_status_when_apply_fails(self):
        self.install_stub(
            "legion_cli",
            'printf "legion_cli %s\\n" "$*" >> "$TEST_LOG"\n'
            'if [ "$*" = "graphics-mode apply" ]; then exit 42; fi\n'
            "exit 0",
        )
        self.install_stub("chvt", 'printf "chvt %s\\n" "$*" >> "$TEST_LOG"')

        self.assertEqual(self.run_hook("pre").returncode, 0)
        self.tty_active.write_text("tty1\n", encoding="ascii")
        post = self.run_hook("post")
        self.assertEqual(post.returncode, 42)
        self.assertFalse(self.state_file.exists())
        self.assertEqual(
            self.log_file.read_text(encoding="ascii").splitlines(),
            [
                "legion_cli graphics-mode apply --help",
                "legion_cli graphics-mode apply",
                "chvt 2",
            ],
        )

    def test_suspend_exits_without_touching_state_file(self):
        self.install_stub("legion_cli", 'printf "legion_cli %s\\n" "$*" >> "$TEST_LOG"')
        self.install_stub("chvt", 'printf "chvt %s\\n" "$*" >> "$TEST_LOG"')

        pre = self.run_hook("pre", action="suspend", sleep_action="suspend")
        post = self.run_hook("post", action="suspend", sleep_action="suspend")
        self.assertEqual(pre.returncode, 0)
        self.assertEqual(post.returncode, 0)
        self.assertFalse(self.state_file.exists())
        self.assertFalse(self.log_file.exists())

    def test_pre_selects_shutdown_mode_when_igpu_only_and_dgpu_detached(self):
        pre = self.run_hook("pre")
        self.assertEqual(pre.returncode, 0, pre.stderr)
        self.assertEqual(self.power_disk.read_text(encoding="ascii"), "shutdown\n")

    def test_pre_preserves_hibernate_mode_when_hybrid_policy_selected(self):
        self.igpumode.write_text("0\n", encoding="ascii")
        pre = self.run_hook("pre")
        self.assertEqual(pre.returncode, 0, pre.stderr)
        self.assertEqual(self.power_disk.read_text(encoding="ascii"), "platform\n")

    def test_pre_preserves_hibernate_mode_when_nvidia_gpu_attached(self):
        gpu = self.pci_devices / "0000:01:00.0"
        gpu.mkdir()
        (gpu / "vendor").write_text("0x10de\n", encoding="ascii")
        (gpu / "class").write_text("0x030000\n", encoding="ascii")

        pre = self.run_hook("pre")
        self.assertEqual(pre.returncode, 0, pre.stderr)
        self.assertEqual(self.power_disk.read_text(encoding="ascii"), "platform\n")

    def test_post_passes_resume_trigger_to_legion_cli(self):
        self.install_stub(
            "legion_cli",
            'printf "trigger=%s args=%s\\n" "${LEGION_GRAPHICS_APPLY_TRIGGER:-unset}" "$*" >> "$TEST_LOG"',
        )
        post = self.run_hook("post")
        self.assertEqual(post.returncode, 0, post.stderr)
        self.assertEqual(
            self.log_file.read_text(encoding="ascii").splitlines(),
            [
                "trigger=unset args=graphics-mode apply --help",
                "trigger=resume args=graphics-mode apply",
            ],
        )

    def test_pre_preserves_power_disk_for_hybrid_sleep(self):
        self.power_disk.write_text("suspend\n", encoding="ascii")
        pre = self.run_hook("pre", action="hybrid-sleep", sleep_action="hybrid-sleep")
        self.assertEqual(pre.returncode, 0, pre.stderr)
        self.assertEqual(self.power_disk.read_text(encoding="ascii"), "suspend\n")


if __name__ == "__main__":
    unittest.main()
