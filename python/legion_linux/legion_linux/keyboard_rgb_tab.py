"""PyQt6 tab for controlling Lenovo Spectrum RGB keyboard backlighting."""

# pylint: disable=c-extension-no-member
import logging
from typing import Callable, Dict, List, Optional

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from legion_linux.keyboard_rgb import (
    CLOCKWISE_NAME_MAP,
    COLOR_MODE_NAME_MAP,
    DIRECTION_NAME_MAP,
    EFFECT_NAME_MAP,
    MAX_BRIGHTNESS,
    MAX_PROFILE,
    MIN_BRIGHTNESS,
    MIN_PROFILE,
    SPECTRUM_DEFAULT_ZONE_COUNT,
    RgbColor,
    SpectrumController,
    SpectrumEffectType,
    SpectrumError,
    SpectrumNotFoundError,
    SpectrumPermissionError,
)

_DEFAULT_COLOR = RgbColor(0x76, 0x00, 0xFF)
_ZONE_COLUMNS = 12
log = logging.getLogger(__name__)


def _color_button_stylesheet(color: RgbColor) -> str:
    luminance = (0.299 * color.r) + (0.587 * color.g) + (0.114 * color.b)
    text_color = "#000000" if luminance > 140 else "#FFFFFF"
    return (
        f"background-color: {color.to_hex()}; "
        f"color: {text_color}; "
        "border: 1px solid #555555; "
        "border-radius: 3px; "
        "padding: 4px;"
    )


def _to_qcolor(color: RgbColor) -> QColor:
    return QColor(color.r, color.g, color.b)


def _from_qcolor(qcolor: QColor) -> RgbColor:
    return RgbColor(qcolor.red(), qcolor.green(), qcolor.blue())


# pylint: disable=attribute-defined-outside-init
class KeyboardRgbTab(QWidget):
    """GUI tab for Lenovo Spectrum RGB keyboards (ITE 8258 and compatible)."""

    def __init__(
        self,
        controller_factory: Optional[Callable[[], SpectrumController]] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self._controller_factory = controller_factory or SpectrumController
        self._controller: Optional[SpectrumController] = None
        self._primary_color = _DEFAULT_COLOR
        self._zone_colors: Dict[int, RgbColor] = {}
        self._zone_buttons: Dict[int, QPushButton] = {}
        self._init_ui()
        self.refresh_state()

    def _init_ui(self) -> None:
        main_layout = QVBoxLayout()
        main_layout.addLayout(self._build_status_bar())
        main_layout.addWidget(self._build_hardware_group())
        main_layout.addWidget(self._build_effect_group())
        main_layout.addWidget(self._build_zone_group())
        main_layout.addStretch()
        self.setLayout(main_layout)
        self._rebuild_zone_buttons(list(range(1, SPECTRUM_DEFAULT_ZONE_COUNT + 1)))
        self._set_controls_enabled(False)

    def _build_status_bar(self) -> QHBoxLayout:
        status_layout = QHBoxLayout()
        self.status_label = QLabel("Detecting Lenovo Spectrum keyboard...")
        self.status_label.setWordWrap(True)
        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.clicked.connect(self.refresh_state)
        status_layout.addWidget(self.status_label, 1)
        status_layout.addWidget(self.refresh_button)
        return status_layout

    def _build_hardware_group(self) -> QGroupBox:
        self.hw_group = QGroupBox("Hardware Controls")
        hw_layout = QGridLayout()

        hw_layout.addWidget(QLabel("Profile:"), 0, 0)
        self.profile_combo = QComboBox()
        for prof in range(MIN_PROFILE, MAX_PROFILE + 1):
            self.profile_combo.addItem(f"Profile {prof}", prof)
        self.profile_combo.currentIndexChanged.connect(self._on_profile_changed)
        hw_layout.addWidget(self.profile_combo, 0, 1)

        hw_layout.addWidget(QLabel("Brightness:"), 1, 0)
        brightness_row = QHBoxLayout()
        self.brightness_slider = QSlider(Qt.Orientation.Horizontal)
        self.brightness_slider.setRange(MIN_BRIGHTNESS, MAX_BRIGHTNESS)
        self.brightness_slider.setTickPosition(QSlider.TickPosition.TicksBelow)
        self.brightness_slider.setTickInterval(1)
        self.brightness_value_label = QLabel("0")
        self.brightness_value_label.setMinimumWidth(24)
        self.brightness_slider.valueChanged.connect(self._on_brightness_changed)
        brightness_row.addWidget(self.brightness_slider, 1)
        brightness_row.addWidget(self.brightness_value_label)
        hw_layout.addLayout(brightness_row, 1, 1)

        self.logo_checkbox = QCheckBox("Lid / Logo LED")
        self.logo_checkbox.toggled.connect(self._on_logo_toggled)
        hw_layout.addWidget(self.logo_checkbox, 2, 0, 1, 2)

        self.hw_group.setLayout(hw_layout)
        return self.hw_group

    def _build_effect_group(self) -> QGroupBox:
        self.effect_group = QGroupBox("Lighting Effect")
        effect_layout = QGridLayout()

        effect_layout.addWidget(QLabel("Effect:"), 0, 0)
        self.effect_combo = QComboBox()
        for name in sorted(EFFECT_NAME_MAP):
            self.effect_combo.addItem(name, int(EFFECT_NAME_MAP[name]))
        self.effect_combo.currentIndexChanged.connect(self._update_effect_control_states)
        effect_layout.addWidget(self.effect_combo, 0, 1)

        effect_layout.addWidget(QLabel("Speed:"), 1, 0)
        self.speed_combo = QComboBox()
        for label, val in (("None (0)", 0), ("Slow (1)", 1), ("Medium (2)", 2), ("Fast (3)", 3)):
            self.speed_combo.addItem(label, val)
        self.speed_combo.setCurrentIndex(2)
        effect_layout.addWidget(self.speed_combo, 1, 1)

        effect_layout.addWidget(QLabel("Direction:"), 2, 0)
        self.direction_combo = QComboBox()
        for label, key in (
            ("None", "none"),
            ("Left -> Right", "right"),
            ("Right -> Left", "left"),
            ("Bottom -> Top", "up"),
            ("Top -> Bottom", "down"),
        ):
            self.direction_combo.addItem(label, int(DIRECTION_NAME_MAP[key]))
        effect_layout.addWidget(self.direction_combo, 2, 1)

        effect_layout.addWidget(QLabel("Rotation:"), 3, 0)
        self.clockwise_combo = QComboBox()
        for label, key in (("None", "none"), ("Clockwise", "cw"), ("Counter-Clockwise", "ccw")):
            self.clockwise_combo.addItem(label, int(CLOCKWISE_NAME_MAP[key]))
        effect_layout.addWidget(self.clockwise_combo, 3, 1)

        effect_layout.addWidget(QLabel("Color Mode:"), 4, 0)
        self.color_mode_combo = QComboBox()
        self.color_mode_combo.addItem("Random", int(COLOR_MODE_NAME_MAP["random"]))
        self.color_mode_combo.addItem("Custom Color", int(COLOR_MODE_NAME_MAP["list"]))
        self.color_mode_combo.currentIndexChanged.connect(self._update_effect_control_states)
        effect_layout.addWidget(self.color_mode_combo, 4, 1)

        effect_layout.addWidget(QLabel("Primary Color:"), 5, 0)
        self.primary_color_button = QPushButton(self._primary_color.to_hex())
        self.primary_color_button.setStyleSheet(_color_button_stylesheet(self._primary_color))
        self.primary_color_button.clicked.connect(self._pick_primary_color)
        effect_layout.addWidget(self.primary_color_button, 5, 1)

        self.apply_effect_button = QPushButton("Apply Effect")
        self.apply_effect_button.clicked.connect(self._on_apply_effect)
        effect_layout.addWidget(self.apply_effect_button, 6, 0, 1, 2)

        self.effect_group.setLayout(effect_layout)
        return self.effect_group

    def _build_zone_group(self) -> QGroupBox:
        self.zone_group = QGroupBox("Per-Zone Static Colors")
        zone_outer = QVBoxLayout()
        self.zone_grid = QGridLayout()
        zone_outer.addLayout(self.zone_grid)

        zone_actions = QHBoxLayout()
        self.set_all_zones_button = QPushButton("Set All Zones...")
        self.set_all_zones_button.clicked.connect(self._on_set_all_zones)
        self.apply_zones_button = QPushButton("Apply Zone Colors")
        self.apply_zones_button.clicked.connect(self._on_apply_zones)
        zone_actions.addWidget(self.set_all_zones_button)
        zone_actions.addStretch()
        zone_actions.addWidget(self.apply_zones_button)
        zone_outer.addLayout(zone_actions)

        self.zone_group.setLayout(zone_outer)
        return self.zone_group

    def _set_controls_enabled(self, enabled: bool) -> None:
        self.hw_group.setEnabled(enabled)
        self.effect_group.setEnabled(enabled)
        self.zone_group.setEnabled(enabled)

    def _ensure_controller(self) -> Optional[SpectrumController]:
        if self._controller is not None:
            return self._controller
        self._controller = self._controller_factory()
        return self._controller

    def _close_controller(self) -> None:
        if self._controller is not None:
            try:
                self._controller.close()
            except OSError as err:
                log.warning("Failed to close Spectrum RGB controller cleanly: %s", err)
            self._controller = None

    def _report_error(self, title: str, err: Exception) -> None:
        QMessageBox.warning(self, title, str(err))

    def _rebuild_zone_buttons(self, zone_ids: List[int]) -> None:
        for button in self._zone_buttons.values():
            self.zone_grid.removeWidget(button)
            button.deleteLater()
        self._zone_buttons.clear()

        new_colors: Dict[int, RgbColor] = {}
        for idx, zone_id in enumerate(zone_ids):
            color = self._zone_colors.get(zone_id, self._primary_color)
            new_colors[zone_id] = color
            btn = QPushButton(str(zone_id))
            btn.setMinimumWidth(40)
            btn.setStyleSheet(_color_button_stylesheet(color))
            btn.clicked.connect(lambda _checked=False, zid=zone_id: self._pick_zone_color(zid))
            self.zone_grid.addWidget(btn, idx // _ZONE_COLUMNS, idx % _ZONE_COLUMNS)
            self._zone_buttons[zone_id] = btn
        self._zone_colors = new_colors

    def _update_zone_button(self, zone_id: int, color: RgbColor) -> None:
        self._zone_colors[zone_id] = color
        btn = self._zone_buttons.get(zone_id)
        if btn is not None:
            btn.setStyleSheet(_color_button_stylesheet(color))

    def _update_effect_control_states(self) -> None:
        effect_val = self.effect_combo.currentData()
        is_rotary = effect_val in (int(SpectrumEffectType.SCREW_RAINBOW),)
        is_static = effect_val == int(SpectrumEffectType.STATIC)
        is_off = effect_val == int(SpectrumEffectType.OFF)
        color_mode = self.color_mode_combo.currentData()
        self.speed_combo.setEnabled(not is_static and not is_off)
        self.direction_combo.setEnabled(not is_static and not is_off and not is_rotary)
        self.clockwise_combo.setEnabled(is_rotary)
        self.color_mode_combo.setEnabled(not is_static and not is_off)
        self.primary_color_button.setEnabled(
            (is_static or color_mode == int(COLOR_MODE_NAME_MAP["list"])) and not is_off
        )

    @staticmethod
    def _set_combo_data(combo: QComboBox, value: int) -> None:
        combo.blockSignals(True)
        idx = combo.findData(value)
        if idx >= 0:
            combo.setCurrentIndex(idx)
        combo.blockSignals(False)

    def _apply_effects_to_controls(self, effects) -> None:
        first = effects[0]
        if first.colors:
            self._primary_color = first.colors[0]
            self.primary_color_button.setText(self._primary_color.to_hex())
            self.primary_color_button.setStyleSheet(_color_button_stylesheet(self._primary_color))
        self._set_combo_data(self.effect_combo, first.effect_type)
        self._set_combo_data(self.speed_combo, first.speed)
        self._set_combo_data(self.direction_combo, first.direction)
        self._set_combo_data(self.clockwise_combo, first.clockwise)
        self._set_combo_data(self.color_mode_combo, first.color_mode)

        for eff in effects:
            if not eff.colors:
                continue
            for kc in eff.keycodes:
                if kc > 0:
                    self._zone_colors[kc] = eff.colors[0]

    def refresh_state(self) -> None:
        self._close_controller()
        try:
            controller = self._ensure_controller()
            assert controller is not None
            status = controller.get_status()
        except (SpectrumNotFoundError, SpectrumPermissionError) as err:
            self._close_controller()
            self.status_label.setText(f"Unavailable: {err}")
            self._set_controls_enabled(False)
            return
        except (SpectrumError, OSError, ValueError) as err:
            self._close_controller()
            self.status_label.setText(f"Error reading RGB keyboard: {err}")
            self._set_controls_enabled(False)
            return

        self.status_label.setText(
            f"Connected: {status.device.name} ({status.device.hidraw_path}, "
            f"{status.device.vendor_id:04x}:{status.device.product_id:04x}) — "
            f"{status.zone_count} zones"
        )
        self._set_controls_enabled(True)
        self._set_combo_data(self.profile_combo, status.profile)

        self.brightness_slider.blockSignals(True)
        self.brightness_slider.setValue(status.brightness)
        self.brightness_value_label.setText(str(status.brightness))
        self.brightness_slider.blockSignals(False)

        self.logo_checkbox.blockSignals(True)
        self.logo_checkbox.setChecked(status.logo_on)
        self.logo_checkbox.blockSignals(False)

        zone_ids = sorted({kc for eff in status.effects for kc in eff.keycodes if kc > 0})
        if not zone_ids:
            zone_ids = list(range(1, SPECTRUM_DEFAULT_ZONE_COUNT + 1))

        if status.effects:
            self._apply_effects_to_controls(status.effects)

        self._rebuild_zone_buttons(zone_ids)
        self._update_effect_control_states()

    def _on_profile_changed(self) -> None:
        if self._controller is None:
            return
        profile = self.profile_combo.currentData()
        try:
            self._controller.set_profile(int(profile))
            self.refresh_state()
        except (SpectrumError, OSError, ValueError) as err:
            self._report_error("Profile Change Failed", err)

    def _on_brightness_changed(self, value: int) -> None:
        self.brightness_value_label.setText(str(value))
        if self._controller is None:
            return
        try:
            self._controller.set_brightness(int(value))
        except (SpectrumError, OSError, ValueError) as err:
            self._report_error("Brightness Change Failed", err)

    def _on_logo_toggled(self, checked: bool) -> None:
        if self._controller is None:
            return
        try:
            self._controller.set_logo_status(bool(checked))
        except (SpectrumError, OSError, ValueError) as err:
            self._report_error("Logo LED Toggle Failed", err)

    def _pick_primary_color(self) -> None:
        chosen = QColorDialog.getColor(_to_qcolor(self._primary_color), self, "Select Primary RGB Color")
        if chosen.isValid():
            self._primary_color = _from_qcolor(chosen)
            self.primary_color_button.setText(self._primary_color.to_hex())
            self.primary_color_button.setStyleSheet(_color_button_stylesheet(self._primary_color))

    def _pick_zone_color(self, zone_id: int) -> None:
        current = self._zone_colors.get(zone_id, self._primary_color)
        chosen = QColorDialog.getColor(_to_qcolor(current), self, f"Select Color for Zone {zone_id}")
        if chosen.isValid():
            self._update_zone_button(zone_id, _from_qcolor(chosen))

    def _on_set_all_zones(self) -> None:
        chosen = QColorDialog.getColor(_to_qcolor(self._primary_color), self, "Select Color for All Zones")
        if chosen.isValid():
            color = _from_qcolor(chosen)
            for zone_id in list(self._zone_colors):
                self._update_zone_button(zone_id, color)

    def _on_apply_effect(self) -> None:
        if self._controller is None:
            return
        effect_val = int(self.effect_combo.currentData())
        profile = int(self.profile_combo.currentData())
        zone_ids = sorted(self._zone_colors)
        try:
            if effect_val == int(SpectrumEffectType.STATIC):
                self._controller.set_static_color(self._primary_color, profile=profile, zones=zone_ids)
            elif effect_val == int(SpectrumEffectType.OFF):
                self._controller.set_effect(
                    effect_type=SpectrumEffectType.OFF,
                    profile=profile,
                    speed=0,
                    direction=0,
                    clockwise=0,
                    color_mode=0,
                    colors=[],
                    zones=zone_ids,
                )
            else:
                color_mode = int(self.color_mode_combo.currentData())
                colors = [self._primary_color] if color_mode == int(COLOR_MODE_NAME_MAP["list"]) else []
                self._controller.set_effect(
                    effect_type=effect_val,
                    profile=profile,
                    speed=int(self.speed_combo.currentData()),
                    direction=int(self.direction_combo.currentData()),
                    clockwise=int(self.clockwise_combo.currentData()),
                    color_mode=color_mode,
                    colors=colors,
                    zones=zone_ids,
                )
            self.refresh_state()
        except (SpectrumError, OSError, ValueError) as err:
            self._report_error("Apply Effect Failed", err)

    def _on_apply_zones(self) -> None:
        if self._controller is None:
            return
        profile = int(self.profile_combo.currentData())
        try:
            self._controller.set_zone_colors(dict(self._zone_colors), profile=profile)
            self.refresh_state()
        except (SpectrumError, OSError, ValueError) as err:
            self._report_error("Apply Zone Colors Failed", err)

    def closeEvent(self, event) -> None:  # pylint: disable=invalid-name
        self._close_controller()
        super().closeEvent(event)
