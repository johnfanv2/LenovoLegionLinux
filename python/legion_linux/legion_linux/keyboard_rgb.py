"""Lenovo Spectrum RGB keyboard controller over Linux hidraw.

Communicates directly with Lenovo Spectrum-compatible ITE RGB controllers
(for example ITE 8258 ``048d:c176``) using 960-byte HID Feature Report ``0x07``
on Usage Page ``0xFF89``. Uses only the Python standard library.
"""

from enum import IntEnum
import fcntl
import glob
import os
import struct
import time
from typing import Dict, List, Optional, Sequence, Tuple

ITE_VENDOR_ID = 0x048D
SPECTRUM_REPORT_ID = 0x07
SPECTRUM_REPORT_SIZE = 960
SPECTRUM_HEADER_SIZE = 4
SPECTRUM_EFFECT_HEADER_OFFSET = 7
SPECTRUM_DESCRIPTOR_SIGNATURE = b"\x06\x89\xff\x09\x07"
SPECTRUM_DEFAULT_ZONE_COUNT = 24
SPECTRUM_QUERY_DELAY_S = 0.05

MIN_PROFILE = 1
MAX_PROFILE = 6
MIN_BRIGHTNESS = 0
MAX_BRIGHTNESS = 9
MAX_KEYCODE = 0xFFFF

UDEV_RULE_HINT = (
    "Install extra/udev/70-legion-rgb.rules to /etc/udev/rules.d/70-legion-rgb.rules "
    "and run: sudo udevadm control --reload-rules && sudo udevadm trigger --subsystem-match=hidraw"
)

# Linux ioctl direction bits for _IOC(dir, type, nr, size)
_IOC_WRITE = 1
_IOC_READ = 2
_IOC_NRSHIFT = 0
_IOC_TYPESHIFT = 8
_IOC_SIZESHIFT = 16
_IOC_DIRSHIFT = 30


def _ioc(direction: int, ioc_type: int, nr: int, size: int) -> int:
    return (direction << _IOC_DIRSHIFT) | (size << _IOC_SIZESHIFT) | (ioc_type << _IOC_TYPESHIFT) | (nr << _IOC_NRSHIFT)


def _hidiocsfeature(length: int) -> int:
    return _ioc(_IOC_READ | _IOC_WRITE, ord("H"), 0x06, length)


def _hidiocgfeature(length: int) -> int:
    return _ioc(_IOC_READ | _IOC_WRITE, ord("H"), 0x07, length)


class SpectrumOp(IntEnum):
    """HID Feature Report 0x07 operation opcodes."""

    GET_LOGO = 0xA5
    SET_LOGO = 0xA6
    KEY_COUNT = 0xC4
    SET_PROFILE = 0xC8
    GET_STATE = 0xC9
    GET_PROFILE = 0xCA
    SET_EFFECT = 0xCB
    GET_EFFECT = 0xCC
    GET_BRIGHTNESS = 0xCD
    SET_BRIGHTNESS = 0xCE
    COMPATIBILITY = 0xD1


class SpectrumEffectType(IntEnum):
    """Lenovo Spectrum hardware lighting effect IDs."""

    SCREW_RAINBOW = 0x01
    RAINBOW_WAVE = 0x02
    COLOR_CHANGE = 0x03
    COLOR_PULSE = 0x04
    COLOR_WAVE = 0x05
    SMOOTH = 0x06
    RAIN = 0x07
    RIPPLE = 0x08
    AUDIO_BOUNCE = 0x09
    AUDIO_RIPPLE = 0x0A
    STATIC = 0x0B
    TYPE_LIGHTING = 0x0C
    OFF = 0xFF


EFFECT_NAME_MAP: Dict[str, SpectrumEffectType] = {
    "screw-rainbow": SpectrumEffectType.SCREW_RAINBOW,
    "rainbow-wave": SpectrumEffectType.RAINBOW_WAVE,
    "color-change": SpectrumEffectType.COLOR_CHANGE,
    "color-pulse": SpectrumEffectType.COLOR_PULSE,
    "color-wave": SpectrumEffectType.COLOR_WAVE,
    "smooth": SpectrumEffectType.SMOOTH,
    "rain": SpectrumEffectType.RAIN,
    "ripple": SpectrumEffectType.RIPPLE,
    "audio-bounce": SpectrumEffectType.AUDIO_BOUNCE,
    "audio-ripple": SpectrumEffectType.AUDIO_RIPPLE,
    "static": SpectrumEffectType.STATIC,
    "type-lighting": SpectrumEffectType.TYPE_LIGHTING,
    "off": SpectrumEffectType.OFF,
}

EFFECT_VALUE_TO_NAME: Dict[int, str] = {int(val): name for name, val in EFFECT_NAME_MAP.items()}


class SpectrumSpeed(IntEnum):
    """Animation speed values."""

    NONE = 0
    SLOW = 1
    MEDIUM = 2
    FAST = 3


class SpectrumClockwise(IntEnum):
    """Rotation direction values."""

    NONE = 0
    CLOCKWISE = 1
    COUNTER_CLOCKWISE = 2


CLOCKWISE_NAME_MAP: Dict[str, SpectrumClockwise] = {
    "none": SpectrumClockwise.NONE,
    "cw": SpectrumClockwise.CLOCKWISE,
    "ccw": SpectrumClockwise.COUNTER_CLOCKWISE,
}


class SpectrumDirection(IntEnum):
    """Linear wave direction values."""

    NONE = 0
    BOTTOM_TO_TOP = 1
    TOP_TO_BOTTOM = 2
    RIGHT_TO_LEFT = 3
    LEFT_TO_RIGHT = 4


DIRECTION_NAME_MAP: Dict[str, SpectrumDirection] = {
    "none": SpectrumDirection.NONE,
    "up": SpectrumDirection.BOTTOM_TO_TOP,
    "down": SpectrumDirection.TOP_TO_BOTTOM,
    "left": SpectrumDirection.RIGHT_TO_LEFT,
    "right": SpectrumDirection.LEFT_TO_RIGHT,
}


class SpectrumColorMode(IntEnum):
    """Color selection mode for animated effects."""

    NONE = 0
    RANDOM = 1
    COLOR_LIST = 2


COLOR_MODE_NAME_MAP: Dict[str, SpectrumColorMode] = {
    "none": SpectrumColorMode.NONE,
    "random": SpectrumColorMode.RANDOM,
    "list": SpectrumColorMode.COLOR_LIST,
}


class SpectrumError(RuntimeError):
    """Base exception for Lenovo Spectrum keyboard RGB errors."""


class SpectrumNotFoundError(SpectrumError, FileNotFoundError):
    """Raised when no compatible Lenovo Spectrum HID device is found."""


class SpectrumPermissionError(SpectrumError, PermissionError):
    """Raised when opening the Spectrum hidraw device is denied."""


class RgbColor:
    """24-bit RGB color."""

    def __init__(self, r: int, g: int, b: int):
        for name, value in (("r", r), ("g", g), ("b", b)):
            if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 255:
                raise ValueError(f"Color channel '{name}' must be an integer between 0 and 255, got {value!r}")
        self.r = r
        self.g = g
        self.b = b

    @classmethod
    def from_hex(cls, value: str) -> "RgbColor":
        if not isinstance(value, str):
            raise ValueError(f"Expected hex color string, got {type(value).__name__}")
        raw = value.strip()
        if raw.startswith("#"):
            raw = raw[1:]
        if len(raw) != 6:
            raise ValueError(f"Hex color must be 6 hex digits (RRGGBB or #RRGGBB), got {value!r}")
        try:
            r = int(raw[0:2], 16)
            g = int(raw[2:4], 16)
            b = int(raw[4:6], 16)
        except ValueError as err:
            raise ValueError(f"Invalid hex color {value!r}") from err
        return cls(r, g, b)

    def to_hex(self) -> str:
        return f"#{self.r:02X}{self.g:02X}{self.b:02X}"

    def as_tuple(self) -> Tuple[int, int, int]:
        return (self.r, self.g, self.b)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, RgbColor):
            return NotImplemented
        return (self.r, self.g, self.b) == (other.r, other.g, other.b)

    def __hash__(self) -> int:
        return hash((self.r, self.g, self.b))

    def __repr__(self) -> str:
        return f"RgbColor({self.r}, {self.g}, {self.b})"


class SpectrumEffect:
    """Single Lenovo Spectrum effect block within a profile."""

    def __init__(
        self,
        effect_no: int,
        effect_type: int,
        *,
        speed: int = SpectrumSpeed.NONE,
        clockwise: int = SpectrumClockwise.NONE,
        direction: int = SpectrumDirection.NONE,
        color_mode: int = SpectrumColorMode.NONE,
        colors: Optional[Sequence[RgbColor]] = None,
        keycodes: Optional[Sequence[int]] = None,
        param_flag: int = 0,
    ):
        self.effect_no = int(effect_no)
        self.effect_type = int(effect_type)
        self.speed = int(speed)
        self.clockwise = int(clockwise)
        self.direction = int(direction)
        self.color_mode = int(color_mode)
        self.colors: List[RgbColor] = list(colors) if colors is not None else []
        self.keycodes: List[int] = [int(kc) for kc in keycodes] if keycodes is not None else []
        self.param_flag = int(param_flag)

    def effect_name(self) -> str:
        return EFFECT_VALUE_TO_NAME.get(self.effect_type, f"0x{self.effect_type:02x}")

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, SpectrumEffect):
            return NotImplemented
        return (
            self.effect_no == other.effect_no
            and self.effect_type == other.effect_type
            and self.speed == other.speed
            and self.clockwise == other.clockwise
            and self.direction == other.direction
            and self.color_mode == other.color_mode
            and self.colors == other.colors
            and self.keycodes == other.keycodes
            and self.param_flag == other.param_flag
        )

    def __repr__(self) -> str:
        return (
            f"SpectrumEffect(effect_no={self.effect_no}, effect_type=0x{self.effect_type:02x}, "
            f"speed={self.speed}, clockwise={self.clockwise}, direction={self.direction}, "
            f"color_mode={self.color_mode}, colors={self.colors!r}, keycodes={self.keycodes!r}, "
            f"param_flag={self.param_flag})"
        )


class SpectrumDeviceInfo:
    """Metadata for a discovered Lenovo Spectrum hidraw interface."""

    def __init__(self, hidraw_path: str, vendor_id: int, product_id: int, name: str):
        self.hidraw_path = hidraw_path
        self.vendor_id = vendor_id
        self.product_id = product_id
        self.name = name

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, SpectrumDeviceInfo):
            return NotImplemented
        return (
            self.hidraw_path == other.hidraw_path
            and self.vendor_id == other.vendor_id
            and self.product_id == other.product_id
            and self.name == other.name
        )

    def __repr__(self) -> str:
        return (
            f"SpectrumDeviceInfo(hidraw_path={self.hidraw_path!r}, "
            f"vendor_id=0x{self.vendor_id:04x}, product_id=0x{self.product_id:04x}, name={self.name!r})"
        )


# pylint: disable=too-few-public-methods
class SpectrumStatus:
    """Snapshot of the keyboard's current Spectrum RGB state."""

    def __init__(
        self,
        *,
        device: SpectrumDeviceInfo,
        compatible: int,
        layout_type: int,
        zone_count: int,
        profile: int,
        brightness: int,
        logo_on: bool,
        effects: Sequence[SpectrumEffect],
    ):
        self.device = device
        self.compatible = compatible
        self.layout_type = layout_type
        self.zone_count = zone_count
        self.profile = profile
        self.brightness = brightness
        self.logo_on = logo_on
        self.effects: List[SpectrumEffect] = list(effects)

    def __repr__(self) -> str:
        return (
            f"SpectrumStatus(device={self.device!r}, compatible={self.compatible}, "
            f"layout_type={self.layout_type}, zone_count={self.zone_count}, profile={self.profile}, "
            f"brightness={self.brightness}, logo_on={self.logo_on}, effects={self.effects!r})"
        )


def validate_profile(profile: int) -> int:
    if not isinstance(profile, int) or isinstance(profile, bool) or not MIN_PROFILE <= profile <= MAX_PROFILE:
        raise ValueError(f"Profile must be between {MIN_PROFILE} and {MAX_PROFILE}, got {profile!r}")
    return profile


def validate_brightness(level: int) -> int:
    if not isinstance(level, int) or isinstance(level, bool) or not MIN_BRIGHTNESS <= level <= MAX_BRIGHTNESS:
        raise ValueError(f"Brightness must be between {MIN_BRIGHTNESS} and {MAX_BRIGHTNESS}, got {level!r}")
    return level


def parse_effect_type(value: str) -> SpectrumEffectType:
    key = value.strip().lower()
    if key in EFFECT_NAME_MAP:
        return EFFECT_NAME_MAP[key]
    raise ValueError(f"Unknown effect {value!r}. Valid effects: {', '.join(sorted(EFFECT_NAME_MAP))}")


def _parse_zone_token(token: str, max_zone: int, raw_spec: str) -> List[int]:
    if not token:
        raise ValueError(f"Empty token in zone specification {raw_spec!r}")
    if "-" in token:
        pieces = token.split("-")
        if len(pieces) != 2:
            raise ValueError(f"Invalid zone range {token!r} in {raw_spec!r}")
        try:
            start = int(pieces[0].strip())
            end = int(pieces[1].strip())
        except ValueError as err:
            raise ValueError(f"Invalid zone range {token!r} in {raw_spec!r}") from err
        if start > end or start < 1 or end > max_zone:
            raise ValueError(f"Zone range {token!r} is out of bounds (1-{max_zone})")
        return list(range(start, end + 1))

    try:
        single = int(token)
    except ValueError as err:
        raise ValueError(f"Invalid zone index {token!r} in {raw_spec!r}") from err
    if single < 1 or single > max_zone:
        raise ValueError(f"Zone index {single} is out of bounds (1-{max_zone})")
    return [single]


def parse_zone_spec(spec: str, max_zone: int = SPECTRUM_DEFAULT_ZONE_COUNT) -> List[int]:
    """Parse zone selector strings such as ``'all'``, ``'1-24'``, or ``'1,2,5-8'``."""
    if max_zone < 1:
        raise ValueError(f"max_zone must be >= 1, got {max_zone!r}")
    raw = spec.strip().lower()
    if not raw:
        raise ValueError("Zone specification must not be empty")
    if raw == "all":
        return list(range(1, max_zone + 1))

    zones: List[int] = []
    seen = set()
    for part in raw.split(","):
        for zone in _parse_zone_token(part.strip(), max_zone, spec):
            if zone not in seen:
                seen.add(zone)
                zones.append(zone)
    return zones


def build_feature_packet(op: int, payload: bytes = b"") -> bytes:
    """Build a 960-byte Lenovo Spectrum HID Feature Report 0x07 packet."""
    max_payload = SPECTRUM_REPORT_SIZE - SPECTRUM_HEADER_SIZE
    if len(payload) > max_payload:
        raise ValueError(f"Spectrum payload length {len(payload)} exceeds maximum {max_payload} bytes")
    buf = bytearray(SPECTRUM_REPORT_SIZE)
    buf[0] = SPECTRUM_REPORT_ID
    buf[1] = int(op) & 0xFF
    buf[2] = SPECTRUM_REPORT_SIZE & 0xFF
    buf[3] = (SPECTRUM_REPORT_SIZE >> 8) & 0xFF
    buf[SPECTRUM_HEADER_SIZE : SPECTRUM_HEADER_SIZE + len(payload)] = payload
    return bytes(buf)


def encode_effect(effect: SpectrumEffect) -> bytes:
    """Encode a single SpectrumEffect block."""
    if not 1 <= effect.effect_no <= 0xFF:
        raise ValueError(f"effect_no must be between 1 and 255, got {effect.effect_no!r}")
    if not 0 <= effect.effect_type <= 0xFF:
        raise ValueError(f"effect_type must be between 0 and 255, got {effect.effect_type!r}")
    if len(effect.colors) > 0xFF:
        raise ValueError(f"Too many colors ({len(effect.colors)}); maximum is 255")
    if len(effect.keycodes) > 0xFF:
        raise ValueError(f"Too many keycodes ({len(effect.keycodes)}); maximum is 255")
    for kc in effect.keycodes:
        if not 0 <= kc <= MAX_KEYCODE:
            raise ValueError(f"Keycode {kc!r} out of range (0-{MAX_KEYCODE})")

    out = bytearray()
    out.append(effect.effect_no)
    # 6 (tag, value) parameter pairs matching the verified ITE 8258 Spectrum wire format
    out.extend(
        [
            0x06,
            0x01,
            effect.effect_type & 0xFF,
            0x02,
            effect.speed & 0xFF,
            0x03,
            effect.clockwise & 0xFF,
            0x04,
            effect.direction & 0xFF,
            0x05,
            effect.color_mode & 0xFF,
            0x06,
            effect.param_flag & 0xFF,
        ]
    )
    out.append(len(effect.colors))
    for color in effect.colors:
        out.extend([color.r, color.g, color.b])
    out.append(len(effect.keycodes))
    for kc in effect.keycodes:
        out.extend(struct.pack("<H", kc))
    return bytes(out)


def encode_profile_effects(profile: int, effects: Sequence[SpectrumEffect]) -> bytes:
    """Encode a full ``SET_EFFECT`` (``0xCB``) payload for a profile."""
    validate_profile(profile)
    if not effects:
        raise ValueError("At least one effect block is required")
    payload = bytearray([profile, 0x01, 0x01])
    for effect in effects:
        payload.extend(encode_effect(effect))
    max_payload = SPECTRUM_REPORT_SIZE - SPECTRUM_HEADER_SIZE
    if len(payload) > max_payload:
        raise ValueError(f"Encoded profile payload ({len(payload)} bytes) exceeds report limit ({max_payload} bytes)")
    return bytes(payload)


def _decode_single_effect(report: bytes, offset: int) -> Tuple[SpectrumEffect, int]:
    effect_no = report[offset]
    offset += 1
    if offset >= len(report):
        raise ValueError(f"Truncated Spectrum effect {effect_no}: missing parameter count")
    param_count = report[offset]
    offset += 1
    if offset + (param_count * 2) > len(report):
        raise ValueError(f"Truncated Spectrum effect {effect_no}: missing parameters")
    params: Dict[int, int] = {}
    for _ in range(param_count):
        params[report[offset]] = report[offset + 1]
        offset += 2

    if offset >= len(report):
        raise ValueError(f"Truncated Spectrum effect {effect_no}: missing color count")
    color_count = report[offset]
    offset += 1
    if offset + (color_count * 3) > len(report):
        raise ValueError(f"Truncated Spectrum effect {effect_no}: missing color bytes")
    colors: List[RgbColor] = []
    for _ in range(color_count):
        colors.append(RgbColor(report[offset], report[offset + 1], report[offset + 2]))
        offset += 3

    if offset >= len(report):
        raise ValueError(f"Truncated Spectrum effect {effect_no}: missing keycode count")
    key_count = report[offset]
    offset += 1
    if offset + (key_count * 2) > len(report):
        raise ValueError(f"Truncated Spectrum effect {effect_no}: missing keycode bytes")
    keycodes: List[int] = []
    for _ in range(key_count):
        (kc,) = struct.unpack_from("<H", report, offset)
        keycodes.append(kc)
        offset += 2

    effect = SpectrumEffect(
        effect_no=effect_no,
        effect_type=params.get(0x01, SpectrumEffectType.OFF),
        speed=params.get(0x02, SpectrumSpeed.NONE),
        clockwise=params.get(0x03, SpectrumClockwise.NONE),
        direction=params.get(0x04, SpectrumDirection.NONE),
        color_mode=params.get(0x05, SpectrumColorMode.NONE),
        colors=colors,
        keycodes=keycodes,
        param_flag=params.get(0x06, 0),
    )
    return effect, offset


def decode_profile_effects(report: bytes) -> Tuple[int, List[SpectrumEffect]]:
    """Decode a 960-byte ``GET_EFFECT`` (``0xCC``) response report.

    Does not trust the header length field because some ITE 8258 profile slots
    leave ``0x03C0`` (960) there; instead walks structured effect blocks starting
    at byte 7 until ``effect_no == 0`` or the end of the report.
    """
    if len(report) < SPECTRUM_EFFECT_HEADER_OFFSET:
        raise ValueError(f"Spectrum effect report too short: {len(report)} bytes")
    if report[0] != SPECTRUM_REPORT_ID or report[1] != SpectrumOp.GET_EFFECT:
        raise ValueError(f"Unexpected Spectrum effect report header: report_id=0x{report[0]:02x}, op=0x{report[1]:02x}")

    profile = report[4]
    offset = SPECTRUM_EFFECT_HEADER_OFFSET
    effects: List[SpectrumEffect] = []

    while offset < len(report) and report[offset] != 0:
        effect, offset = _decode_single_effect(report, offset)
        effects.append(effect)

    return profile, effects


def _parse_uevent(uevent_text: str) -> Tuple[Optional[int], Optional[int], str]:
    vendor_id: Optional[int] = None
    product_id: Optional[int] = None
    name = "Lenovo Spectrum RGB Keyboard"
    for line in uevent_text.splitlines():
        if line.startswith("HID_ID="):
            parts = line.split("=", 1)[1].split(":")
            if len(parts) == 3:
                try:
                    vendor_id = int(parts[1], 16)
                    product_id = int(parts[2], 16)
                except ValueError:
                    vendor_id = None
                    product_id = None
        elif line.startswith("HID_NAME="):
            parsed = line.split("=", 1)[1].strip()
            if parsed:
                name = parsed
    return vendor_id, product_id, name


def discover_spectrum_devices(sysfs_root: str = "/sys/class/hidraw") -> List[SpectrumDeviceInfo]:
    """Discover Lenovo Spectrum (ITE Usage Page 0xFF89, Report 0x07) hidraw nodes."""
    pattern = os.path.join(sysfs_root, "hidraw*", "device", "uevent")
    devices: List[SpectrumDeviceInfo] = []
    for uevent_path in sorted(glob.glob(pattern)):
        try:
            with open(uevent_path, "r", encoding="utf-8", errors="ignore") as handle:
                uevent_text = handle.read()
        except OSError:
            continue
        vendor_id, product_id, name = _parse_uevent(uevent_text)
        if vendor_id != ITE_VENDOR_ID or product_id is None:
            continue

        device_dir = os.path.dirname(uevent_path)
        descriptor_path = os.path.join(device_dir, "report_descriptor")
        try:
            with open(descriptor_path, "rb") as handle:
                descriptor = handle.read()
        except OSError:
            continue
        if SPECTRUM_DESCRIPTOR_SIGNATURE not in descriptor:
            continue

        hidraw_name = os.path.basename(os.path.dirname(device_dir))
        devices.append(
            SpectrumDeviceInfo(
                hidraw_path=f"/dev/{hidraw_name}",
                vendor_id=vendor_id,
                product_id=product_id,
                name=name,
            )
        )
    return devices


class HidrawTransport:
    """Thin context-managed wrapper around Linux hidraw feature report ioctls."""

    def __init__(self, path: str, query_delay_s: float = SPECTRUM_QUERY_DELAY_S):
        self.path = path
        self.query_delay_s = query_delay_s
        self._fd: Optional[int] = None

    def open(self) -> None:
        if self._fd is not None:
            return
        try:
            self._fd = os.open(self.path, os.O_RDWR)
        except PermissionError as err:
            raise SpectrumPermissionError(f"Permission denied opening {self.path}: {err}. {UDEV_RULE_HINT}") from err
        except FileNotFoundError as err:
            raise SpectrumNotFoundError(f"HID device {self.path} not found: {err}") from err

    def close(self) -> None:
        if self._fd is not None:
            try:
                os.close(self._fd)
            finally:
                self._fd = None

    def __enter__(self) -> "HidrawTransport":
        self.open()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    def set_feature(self, data: bytes) -> None:
        self.open()
        assert self._fd is not None
        buf = bytearray(data)
        fcntl.ioctl(self._fd, _hidiocsfeature(len(buf)), buf)

    def get_feature(self, report_id: int, length: int = SPECTRUM_REPORT_SIZE) -> bytes:
        self.open()
        assert self._fd is not None
        buf = bytearray(length)
        buf[0] = report_id & 0xFF
        fcntl.ioctl(self._fd, _hidiocgfeature(length), buf)
        return bytes(buf)

    def query(self, op: int, payload: bytes = b"") -> bytes:
        self.set_feature(build_feature_packet(op, payload))
        if self.query_delay_s > 0:
            time.sleep(self.query_delay_s)
        return self.get_feature(SPECTRUM_REPORT_ID, SPECTRUM_REPORT_SIZE)


def group_zone_colors(zone_colors: Dict[int, RgbColor]) -> List[SpectrumEffect]:
    """Pack per-zone static colors into the fewest possible SpectrumEffect blocks."""
    if not zone_colors:
        raise ValueError("zone_colors mapping must not be empty")
    groups: Dict[RgbColor, List[int]] = {}
    for zone in sorted(zone_colors):
        if not isinstance(zone, int) or isinstance(zone, bool) or not 1 <= zone <= MAX_KEYCODE:
            raise ValueError(f"Zone ID must be an integer between 1 and {MAX_KEYCODE}, got {zone!r}")
        color = zone_colors[zone]
        if not isinstance(color, RgbColor):
            raise ValueError(f"Zone {zone} color must be RgbColor, got {type(color).__name__}")
        groups.setdefault(color, []).append(zone)

    effects: List[SpectrumEffect] = []
    for index, (color, zones) in enumerate(groups.items(), start=1):
        effects.append(
            SpectrumEffect(
                effect_no=index,
                effect_type=SpectrumEffectType.STATIC,
                speed=SpectrumSpeed.NONE,
                clockwise=SpectrumClockwise.NONE,
                direction=SpectrumDirection.NONE,
                color_mode=SpectrumColorMode.COLOR_LIST,
                colors=[color],
                keycodes=zones,
            )
        )
    return effects


class SpectrumController:
    """High-level API for controlling Lenovo Spectrum RGB keyboards."""

    def __init__(
        self,
        device_path: Optional[str] = None,
        transport: Optional[HidrawTransport] = None,
        sysfs_root: str = "/sys/class/hidraw",
    ):
        self._sysfs_root = sysfs_root
        if transport is not None:
            self.device = SpectrumDeviceInfo(
                hidraw_path=getattr(transport, "path", device_path or "<mock>"),
                vendor_id=ITE_VENDOR_ID,
                product_id=0,
                name="Lenovo Spectrum RGB Keyboard",
            )
            self._transport = transport
        else:
            self.device = self._resolve_device(device_path)
            self._transport = HidrawTransport(self.device.hidraw_path)

    def _resolve_device(self, device_path: Optional[str]) -> SpectrumDeviceInfo:
        discovered = discover_spectrum_devices(self._sysfs_root)
        if device_path is not None:
            for info in discovered:
                if info.hidraw_path == device_path:
                    return info
            if not os.path.exists(device_path):
                raise SpectrumNotFoundError(f"Spectrum device path does not exist: {device_path}")
            return SpectrumDeviceInfo(
                hidraw_path=device_path,
                vendor_id=ITE_VENDOR_ID,
                product_id=0,
                name="Lenovo Spectrum RGB Keyboard",
            )
        if not discovered:
            raise SpectrumNotFoundError(
                "No Lenovo Spectrum RGB keyboard (vendor 048d, usage page 0xFF89) found. "
                f"If the device exists, check permissions. {UDEV_RULE_HINT}"
            )
        return discovered[0]

    def close(self) -> None:
        self._transport.close()

    def __enter__(self) -> "SpectrumController":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    def is_compatible(self) -> int:
        resp = self._transport.query(SpectrumOp.COMPATIBILITY)
        return resp[4] if len(resp) > 4 else 0

    def get_layout_type(self) -> int:
        resp = self._transport.query(SpectrumOp.KEY_COUNT)
        return resp[2] if len(resp) > 2 else 0

    def get_brightness(self) -> int:
        resp = self._transport.query(SpectrumOp.GET_BRIGHTNESS)
        if len(resp) < 5:
            raise SpectrumError(f"Truncated GET_BRIGHTNESS response: {len(resp)} bytes")
        return resp[4]

    def set_brightness(self, level: int) -> None:
        validate_brightness(level)
        self._transport.set_feature(build_feature_packet(SpectrumOp.SET_BRIGHTNESS, bytes([level])))

    def get_profile(self) -> int:
        resp = self._transport.query(SpectrumOp.GET_PROFILE)
        if len(resp) < 5:
            raise SpectrumError(f"Truncated GET_PROFILE response: {len(resp)} bytes")
        return resp[4]

    def set_profile(self, profile: int) -> None:
        validate_profile(profile)
        self._transport.set_feature(build_feature_packet(SpectrumOp.SET_PROFILE, bytes([profile])))

    def get_logo_status(self) -> bool:
        resp = self._transport.query(SpectrumOp.GET_LOGO)
        if len(resp) < 5:
            raise SpectrumError(f"Truncated GET_LOGO response: {len(resp)} bytes")
        return resp[4] != 0

    def set_logo_status(self, enabled: bool) -> None:
        self._transport.set_feature(build_feature_packet(SpectrumOp.SET_LOGO, bytes([1 if enabled else 0])))

    def get_profile_effects(self, profile: Optional[int] = None) -> List[SpectrumEffect]:
        target = self.get_profile() if profile is None else validate_profile(profile)
        resp = self._transport.query(SpectrumOp.GET_EFFECT, bytes([target]))
        _, effects = decode_profile_effects(resp)
        return effects

    def set_profile_effects(self, profile: int, effects: Sequence[SpectrumEffect]) -> None:
        payload = encode_profile_effects(profile, effects)
        self._transport.set_feature(build_feature_packet(SpectrumOp.SET_EFFECT, payload))

    def get_known_zones(self, profile: Optional[int] = None) -> List[int]:
        try:
            effects = self.get_profile_effects(profile)
        except ValueError:
            effects = []
        seen = set()
        zones: List[int] = []
        for eff in effects:
            for kc in eff.keycodes:
                if kc > 0 and kc not in seen:
                    seen.add(kc)
                    zones.append(kc)
        if zones:
            return sorted(zones)
        return list(range(1, SPECTRUM_DEFAULT_ZONE_COUNT + 1))

    def get_zone_count(self, profile: Optional[int] = None) -> int:
        return len(self.get_known_zones(profile))

    def set_effect(
        self,
        effect_type: int,
        *,
        profile: Optional[int] = None,
        speed: int = SpectrumSpeed.MEDIUM,
        direction: int = SpectrumDirection.NONE,
        clockwise: int = SpectrumClockwise.NONE,
        color_mode: int = SpectrumColorMode.RANDOM,
        colors: Optional[Sequence[RgbColor]] = None,
        zones: Optional[Sequence[int]] = None,
    ) -> int:
        target = self.get_profile() if profile is None else validate_profile(profile)
        if not SpectrumSpeed.NONE <= speed <= SpectrumSpeed.FAST:
            raise ValueError(f"Speed must be between 0 and 3, got {speed!r}")
        if not SpectrumDirection.NONE <= direction <= SpectrumDirection.LEFT_TO_RIGHT:
            raise ValueError(f"Direction must be between 0 and 4, got {direction!r}")
        if not SpectrumClockwise.NONE <= clockwise <= SpectrumClockwise.COUNTER_CLOCKWISE:
            raise ValueError(f"Clockwise must be between 0 and 2, got {clockwise!r}")
        if not SpectrumColorMode.NONE <= color_mode <= SpectrumColorMode.COLOR_LIST:
            raise ValueError(f"Color mode must be between 0 and 2, got {color_mode!r}")

        color_list = list(colors) if colors is not None else []
        if color_mode == SpectrumColorMode.COLOR_LIST and not color_list:
            raise ValueError("At least one color is required when color_mode is 'list'")
        target_zones = list(zones) if zones is not None else self.get_known_zones(target)
        if not target_zones:
            raise ValueError("At least one target zone is required")

        effect = SpectrumEffect(
            effect_no=1,
            effect_type=effect_type,
            speed=speed,
            clockwise=clockwise,
            direction=direction,
            color_mode=color_mode,
            colors=color_list,
            keycodes=target_zones,
        )
        self.set_profile_effects(target, [effect])
        return target

    def set_static_color(
        self,
        color: RgbColor,
        profile: Optional[int] = None,
        zones: Optional[Sequence[int]] = None,
    ) -> int:
        return self.set_effect(
            effect_type=SpectrumEffectType.STATIC,
            profile=profile,
            speed=SpectrumSpeed.NONE,
            direction=SpectrumDirection.NONE,
            clockwise=SpectrumClockwise.NONE,
            color_mode=SpectrumColorMode.COLOR_LIST,
            colors=[color],
            zones=zones,
        )

    def set_zone_colors(self, zone_colors: Dict[int, RgbColor], profile: Optional[int] = None) -> int:
        target = self.get_profile() if profile is None else validate_profile(profile)
        effects = group_zone_colors(zone_colors)
        self.set_profile_effects(target, effects)
        return target

    def get_status(self) -> SpectrumStatus:
        compatible = self.is_compatible()
        layout_type = self.get_layout_type()
        profile = self.get_profile()
        brightness = self.get_brightness()
        logo_on = self.get_logo_status()
        effects = self.get_profile_effects(profile)
        zone_ids = sorted({kc for eff in effects for kc in eff.keycodes if kc > 0})
        zone_count = len(zone_ids) if zone_ids else SPECTRUM_DEFAULT_ZONE_COUNT
        return SpectrumStatus(
            device=self.device,
            compatible=compatible,
            layout_type=layout_type,
            zone_count=zone_count,
            profile=profile,
            brightness=brightness,
            logo_on=logo_on,
            effects=effects,
        )
