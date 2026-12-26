"""Read and change Lenovo graphics modes and check whether NVIDIA is connected."""

from contextlib import contextmanager
from enum import Enum
import fcntl
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import time

from legion_linux.legion import LEGION_SYS_BASEPATH
from legion_linux.graphics_boot import BootSupportAction, GraphicsBoot


class LiveSwitchBlocked(RuntimeError):
    """The desktop release stopped while firmware was still in Hybrid."""


class LiveSwitchIncomplete(RuntimeError):
    """Firmware or desktop device recovery needs attention."""


class Mode(str, Enum):
    HYBRID = "hybrid"
    IGPU_ONLY = "hybrid-igpu-only"
    AUTO = "hybrid-auto"
    DISCRETE = "discrete"


class BootDefault(str, Enum):
    IGPU_ONLY = "hybrid-igpu-only"
    KEEP = "keep"


IGPU_MODES = (Mode.HYBRID, Mode.IGPU_ONLY, Mode.AUTO)


class GraphicsMode:
    def __init__(
        self,
        legion=Path(LEGION_SYS_BASEPATH),
        sysfs=Path("/sys"),
        devices=Path("/dev"),
        state=Path("/var/lib/legion-graphics"),
        mounts=Path("/proc/self/mounts"),
    ):
        self.legion = legion
        self.sysfs = sysfs
        self.devices = devices
        self.pending = state / "igpu-only-request"
        self.boot_default = state / "boot-default"
        self.mounts = mounts
        self.boot = GraphicsBoot()

    @contextmanager
    def _lock_request(self):
        if os.geteuid() != 0:
            raise RuntimeError("Run graphics mode changes as root.")
        self.pending.parent.mkdir(parents=True, exist_ok=True)
        with (self.pending.parent / "lock").open("a", encoding="ascii") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    @staticmethod
    def _boot_id():
        return Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()

    def _read(self, attribute):
        return (self.legion / attribute).read_text(encoding="ascii").strip()

    def _write(self, attribute, value):
        path = self.legion / attribute
        path.write_text(f"{value}\n", encoding="ascii")
        if attribute != "notify_dgpu" and self._read(attribute) != str(value):
            raise RuntimeError(f"Firmware did not accept {attribute}={value}.")

    def _supports(self, attribute):
        try:
            return int(self._read(f"issupport{attribute}")) > 0 and (self.legion / attribute).is_file()
        except FileNotFoundError:
            return False

    def choices(self):
        mux = self._supports("gsync")
        policy = self._supports("igpumode")
        modes = list(IGPU_MODES if policy else [Mode.HYBRID] if mux else [])
        if mux:
            modes.append(Mode.DISCRETE)
        return modes

    def selected(self):
        modes = self.choices()
        if not modes:
            raise RuntimeError("The firmware does not expose graphics modes.")
        if Mode.DISCRETE in modes and self._read("gsync") == "0":
            return Mode.DISCRETE
        if Mode.IGPU_ONLY not in modes:
            return Mode.HYBRID
        raw = int(self._read("igpumode"))
        if not 0 <= raw < len(IGPU_MODES):
            raise RuntimeError(f"Unknown firmware iGPU mode {raw}.")
        return IGPU_MODES[raw]

    def _nvidia_functions(self):
        devices = self.sysfs / "bus/pci/devices"
        functions = []
        for entry in devices.iterdir():
            try:
                vendor = (entry / "vendor").read_text(encoding="ascii").strip()
            except FileNotFoundError:
                continue
            if vendor == "0x10de":
                functions.append(entry)
        return functions

    def status(self):
        functions = self._nvidia_functions()
        state = "detached"
        if functions:
            display = any((device / "class").read_text(encoding="ascii").startswith("0x03") for device in functions)
            state = (
                "attached" if display and all((device / "driver").is_symlink() for device in functions) else "partial"
            )
        supported = self._supports_igpu_disconnect()
        boot_status = self.boot.status(supported, which=shutil.which)
        boot_status["always_start_igpu_only"] = self._always_start_igpu_only()
        return {
            "schema_version": 2,
            "live_igpu_switch": supported,
            "selected_mode": self.selected().value,
            "pending_mode": Mode.IGPU_ONLY.value if self.pending.is_file() else None,
            "dgpu_state": state,
            "available_modes": [mode.value for mode in self.choices()],
            "boot_support": boot_status,
        }

    def _always_start_igpu_only(self):
        try:
            return self.boot_default.read_text(encoding="ascii").strip() == BootDefault.IGPU_ONLY.value
        except FileNotFoundError:
            return False

    def _supports_igpu_disconnect(self):
        dmi = self.sysfs / "class/dmi/id"
        try:
            model = (dmi / "product_name").read_text(encoding="ascii").strip()
            bios = (dmi / "bios_version").read_text(encoding="ascii").strip()
        except FileNotFoundError:
            return False
        return model == "82Y4" and bios.startswith("M1CN") and self._supports("igpumode")

    def _check_model(self):
        if not self._supports_igpu_disconnect():
            raise RuntimeError("iGPU-only disconnection has been verified on the Legion Slim 7 16APH8 (82Y4).")

    def configure_boot_support(self, action):
        with self._lock_request():
            if action == BootSupportAction.ENABLE:
                self._check_model()
                unavailable = self.boot.status(True, which=shutil.which, require_system_lsof=True)["setup_unavailable"]
                if unavailable == "missing-systemd":
                    raise RuntimeError("Graphics boot support requires systemd.")
                if unavailable == "missing-lsof":
                    raise RuntimeError("Install lsof system-wide before enabling graphics boot support.")
                self.boot.configure(enable=True)
            elif action == BootSupportAction.DISABLE:
                self.boot.configure(enable=False)
            if not self.boot.enabled():
                self.pending.unlink(missing_ok=True)
                self.boot_default.unlink(missing_ok=True)
            self.boot.reload()

    def set_boot_default(self, policy):
        with self._lock_request():
            if policy == BootDefault.IGPU_ONLY:
                self._check_model()
                request = self.boot_default.with_suffix(".tmp")
                request.write_text(f"{BootDefault.IGPU_ONLY.value}\n", encoding="ascii")
                request.replace(self.boot_default)
                return "Always start in iGPU-only mode is enabled."
            self.boot_default.unlink(missing_ok=True)
            return "Always start in iGPU-only mode is disabled."

    @staticmethod
    def _check_attached(functions):
        graphics = [device for device in functions if (device / "class").read_text(encoding="ascii").startswith("0x03")]
        audio = [device for device in functions if (device / "class").read_text(encoding="ascii").startswith("0x04")]
        if (
            len(functions) != 2
            or len(graphics) != 1
            or len(audio) != 1
            or graphics[0].name[:-1] != audio[0].name[:-1]
            or not all((device / "driver").is_symlink() for device in functions)
        ):
            raise RuntimeError(
                "NVIDIA graphics and audio must both be attached. Restart to recover an incomplete switch."
            )
        return graphics[0], audio[0]

    @staticmethod
    def _asleep(gpu):
        return all(
            (gpu / attribute).read_text(encoding="ascii").strip() == expected
            for attribute, expected in (
                ("power_state", "D3cold"),
                ("power/runtime_status", "suspended"),
                ("power/runtime_usage", "0"),
            )
        )

    @staticmethod
    def _resync_power(gpu):
        control = gpu / "power/control"
        try:
            previous = control.read_text(encoding="ascii").strip()
        except FileNotFoundError:
            return False
        if previous != "auto":
            return False
        try:
            control.write_text("on\n", encoding="ascii")
        except FileNotFoundError:
            return False
        finally:
            try:
                control.write_text(f"{previous}\n", encoding="ascii")
            except FileNotFoundError:
                pass
        return True

    def _client_nodes(self, gpu, audio):
        drm = [
            self.devices / "dri" / node.name
            for node in (gpu / "drm").glob("*")
            if re.fullmatch(r"card\d+|renderD\d+", node.name)
        ]
        sound = [
            self.devices / "snd" / node.name
            for node in (self.sysfs / "class/sound").glob("*")
            if audio.resolve() in node.resolve().parents
        ]
        nvidia = []
        for entry in self.devices.glob("nvidia*"):
            # /dev/nvidiactl is a driver-global control node kept open by EGL/VA-API
            # probes even when no GPU is attached and holds no per-GPU usage reference.
            if entry.name == "nvidiactl":
                continue
            if entry.is_dir():
                nvidia.extend(entry.iterdir())
            else:
                nvidia.append(entry)
        nodes = sorted({node for node in [*nvidia, *drm, *sound] if node.is_char_device()})
        if not nodes:
            raise RuntimeError("Could not find NVIDIA device files to check.")
        return nodes

    def _fuse_mounts(self):
        try:
            text = self.mounts.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return []
        mounts = set()
        for line in text.splitlines():
            fields = line.split()
            if len(fields) < 3:
                continue
            fstype = fields[2]
            if fstype != "fuse" and not fstype.startswith("fuse."):
                continue
            target = re.sub(r"\\([0-7]{3})", lambda match: chr(int(match.group(1), 8)), fields[1])
            if target == "/" or target == "/dev" or target.startswith("/dev/"):
                continue
            mounts.add(target)
        return sorted(mounts)

    @staticmethod
    def _node_ids(nodes):
        identities = {}
        for node in nodes:
            info = node.stat()
            identities[node] = (info.st_dev, info.st_ino, info.st_rdev)
        return identities

    def _check_clients(self, gpu, audio, expected=None):
        nodes = self._client_nodes(gpu, audio)
        if expected is not None and self._node_ids(nodes) != expected:
            raise RuntimeError("NVIDIA device files changed during the switch. Try again.")
        exempt = [arg for mount in self._fuse_mounts() for arg in ("-e", mount)]
        try:
            result = subprocess.run(
                ["lsof", "-w", *exempt, "-nP", "+c", "0", "-f", "--", *map(str, nodes)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=5,
                check=False,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired) as error:
            raise RuntimeError("Could not inspect NVIDIA clients. Install lsof and run before sign-in.") from error
        if result.stdout.strip():
            lines = result.stdout.strip().splitlines()
            holders = "\n".join(lines[:17])
            if len(lines) > 17:
                holders += f"\n{len(lines) - 17} more open handles."
            raise RuntimeError(f"NVIDIA device files are still open.\n{holders}")
        # Older lsof versions return 1 with no output when no process matches.
        if result.returncode not in (0, 1) or result.stderr.strip():
            raise RuntimeError(f"Could not inspect NVIDIA clients. {result.stderr.strip()}")

    def _wait_for_idle(self):
        for _ in range(30):
            functions = self._nvidia_functions()
            if not functions:
                return functions
            if len(functions) == 2 and all((device / "driver").is_symlink() for device in functions):
                try:
                    gpu, _ = self._check_attached(functions)
                    if self._asleep(gpu):
                        return functions
                except FileNotFoundError:
                    pass
            time.sleep(1)
        return self._nvidia_functions()

    def _try_power_resync(self, functions):
        if len(functions) != 2 or not all((device / "driver").is_symlink() for device in functions):
            return False
        try:
            gpu, _ = self._check_attached(functions)
            if not (self._asleep(gpu) and self._resync_power(gpu)):
                return False
        except FileNotFoundError:
            return False
        if not self._wait_for_idle():
            return True
        for _ in range(5):
            time.sleep(1)
            if not self._nvidia_functions():
                return True
        return False

    def _verify_detach_ready(self, functions, select, live_nodes, client_ids):
        gpu, audio = self._check_attached(functions)
        if live_nodes:
            self._check_live_nodes(gpu, live_nodes)
            self._check_display_outputs(gpu)
        self._check_clients(gpu, audio, client_ids)
        if not self._asleep(gpu):
            raise RuntimeError("NVIDIA must be in D3cold before requesting disconnection.")
        if self.selected() != (Mode.HYBRID if select else Mode.IGPU_ONLY):
            raise RuntimeError("Graphics state changed during the device check. Try again before sign-in.")

    def _detach(self, select, live_nodes=(), client_ids=None):
        self._check_model()
        functions = self._wait_for_idle()
        power_resynced = False
        for _ in range(5):
            if not functions:
                if select:
                    raise RuntimeError("NVIDIA must be present to select iGPU-only from hybrid mode.")
                return
            self._verify_detach_ready(functions, select, live_nodes, client_ids)
            if select:
                self._write("igpumode", 1)
                select = False
            else:
                self._write("notify_dgpu", 1)
            time.sleep(5)
            functions = self._nvidia_functions()
            if not functions:
                return
            # After shutdown-mode hibernation, ACPI PG00's cached on-state
            # (M239) can stay 0 while the GPU rail is still powered on, so
            # PG00._OFF skips cutting power and DGHP(0) only sets DGBS=1.
            # One D3cold -> D0 -> D3cold cycle runs PG00._ON (syncing M239=1)
            # and PG00._OFF (cutting rail power and firing the deferred eject).
            if not live_nodes and not power_resynced:
                power_resynced = True
                if self._try_power_resync(functions):
                    return
                functions = self._nvidia_functions()
        if self._nvidia_functions():
            raise RuntimeError("The firmware request did not disconnect NVIDIA.")

    @staticmethod
    def _drm_nodes(gpu):
        nodes = sorted(node for node in (gpu / "drm").iterdir() if re.fullmatch(r"card\d+|renderD\d+", node.name))
        if len(nodes) != 2 or not nodes[0].name.startswith("card") or not nodes[1].name.startswith("renderD"):
            raise RuntimeError("Could not identify both NVIDIA display and render devices.")
        return nodes

    def _check_live_nodes(self, gpu, expected):
        if self._drm_nodes(gpu) != expected:
            raise RuntimeError("NVIDIA device identities changed.")
        for node in expected:
            info = (self.devices / "dri" / node.name).stat()
            number = (node / "dev").read_text(encoding="ascii").strip()
            if not stat.S_ISCHR(info.st_mode) or number != f"{os.major(info.st_rdev)}:{os.minor(info.st_rdev)}":
                raise RuntimeError("Could not verify the NVIDIA device files for client inspection.")

    def _check_display_outputs(self, gpu):
        # The desktop needs an enabled output on a different GPU during removal.
        drm = self.sysfs / "class/drm"
        outputs = drm.glob("card*-*/enabled")
        other_enabled = False
        for output in outputs:
            value = output.read_text(encoding="ascii").strip()
            if value not in ("enabled", "disabled"):
                raise RuntimeError("Could not verify which GPU drives the display.")
            if value == "enabled":
                card = output.parent.name.split("-", 1)[0]
                device = (drm / card / "device").resolve(strict=True)
                if device == gpu.resolve():
                    raise RuntimeError("Disconnect displays driven by NVIDIA and try again.")
                if (device / "class").read_text(encoding="ascii").startswith("0x03"):
                    other_enabled = True
        if not other_enabled:
            raise RuntimeError("An active display on another GPU is required for a live switch.")

    def _schedule(self):
        request = self.pending.with_suffix(".tmp")
        request.write_text(f"{self._boot_id()}\n", encoding="ascii")
        request.replace(self.pending)

    def _handle_live_switch_failure(self, notified, recovery, error):
        if self.selected() != Mode.HYBRID:
            raise LiveSwitchIncomplete(f"{error}{recovery}") from error
        restore_errors = []
        for node, restore_action in reversed(notified):
            try:
                (node / "uevent").write_text(f"{restore_action}\n", encoding="ascii")
            except OSError as restore_error:
                restore_errors.append(str(restore_error))
        if restore_errors:
            raise LiveSwitchIncomplete(
                "Could not restore desktop devices: " + ", ".join(restore_errors) + recovery
            ) from error
        raise LiveSwitchBlocked(f"{error}\nTry again after releasing NVIDIA.{recovery}") from error

    def switch_integrated_live(self):
        with self._lock_request():
            self._check_model()
            if self.selected() != Mode.HYBRID:
                raise RuntimeError("Select Hybrid before trying a live switch.")
            if not shutil.which("lsof"):
                raise RuntimeError("Install lsof system-wide to check which processes have NVIDIA open.")
            fallback = self.boot.enabled() and self.boot.has_lsof(which=shutil.which)
            if fallback:
                self._schedule()
            else:
                self.pending.unlink(missing_ok=True)
            recovery = " Integrated graphics is scheduled for restart." if fallback else ""
            notified = []
            try:
                gpu, audio = self._check_attached(self._nvidia_functions())
                client_ids = self._node_ids(self._client_nodes(gpu, audio))
                self._check_display_outputs(gpu)
                nodes = self._drm_nodes(gpu)
                self._check_live_nodes(gpu, nodes)
                devices = [(node, "add") for node in nodes]
                # ALSA announces a ready card with a change event after its controls exist.
                devices.extend(
                    (card, "change") for card in (audio / "sound").glob("card*") if re.fullmatch(r"card\d+", card.name)
                )
                for node, restore_action in devices:
                    (node / "uevent").write_text("remove\n", encoding="ascii")
                    notified.append((node, restore_action))
                # Give display and audio services time to release their handles.
                time.sleep(1)
                self._detach(select=True, live_nodes=nodes, client_ids=client_ids)
            except (OSError, RuntimeError, ValueError) as error:
                self._handle_live_switch_failure(notified, recovery, error)
            self.pending.unlink(missing_ok=True)
            return "NVIDIA graphics and audio are disconnected."

    def apply(self):
        with self._lock_request():
            selected = self.selected()
            trigger = os.environ.get("LEGION_GRAPHICS_APPLY_TRIGGER", "").strip().lower()
            if self.pending.is_file():
                if self.pending.read_text(encoding="ascii").strip() == self._boot_id():
                    return "iGPU-only is scheduled for the next boot."
                if selected not in (Mode.HYBRID, Mode.IGPU_ONLY):
                    raise RuntimeError("iGPU-only requires Hybrid. Select Hybrid and restart.")
                self._detach(select=selected == Mode.HYBRID)
                self.pending.unlink()
            elif selected == Mode.IGPU_ONLY:
                self._detach(select=False)
            elif selected == Mode.HYBRID and trigger == "boot" and self._always_start_igpu_only():
                self._detach(select=True)
            else:
                return "The selected graphics mode does not need a startup disconnect."
            return "NVIDIA graphics and audio are disconnected."

    def set(self, mode):
        if mode not in self.choices():
            raise RuntimeError(f"The firmware does not advertise {mode.value}.")
        if mode == Mode.AUTO:
            raise RuntimeError("Hybrid Auto can eject NVIDIA after an AC power change. Automatic switching is pending.")
        with self._lock_request():
            selected = self.selected()
            if mode == Mode.IGPU_ONLY:
                self._check_model()
                if selected not in (Mode.HYBRID, Mode.IGPU_ONLY):
                    raise RuntimeError("Select Hybrid and restart before switching to iGPU-only.")
                self._schedule()
                return "iGPU-only is scheduled. Restart to disconnect NVIDIA before sign-in."
            result = self._set_hybrid_or_discrete(mode, selected)
            if self.pending.is_file():
                self.pending.unlink()
                return f"Canceled the scheduled iGPU-only switch. {result}"
            return result

    def _set_hybrid_or_discrete(self, mode, selected):
        if mode == selected:
            return f"{mode.value} is already selected."
        if selected in (Mode.IGPU_ONLY, Mode.AUTO):
            self._check_model()
            functions = self._nvidia_functions()
            if functions:
                self._check_attached(functions)
            self._write("igpumode", 0)
        if Mode.DISCRETE in (mode, selected):
            # The firmware reports the current MUX position until the next boot.
            (self.legion / "gsync").write_text(f"{int(mode == Mode.HYBRID)}\n", encoding="ascii")
            return f"Requested {mode.value}. Restart to apply the display routing."
        return "Hybrid is selected."
