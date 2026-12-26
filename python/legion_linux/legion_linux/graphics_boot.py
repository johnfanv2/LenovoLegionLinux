"""Set up the one-shot graphics startup unit and hibernate sleep hook."""

from enum import Enum
import os
from pathlib import Path
import shlex
import shutil
import subprocess
from tempfile import NamedTemporaryFile

UNIT_NAME = "legion-graphics.service"
SLEEP_HOOK_NAME = "legion-graphics"
SLEEP_TEMPLATE_NAME = "legion-graphics-sleep"
BOOT_PATH = "/run/current-system/sw/bin:/usr/local/bin:/usr/bin:/bin"
LOCAL_UNITS = Path("/etc/systemd/system.attached")
LOCAL_SLEEP_HOOKS = Path("/etc/systemd/system-sleep")
SYSTEM_UNITS = (
    Path("/etc/systemd/system"),
    Path("/usr/local/lib/systemd/system"),
    Path("/usr/lib/systemd/system"),
    Path("/lib/systemd/system"),
)
OWNER = "# Managed by legion_cli graphics-mode boot-support.\n"
LEGACY_OWNER = "# Installed by legion_cli for AppImage graphics boot support.\n"
OWNERS = (OWNER, LEGACY_OWNER)


class BootSupportAction(str, Enum):
    ENABLE = "enable"
    DISABLE = "disable"
    CLEANUP = "cleanup"


def _wants_directory(unit_directory):
    return unit_directory / "display-manager.service.wants"


def _enabled(unit_directory):
    link = _wants_directory(unit_directory) / UNIT_NAME
    return link.is_symlink() and link.is_file()


def _has_owner_marker(path, after_shebang=False):
    if path.is_symlink() or not path.is_file():
        return False
    try:
        with path.open(encoding="ascii", errors="replace") as stream:
            if after_shebang and stream.readline() != "#!/bin/sh\n":
                return False
            return stream.readline() in OWNERS
    except OSError:
        return False


def _unit_path(unit_file):
    try:
        text = unit_file.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return BOOT_PATH
    in_service = False
    configured_path = None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("[") and line.endswith("]"):
            in_service = line == "[Service]"
            continue
        if not in_service or not line.startswith("Environment="):
            continue
        value = line.split("=", 1)[1].strip()
        if not value:
            configured_path = None
            continue
        try:
            tokens = shlex.split(value)
        except ValueError:
            continue
        for token in tokens:
            if token.startswith("PATH="):
                configured_path = token.split("=", 1)[1]
    return configured_path or BOOT_PATH


class GraphicsBoot:
    def __init__(self, local=LOCAL_UNITS, system=SYSTEM_UNITS, sleep_hooks=LOCAL_SLEEP_HOOKS):
        self.local = local
        self.system = system
        self.unit = local / UNIT_NAME
        self.link = _wants_directory(local) / UNIT_NAME
        self.sleep_hook = sleep_hooks / SLEEP_HOOK_NAME

    def _owns_unit(self):
        return _has_owner_marker(self.unit)

    def _owns_sleep_hook(self):
        return _has_owner_marker(self.sleep_hook, after_shebang=True)

    def _enabled_units(self):
        units = []
        for location in (*self.system, self.local):
            link = _wants_directory(location) / UNIT_NAME
            if link.is_symlink() and link.is_file():
                units.append(link)
        return units

    def enabled(self):
        return bool(self._enabled_units())

    def has_lsof(self, which=shutil.which, require_system_lsof=False):
        if require_system_lsof:
            return bool(which("lsof", path=BOOT_PATH))
        units = self._enabled_units()
        if not units:
            return bool(which("lsof", path=BOOT_PATH))
        return any(bool(which("lsof", path=_unit_path(unit))) for unit in units)

    def status(self, supported_model, which=shutil.which, require_system_lsof=False):
        reason = None
        if not supported_model:
            reason = "unsupported-model"
        elif not Path("/run/systemd/system").is_dir():
            reason = "missing-systemd"
        elif not self.has_lsof(which=which, require_system_lsof=require_system_lsof):
            reason = "missing-lsof"
        return {
            "enabled": supported_model and Path("/run/systemd/system").is_dir() and self.enabled(),
            # Retained key name for external GUI compatibility.
            "appimage_enabled": self._owns_unit() and _enabled(self.local),
            "setup_unavailable": reason,
        }

    @staticmethod
    def _write_atomic(target, content, mode):
        with NamedTemporaryFile(mode="w", dir=target.parent, encoding="ascii", delete=False) as stream:
            temporary = Path(stream.name)
            try:
                stream.write(content)
                stream.flush()
                os.fchmod(stream.fileno(), mode)
                temporary.replace(target)
            finally:
                temporary.unlink(missing_ok=True)

    def _check_local_paths(self):
        checked = set()
        for leaf in (self.link.parent, self.sleep_hook.parent):
            for directory in (*reversed(leaf.parents), leaf):
                if directory in checked:
                    continue
                checked.add(directory)
                if not directory.exists() and not directory.is_symlink():
                    continue
                info = directory.lstat()
                if directory.is_symlink() or not directory.is_dir() or info.st_uid != 0 or info.st_mode & 0o022:
                    raise RuntimeError(f"Boot support requires an administrator-controlled directory: {directory}.")
        if (self.unit.exists() or self.unit.is_symlink()) and not self._owns_unit():
            raise RuntimeError(f"Another installation owns {self.unit}.")
        if (self.sleep_hook.exists() or self.sleep_hook.is_symlink()) and not self._owns_sleep_hook():
            raise RuntimeError(f"Another installation owns {self.sleep_hook}.")
        if self.link.is_symlink() and self.link.readlink() == Path("..", UNIT_NAME):
            return
        if self.link.exists() or self.link.is_symlink():
            raise RuntimeError(f"Another installation owns {self.link}.")

    def configure(self, enable):
        self._check_local_paths()
        if enable:
            self.link.parent.mkdir(parents=True, exist_ok=True)
            self.sleep_hook.parent.mkdir(parents=True, exist_ok=True)
            unit_content = OWNER + Path(__file__).with_name(UNIT_NAME).read_text(encoding="ascii")
            if not self._owns_unit() or self.unit.read_text(encoding="ascii", errors="replace") != unit_content:
                self._write_atomic(self.unit, unit_content, 0o644)
            if not self.link.is_symlink():
                self.link.symlink_to(Path("..", UNIT_NAME))
            hook_template = Path(__file__).with_name(SLEEP_TEMPLATE_NAME).read_text(encoding="ascii")
            shebang, rest = hook_template.split("\n", 1)
            if shebang != "#!/bin/sh":
                raise RuntimeError(f"Unexpected sleep hook shebang: {shebang}.")
            hook_content = f"{shebang}\n{OWNER}{rest}"
            if (
                not self._owns_sleep_hook()
                or self.sleep_hook.read_text(encoding="ascii", errors="replace") != hook_content
            ):
                self._write_atomic(self.sleep_hook, hook_content, 0o755)
        else:
            if self._owns_unit():
                if self.link.is_symlink():
                    self.link.unlink()
                self.unit.unlink()
            if self._owns_sleep_hook():
                self.sleep_hook.unlink()

    @staticmethod
    def reload():
        systemctl = shutil.which("systemctl", path=BOOT_PATH)
        if systemctl and Path("/run/systemd/system").is_dir():
            subprocess.run([systemctl, "daemon-reload"], check=True, timeout=5)
