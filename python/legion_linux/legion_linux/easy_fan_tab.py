"""Simple "Fan Control" tab for legion_gui (NitroSense-like): Auto / Manual / Curve / Max fan modes."""
import glob
import json
import os

from PyQt6 import QtCore
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

HELPER_PATHS = ("/usr/libexec/legion_fan_helper", "/usr/local/libexec/legion_fan_helper")
LEGION_SYS_BASEPATH = "/sys/bus/platform/drivers/legion/legion"
CONFIG_FILE = os.path.join(os.path.expanduser("~"), ".config", "legion_linux", "easy_fan.json")
# Minimum fan level the firmware accepts for each of the 10 curve points
POINT_MIN_LEVEL = [1, 1, 1, 1, 1, 1, 1, 1, 3, 5]
MAX_FAN_LEVEL = 10
REFRESH_MS = 1500

# Fan level (1-10) for each of the 10 firmware temperature points
CURVE_PRESETS = {
    "quiet": [1, 1, 1, 1, 2, 3, 4, 5, 6, 7],
    "balanced": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
    "gaming": [2, 3, 4, 5, 6, 7, 8, 9, 10, 10],
    "aggressive": [5, 6, 7, 8, 9, 10, 10, 10, 10, 10],
}
CURVE_NAMES = (
    ("quiet", "Quiet"),
    ("balanced", "Balanced"),
    ("gaming", "Gaming"),
    ("aggressive", "Aggressive"),
)
FAN_MODES = (
    ("auto", "Auto", "Default behaviour: the firmware controls the fans"),
    ("manual", "Manual", "Fixed fan speed set with the slider"),
    ("curve", "Curve", "Fan curve presets"),
    ("max", "Max", "Maximum fan speed"),
)
POWER_PROFILES = (
    ("low-power", "Quiet"),
    ("balanced", "Balanced"),
    ("performance", "Performance"),
    ("max-power", "Max"),
)
DEFAULT_CONFIG = {"mode": "auto", "level": 6, "profile": "balanced", "curve": "gaming"}

STYLE = """
QWidget#easyFanTab { background: #15171c; }
QLabel { color: #e6e6e6; }
QLabel[class="section"] { color: #8b93a7; font-size: 13px; font-weight: 600; letter-spacing: 1px; }
QLabel[class="caption"] { color: #8b93a7; font-size: 12px; }
QLabel[class="value"] { font-size: 30px; font-weight: 700; color: #ffffff; }
QFrame[class="card"] { background: #1f232b; border-radius: 12px; }
QPushButton[class="mode"] { background: #262b35; color: #d9dce3; border: 1px solid #323846; border-radius: 10px;
                            padding: 12px 10px; font-size: 14px; font-weight: 600; }
QPushButton[class="mode"]:hover { border-color: #4b5568; }
QPushButton[class="mode"]:checked { background: #c62828; border-color: #ef5350; color: white; }
QPushButton[class="mode"]:disabled { color: #5b6170; }
QSlider::groove:horizontal { height: 8px; background: #2b303b; border-radius: 4px; }
QSlider::sub-page:horizontal { background: #e53935; border-radius: 4px; }
QSlider::handle:horizontal { background: white; width: 22px; margin: -8px 0; border-radius: 11px; }
QCheckBox { color: #d9dce3; font-size: 14px; }
"""


def read_file(path, default=None):
    try:
        with open(path, encoding="utf-8") as filepointer:
            return filepointer.read().strip()
    except OSError:
        return default


def find_hwmon():
    for name_file in glob.glob("/sys/class/hwmon/hwmon*/name"):
        if read_file(name_file) == "legion_hwmon":
            return os.path.dirname(name_file)
    return None


def find_profile_file():
    for device in glob.glob("/sys/class/platform-profile/*"):
        if read_file(os.path.join(device, "name")) == "lenovo-wmi-gamezone":
            return os.path.join(device, "profile")
    return "/sys/firmware/acpi/platform_profile"


def find_helper():
    for path in HELPER_PATHS:
        if os.path.exists(path):
            return path
    return None


def curve_levels(mode, manual_level, curve):
    if mode == "manual":
        return [max(manual_level, minimum) for minimum in POINT_MIN_LEVEL]
    return [max(level, minimum) for level, minimum in zip(CURVE_PRESETS[curve], POINT_MIN_LEVEL)]


def level_to_pwm(level):
    """Value the kernel module reports in pwm1_auto_pointN_pwm for a fan level."""
    return level * 255 // MAX_FAN_LEVEL


def styled(widget, css_class):
    widget.setProperty("class", css_class)
    return widget


class ValueCard(QFrame):
    def __init__(self, caption):
        super().__init__()
        styled(self, "card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        self.value = styled(QLabel("-"), "value")
        layout.addWidget(self.value)
        layout.addWidget(styled(QLabel(caption), "caption"))


# pylint: disable=too-many-instance-attributes
class EasyFanTab(QWidget):
    def __init__(self, controller=None):
        super().__init__()
        self.controller = controller
        self.setObjectName("easyFanTab")
        self.setStyleSheet(STYLE)
        self.hwmon = find_hwmon()
        self.profile_file = find_profile_file()
        self.helper = find_helper()
        try:
            self.rpm_table = [int(rpm) for rpm in read_file(f"{LEGION_SYS_BASEPATH}/fan1_level_rpm_table", "").split()]
        except ValueError:
            self.rpm_table = []
        self.config = dict(DEFAULT_CONFIG)
        try:
            with open(CONFIG_FILE, encoding="utf-8") as filepointer:
                self.config.update(json.load(filepointer))
        except (OSError, ValueError):
            pass
        if self.config["mode"] not in dict((key, None) for key, _, _ in FAN_MODES):
            self.config["mode"] = "auto"
        if self.config["curve"] not in CURVE_PRESETS:
            self.config["curve"] = "gaming"
        self.busy = False
        self.pending = None
        self.process = QtCore.QProcess(self)
        self.process.finished.connect(self.on_helper_finished)
        self.build_ui()
        self.sync_ui()
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(REFRESH_MS)
        self.refresh()
        # The firmware forgets custom fan settings on reboot/suspend: restore the last choice
        if self.config["mode"] != "auto":
            QtCore.QTimer.singleShot(400, self.apply_config)

    # ---------- UI ----------
    @staticmethod
    def section(text):
        return styled(QLabel(text.upper()), "section")

    def mode_button(self, label, group, callback, tooltip=None):
        button = styled(QPushButton(label), "mode")
        button.setCheckable(True)
        if tooltip:
            button.setToolTip(tooltip)
        button.clicked.connect(callback)
        group.addButton(button)
        return button

    def build_ui(self):  # pylint: disable=too-many-statements
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        root.addWidget(self.section("Status"))
        cards = QHBoxLayout()
        self.cpu_card, self.gpu_card, self.ic_card = ValueCard("CPU"), ValueCard("GPU"), ValueCard("IC")
        self.fan1_card, self.fan2_card = ValueCard("Fan 1"), ValueCard("Fan 2")
        for card in (self.cpu_card, self.gpu_card, self.ic_card, self.fan1_card, self.fan2_card):
            cards.addWidget(card)
        root.addLayout(cards)

        root.addWidget(self.section("Fans"))
        row = QHBoxLayout()
        self.fan_group = QButtonGroup(self)
        self.fan_buttons = {}
        for key, label, tooltip in FAN_MODES:
            self.fan_buttons[key] = self.mode_button(
                label, self.fan_group, lambda _=False, k=key: self.set_fan_mode(k), tooltip
            )
            row.addWidget(self.fan_buttons[key])
        root.addLayout(row)

        self.curve_box = QWidget()
        row = QHBoxLayout(self.curve_box)
        row.setContentsMargins(0, 0, 0, 0)
        self.curve_group = QButtonGroup(self)
        self.curve_buttons = {}
        for key, label in CURVE_NAMES:
            self.curve_buttons[key] = self.mode_button(
                label, self.curve_group, lambda _=False, k=key: self.set_curve(k)
            )
            row.addWidget(self.curve_buttons[key])
        root.addWidget(self.curve_box)

        self.slider_box = QWidget()
        row = QHBoxLayout(self.slider_box)
        row.setContentsMargins(0, 0, 0, 0)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(1, MAX_FAN_LEVEL)
        self.slider.setPageStep(1)
        self.slider.setValue(int(self.config["level"]))
        self.slider.valueChanged.connect(self.on_slider_changed)
        self.slider.sliderReleased.connect(lambda: self.slider_timer.start(50))
        self.slider_label = QLabel()
        self.slider_label.setMinimumWidth(190)
        row.addWidget(QLabel("Fan speed"))
        row.addWidget(self.slider, 1)
        row.addWidget(self.slider_label)
        root.addWidget(self.slider_box)
        self.slider_timer = QtCore.QTimer(self)
        self.slider_timer.setSingleShot(True)
        self.slider_timer.timeout.connect(lambda: self.set_fan_mode("manual"))
        self.update_slider_label()

        root.addWidget(self.section("Power profile"))
        row = QHBoxLayout()
        self.profile_group = QButtonGroup(self)
        self.profile_buttons = {}
        for key, label in POWER_PROFILES:
            self.profile_buttons[key] = self.mode_button(
                label, self.profile_group, lambda _=False, k=key: self.set_profile(k)
            )
            row.addWidget(self.profile_buttons[key])
        root.addLayout(row)
        self.profile_hint = styled(QLabel(), "caption")
        self.profile_hint.setWordWrap(True)
        root.addWidget(self.profile_hint)

        root.addWidget(self.section("Battery"))
        self.conservation = QCheckBox("Battery conservation (limit charge to ~80% to extend battery life)")
        self.conservation.setChecked(read_file(f"{LEGION_SYS_BASEPATH}/battery_conservation") == "1")
        self.conservation.toggled.connect(lambda on: self.run_helper(["conservation", "on" if on else "off"]))
        root.addWidget(self.conservation)

        self.status = styled(QLabel(""), "caption")
        root.addWidget(self.status)
        root.addStretch(1)

    def sync_ui(self):
        mode = self.config["mode"]
        self.fan_buttons[mode].setChecked(True)
        self.slider_box.setVisible(mode == "manual")
        self.curve_box.setVisible(mode == "curve")
        self.curve_buttons[self.config["curve"]].setChecked(True)
        profile_selectable = mode in ("auto", "max")
        # an exclusive group never unchecks its last button, so relax it while syncing
        self.profile_group.setExclusive(False)
        for key, button in self.profile_buttons.items():
            button.setEnabled(profile_selectable)
            button.setChecked(profile_selectable and key == self.config["profile"])
        self.profile_group.setExclusive(True)
        self.profile_hint.setText(
            ""
            if profile_selectable
            else "Manual and Curve use the custom power mode. Select Auto to choose a power profile again."
        )
        if not self.helper:
            self.status.setText("legion_fan_helper is not installed: see extra/easy_fan/README.md")

    def update_slider_label(self):
        level = self.slider.value()
        rpm = self.rpm_table[level - 1] if len(self.rpm_table) >= level else None
        self.slider_label.setText(f"{level * 10}%" + (f"  ·  ~{rpm} RPM" if rpm else ""))

    def on_slider_changed(self, _value):
        self.update_slider_label()
        if not self.slider.isSliderDown():
            self.slider_timer.start(350)

    # ---------- actions ----------
    def save_config(self):
        try:
            os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
            with open(CONFIG_FILE, "w", encoding="utf-8") as filepointer:
                json.dump(self.config, filepointer)
        except OSError:
            pass

    def run_helper(self, args):
        if not self.helper:
            return
        if self.busy:
            self.pending = args
            return
        self.busy = True
        self.status.setText("Applying...")
        self.process.start("pkexec", [self.helper] + args)

    def on_helper_finished(self, exit_code, _exit_status):
        self.busy = False
        if exit_code == 0:
            self.status.setText("Applied")
        else:
            error = bytes(self.process.readAllStandardError()).decode(errors="replace").strip()
            self.status.setText(f"Could not apply: {error[-200:] or exit_code}")
        if self.pending:
            args, self.pending = self.pending, None
            self.run_helper(args)

    def apply_config(self):
        mode = self.config["mode"]
        if mode == "auto":
            self.run_helper(["profile", self.config["profile"]])
        elif mode == "max":
            self.run_helper(["fullspeed", "on"])
        else:
            levels = curve_levels(mode, self.slider.value(), self.config["curve"])
            self.run_helper(["curve", ",".join(map(str, levels))])

    def set_fan_mode(self, mode):
        self.config["mode"] = mode
        if mode == "manual":
            self.config["level"] = self.slider.value()
        self.save_config()
        self.sync_ui()
        self.apply_config()

    def set_curve(self, curve):
        self.config["curve"] = curve
        self.set_fan_mode("curve")

    def set_profile(self, profile):
        self.config["profile"] = profile
        if self.config["mode"] == "max":
            # keep the fans at full speed; the profile is applied when returning to Auto
            self.save_config()
            self.sync_ui()
            return
        self.set_fan_mode("auto")

    # ---------- monitoring ----------
    def refresh(self):
        hwmon = self.hwmon = self.hwmon or find_hwmon()
        if hwmon:

            def temperature(index):
                value = read_file(f"{hwmon}/temp{index}_input")
                return f"{int(value) // 1000} °C" if value else "-"

            def fan_speed(index):
                value = read_file(f"{hwmon}/fan{index}_input")
                return f"{value} RPM" if value else "-"

            self.cpu_card.value.setText(temperature(1))
            self.gpu_card.value.setText(temperature(2))
            self.ic_card.value.setText(temperature(3))
            self.fan1_card.value.setText(fan_speed(1))
            self.fan2_card.value.setText(fan_speed(2))
        if self.busy or not self.helper:
            return
        profile = read_file(self.profile_file, "")
        mode = self.config["mode"]
        if mode in ("manual", "curve"):
            if profile and profile != "custom":
                # Power mode changed with Fn+Q: do not fight it, go back to Auto
                self.config["mode"], self.config["profile"] = "auto", profile
                self.save_config()
                self.sync_ui()
                self.status.setText(f"Power mode changed to {profile}: fans back to Auto")
            elif hwmon:
                wanted = [
                    str(level_to_pwm(level))
                    for level in curve_levels(mode, self.slider.value(), self.config["curve"])
                ]
                current = [read_file(f"{hwmon}/pwm1_auto_point{i}_pwm") for i in range(1, MAX_FAN_LEVEL + 1)]
                if current != wanted:
                    # the firmware reset the curve (e.g. after suspend)
                    self.apply_config()
        elif mode == "auto" and profile and profile not in ("custom", self.config["profile"]):
            self.config["profile"] = profile
            self.save_config()
            self.sync_ui()
