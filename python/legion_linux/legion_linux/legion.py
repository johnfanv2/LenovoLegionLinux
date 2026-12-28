# pylint: disable=too-many-lines
import os
import glob
from dataclasses import asdict, dataclass
import shutil
import time
from typing import Callable, List, Optional, Tuple, Dict
from pathlib import Path
import logging
import subprocess
import struct
import tempfile
import zlib
from datetime import datetime
from math import isfinite
import yaml

try:
    from PIL import Image

    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False
    Image = None  # type: ignore[assignment]

# import jsonrpyc
# import inotify.adapters


log = logging.getLogger(__name__)
kernel_version = tuple(map(int, os.uname().release.split("-")[0].split(".")))

DEFAULT_ENCODING = "utf8"
DEFAULT_CONFIG_DIR = "/etc/legion_linux"
if kernel_version >= (7, 0, 0):
    LEGION_SYS_BASEPATH = "/sys/module/legion_laptop/drivers/platform:legion/legion"
else:
    LEGION_SYS_BASEPATH = "/sys/module/legion_laptop/drivers/platform:legion/PNP0C09:00"
IDEAPAD_SYS_BASEPATH = "/sys/bus/platform/drivers/ideapad_acpi/VPC2004:00"
PLATFORM_PROFILE_CLASS_DIR = "/sys/class/platform-profile"
FIRMWARE_ATTRIBUTES_DIR = "/sys/class/firmware-attributes"
PLATFORM_PROFILE_ACPI_PATH = "/sys/firmware/acpi/platform_profile"
PLATFORM_PROFILE_ACPI_CHOICES_PATH = "/sys/firmware/acpi/platform_profile_choices"
PLATFORM_PROFILE_PROVIDER_PRIORITY = ("lenovo-wmi-gamezone", "lenovo-legion")
LBLDVC_FILE = "/sys/firmware/efi/efivars/LBLDVC-871455d1-5576-4fb8-9865-af0824463c9f"
LBLDESP_FILE = "/sys/firmware/efi/efivars/LBLDESP-871455d0-5576-4fb8-9865-af0824463b9e"


def is_root_user():
    return os.geteuid() == 0


def get_dmesg(only_tail=False, filter_log=True):
    try:
        if filter_log:
            cmd = "dmesg | grep legion | tail -n 20" if only_tail else "dmesg | grep legion"
        else:
            cmd = "dmesg | tail -n 20" if only_tail else "dmesg"
        with subprocess.Popen(["bash", "-c", cmd], stdout=subprocess.PIPE) as process:
            out, _ = process.communicate(timeout=1)
            out_str = out.decode(DEFAULT_ENCODING, errors="replace")
            return out_str
    except (OSError, subprocess.SubprocessError) as ex:
        log.error(ex)
        return str(ex)


@dataclass(order=True)
class FanCurveEntry:
    fan1_speed: float  # fan speed in rpm
    fan2_speed: float  # fan speed in rpm
    cpu_lower_temp: int
    cpu_upper_temp: int
    gpu_lower_temp: int
    gpu_upper_temp: int
    ic_lower_temp: int
    ic_upper_temp: int
    acceleration: int
    deceleration: int

    def is_empty(self):
        """Returns True if the entry holds no data (all values are zero).

        Such entries are read back for fan curve points beyond the size
        supported by the EC and must not be written back to the EC.
        """
        return (
            self.fan1_speed == 0
            and self.fan2_speed == 0
            and self.cpu_lower_temp == 0
            and self.cpu_upper_temp == 0
            and self.gpu_lower_temp == 0
            and self.gpu_upper_temp == 0
            and self.ic_lower_temp == 0
            and self.ic_upper_temp == 0
            and self.acceleration == 0
            and self.deceleration == 0
        )


class Serializable:
    def __init__(self) -> None:
        pass

    def to_yaml(self):
        raise NotImplementedError()

    @classmethod
    def from_yaml(cls, yaml_str: str):
        raise NotImplementedError()

    def save_to_file(self, filename, create_dir=True):
        name = type(self).__name__
        if create_dir:
            directory = Path(filename).parent.resolve()
            log.info("Create directory %s for presets", directory)
            Path(directory).mkdir(parents=True, exist_ok=True)
        log.info("Trying to save %s to %s", name, filename)
        with open(filename, "w", encoding=DEFAULT_ENCODING) as filepointer:
            filepointer.write(self.to_yaml())
        log.info("Saved %s to %s", name, filename)

    @classmethod
    def load_from_file(cls, filename):
        with open(filename, "r", encoding=DEFAULT_ENCODING) as filepointer:
            return cls.from_yaml(filepointer.read())


@dataclass
class FanCurve(Serializable):
    name: str
    entries: List[FanCurveEntry]
    enable_minifancurve: bool = True

    def to_yaml(self):
        return yaml.dump(asdict(self), default_flow_style=False, sort_keys=False)

    @classmethod
    def from_yaml(cls, yaml_str):
        data = yaml.load(yaml_str, Loader=yaml.SafeLoader)
        name = data["name"]
        entries = [FanCurveEntry(**entry) for entry in data["entries"]]
        enable_minifancurve = bool(data["enable_minifancurve"]) if "enable_minifancurve" in data else True
        fan_curve = cls(name, entries, enable_minifancurve)
        return fan_curve


# pylint: disable=too-few-public-methods


class NamedValue:
    value: str
    name: str

    def __init__(self, value, name):
        self.value = value
        self.name = name


def write_file_with_legion_cli(name, values):
    cmd_list = ["pkexec", "legion_cli", "set-feature", name]
    cmd_list = cmd_list + [str(val) for val in values]
    log.info('FileFeature %s execute "%s"', name, cmd_list)
    out_str = ""
    err_str = ""
    try:
        with subprocess.Popen(cmd_list, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
            stdout, stderr = process.communicate(timeout=None)
            out_str = stdout.decode(DEFAULT_ENCODING, errors="replace")
            err_str = stderr.decode(DEFAULT_ENCODING, errors="replace")
            returncode = process.returncode
            log.info("FileFeature %s executed with code %d: %s; %s", name, returncode, out_str, err_str)
        if returncode != 0:
            log.error("FileFeature %s failed with code %d: %s; %s", name, returncode, out_str, err_str)
            raise RuntimeError(f"legion_cli failed for {name} with code {returncode}: {err_str}")
    except IOError as err:
        log.error("FileFeature %s executed with error %s and out %s and err %s", name, str(err), out_str, err_str)
        log.error(get_dmesg(only_tail=True, filter_log=False))
        raise err


# def write_file_with_legion_cli_rpc(name, value):


class Feature:
    features: List["FileFeature"] = []
    default_use_legion_cli_to_write: bool = False

    use_legion_cli_to_write: bool

    def __init__(self) -> None:
        Feature.features.append(self)
        self.use_legion_cli_to_write = Feature.default_use_legion_cli_to_write
        self.callbacks = []

    def set_str_value(self, value: str):
        pass

    def set_str_values(self, values: List[str]):
        self.set_str_value(values[0])

    def name(self):
        return type(self).__name__

    def add_callback(self, callback: Callable[[any], None]):
        self.callbacks.append(callback)

    def _notify(self):
        log.info("Notifying subscribers of change")
        for func in self.callbacks:
            func(self)

    def exists(self):
        return True

    def get_values(self) -> List[NamedValue]:
        return []

    @staticmethod
    def set_feature_to_str_value(name: str, values: List[str]):
        for feat in Feature.features:
            if feat.name() == name:
                if len(values) == 1:
                    feat.set_str_value(values[0])
                else:
                    feat.set_str_values(values)
                return True
        return False

    @staticmethod
    def set_feature_to_value(name: str, value):
        for feat in Feature.features:
            if feat.name() == name:
                feat.set(value)
                return True
        return False


def parse_bool_str(value: str) -> bool:
    parsed = str(value).strip().lower()
    if parsed in ("1", "true", "yes", "on"):
        return True
    if parsed in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"Invalid boolean value {value}")


class BoolSettingFeature(Feature):

    def __init__(self, name) -> None:
        super().__init__()
        self._name = name
        self.value = True

    def name(self):
        return self._name

    def set(self, value: bool):
        log.info("Setting feature %s to %d", self.name(), value)
        self.value = value
        self._notify()

    def set_str_value(self, value: str):
        return self.set(parse_bool_str(value))

    def get(self) -> bool:
        return self.value


class EnumSettingFeature(Feature):
    def __init__(self, name, value, all_values: List[NamedValue]) -> None:
        super().__init__()
        self._name = name
        self._all_values = all_values
        self.value = value

    def name(self):
        return self._name

    def get_values(self) -> List[NamedValue]:
        return self._all_values

    def set(self, value: str):
        log.info("Setting feature %s to %s", self.name(), str(value))
        if value in [nv.value for nv in self._all_values]:
            self.value = value
            self._notify()
        else:
            log.error("Setting invalid value %s", value)
            raise ValueError(f"Invalid value {value}")

    def set_str_value(self, value: str):
        return self.set(value)

    def get(self) -> str:
        return self.value


class FileFeature(Feature):
    pattern: str
    filename: str

    def __init__(self, pattern):
        super().__init__()
        self.pattern = pattern
        self.filename = FileFeature._find_by_file_pattern(pattern)
        log.info("Feature %s with pattern %s and path %s", self.name(), pattern, self.filename)
        if not self.exists():
            log.warning("Feature %s does not exist. exits: %d", self.name(), self.exists())

    def _read_file_str(self, file_path) -> str:
        log.info("Feature %s reading", self.name())
        if not self.exists():
            log.warning("Feature %s reading from non existing", self.name())
        try:
            with open(file_path, "r", encoding=DEFAULT_ENCODING) as filepointer:
                out = str(filepointer.read()).strip()
            log.info("Feature %s reading: %s", self.name(), str(out))
            return out
        except IOError as err:
            log.error("Feature %s reading error %s", self.name(), str(err))
            log.error(get_dmesg(only_tail=True, filter_log=False))
            raise err

    def _read_file_int(self, file_path) -> int:
        return int(self._read_file_str(file_path))

    def set_str_value(self, value: str):
        return self._write_file(self.filename, value)

    def _write_file(self, file_path, value):
        if self.use_legion_cli_to_write:
            write_file_with_legion_cli(self.name(), [value])
            return
        log.info("Feature %s writing: %s", self.name(), str(value))
        if not self.exists():
            log.error("Feature %s writing to non existing", self.name())
        try:
            with open(file_path, "w", encoding=DEFAULT_ENCODING) as filepointer:
                filepointer.write(str(value))
        except IOError as err:
            log.error("Feature %s writing error %s", self.name(), str(err))
            log.error(get_dmesg(only_tail=True, filter_log=False))
            raise err

    @staticmethod
    def _find_by_file_pattern(pattern):
        if isinstance(pattern, list):
            matches_by_pattern = [list(glob.glob(p)) for p in pattern]
            all_matches = sum(matches_by_pattern, [])
            if all_matches:
                return all_matches[0]
        else:
            matches = glob.glob(pattern)
            if matches:
                return matches[0]
        return None

    def get_values(self) -> List[NamedValue]:
        return []

    def exists(self):
        return self.filename is not None

    def set(self, value):
        outvalue = 1 if value else 0
        return self._write_file(self.filename, outvalue)

    def get(self):
        invalue = self._read_file_int(self.filename)
        return invalue != 0


class StrFileFeature(FileFeature):

    def set(self, value: str):
        return self._write_file(self.filename, value)

    def get(self):
        return self._read_file_str(self.filename)


class BoolFileFeature(FileFeature):

    def set_str_value(self, value: str):
        return self.set(parse_bool_str(value))

    def set(self, value: bool):
        value = bool(value)
        outvalue = 1 if value else 0
        return self._write_file(self.filename, outvalue)

    def get(self):
        invalue = self._read_file_int(self.filename)
        return invalue != 0


class LegionGUIAutostart(BoolFileFeature):

    def __init__(self):
        self.autostart_dekstop_folder_path = Path.home() / ".config" / "autostart"
        self.desktop_file_path = Path("/usr/share/applications") / "legion_gui.desktop"
        self.autostart_desktop_file_path = self.autostart_dekstop_folder_path / "legion_gui.desktop"
        super().__init__(str(Path.home() / ".config"))

    def exists(self):
        return self.desktop_file_path.exists()

    def set(self, value: bool):
        log.info("Feature %s setting to %d", self.name(), value)
        if value:
            self.autostart_dekstop_folder_path.mkdir(parents=True, exist_ok=True)
            src = self.desktop_file_path
            dest = self.autostart_desktop_file_path
            log.info("Feature %s: Copy %s to %s", self.name(), src, dest)
            shutil.copyfile(src, dest)
        else:
            dest = self.autostart_desktop_file_path
            log.info("Feature %s: Delete %s", self.name(), dest)
            dest.unlink(missing_ok=True)
            log.info("Feature %s: Deleted %s", self.name(), dest)

    def get(self) -> bool:
        if not self.autostart_desktop_file_path.exists():
            return False
        return True


class IntFileFeature(FileFeature):
    limit_low_default: int
    limit_up_default: int
    step_default: int

    def __init__(self, pattern, limit_low_default=0, limit_up_default=255, step_default=1):
        super().__init__(pattern)
        self.limit_low_default = limit_low_default
        self.limit_up_default = limit_up_default
        self.step_default = step_default

    def get_limits_and_step(self):
        return (self.limit_low_default, self.limit_up_default, self.step_default)

    def set(self, value: int):
        value = int(value)
        return self._write_file(self.filename, str(value))

    def get(self) -> int:
        return self._read_file_int(self.filename)


class FloatFileFeature(FileFeature):
    limit_low_default: int
    limit_up_default: int
    step_default: int

    def __init__(self, pattern, limit_low_default=0, limit_up_default=255, step_default=1):
        super().__init__(pattern)
        self.limit_low_default = limit_low_default
        self.limit_up_default = limit_up_default
        self.step_default = step_default

    def get_limits_and_step(self):
        return (self.limit_low_default, self.limit_up_default, self.step_default)

    def set(self, value: float):
        value = float(value)
        return self._write_file(self.filename, str(value))

    def get(self):
        value = self._read_file_str(self.filename)
        return float(value)


class LockFanController(BoolFileFeature):
    def __init__(self):
        super().__init__(os.path.join(LEGION_SYS_BASEPATH, "lockfancontroller"))


class FanUnlock(BoolFileFeature):
    """Lift the firmware-imposed fan ceiling on supported Legion firmwares.

    On models such as the Legion Pro 7 16IRX8H (BIOS KWCN54WW), the EC
    autonomously caps fans at ~4400 RPM in Performance mode. Writing 1 here
    invokes the WMAA(0, 0x0D, 0x01) sub-command which raises the ceiling to
    the EC's high-end fan curve subtable (~7000-7100 RPM observed). Writing 0
    reverts. See johnfanv2/LenovoLegionLinux issue #429 for the discovery context.

    The kernel module only creates the underlying ``fan_unlock`` sysfs node on
    firmwares whitelisted via a ``model_config.has_fan_unlock`` flag, so on
    unverified models the file is absent and ``exists()`` returns False.
    """

    def __init__(self):
        super().__init__(os.path.join(LEGION_SYS_BASEPATH, "fan_unlock"))


class BatteryConservation(BoolFileFeature):
    def __init__(self, rapidcharging_feature):
        super().__init__(
            [
                os.path.join(IDEAPAD_SYS_BASEPATH, "conservation_mode"),
                os.path.join(LEGION_SYS_BASEPATH, "battery_conservation"),
            ]
        )
        self.rapidcharging_feature = rapidcharging_feature

    def set(self, value):
        # disable rapid charging when enabling battery conservation
        if value and (self.rapidcharging_feature is not None) and self.rapidcharging_feature.exists():
            self.rapidcharging_feature.set(False)
        return super().set(value)

    def set_if_not_set(self, value: bool) -> None:
        if value != self.get():
            self.set(value)
        else:
            log.info("Already has value %s - skip setting again.", value)


class RapidChargingFeature(BoolFileFeature):
    """Rapid charging of laptop battery"""

    def __init__(self, batterconservation_feature: BatteryConservation):
        super().__init__(os.path.join(LEGION_SYS_BASEPATH, "rapidcharge"))
        self.batterconservation_feature = batterconservation_feature

    def set(self, value):
        # disable battery conservation when enabling rapid charging
        if value and (self.batterconservation_feature is not None) and self.batterconservation_feature.exists():
            self.batterconservation_feature.set(False)
        return super().set(value)


class FnLockFeature(BoolFileFeature):
    def __init__(self):
        super().__init__(
            [
                os.path.join(IDEAPAD_SYS_BASEPATH, "fn_lock"),
                os.path.join(LEGION_SYS_BASEPATH, "fn_lock"),
            ]
        )


class WinkeyFeature(BoolFileFeature):
    def __init__(self):
        super().__init__(os.path.join(LEGION_SYS_BASEPATH, "winkey"))


class TouchpadFeature(BoolFileFeature):
    def __init__(self):
        super().__init__(
            [os.path.join(IDEAPAD_SYS_BASEPATH, "touchpad"), os.path.join(LEGION_SYS_BASEPATH, "touchpad")]
        )


class CameraPowerFeature(BoolFileFeature):
    def __init__(self):
        super().__init__(os.path.join(IDEAPAD_SYS_BASEPATH, "camera_power"))


class OverdriveFeature(BoolFileFeature):
    def __init__(self):
        super().__init__(os.path.join(LEGION_SYS_BASEPATH, "overdrive"))


class GsyncFeature(BoolFileFeature):
    def __init__(self):
        super().__init__(os.path.join(LEGION_SYS_BASEPATH, "gsync"))


class IGPUModeFeature(FileFeature):
    """Firmware iGPU working mode via GameZone WMI (igpumode / issupportigpumode)."""

    MODES = (
        (0, NamedValue("default", "Default")),
        (1, NamedValue("igpu-only", "iGPU-Only")),
        (2, NamedValue("auto", "Auto")),
    )

    def __init__(self):
        self._support_filename = FileFeature._find_by_file_pattern(
            os.path.join(LEGION_SYS_BASEPATH, "issupportigpumode")
        )
        super().__init__(os.path.join(LEGION_SYS_BASEPATH, "igpumode"))

    def exists(self) -> bool:
        if not super().exists() or not self._support_filename:
            return False
        try:
            with open(self._support_filename, "r", encoding=DEFAULT_ENCODING) as filepointer:
                return int(filepointer.read().strip()) > 0
        except (OSError, ValueError):
            return False

    def get_values(self) -> List[NamedValue]:
        if not self.exists():
            return []
        return [named for _, named in self.MODES]

    @classmethod
    def _resolve_raw(cls, value) -> int:
        normalized = str(value).strip().lower()
        for raw, named in cls.MODES:
            if normalized in (named.value, str(raw)):
                return raw
        valid = ", ".join(named.value for _, named in cls.MODES)
        raise ValueError(f"Invalid igpumode value {value!r} (expected one of: {valid})")

    def set_str_value(self, value: str):
        return self.set(value)

    def set(self, value: str):
        raw = self._resolve_raw(value)
        if not self.exists():
            raise OSError("IGPUModeFeature is not supported on this hardware")
        return self._write_file(self.filename, str(raw))

    def get(self) -> str:
        if not self.exists():
            raise OSError("IGPUModeFeature is not supported on this hardware")
        raw = self._read_file_int(self.filename)
        for code, named in self.MODES:
            if code == raw:
                return named.value
        raise ValueError(f"Unknown igpumode value: {raw}")


class AlwaysOnUSBChargingFeature(BoolFileFeature):
    """Always on USB Charging of external devices while laptop is off"""

    def __init__(self):
        super().__init__(os.path.join(IDEAPAD_SYS_BASEPATH, "usb_charging"))


class InstantBootACFeature(BoolFileFeature):
    """Power on when an AC adapter is connected"""

    def __init__(self):
        super().__init__(os.path.join(LEGION_SYS_BASEPATH, "instant_boot_ac"))


class InstantBootUSBPDFeature(BoolFileFeature):
    """Power on when a USB-PD charger is connected"""

    def __init__(self):
        super().__init__(os.path.join(LEGION_SYS_BASEPATH, "instant_boot_usb_pd"))


class MaximumFanSpeedFeature(BoolFileFeature):
    def __init__(self):
        super().__init__(os.path.join(LEGION_SYS_BASEPATH, "fan_fullspeed"))


def find_platform_profile_paths(
    class_dir: str = PLATFORM_PROFILE_CLASS_DIR,
    legion_basepath: str = LEGION_SYS_BASEPATH,
    acpi_profile_path: str = PLATFORM_PROFILE_ACPI_PATH,
    acpi_choices_path: str = PLATFORM_PROFILE_ACPI_CHOICES_PATH,
) -> Tuple[Optional[str], Optional[str]]:
    """Resolve the active platform-profile (profile, choices) path pair.

    Prefers the mainline ``lenovo-wmi-gamezone`` class provider when present so
    both standard profiles and ``custom``/``max-power`` work without needing
    ``legion_laptop``'s duplicate provider. Falls back to ``lenovo-legion``,
    then any other ``/sys/class/platform-profile/`` provider, and finally the
    legacy ``/sys/firmware/acpi/platform_profile`` interface.
    """
    providers: List[Tuple[str, str, str]] = []
    for entry in sorted(glob.glob(os.path.join(class_dir, "platform-profile-*"))):
        profile_file = os.path.join(entry, "profile")
        choices_file = os.path.join(entry, "choices")
        if not os.path.exists(profile_file):
            continue
        provider_name = ""
        name_file = os.path.join(entry, "name")
        if os.path.exists(name_file):
            try:
                with open(name_file, "r", encoding=DEFAULT_ENCODING) as filepointer:
                    provider_name = filepointer.read().strip()
            except OSError:
                provider_name = ""
        providers.append((provider_name, profile_file, choices_file))

    for preferred in PLATFORM_PROFILE_PROVIDER_PRIORITY:
        for provider_name, profile_file, choices_file in providers:
            if provider_name == preferred:
                return profile_file, choices_file

    legion_matches = sorted(glob.glob(os.path.join(legion_basepath, "platform-profile/platform-profile-[0-9]/profile")))
    if legion_matches:
        profile_file = legion_matches[0]
        return profile_file, os.path.join(os.path.dirname(profile_file), "choices")

    if providers:
        _, profile_file, choices_file = providers[0]
        return profile_file, choices_file

    if os.path.exists(acpi_profile_path):
        return acpi_profile_path, acpi_choices_path

    return None, None


class PlatformProfileFeature(FileFeature):
    """Power mode (ACPI / WMI platform profile).

    Prefers the mainline ``lenovo-wmi-gamezone`` provider when active, then
    ``legion_laptop``'s own ``lenovo-legion`` provider, then any other
    registered platform-profile handler (e.g. ``ideapad-laptop``), and finally
    the legacy ``/sys/firmware/acpi/platform_profile`` interface.
    """

    def __init__(self):
        profile_path, choices_path = find_platform_profile_paths(
            class_dir=PLATFORM_PROFILE_CLASS_DIR,
            legion_basepath=LEGION_SYS_BASEPATH,
            acpi_profile_path=PLATFORM_PROFILE_ACPI_PATH,
            acpi_choices_path=PLATFORM_PROFILE_ACPI_CHOICES_PATH,
        )
        super().__init__([profile_path] if profile_path else [])
        self.choices = StrFileFeature([choices_path] if choices_path else [])
        # All names the kernel platform_profile core can report; values not
        # listed in the firmware/driver choices file are filtered out below.
        self.all_values = [
            NamedValue("low-power", "Low Power"),
            NamedValue("quiet", "Quiet Mode"),
            NamedValue("balanced", "Balanced Mode"),
            NamedValue("balanced-performance", "Balanced Performance"),
            NamedValue("performance", "Performance Mode"),
            NamedValue("custom", "Custom Mode"),
            NamedValue("max-power", "Max Power"),
        ]

    def get_values(self) -> List[NamedValue]:
        try:
            available_choices_str = self.choices.get()
        except IOError as error:
            log.error("Failed to read platform profile choices: %s", error)
            available_choices_str = ""
        available_choices = available_choices_str.split(" ")
        return [p for p in self.all_values if p.value in available_choices]

    def set(self, value: str):
        self._write_file(self.filename, value)

    def get(self):
        value = self._read_file_str(self.filename)
        return value


def _find_power_supply_dir(supply_type):
    """Return the first power_supply entry of the given type, or None.

    Legacy names (ADP0/BAT0) are only used as a fallback since the Linux
    power_supply class names the batteries/adapters by port location.
    """
    for supply_dir in glob.glob("/sys/class/power_supply/*"):
        type_file = os.path.join(supply_dir, "type")
        if os.path.exists(type_file):
            with open(type_file, "r", encoding=DEFAULT_ENCODING) as filepointer:
                if filepointer.read().strip() == supply_type:
                    return supply_dir
    return None


class IsOnPowerSupplyFeature(BoolFileFeature):
    def __init__(self):
        supply_dir = _find_power_supply_dir("Mains") or "/sys/class/power_supply/ADP0"
        super().__init__(os.path.join(supply_dir, "online"))

    def set(self, value: str):
        raise NotImplementedError()

    def get(self):
        if not self.exists():
            return False
        return super().get()


class BatteryIsCharging(BoolFileFeature):
    def __init__(self):
        supply_dir = _find_power_supply_dir("Battery") or "/sys/class/power_supply/BAT0"
        super().__init__(os.path.join(supply_dir, "status"))

    def set(self, _: str):
        raise NotImplementedError()

    def get(self):
        if not self.exists():
            return False
        value = self._read_file_str(self.filename)
        return value == "Charging"


class BatteryCurrentCapacityPercentage(FloatFileFeature):
    def __init__(self):
        supply_dir = _find_power_supply_dir("Battery") or "/sys/class/power_supply/BAT0"
        super().__init__(os.path.join(supply_dir, "capacity"))

    def set(self, _: str):
        raise NotImplementedError()

    def get(self):
        if not self.exists():
            return 0
        return super().get()


class FirmwareAttributeIntFeature(IntFileFeature):
    """Integer tuning control preferring mainline ``lenovo-wmi-other`` attributes.

    When mainline ``lenovo-wmi-other`` exposes ``<attr>/current_value`` under
    ``/sys/class/firmware-attributes/lenovo-wmi-other*/attributes/`` and it is
    readable (i.e. ``lenovo-wmi-gamezone`` is bound), reads/writes go through
    the standard kernel interface and min/max/step are read dynamically from
    ``min_value``, ``max_value``, and ``scalar_increment``. Otherwise falls
    back transparently to ``legion_laptop``'s legacy sysfs attribute.
    """

    def __init__(
        self,
        fw_attr_name: str,
        legacy_path: str,
        limit_low_default: int = 0,
        limit_up_default: int = 255,
        step_default: int = 1,
    ):
        self._fw_attr_dir: Optional[str] = None
        selected = self._select_path(fw_attr_name, legacy_path)
        super().__init__([selected] if selected else [], limit_low_default, limit_up_default, step_default)

    def _select_path(self, fw_attr_name: str, legacy_path: str) -> Optional[str]:
        fw_pattern = os.path.join(
            FIRMWARE_ATTRIBUTES_DIR, "lenovo-wmi-other*", "attributes", fw_attr_name, "current_value"
        )
        for candidate in sorted(glob.glob(fw_pattern)):
            try:
                with open(candidate, "r", encoding=DEFAULT_ENCODING) as filepointer:
                    int(filepointer.read().strip())
                self._fw_attr_dir = os.path.dirname(candidate)
                return candidate
            except (OSError, ValueError):
                # e.g. -EINVAL while lenovo-wmi-gamezone has no bound device;
                # fall back to legion_laptop's attribute if present.
                continue
        if os.path.exists(legacy_path):
            return legacy_path
        return None

    def _read_optional_int(self, filename: str, default: int) -> int:
        if not self._fw_attr_dir:
            return default
        path = os.path.join(self._fw_attr_dir, filename)
        try:
            with open(path, "r", encoding=DEFAULT_ENCODING) as filepointer:
                return int(filepointer.read().strip())
        except (OSError, ValueError):
            return default

    def get_limits_and_step(self):
        if self._fw_attr_dir:
            low = self._read_optional_int("min_value", self.limit_low_default)
            high = self._read_optional_int("max_value", self.limit_up_default)
            step = self._read_optional_int("scalar_increment", self.step_default)
            if low <= high and step > 0:
                return (low, high, step)
        return super().get_limits_and_step()


class CPUOverclock(BoolFileFeature):
    def __init__(self):
        super().__init__(os.path.join(LEGION_SYS_BASEPATH, "cpu_oc"))


class GPUOverclock(BoolFileFeature):
    def __init__(self):
        super().__init__(os.path.join(LEGION_SYS_BASEPATH, "gpu_oc"))


class CPUShorttermPowerLimit(FirmwareAttributeIntFeature):
    def __init__(self):
        super().__init__("ppt_pl2_sppt", os.path.join(LEGION_SYS_BASEPATH, "cpu_shortterm_powerlimit"), 5, 200, 1)


class CPULongtermPowerLimit(FirmwareAttributeIntFeature):
    def __init__(self):
        super().__init__("ppt_pl1_spl", os.path.join(LEGION_SYS_BASEPATH, "cpu_longterm_powerlimit"), 5, 200, 1)


class CPUPeakPowerLimit(FirmwareAttributeIntFeature):
    def __init__(self):
        super().__init__("ppt_pl3_fppt", os.path.join(LEGION_SYS_BASEPATH, "cpu_peak_powerlimit"), 0, 200, 1)


class CPUAPUSPPTPowerLimit(FirmwareAttributeIntFeature):
    def __init__(self):
        super().__init__("ppt_pl1_apu_spl", os.path.join(LEGION_SYS_BASEPATH, "cpu_apu_sppt_powerlimit"), 0, 100, 1)


class CPUDefaultPowerLimit(IntFileFeature):
    def __init__(self):
        super().__init__(os.path.join(LEGION_SYS_BASEPATH, "cpu_default_powerlimit"), 0, 100, 1)


class CPUCrossLoadingPowerLimit(FirmwareAttributeIntFeature):
    def __init__(self):
        super().__init__("ppt_cpu_cl", os.path.join(LEGION_SYS_BASEPATH, "cpu_cross_loading_powerlimit"), 0, 100, 1)


class GPUBoostClock(FirmwareAttributeIntFeature):
    def __init__(self):
        super().__init__("dgpu_boost_clk", os.path.join(LEGION_SYS_BASEPATH, "gpu_boost_clock"), 0, 10000, 1)


class GPUCTGPPowerLimit(FirmwareAttributeIntFeature):
    def __init__(self):
        super().__init__("gpu_nv_ctgp", os.path.join(LEGION_SYS_BASEPATH, "gpu_ctgp_powerlimit"), 0, 200, 1)


class GPUPPABPowerLimit(FirmwareAttributeIntFeature):
    def __init__(self):
        super().__init__("gpu_nv_ppab", os.path.join(LEGION_SYS_BASEPATH, "gpu_ppab_powerlimit"), 0, 200, 1)


class GPUTemperatureLimit(FirmwareAttributeIntFeature):
    def __init__(self):
        super().__init__("gpu_temp", os.path.join(LEGION_SYS_BASEPATH, "gpu_temperature_limit"), 0, 120, 1)


class YLogoLight(BoolFileFeature):
    def __init__(self):
        super().__init__("/sys/class/leds/platform::ylogo/brightness")


class IOPortLight(BoolFileFeature):
    def __init__(self):
        super().__init__("/sys/class/leds/platform::ioport/brightness")


class NVIDIAGPUIsRunning(BoolFileFeature):
    def __init__(self):
        super().__init__("/sys/bus/pci/devices/0000:01:00.0/power/runtime_status")

    def set(self, _: bool):
        raise NotImplementedError()

    def get(self):
        if self.exists():
            value = self._read_file_str(self.filename)
            return value != "suspended"
        return False


class CommandFeature:
    _exists: bool

    def __init__(self, cmds):
        self.cmds = cmds
        self._exists = False
        log.info("CommandFeature %s: %s", self.name(), self.cmds)
        if not self.exists():
            log.warning("Feature %s does not exist. exits: %d", self.name(), self.exists())

    def _exec_cmd(self, cmd, timeout=None) -> Tuple[str, int]:
        log.info('CommandFeature %s execute "%s"', self.name(), cmd)
        try:
            with subprocess.Popen(["bash", "-c", cmd], stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
                stdout, _ = process.communicate(timeout=timeout)
                out_str = stdout.decode(DEFAULT_ENCODING, errors="replace")
                returncode = process.returncode
                log.info("CommandFeature %s reading with code %d: %s", self.name(), returncode, out_str)
                return out_str, returncode
        except IOError as err:
            log.error("CommandFeature %s reading error %s", self.name(), str(err))
            log.error(get_dmesg(only_tail=True, filter_log=False))
            raise err

    def name(self):
        return type(self).__name__

    def get_values(self) -> List[NamedValue]:
        return []

    def exists(self):
        return self._exists

    def set(self, value):
        raise NotImplementedError()

    def get(self):
        raise NotImplementedError()


class BoolCommandFeature(CommandFeature):

    def set(self, value):
        raise NotImplementedError()

    def get(self) -> bool:
        raise NotImplementedError()


RUNIT_SV_DIRS = ("/etc/sv", "/etc/runit/sv")
RUNIT_ACTIVE_DIRS = ("/var/service", "/run/runit/service")
_INIT_AUTO = "auto"


def detect_init_system() -> Optional[str]:
    if os.path.isdir("/run/systemd/system") and shutil.which("systemctl"):
        return "systemd"
    if os.path.isdir("/run/openrc") and shutil.which("rc-service") and shutil.which("rc-update"):
        return "openrc"
    if (os.path.isdir("/run/runit") or any(os.path.isdir(d) for d in RUNIT_ACTIVE_DIRS)) and shutil.which("sv"):
        return "runit"
    if (os.path.exists("/run/dinitctl") or os.path.isdir("/run/dinit")) and shutil.which("dinitctl"):
        return "dinit"
    return None


class ServiceFeature(BoolCommandFeature):
    def __init__(
        self,
        servicename: str,
        init_services: Optional[Dict[str, str]] = None,
        init_system: Optional[str] = _INIT_AUTO,
    ):
        super().__init__([])
        self.init_system = detect_init_system() if init_system == _INIT_AUTO else init_system
        services = init_services or {}
        self.servicename = services.get(self.init_system, servicename) if self.init_system else servicename
        self._exists = self._does_service_exists()

    def _runit_available_path(self) -> Optional[str]:
        for base in RUNIT_SV_DIRS:
            candidate = os.path.join(base, self.servicename)
            if os.path.isdir(candidate):
                return candidate
        return None

    def _runit_active_path(self) -> Optional[str]:
        for base in RUNIT_ACTIVE_DIRS:
            candidate = os.path.join(base, self.servicename)
            if os.path.exists(candidate) or os.path.islink(candidate):
                return candidate
        return None

    def _does_service_exists(self) -> bool:
        if self.init_system == "systemd":
            _, returncode = self._exec_cmd(f"systemctl status {self.servicename}")
            return returncode not in (4, 127)
        if self.init_system == "openrc":
            _, returncode = self._exec_cmd(f"rc-service -e {self.servicename}")
            return returncode == 0
        if self.init_system == "runit":
            return self._runit_active_path() is not None or self._runit_available_path() is not None
        if self.init_system == "dinit":
            output, returncode = self._exec_cmd(f"dinitctl status {self.servicename}")
            return returncode == 0 or "Service:" in output
        return False

    def _set_runit(self, value: bool):
        active = self._runit_active_path()
        available = self._runit_available_path()
        if value:
            if active is None and available is not None:
                for base in RUNIT_ACTIVE_DIRS:
                    if os.path.isdir(base):
                        target = os.path.join(base, self.servicename)
                        os.symlink(available, target)
                        active = target
                        break
            if active is not None:
                self._exec_cmd(f"sv up {active}")
        elif active is not None:
            self._exec_cmd(f"sv down {active}")
            if os.path.islink(active) and available is not None:
                os.unlink(active)

    def set(self, value: bool):
        if not self.exists():
            return
        if self.init_system == "systemd":
            cmds = (
                (f"systemctl start {self.servicename}", f"systemctl enable {self.servicename}")
                if value
                else (f"systemctl stop {self.servicename}", f"systemctl disable {self.servicename}")
            )
            for cmd in cmds:
                self._exec_cmd(cmd)
        elif self.init_system == "openrc":
            cmds = (
                (f"rc-service {self.servicename} start", f"rc-update add {self.servicename} default")
                if value
                else (f"rc-service {self.servicename} stop", f"rc-update del {self.servicename} default")
            )
            for cmd in cmds:
                self._exec_cmd(cmd)
        elif self.init_system == "runit":
            self._set_runit(value)
        elif self.init_system == "dinit":
            cmds = (
                (f"dinitctl start {self.servicename}", f"dinitctl enable {self.servicename}")
                if value
                else (f"dinitctl stop {self.servicename}", f"dinitctl disable {self.servicename}")
            )
            for cmd in cmds:
                self._exec_cmd(cmd)

    def get(self) -> bool:
        if not self.exists():
            return False
        if self.init_system == "runit":
            active = self._runit_active_path()
            if active is None:
                return False
            output, returncode = self._exec_cmd(f"sv status {active}")
            return returncode == 0 and output.lstrip().startswith("run:")
        check_cmds = {
            "systemd": f"systemctl is-active {self.servicename}",
            "openrc": f"rc-service {self.servicename} status",
            "dinit": f"dinitctl is-started {self.servicename}",
        }
        cmd = check_cmds.get(self.init_system or "")
        if cmd is None:
            return False
        _, returncode = self._exec_cmd(cmd)
        return returncode == 0


class SystemDServiceFeature(ServiceFeature):
    pass


class PowerProfilesDaemonService(ServiceFeature):
    def __init__(self):
        super().__init__("power-profiles-daemon")


class LenovoLegionLaptopSupportService(ServiceFeature):
    def __init__(self):
        super().__init__(
            "legiond.service legiond-onresume.service legiond-cpuset.service legiond-cpuset.timer",
            init_services={"openrc": "legiond", "runit": "legiond", "dinit": "legiond"},
        )


# Models whose WMI3 fan curve takes level indices 0-10 instead of percentages
# (FAN_SPEED_UNIT_LEVEL in the kernel module, debugfs unit 5) expose the
# firmware's per-level RPM ladders through these platform device attributes.
# The kernel module reads them from the LENOVO_FAN_TABLE_DATA WMI data block
# (per fan and power mode), so nothing per-model is hardcoded here and the
# values always match the current power mode.
FAN_LEVEL_RPM_TABLE_FILES = ("fan1_level_rpm_table", "fan2_level_rpm_table")
FANCURVE_SPEED_UNIT_FILE = "fancurve_speed_unit"
# Lowest level allowed by the kernel's safety policy per curve point
# (the kernel module rejects anything below with EOPNOTSUPP).
LEVEL_POINT_MIN = [1, 1, 1, 1, 1, 1, 1, 1, 3, 5]
MAX_FAN_LEVEL = 10
# Temperature bounds enforced by the kernel's fancurve_is_valid_{min,max}_temp.
FANCURVE_MAX_TEMP_C = 127
# BIOS prefixes whose WMI3 fan table holds level indices although kernel
# modules before the LPCN fix report it as "percent". On a Legion Pro 5 16ARX8
# (LPCN59WW) a percent byte above MAX_FAN_LEVEL hard-powered-off the laptop, so
# with such a module only bytes the firmware can read as a level are written.
LEVEL_TABLE_BIOS_PREFIXES = ("LPCN", "N0CN", "SUCN")
DMI_BIOS_VERSION_FILE = "/sys/class/dmi/id/bios_version"


def read_bios_version():
    """DMI BIOS version (e.g. LPCN59WW), or an empty string if unreadable."""
    try:
        with open(DMI_BIOS_VERSION_FILE, "r", encoding=DEFAULT_ENCODING) as filepointer:
            return filepointer.read().strip()
    except OSError:
        return ""


def read_fan_level_rpm_tables():
    """Read the per-fan level->RPM ladders from the kernel module.

    Returns a tuple (fan 1 ladder, fan 2 ladder) where each ladder maps level
    i+1 to its nominal RPM, or (None, None) when the running kernel module
    does not expose the attributes (older module, or a model whose firmware
    does not publish the WMI fan table data block).
    """
    ladders = []
    for name in FAN_LEVEL_RPM_TABLE_FILES:
        path = os.path.join(LEGION_SYS_BASEPATH, name)
        try:
            with open(path, "r", encoding=DEFAULT_ENCODING) as filepointer:
                rpm_strings = filepointer.read().split()
        except OSError:
            ladders.append(None)
            continue
        try:
            ladder = [int(rpm) for rpm in rpm_strings]
            if not ladder or len(ladder) > MAX_FAN_LEVEL or ladder[0] < 0 or ladder[-1] <= 0:
                raise ValueError("Invalid RPM ladder length or range")
            if any(left > right for left, right in zip(ladder, ladder[1:])):
                raise ValueError("RPM ladder is decreasing")
            ladders.append(ladder)
        except ValueError:
            log.warning("Unexpected content in %s: %s", path, rpm_strings)
            ladders.append(None)
    if ladders[0] is None and ladders[1] is None:
        return None, None
    return ladders[0], ladders[1]


def fan_level_to_pwm(level):
    """Hwmon pwm value the kernel module maps back to exactly this level."""
    return round(level * 255 / MAX_FAN_LEVEL)


def fan_pwm_to_level(pwm):
    """Level the kernel module derives from a pwm value (DIV_ROUND_CLOSEST(pwm * 10, 255))."""
    return (pwm * MAX_FAN_LEVEL + 127) // 255


def fan_rpm_to_level(rpm, point_id, table):
    """Nearest level for an RPM value, clamped to the point's minimum and MAX_FAN_LEVEL.

    An RPM exactly between two levels resolves to the lower (quieter) one.
    Even a zero-RPM request must respect the point minimum: the kernel
    rejects level 0. Native RPM curves do not use this conversion.
    """
    if not isfinite(rpm):
        raise ValueError("Fan speed must be finite")
    if not table or len(table) < LEVEL_POINT_MIN[point_id - 1]:
        raise ValueError("Firmware RPM ladder does not cover this point's minimum level")
    rpm = max(table[0], min(table[-1], rpm))
    level = 1 + min(range(len(table)), key=lambda i: abs(table[i] - rpm))
    return max(LEVEL_POINT_MIN[point_id - 1], min(MAX_FAN_LEVEL, level))


def fan_level_to_rpm(level, table):
    """Nominal RPM of a level (0 for level 0)."""
    if level == 0:
        return 0
    if table and 1 <= level <= len(table):
        return table[level - 1]
    raise ValueError("Firmware RPM ladder does not cover the current fan level")


class FanCurveIO(Feature):
    hwmon_dir_pattern = os.path.join(LEGION_SYS_BASEPATH, "hwmon/hwmon*")
    pwm1_fan_speed = "pwm1_auto_point{}_pwm"
    pwm2_fan_speed = "pwm2_auto_point{}_pwm"
    pwm1_temp_hyst = "pwm1_auto_point{}_temp_hyst"
    pwm1_temp = "pwm1_auto_point{}_temp"
    pwm2_temp_hyst = "pwm2_auto_point{}_temp_hyst"
    pwm2_temp = "pwm2_auto_point{}_temp"
    pwm3_temp_hyst = "pwm3_auto_point{}_temp_hyst"
    pwm3_temp = "pwm3_auto_point{}_temp"
    pwm1_accel = "pwm1_auto_point{}_accel"
    pwm1_decel = "pwm1_auto_point{}_decel"

    # Ranges the driver enforces in fancurve_is_valid_min_temp /
    # fancurve_is_valid_max_temp / fancurve_set_accel / fancurve_set_decel
    # (kernel_module/legion-laptop.c). A store outside them is rejected there,
    # so rejecting them here keeps a bad curve from being half applied.
    KERNEL_TEMP_RANGE = (0, 127)
    KERNEL_ACCEL_RANGE = (2, 5)
    KERNEL_DECEL_RANGE = (2, 5)
    minifancurve = "minifancurve"
    fan1_max = "fan1_max"
    fan2_max = "fan2_max"
    auto_points_size = "auto_points_size"
    temperature_files = {
        "cpu_lower_temp": pwm1_temp_hyst,
        "cpu_upper_temp": pwm1_temp,
        "gpu_lower_temp": pwm2_temp_hyst,
        "gpu_upper_temp": pwm2_temp,
        "ic_lower_temp": pwm3_temp_hyst,
        "ic_upper_temp": pwm3_temp,
    }

    encoding = DEFAULT_ENCODING

    def __init__(self, expect_hwmon=True):
        super().__init__()
        self.hwmon_path = self._find_hwmon_dir()
        if (not self.hwmon_path) and expect_hwmon:
            raise FileNotFoundError("hwmon dir not found")

    @property
    def speed_unit(self):
        """Unit advertised by the active backend, or None for older modules."""
        unit_path = os.path.join(LEGION_SYS_BASEPATH, FANCURVE_SPEED_UNIT_FILE)
        try:
            with open(unit_path, "r", encoding=DEFAULT_ENCODING) as filepointer:
                unit = filepointer.read().strip()
        except FileNotFoundError:
            unit = None  # Older modules identify level curves by their ladder attrs.
        if unit not in (None, "level", "rpm", "percent"):
            raise ValueError(f"Unknown fan curve speed unit: {unit}")
        return unit

    @property
    def level_tables(self):
        """Read current-mode calibration, never guess a linear scale for level curves."""
        unit = self.speed_unit
        if unit in ("rpm", "percent"):
            return None
        tables = read_fan_level_rpm_tables()
        has_ladder_attrs = any(
            os.path.exists(os.path.join(LEGION_SYS_BASEPATH, name)) for name in FAN_LEVEL_RPM_TABLE_FILES
        )
        if unit is None and not has_ladder_attrs and all(table is None for table in tables):
            return None
        if tables[0] is None:
            raise ValueError("Cannot edit RPM: the firmware fan 1 RPM ladder is unavailable")
        return tables

    def uses_fan_levels(self):
        """True when the fan curve speeds are firmware level indices, not percentages."""
        return self.level_tables is not None

    def percent_unit_on_level_table(self):
        """True when an older module reports percent for a firmware table that holds levels."""
        return self.speed_unit == "percent" and read_bios_version().startswith(LEVEL_TABLE_BIOS_PREFIXES)

    @staticmethod
    def _is_level_safe_pwm(value):
        """The kernel's percent setter stores pwm * 100 // 255; keep that a valid level."""
        return int(value) * 100 // 255 <= MAX_FAN_LEVEL

    @classmethod
    def _is_level_safe_restore(cls, file_path, value):
        """Only speed attributes carry level bytes; other values restore as before."""
        return not str(file_path).endswith("_pwm") or cls._is_level_safe_pwm(value)

    def _check_level_table_pwm(self, point_id, value, level_table=None):
        """Refuse percent bytes the firmware would read as an out-of-range level."""
        if level_table is None:
            level_table = self.percent_unit_on_level_table()
        if level_table and not self._is_level_safe_pwm(value):
            raise ValueError(
                f"Refusing fan curve point {point_id}: pwm {value} becomes {int(value) * 100 // 255} in a fan table "
                f"that takes levels 0-{MAX_FAN_LEVEL} on this firmware and can power the laptop off; "
                "update the legion_laptop kernel module"
            )
        return value

    def exists(self):
        if self.hwmon_path is not None:
            file_path = self.hwmon_path + self.pwm1_fan_speed.format(1)
            has_point1 = os.path.exists(file_path)
            return has_point1
        return False

    def _has_point_file(self, pattern):
        return self.hwmon_path is not None and os.path.exists(self.hwmon_path + pattern.format(1))

    def has_fan_2_speed(self):
        return self._has_point_file(self.pwm2_fan_speed)

    def temperature_fields(self):
        """Supported temperature fields; EC2/EC4 support only part of the schema."""
        return {name for name, pattern in self.temperature_files.items() if self._has_point_file(pattern)}

    def has_temperature_curve(self):
        return bool(self.temperature_fields())

    def has_acceleration_curve(self):
        return self._has_point_file(self.pwm1_accel) and self._has_point_file(self.pwm1_decel)

    def _find_hwmon_dir(self):
        matches = glob.glob(self.hwmon_dir_pattern)
        if matches:
            return matches[0] + "/"
        return None

    def _require_hwmon(self):
        if self.hwmon_path is None:
            raise RuntimeError("hwmon dir not found: is the legion-laptop kernel module loaded?")

    @staticmethod
    def _validate_point_id(point_id):
        if point_id < 1 or point_id > 10:
            raise ValueError("Invalid point_id. Must be between 1 and 10.")
        return point_id

    @staticmethod
    def _read_file(file_path):
        with open(file_path, "r", encoding=DEFAULT_ENCODING) as filepointer:
            return int(filepointer.read())

    @staticmethod
    def _read_file_or(file_path, default):
        if os.path.exists(file_path):
            return FanCurveIO._read_file(file_path)
        return default

    @staticmethod
    def _write_file(file_path, value):
        with open(file_path, "w", encoding=DEFAULT_ENCODING) as filepointer:
            filepointer.write(str(value))

    @staticmethod
    def _write_file_or(file_path, value):
        if os.path.exists(file_path):
            FanCurveIO._write_file(file_path, value)

    def get_fan_1_max_rpm(self):
        file_path = self.hwmon_path + self.fan1_max
        return int(self._read_file(file_path))

    def get_fan_2_max_rpm(self):
        file_path = self.hwmon_path + self.fan2_max
        return int(self._read_file(file_path))

    def _count_point_files(self):
        if self.hwmon_path is None:
            return 0
        return len(glob.glob(self.hwmon_path + self.pwm1_fan_speed.format("*")))

    def get_auto_points_size(self):
        if self.hwmon_path is None:
            return None
        file_path = self.hwmon_path + self.auto_points_size
        if not os.path.exists(file_path):
            return None
        return self._read_file(file_path)

    def has_writable_auto_points_size(self):
        """True when auto_points_size can resize the active curve (EC backend)."""
        if self.hwmon_path is None:
            return False
        file_path = self.hwmon_path + self.auto_points_size
        try:
            mode = os.stat(file_path).st_mode
        except OSError:
            return False
        return bool(mode & 0o222)

    def get_active_point_count(self):
        """Number of points currently active in hardware."""
        count = self.get_auto_points_size()
        if count is not None:
            return count
        return self._count_point_files()

    def get_point_count(self):
        """Maximum number of curve points this backend accepts."""
        slot_count = self._count_point_files()
        if self.has_writable_auto_points_size():
            return slot_count
        count = self.get_auto_points_size()
        if count is not None:
            return count
        return slot_count

    def set_fan_1_speed_pwm(self, point_id, value):
        point_id = self._validate_point_id(point_id)
        self._check_level_table_pwm(point_id, value)
        file_path = self.hwmon_path + self.pwm1_fan_speed.format(point_id)
        self._write_file(file_path, value)

    def set_fan_2_speed_pwm(self, point_id, value):
        point_id = self._validate_point_id(point_id)
        self._check_level_table_pwm(point_id, value)
        file_path = self.hwmon_path + self.pwm2_fan_speed.format(point_id)
        self._write_file(file_path, value)

    def _rpm_to_pwm_by_level(self, point_id, value, table):
        point_id = self._validate_point_id(point_id)
        level = fan_rpm_to_level(value, point_id, table)
        nominal = fan_level_to_rpm(level, table)
        if abs(nominal - value) >= 50:
            log.info("Fan curve point %d: %s rpm becomes level %d (%d rpm)", point_id, value, level, nominal)
        return fan_level_to_pwm(level)

    def _get_max_rpm(self, fan_id):
        max_rpm = (self.get_fan_1_max_rpm, self.get_fan_2_max_rpm)[fan_id]()
        if max_rpm <= 0:
            raise ValueError(f"fan{fan_id + 1}_max is not positive, cannot convert rpm to pwm")
        return max_rpm

    def _rpm_to_pwm(self, point_id, value, fan_id, tables):
        self._validate_point_id(point_id)
        if not isfinite(value):
            raise ValueError("Fan speed must be finite")
        if tables is not None:
            return self._rpm_to_pwm_by_level(point_id, value, tables[fan_id])
        max_rpm = self._get_max_rpm(fan_id)
        value = max(0, min(max_rpm, value))
        if self.speed_unit == "percent":
            percent = round(value * 100 / max_rpm)
            # Ceiling PWM avoids losing a percentage point in the kernel's floor.
            return (percent * 255 + 99) // 100
        return max(0, min(255, int(value // 100 * (100 * 255) / max_rpm)))

    def set_fan_1_speed_rpm(self, point_id, value):
        return self.set_fan_1_speed_pwm(point_id, self._rpm_to_pwm(point_id, value, 0, self.level_tables))

    def set_fan_2_speed_rpm(self, point_id, value):
        return self.set_fan_2_speed_pwm(point_id, self._rpm_to_pwm(point_id, value, 1, self.level_tables))

    def set_lower_cpu_temperature(self, point_id, value):
        point_id = self._validate_point_id(point_id)
        file_path = self.hwmon_path + self.pwm1_temp_hyst.format(point_id)
        self._write_file(file_path, value)

    def set_upper_cpu_temperature(self, point_id, value):
        point_id = self._validate_point_id(point_id)
        file_path = self.hwmon_path + self.pwm1_temp.format(point_id)
        self._write_file(file_path, value)

    def set_lower_gpu_temperature(self, point_id, value):
        point_id = self._validate_point_id(point_id)
        file_path = self.hwmon_path + self.pwm2_temp_hyst.format(point_id)
        self._write_file(file_path, value)

    def set_upper_gpu_temperature(self, point_id, value):
        point_id = self._validate_point_id(point_id)
        file_path = self.hwmon_path + self.pwm2_temp.format(point_id)
        self._write_file(file_path, value)

    def set_lower_ic_temperature(self, point_id, value):
        point_id = self._validate_point_id(point_id)
        file_path = self.hwmon_path + self.pwm3_temp_hyst.format(point_id)
        self._write_file(file_path, value)

    def set_upper_ic_temperature(self, point_id, value):
        point_id = self._validate_point_id(point_id)
        file_path = self.hwmon_path + self.pwm3_temp.format(point_id)
        self._write_file(file_path, value)

    def set_acceleration(self, point_id, value):
        point_id = self._validate_point_id(point_id)
        file_path = self.hwmon_path + self.pwm1_accel.format(point_id)
        self._write_file(file_path, value)

    def set_deceleration(self, point_id, value):
        point_id = self._validate_point_id(point_id)
        file_path = self.hwmon_path + self.pwm1_decel.format(point_id)
        self._write_file(file_path, value)

    def get_fan_1_speed_pwm(self, point_id):
        point_id = self._validate_point_id(point_id)
        file_path = self.hwmon_path + self.pwm1_fan_speed.format(point_id)
        return self._read_file(file_path)

    def get_fan_2_speed_pwm(self, point_id):
        point_id = self._validate_point_id(point_id)
        file_path = self.hwmon_path + self.pwm2_fan_speed.format(point_id)
        return self._read_file(file_path)

    def _get_speed_rpm(self, point_id, fan_id, tables):
        shared_speed = tables is not None and not self.has_fan_2_speed()
        pwm_reader = (self.get_fan_1_speed_pwm, self.get_fan_2_speed_pwm)[0 if shared_speed else fan_id]
        pwm = pwm_reader(point_id)
        if tables is not None:
            return fan_level_to_rpm(fan_pwm_to_level(pwm), tables[fan_id])
        max_rpm = self._get_max_rpm(fan_id)
        if self.speed_unit == "percent":
            percent = (pwm * 100 + 254) // 255
            return round(percent * max_rpm / 100, ndigits=2)
        return round(((pwm * max_rpm + (100 * 255) - 1) // (100 * 255)) * 100, ndigits=2)

    def get_fan_1_speed_rpm(self, point_id):
        return self._get_speed_rpm(point_id, 0, self.level_tables)

    def get_fan_2_speed_rpm(self, point_id):
        return self._get_speed_rpm(point_id, 1, self.level_tables)

    def get_lower_cpu_temperature(self, point_id):
        point_id = self._validate_point_id(point_id)
        file_path = self.hwmon_path + self.pwm1_temp_hyst.format(point_id)
        return self._read_file(file_path)

    def get_upper_cpu_temperature(self, point_id):
        point_id = self._validate_point_id(point_id)
        file_path = self.hwmon_path + self.pwm1_temp.format(point_id)
        return self._read_file(file_path)

    def get_lower_gpu_temperature(self, point_id):
        point_id = self._validate_point_id(point_id)
        file_path = self.hwmon_path + self.pwm2_temp_hyst.format(point_id)
        return self._read_file(file_path)

    def get_upper_gpu_temperature(self, point_id):
        point_id = self._validate_point_id(point_id)
        file_path = self.hwmon_path + self.pwm2_temp.format(point_id)
        return self._read_file(file_path)

    def get_lower_ic_temperature(self, point_id):
        point_id = self._validate_point_id(point_id)
        file_path = self.hwmon_path + self.pwm3_temp_hyst.format(point_id)
        return self._read_file(file_path)

    def get_upper_ic_temperature(self, point_id):
        point_id = self._validate_point_id(point_id)
        file_path = self.hwmon_path + self.pwm3_temp.format(point_id)
        return self._read_file(file_path)

    def get_acceleration(self, point_id):
        point_id = self._validate_point_id(point_id)
        file_path = self.hwmon_path + self.pwm1_accel.format(point_id)
        return self._read_file(file_path)

    def get_deceleration(self, point_id):
        point_id = self._validate_point_id(point_id)
        file_path = self.hwmon_path + self.pwm1_decel.format(point_id)
        return self._read_file(file_path)

    def has_minifancurve(self):
        return self.exists() and self.hwmon_path is not None and os.path.exists(self.hwmon_path + self.minifancurve)

    def set_minifancuve(self, value):
        self._require_hwmon()
        log.info("Setting minifancurve to: %s", str(value))
        file_path = self.hwmon_path + self.minifancurve
        outvalue = 1 if value else 0
        return self._write_file_or(file_path, outvalue)

    def get_minifancuve(self):
        self._require_hwmon()
        file_path = self.hwmon_path + self.minifancurve
        invalue = self._read_file_or(file_path, False)
        return invalue != 0

    def set_str_value(self, value: str):
        fancurve = FanCurve.from_yaml(value)
        self.write_fan_curve(fancurve)

    def write_fan_curve(self, fan_curve: FanCurve, _=False):
        """Writes a fan curve object to the file system and sets minifancurve if enabled"""
        self._require_hwmon()
        entries = list(fan_curve.entries)
        while entries and entries[-1].is_empty():
            entries.pop()
        if not entries:
            log.warning("Fan curve has no writable points, skipping")
            return

        point_count = self.get_point_count()
        if point_count <= 0:
            raise RuntimeError("No writable fan curve points are available")
        if len(entries) > point_count:
            log.warning("Trimming fan curve from %d to %d points (hardware limit)", len(entries), point_count)
            entries = entries[:point_count]
        if not entries:
            return

        if self.use_legion_cli_to_write:
            trimmed_curve = FanCurve(fan_curve.name, entries, fan_curve.enable_minifancurve)
            write_file_with_legion_cli(self.name(), [str(trimmed_curve.to_yaml())])
            return

        has_fan_2_speed = self.has_fan_2_speed()
        temperature_fields = self.temperature_fields()
        has_acceleration_curve = self.has_acceleration_curve()
        tables = self.level_tables
        # Calibrate every speed before any write, so a missing ladder or invalid
        # RPM in a later point cannot leave a partly changed curve.
        speeds = [
            (
                self._rpm_to_pwm(index, entry.fan1_speed, 0, tables),
                self._rpm_to_pwm(index, entry.fan2_speed, 1, tables) if has_fan_2_speed else None,
            )
            for index, entry in enumerate(entries, start=1)
        ]
        level_table = self.percent_unit_on_level_table()
        for point_id, (fan1_pwm, fan2_pwm) in enumerate(speeds, start=1):
            self._check_level_table_pwm(point_id, fan1_pwm, level_table)
            if fan2_pwm is not None:
                self._check_level_table_pwm(point_id, fan2_pwm, level_table)
        point_plan = self._fancurve_write_plan(
            entries,
            speeds,
            temperature_fields,
            has_fan_2_speed,
            has_acceleration_curve,
        )
        try:
            log.info("Trying to set minifancurve using fancurve profile to: %s", str(fan_curve.enable_minifancurve))
            self.set_minifancuve(fan_curve.enable_minifancurve)
        except Exception as error:  # pylint: disable=broad-exception-caught
            log.error(str(error))
        plan, snapshot_paths, size_path, clobbered_paths = self._prepare_resize_plan(
            point_plan,
            len(entries),
            point_count,
            temperature_fields=temperature_fields,
            has_fan_2_speed=has_fan_2_speed,
            has_acceleration_curve=has_acceleration_curve,
        )
        try:
            self._write_fancurve_plan(
                plan,
                restore_filter=self._is_level_safe_restore if level_table else None,
                snapshot_paths=snapshot_paths,
                size_path=size_path,
                clobbered_paths=clobbered_paths,
            )
        except PermissionError:
            log.error(
                "The kernel module refused the fan curve write: fan curve writes are disabled on this model "
                "until validated (see allow_unvalidated_fancurve in the README)"
            )
            raise

    def _prepare_resize_plan(
        self, point_plan, target_size, point_count, *, temperature_fields, has_fan_2_speed, has_acceleration_curve
    ):
        """Prepend an auto_points_size update and rollback metadata when resizing an EC curve."""
        if not self.has_writable_auto_points_size():
            return point_plan, None, None, ()
        previous_active_size = self.get_auto_points_size()
        if previous_active_size == target_size:
            return point_plan, None, None, ()
        size_path = self.hwmon_path + self.auto_points_size
        plan = [(size_path, self._validate_point_id(target_size)), *point_plan]
        old_count = max(0, min(previous_active_size or 0, point_count))
        snapshot_paths = [size_path]
        for point_id in range(1, old_count + 1):
            snapshot_paths.extend(
                self._point_attr_paths(point_id, temperature_fields, has_fan_2_speed, has_acceleration_curve)
            )
        clobbered_paths = (
            [
                path
                for point_id in range(min(old_count, target_size), old_count + 1)
                for path in self._point_attr_paths(
                    point_id, temperature_fields, has_fan_2_speed, has_acceleration_curve
                )
            ]
            if old_count >= 1
            else ()
        )
        return plan, snapshot_paths, size_path, clobbered_paths

    def _check_fancurve_range(self, label, value, limits):
        """Return value if the driver would accept it, else raise."""
        low, high = limits
        if not low <= value <= high:
            raise ValueError(f"{label}={value} is outside the range the driver accepts ({low}-{high})")
        return value

    def _point_attr_paths(self, point_id, temperature_fields, has_fan_2_speed, has_acceleration_curve):
        point_id = self._validate_point_id(point_id)
        paths = [self.hwmon_path + self.pwm1_fan_speed.format(point_id)]
        if has_fan_2_speed:
            paths.append(self.hwmon_path + self.pwm2_fan_speed.format(point_id))
        for name, pattern in self.temperature_files.items():
            if name in temperature_fields:
                paths.append(self.hwmon_path + pattern.format(point_id))
        if has_acceleration_curve:
            paths.append(self.hwmon_path + self.pwm1_accel.format(point_id))
            paths.append(self.hwmon_path + self.pwm1_decel.format(point_id))
        return paths

    def _fancurve_write_plan(
        self, entries, speeds, temperature_fields, has_fan_2_speed, has_acceleration_curve, *, resize_points=False
    ):
        """Resolve every fan curve sysfs write before any of them reaches the hardware.

        Returns an ordered list of (file_path, value) pairs for the whole curve.
        Point ids are bounds-checked and every value the driver range-checks is
        validated here, so a curve the driver would reject is refused before
        point 1 is written rather than part way through.
        """
        plan = []
        if resize_points:
            plan.append((self.hwmon_path + self.auto_points_size, self._validate_point_id(len(entries))))
        for index, entry in enumerate(entries):
            point_id = self._validate_point_id(index + 1)
            plan.append((self.hwmon_path + self.pwm1_fan_speed.format(point_id), speeds[index][0]))
            if has_fan_2_speed:
                plan.append((self.hwmon_path + self.pwm2_fan_speed.format(point_id), speeds[index][1]))
            for name, pattern in self.temperature_files.items():
                if name in temperature_fields:
                    value = self._check_fancurve_range(name, getattr(entry, name), self.KERNEL_TEMP_RANGE)
                    plan.append((self.hwmon_path + pattern.format(point_id), value))
            if has_acceleration_curve:
                plan.append(
                    (
                        self.hwmon_path + self.pwm1_accel.format(point_id),
                        self._check_fancurve_range("acceleration", entry.acceleration, self.KERNEL_ACCEL_RANGE),
                    )
                )
                plan.append(
                    (
                        self.hwmon_path + self.pwm1_decel.format(point_id),
                        self._check_fancurve_range("deceleration", entry.deceleration, self.KERNEL_DECEL_RANGE),
                    )
                )
        return plan

    @staticmethod
    def _build_restore_paths(written, size_path=None, clobbered_paths=()):
        if size_path is None or size_path not in written:
            return list(reversed(written))
        seen = {size_path}
        ordered = [size_path]
        for file_path in list(reversed(written)) + list(clobbered_paths):
            if file_path not in seen:
                seen.add(file_path)
                ordered.append(file_path)
        return ordered

    def _write_fancurve_plan(
        self, plan, restore_filter=None, *, snapshot_paths=None, size_path=None, clobbered_paths=()
    ):
        """Apply a whole fan curve, putting the previous values back if a write fails.

        Each point is an independent sysfs attribute, so a failure part way
        through used to leave the EC running a mixture of the old and the new
        curve. Snapshot every file first, then restore the ones already written.
        A previous value rejected by restore_filter (e.g. an out-of-range level
        left by an older module) is not written back.
        """
        paths_to_snapshot = [file_path for file_path, _ in plan] if snapshot_paths is None else snapshot_paths
        previous = {}
        for file_path in paths_to_snapshot:
            if file_path not in previous:
                previous[file_path] = self._read_file_or(file_path, None)
        written = []
        try:
            for file_path, value in plan:
                self._write_file(file_path, value)
                written.append(file_path)
        except Exception as error:  # pylint: disable=broad-exception-caught
            log.error("Fan curve write failed (%s), restoring %d previous values", error, len(written))
            for file_path in self._build_restore_paths(written, size_path, clobbered_paths):
                if previous.get(file_path) is None:
                    continue
                if restore_filter is not None and not restore_filter(file_path, previous[file_path]):
                    log.error("Not restoring %s to unsafe value %s", file_path, previous[file_path])
                    continue
                try:
                    self._write_file(file_path, previous[file_path])
                except Exception as restore_error:  # pylint: disable=broad-exception-caught
                    log.error("Could not restore %s: %s", file_path, restore_error)
            raise

    def read_fan_curve(self) -> FanCurve:
        """Reads a fan curve object from the file system"""
        self._require_hwmon()
        entries = []
        has_fan_2_speed = self.has_fan_2_speed()
        has_acceleration_curve = self.has_acceleration_curve()
        tables = self.level_tables
        active_count = min(self.get_active_point_count(), self.get_point_count())
        for point_id in range(1, active_count + 1):
            fan1_speed = self._get_speed_rpm(point_id, 0, tables)
            fan2_speed = (
                self._get_speed_rpm(point_id, 1, tables)
                if (has_fan_2_speed or (tables is not None and tables[1] is not None))
                else fan1_speed
            )
            temperatures = {
                name: self._read_file_or(self.hwmon_path + pattern.format(point_id), 0)
                for name, pattern in self.temperature_files.items()
            }
            if has_acceleration_curve:
                acceleration = self.get_acceleration(point_id)
                deceleration = self.get_deceleration(point_id)
            else:
                acceleration = 0
                deceleration = 0
            entry = FanCurveEntry(
                fan1_speed=fan1_speed,
                fan2_speed=fan2_speed,
                acceleration=acceleration,
                deceleration=deceleration,
                **temperatures,
            )
            entries.append(entry)
        while entries and entries[-1].is_empty():
            entries.pop()
        fancurve = FanCurve(name="unknown", entries=entries)
        try:
            fancurve.enable_minifancurve = self.get_minifancuve()
        except Exception as error:  # pylint: disable=broad-exception-caught
            log.error(str(error))
        return fancurve


class ApplicationModel:
    automatic_close: BoolSettingFeature
    close_to_tray: BoolSettingFeature
    open_closed_to_tray: BoolSettingFeature
    enable_gui_monitoring: BoolSettingFeature
    icon_color_mode: EnumSettingFeature

    def __init__(self):
        self.automatic_close = BoolSettingFeature("automatic_close")
        self.automatic_close.set(False)

        self.close_to_tray = BoolSettingFeature("close_to_tray")
        self.close_to_tray.set(False)

        self.open_closed_to_tray = BoolSettingFeature("open_closed_to_tray")
        self.open_closed_to_tray.set(False)

        self.enable_gui_monitoring = BoolSettingFeature("enable_gui_monitoring")
        self.enable_gui_monitoring.set(False)

        # Re-read the EC fan curve after an external power-mode change
        # (e.g. Fn+Q), once legiond has re-applied its preset.
        self.auto_refresh_fancurve = BoolSettingFeature("auto_refresh_fancurve")
        self.auto_refresh_fancurve.set(True)

        icon_color_modes = [
            NamedValue("always-color", "Always use colorful color scheme"),
            NamedValue("always-light", "Always use light color scheme"),
            NamedValue("always-dark", "Always use dark color scheme"),
            NamedValue("automatic", "Use system color scheme"),
            NamedValue("automatic-inverted", "Use inverted system color scheme"),
        ]
        self.icon_color_mode = EnumSettingFeature("icon_color_mode", icon_color_modes[0].value, icon_color_modes)
        self.icon_color_mode.set(icon_color_modes[0].value)


@dataclass
class Settings(Serializable):
    setting_entries: Dict

    def to_yaml(self):
        return yaml.dump(asdict(self), default_flow_style=False, sort_keys=False)

    @classmethod
    def from_yaml(cls, yaml_str):
        data = yaml.load(yaml_str, Loader=yaml.SafeLoader)["setting_entries"]
        return Settings(data)


class SettingsManager(Feature):
    features: List[Feature]

    def __init__(self, preset_dir) -> None:
        super().__init__()
        self.preset_dir = preset_dir
        self.features = []

    def add_feature(self, feature: Feature):
        self.features.append(feature)

    def get_settings(self) -> Settings:
        settings = Settings({})
        for feat in self.features:
            name = feat.name()
            value = feat.get()
            log.info("Add to setting: %s, %s", name, value)
            settings.setting_entries[name] = value
        return settings

    def apply_settings(self, preset: Settings):
        for name, value in preset.setting_entries.items():
            try:
                log.info("Try setting %s from preset to %s", name, value)
                has_set = Feature.set_feature_to_value(name, value)
                if not has_set:
                    log.error("Cannot set %s from preset to %s", name, value)
            except Exception as err:  # pylint: disable=broad-exception-caught
                log.error("Failed to set %s from preset to %s: %s", name, value, err)

    def _name_to_filename(self, name):
        return os.path.join(self.preset_dir, name + ".yaml")

    def does_exists_by_name(self, name):
        return os.path.exists(self._name_to_filename(name))

    def load_by_name(self, name):
        return Settings.load_from_file(self._name_to_filename(name))

    def save_by_name(self, name, settings: Settings):
        if self.use_legion_cli_to_write:
            write_file_with_legion_cli(self.name(), [name, str(settings.to_yaml())])
            return
        settings.save_to_file(self._name_to_filename(name))

    def set_str_values(self, values: List[str]):
        name = values[0]
        fancurve = Settings.from_yaml(values[1])
        self.save_by_name(name, fancurve)


class FanCurveRepository(Feature):
    def __init__(self, preset_dir):
        super().__init__()
        self.fancurve_presets = {
            "quiet-battery": None,
            "balanced-battery": None,
            "performance-battery": None,
            "balanced-performance-battery": None,
            "extreme-battery": None,
            "quiet-ac": None,
            "balanced-ac": None,
            "performance-ac": None,
            "balanced-performance-ac": None,
            "extreme-ac": None,
        }

        self.preset_dir = preset_dir

    @staticmethod
    def get_preset_name(profile: str, is_on_powersupply: bool):
        symb = "ac" if is_on_powersupply else "battery"
        preset_name = f"{profile}-{symb}"
        return preset_name

    def _name_to_filename(self, name):
        return os.path.join(self.preset_dir, name + ".yaml")

    def get_names(self):
        return self.fancurve_presets.keys()

    def does_exists_by_name(self, name):
        return os.path.exists(self._name_to_filename(name))

    def load_by_name(self, name):
        return FanCurve.load_from_file(self._name_to_filename(name))

    def load_by_name_or_default(self, name):
        if self.does_exists_by_name(name):
            return self.load_by_name(name)
        return FanCurve(name="unknown", entries=[])

    def save_by_name(self, name, fancurve: FanCurve):
        if self.use_legion_cli_to_write:
            write_file_with_legion_cli(self.name(), [name, str(fancurve.to_yaml())])
            return
        fancurve.save_to_file(self._name_to_filename(name))

    def set_str_values(self, values: List[str]):
        name = values[0]
        fancurve = FanCurve.from_yaml(values[1])
        self.save_by_name(name, fancurve)


class CustomConservationController:
    def __init__(
        self, battery_conservation: BatteryConservation, battery_capacity_perc: BatteryCurrentCapacityPercentage
    ):
        self.battery_conservation = battery_conservation
        self.battery_capacity_perc = battery_capacity_perc
        self.lower_limit = 60
        self.upper_limit = 80

    def run(self):
        battery_cap = self.battery_capacity_perc.get()
        if battery_cap > self.upper_limit:
            log.info(
                "Enabling conservation mode because battery %s is greater than upper limit %s",
                battery_cap,
                self.upper_limit,
            )
            self.battery_conservation.set_if_not_set(True)
            return self.battery_conservation.get()
        if battery_cap < self.lower_limit:
            log.info(
                "Disabling conservation mode because battery %s is lower than lower limit %s",
                battery_cap,
                self.lower_limit,
            )
            self.battery_conservation.set_if_not_set(False)
            return self.battery_conservation.get()
        log.info(
            "Keeping conservation mode because battery %s is within bounds of %s and %s",
            battery_cap,
            self.lower_limit,
            self.upper_limit,
        )
        return self.battery_conservation.get()


@dataclass
class DiagnosticMsg:
    value: bool = None
    has_value: bool = True
    msg: str = ""
    # filter by setting attribute so current message could still be displayed
    filter_do_output: bool = True


class DiagFilter:

    def predicate(self, diag_msg: DiagnosticMsg):
        raise NotImplementedError()

    def apply_filter(self, diag_msg: DiagnosticMsg) -> DiagnosticMsg:
        if diag_msg.has_value and diag_msg.filter_do_output:
            diag_msg.filter_do_output = diag_msg.filter_do_output and self.predicate(diag_msg)
        return diag_msg


class FilterNotChanged(DiagFilter):
    last_value: Optional[bool]

    def __init__(self) -> None:
        super().__init__()
        self.last_value = None

    def predicate(self, diag_msg: DiagnosticMsg) -> bool:
        out = diag_msg.value != self.last_value
        self.last_value = diag_msg.value
        return out


class FilterAtMostEvery(DiagFilter):
    last_output_time: Optional[float]
    period_s: float

    def __init__(self, period_s: float):
        self.period_s = period_s
        self.last_output_time = None

    def predicate(self, diag_msg: DiagnosticMsg) -> bool:
        cur_time = time.time()
        if self.last_output_time is None:
            do_output = True
        else:
            do_output = cur_time > self.last_output_time + self.period_s
        if do_output:
            self.last_output_time = cur_time
        return do_output


class Monitor:
    inputs: List[FileFeature]
    period_s: float

    def __init__(self, inputs: List[FileFeature] = None) -> None:
        if inputs is None:
            inputs = []
        self.inputs = list(inputs)  # copy list
        self.period_s = 1.0

    def run(self) -> List[DiagnosticMsg]:
        raise NotImplementedError()

    def get_inputs(self) -> List[FileFeature]:
        return self.inputs

    def add_input(self, new_input: FileFeature):
        self.inputs.append(new_input)


class NVIDIAGPUMonitor(Monitor):
    gpu_is_running: NVIDIAGPUIsRunning
    filter: DiagFilter

    def __init__(self, gpu_is_running: NVIDIAGPUIsRunning) -> None:
        super().__init__([gpu_is_running])
        self.gpu_is_running = gpu_is_running
        self.filter = FilterNotChanged()

    def run(self) -> List[DiagnosticMsg]:
        is_gpu_running = self.gpu_is_running.get()
        gpu_running_diag = DiagnosticMsg()
        if is_gpu_running:
            gpu_running_diag.value = True
            gpu_running_diag.msg = "GPU wakeup"
        else:
            gpu_running_diag.value = False
            gpu_running_diag.msg = "GPU suspended"
        gpu_running_diag = self.filter.apply_filter(gpu_running_diag)

        return [gpu_running_diag]


class NVIDIAGPUOnBatteryMonitor(Monitor):
    gpu_is_running: NVIDIAGPUIsRunning
    gpu_is_on_power_supply: IsOnPowerSupplyFeature
    filter: DiagFilter

    def __init__(self, gpu_is_running: NVIDIAGPUIsRunning, is_on_power_supply: IsOnPowerSupplyFeature) -> None:
        super().__init__([gpu_is_running, is_on_power_supply])
        self.gpu_is_running = gpu_is_running
        self.is_on_power_supply = is_on_power_supply
        self.filter = FilterAtMostEvery(period_s=10)

    def run(self) -> List[DiagnosticMsg]:
        is_gpu_running = self.gpu_is_running.get()
        is_on_battery = not self.is_on_power_supply.get()
        diag = DiagnosticMsg()
        if is_gpu_running and is_on_battery:
            diag.value = True
            diag.msg = "Running on battery with dGPU on."
            diag = self.filter.apply_filter(diag)
        else:
            diag.value = False
            diag.msg = "Running on battery with dGPU off."
            diag.has_value = False
            diag = self.filter.apply_filter(diag)

        return [diag]


class NVIDIAGPUOnQuietMode(Monitor):
    gpu_is_running: NVIDIAGPUIsRunning
    platform_profile: PlatformProfileFeature
    filter: DiagFilter

    def __init__(self, gpu_is_running: NVIDIAGPUIsRunning, platform_profile: PlatformProfileFeature) -> None:
        super().__init__([gpu_is_running, platform_profile])
        self.gpu_is_running = gpu_is_running
        self.platform_profile = platform_profile
        self.filter = FilterAtMostEvery(period_s=60 * 10)

    def run(self) -> List[DiagnosticMsg]:
        is_gpu_running = self.gpu_is_running.get()
        # Other drivers (fallback when legion-laptop is not loaded) may call
        # the lowest platform profile "quiet" instead of "low-power".
        is_quiet_mode = self.platform_profile.get() in ("low-power", "quiet")
        diag = DiagnosticMsg()
        if is_gpu_running and is_quiet_mode:
            diag.value = True
            diag.msg = "Running on quiet mode with dGPU on."
            diag = self.filter.apply_filter(diag)
        else:
            diag.value = False
            diag.msg = "Not running on quiet mode with dGPU on."
            diag.has_value = False
            diag = self.filter.apply_filter(diag)

        return [diag]


# class INotifyMonitor:

#     def __init__(self):
#         self.monitors = []
#         self.monitors_by_featurefilename = {}
#         self.inot = inotify.adapters.Inotify()


#     def add_monitor(self, monitor:Monitor):
#         for file_feature in monitor.get_inputs():
#             filename = file_feature.filename
#             if filename:
#                 self.inot.add_watch(filename.encode())
#                 if filename in self.monitors_by_featurefilename:
#                     self.monitors_by_featurefilename[filename].append(monitor)
#                 else:
#                     self.monitors_by_featurefilename[filename] = [monitor]
#                 self.monitors.append(monitor)

#     def get_monitors_for_filename(self, filename):
#         return self.monitors_by_featurefilename.get(filename, [])

#     def run(self):
#         monitors_to_notify : List[Monitor] = []
#         for event in self.inot.event_gen(yield_nones=True):
#             # collect all monitors that should be notified
#             if event:
#                 header, type_names, path, filename = event
#                 print(event)
#                 for m in self.get_monitors_for_filename():
#                     if m not in monitors_to_notify:
#                         monitors_to_notify.append(m)
#             # call each monitor that should be notified once
#             # for this timestep
#             if event is None:
#                 for m in monitors_to_notify:
#                     m.run()
#                 monitors_to_notify = []


class NotificationSender:
    disable_notifications: bool

    def __init__(self):
        self.disable_notifications = False

    def notify(self, title, msg):
        return self._send_notification(title, msg)

    def _send_notification(self, title, msg):
        raise NotImplementedError()


class SystemNotificationSender(NotificationSender):

    def _send_notification(self, _, msg):
        if is_root_user():
            # Drop root privileges so we can send notifications
            # TODOs: find a better way
            # Code by user dvilela on stackoverflow
            # https://stackoverflow.com/a/54718205
            sudo_user = os.environ.get("SUDO_USER")
            if sudo_user is None:
                log.warning("Cannot send notification: SUDO_USER not set")
                return
            user_id = (
                subprocess.run(["id", "-u", sudo_user], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
                .stdout.decode("utf-8", errors="replace")
                .replace("\n", "")
            )
            subprocess.run(
                [
                    "sudo",
                    "-u",
                    sudo_user,
                    f"DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/{user_id}/bus",
                    "notify-send",
                    "-i",
                    "utilities-terminal",
                    msg,
                    msg,
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=True,
            )
        else:
            with subprocess.Popen(["notify-send", msg]) as _:
                pass


class LegionModelFacade:
    monitors: List[Monitor]

    # pylint: disable=too-many-statements
    def __init__(self, expect_hwmon=True, use_legion_cli_to_write=False, config_dir=DEFAULT_CONFIG_DIR):
        Feature.default_use_legion_cli_to_write = use_legion_cli_to_write
        log.info(get_dmesg())
        self.fancurve_io = FanCurveIO(expect_hwmon=expect_hwmon)
        self.fancurve_repo = FanCurveRepository(preset_dir=config_dir)
        self.fan_curve = FanCurve(
            name="unknown",
            entries=[FanCurveEntry(0, 0, 0, 0, 0, 0, 0, 0, 0, 0) for i in range(10)],
            enable_minifancurve=False,
        )
        self.lockfancontroller = LockFanController()
        self.fan_unlock = FanUnlock()
        self.rapid_charging = RapidChargingFeature(None)
        self.battery_conservation = BatteryConservation(None)
        # fix this by resolving circular dependency by facade or similar
        self.rapid_charging.batterconservation_feature = self.battery_conservation
        self.battery_conservation.rapidcharging_feature = self.rapid_charging
        self.maximum_fanspeed = MaximumFanSpeedFeature()
        self.fn_lock = FnLockFeature()
        self.winkey = WinkeyFeature()
        self.touchpad = TouchpadFeature()
        self.camera_power = CameraPowerFeature()
        self.overdrive = OverdriveFeature()
        self.gsync = GsyncFeature()
        self.igpu_mode = IGPUModeFeature()
        self.platform_profile = PlatformProfileFeature()
        self.on_power_supply = IsOnPowerSupplyFeature()
        self.always_on_usb_charging = AlwaysOnUSBChargingFeature()
        self.instant_boot_ac = InstantBootACFeature()
        self.instant_boot_usb_pd = InstantBootUSBPDFeature()
        self.battery_capacity_perc = BatteryCurrentCapacityPercentage()
        self.battery_custom_conservation_controller = CustomConservationController(
            self.battery_conservation, self.battery_capacity_perc
        )

        # OC and Power
        self.cpu_overclock = CPUOverclock()
        self.cpu_longterm_power_limit = CPULongtermPowerLimit()
        self.cpu_shortterm_power_limit = CPUShorttermPowerLimit()
        self.cpu_peak_power_limit = CPUPeakPowerLimit()
        self.cpu_default_power_limit = CPUDefaultPowerLimit()
        self.cpu_cross_loading_power_limit = CPUCrossLoadingPowerLimit()
        self.cpu_apu_sppt_power_limit = CPUAPUSPPTPowerLimit()
        self.gpu_overclock = GPUOverclock()
        self.gpu_boost_clock = GPUBoostClock()
        self.gpu_ctgp_power_limit = GPUCTGPPowerLimit()
        self.gpu_ppab_power_limit = GPUPPABPowerLimit()
        self.gpu_temperature_limit = GPUTemperatureLimit()

        # light
        self.ylogo_light = YLogoLight()
        self.ioport_light = IOPortLight()

        # services
        self.power_profiles_deamon_service = PowerProfilesDaemonService()
        self.lenovo_legion_laptop_support_service = LenovoLegionLaptopSupportService()
        self.legion_gui_autostart = LegionGUIAutostart()

        # monitors
        self.nvidia_gpu_running = NVIDIAGPUIsRunning()
        self.nvidia_gpu_monitor = NVIDIAGPUMonitor(self.nvidia_gpu_running)
        self.nvidia_battery_monitor = NVIDIAGPUOnBatteryMonitor(self.nvidia_gpu_running, self.on_power_supply)
        self.dgpu_on_quiet_monitior = NVIDIAGPUOnQuietMode(self.nvidia_gpu_running, self.platform_profile)
        self.monitors = [self.nvidia_gpu_monitor, self.nvidia_battery_monitor, self.dgpu_on_quiet_monitior]

        # Other settings mainly for app
        self.app_model = ApplicationModel()

        # Savable Settings
        self.settings_manager = SettingsManager(preset_dir=config_dir)
        self.settings_manager.add_feature(self.app_model.close_to_tray)
        self.settings_manager.add_feature(self.app_model.open_closed_to_tray)
        self.settings_manager.add_feature(self.app_model.enable_gui_monitoring)
        self.settings_manager.add_feature(self.app_model.auto_refresh_fancurve)
        self.settings_manager.add_feature(self.app_model.icon_color_mode)

    def _replace_efi_file(self, original_file, new_file):
        subprocess.run(["chattr", "-i", original_file], check=True)
        subprocess.run(["cp", new_file, original_file], check=True)
        subprocess.run(["chattr", "+i", original_file], check=True)

    def _backup_file(self, file_path, timestamp):
        base_name = os.path.basename(file_path)

        tmp_fd, tmp_path = tempfile.mkstemp(prefix=f"{base_name}_", suffix=".tmp")
        os.close(tmp_fd)
        shutil.copy(file_path, tmp_path)

        backup_fd, backup_path = tempfile.mkstemp(prefix=f"{base_name}_{timestamp}_", suffix=".bak")
        os.close(backup_fd)
        shutil.copy(file_path, backup_path)
        log.info("Backup of %s created: %s", base_name, backup_path)
        return tmp_path, backup_path

    def _calculate_crc32(self, file_path, length=512):
        with open(file_path, "rb") as file:
            data = file.read(length)
        return zlib.crc32(data) & 0xFFFFFFFF

    def _read_file(self, file_path):
        with open(file_path, "rb") as f:
            return f.read()

    def _check_image_dimensions_and_format(self, image_path, expected_width, expected_height):
        if not PIL_AVAILABLE:
            raise ValueError(
                "Pillow is not installed. Install it (e.g. the python-pillow package of your distribution) "
                "to use boot logo features."
            )
        with Image.open(image_path) as img:
            img_width, img_height = img.size
            img_format = img.format.lower()
            if expected_width not in (0, img_width) or expected_height not in (0, img_height):
                raise ValueError(
                    f"Image dimensions do not match: expect {expected_width}x{expected_height}, "
                    f"got {img_width}x{img_height}."
                )
            if img_format not in ["jpeg", "png", "bmp"]:
                raise ValueError(f"Image format '{img_format.upper()}' is not supported (only JPG/PNG/BMP).")
            return img_width, img_height, img_format

    def get_boot_logo_status(self):
        try:
            data = self._read_file(LBLDESP_FILE)
        except (IOError, OSError) as e:
            log.warning("Could not read LBLDESP_FILE (%s): %s", LBLDESP_FILE, e)
            return False, 0, 0

        if len(data) < 13:
            log.warning("LBLDESP data is unexpectedly short.")
            return False, 0, 0

        fifth_byte = data[4]
        width = int.from_bytes(data[5:9], byteorder="little")
        height = int.from_bytes(data[9:13], byteorder="little")
        is_on = fifth_byte == 0x01
        return is_on, width, height

    def enable_boot_logo(self, image_path):
        is_on, expected_width, expected_height = self.get_boot_logo_status()
        log.info("Current LBLDESP is ON=%s, required size=%sx%s", is_on, expected_width, expected_height)
        img_w, img_h, img_fmt = self._check_image_dimensions_and_format(image_path, expected_width, expected_height)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        tmp_lbldvc, _ = self._backup_file(LBLDVC_FILE, timestamp)
        image_checksum = self._calculate_crc32(image_path, 512)
        with open(tmp_lbldvc, "r+b") as f:
            f.seek(8)
            f.write(struct.pack("<I", image_checksum))
        tmp_lbldesp, _ = self._backup_file(LBLDESP_FILE, timestamp)
        with open(tmp_lbldesp, "r+b") as f:
            f.seek(4)
            f.write(b"\x01")
        self._replace_efi_file(LBLDVC_FILE, tmp_lbldvc)
        self._replace_efi_file(LBLDESP_FILE, tmp_lbldesp)
        boot_dir = "/boot"
        logo_dir = "/EFI/Lenovo/Logo"
        os.remove(tmp_lbldvc)
        os.remove(tmp_lbldesp)
        log.info("Boot logo has been enabled successfully in EFIVars.")
        full_logo_dir = os.path.join(boot_dir, logo_dir.lstrip("/"))
        if os.path.exists(full_logo_dir):
            shutil.rmtree(full_logo_dir)
        os.makedirs(full_logo_dir, exist_ok=True)
        dest_filename = f"mylogo_{img_w}x{img_h}.{img_fmt}"
        dest_path = os.path.join(full_logo_dir, dest_filename)
        shutil.copy(image_path, dest_path)
        log.info("Image copied to %s", dest_path)

    def restore_boot_logo(self):
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        tmp_lbldesp, _ = self._backup_file(LBLDESP_FILE, timestamp)
        with open(tmp_lbldesp, "r+b") as f:
            f.seek(4)
            f.write(b"\x00")

        self._replace_efi_file(LBLDESP_FILE, tmp_lbldesp)
        os.remove(tmp_lbldesp)
        log.info("Boot logo has been restored in EFIVars.")

    @staticmethod
    def is_root_user():
        return is_root_user()

    @staticmethod
    def set_feature_to_str_value(name: str, values: List[str]) -> bool:
        return Feature.set_feature_to_str_value(name, values)

    @staticmethod
    def get_all_features():
        return [feat.name() for feat in Feature.features]

    def set_lockfancontroller(self, value):
        self.lockfancontroller.set(value)

    def get_lockfancontroller(self):
        return self.lockfancontroller.get()

    def get_preset_folder(self):
        return self.fancurve_repo.preset_dir

    def set_preset_folder(self, preset_dir: str):
        self.fancurve_repo.preset_dir = preset_dir

    def read_fancurve_from_hw(self):
        self.fan_curve = self.fancurve_io.read_fan_curve()

    def write_fancurve_to_hw(self, write_minifancurve=False):
        self.fancurve_io.write_fan_curve(self.fan_curve, write_minifancurve)

    def load_fancurve_from_preset(self, name):
        self.fan_curve = self.fancurve_repo.load_by_name(name)

    def save_fancurve_to_preset(self, name):
        self.fancurve_repo.save_by_name(name, self.fan_curve)

    def fancurve_write_preset_to_hw(self, name, write_minifancurve=False):
        self.load_fancurve_from_preset(name)
        self.write_fancurve_to_hw(write_minifancurve)

    def fancurve_write_hw_to_preset(self, name):
        self.read_fancurve_from_hw()
        self.save_fancurve_to_preset(name)

    def fancurve_write_file_to_hw(self, filename: str, write_minifancurve=False):
        self.fan_curve = FanCurve.load_from_file(filename)
        self.write_fancurve_to_hw(write_minifancurve)

    def fancurve_write_hw_to_file(self, filename: str):
        self.read_fancurve_from_hw()
        self.fan_curve.save_to_file(filename)

    def fancurve_write_preset_for_current_profile(self, write_minifancurve=False) -> bool:
        """Write the shipped fan curve preset matching the current power mode.

        Returns True if a curve was written, False if the current power mode
        has no preset. Callers need the difference: three of the five
        platform profiles (low-power, custom, max-power) have no preset, and
        reporting success there would mean silently doing nothing.
        """
        is_on_powersupply = self.on_power_supply.get()
        profile = self.platform_profile.get()
        preset_name = self.fancurve_repo.get_preset_name(profile, is_on_powersupply)
        log.info(
            "Loading preset=%s for profile=%s and is_powersupply=%s",
            preset_name,
            profile,
            is_on_powersupply,
        )
        if preset_name not in self.fancurve_repo.fancurve_presets:
            log.warning(
                "No fan curve preset for power mode '%s' on %s (looked for '%s');"
                " nothing was written. Presets exist for: %s",
                profile,
                "AC" if is_on_powersupply else "battery",
                preset_name,
                ", ".join(sorted(self.fancurve_repo.get_names())),
            )
            return False
        if not self.fancurve_repo.does_exists_by_name(preset_name):
            # no battery preset shipped (e.g. extreme-battery): fall back
            # to the AC twin, mirroring the legiond behavior
            fallback = preset_name.replace("-battery", "-ac")
            log.info("Preset %s not found, falling back to %s", preset_name, fallback)
            preset_name = fallback
        fancurve = self.fancurve_repo.load_by_name(preset_name)
        self.fancurve_io.write_fan_curve(fancurve, write_minifancurve)
        log.info("Fancurve: %s", fancurve)
        return True

    def conservation_apply_mode_for_current_battery_capacity(self, lower_limit=None, upper_limit=None):
        if lower_limit is not None:
            self.battery_custom_conservation_controller.lower_limit = lower_limit
        if upper_limit is not None:
            self.battery_custom_conservation_controller.upper_limit = upper_limit
        return self.battery_custom_conservation_controller.run()

    def load_settings(self):
        if not self.settings_manager.does_exists_by_name("settings"):
            log.info("Settings file does not exist.")
            return
        log.info("Settings file exists and will be loaded.")
        try:
            settings = self.settings_manager.load_by_name("settings")
            log.info("Loaded settings:\n %s", settings.to_yaml())
        except Exception as err:  # pylint: disable=broad-exception-caught
            log.error("Failed to load settings file: %s", err)
            return
        self.settings_manager.apply_settings(settings)

    def save_settings(self):
        log.info("Saving settings...")
        settings = self.settings_manager.get_settings()
        log.info("Settings:\n %s", settings.to_yaml())
        self.settings_manager.save_by_name("settings", settings)
        log.info("Saving settings done")

    def run_monitors(self, period_s):
        notification_sender = SystemNotificationSender()
        period_s = period_s or self.nvidia_gpu_monitor.period_s
        try:
            while True:
                print(".", flush=True, end="")
                diag_msgs: List[DiagnosticMsg] = []
                for mon in self.monitors:
                    try:
                        diag_msgs = diag_msgs + mon.run()
                    except Exception as err:  # pylint: disable=broad-exception-caught
                        log.error(str(err))
                for msg in diag_msgs:
                    if msg.has_value and msg.filter_do_output:
                        print("")
                        print(msg.msg)
                        notification_sender.notify("Legion", msg.msg)
                    elif msg.has_value:
                        print(f"FILTERED: {msg.msg}")
                    else:
                        print(f"FILTERED2: {msg.msg}")
                time.sleep(period_s)
        except KeyboardInterrupt:
            print("Monitor Interrupted!")
