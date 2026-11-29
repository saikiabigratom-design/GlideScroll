"""Lightweight Tray Settings dialog with live config hot-reload."""

from __future__ import annotations

import logging
from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QSlider,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from glidescroll.core.config import ConfigStore
from glidescroll.core.models import (
    AppConfig,
    AppMode,
    HotkeyConfig,
    ScrollDirection,
)
from glidescroll.platform.hotkeys import validate_hotkeys
from glidescroll.vision.camera import CameraManager

logger = logging.getLogger(__name__)


class SettingsDialog(QDialog):
    """User preferences panel for camera, sensitivities, hotkeys, and appearance."""

    def __init__(
        self,
        config_store: ConfigStore,
        on_relaunch_wizard: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("GlideScroll — Settings")
        self.setFixedSize(580, 520)
        self._config_store = config_store
        self._on_relaunch_wizard = on_relaunch_wizard
        self._config = config_store.config

        self._setup_ui()
        self._populate_fields(self._config)

    def _setup_ui(self) -> None:
        self.setStyleSheet("""
            QDialog {
                background-color: #0F172A;
                color: #F8FAFC;
            }
            QLabel {
                color: #F8FAFC;
            }
            QTabWidget::pane {
                border: 1px solid #334155;
                background-color: #1E293B;
                border-radius: 8px;
                padding: 12px;
            }
            QTabBar::tab {
                background-color: #0F172A;
                color: #94A3B8;
                border: 1px solid #334155;
                border-bottom: none;
                border-top-left-radius: 6px;
                border-top-right-radius: 6px;
                padding: 8px 16px;
                margin-right: 2px;
                font-size: 11px;
                font-weight: bold;
            }
            QTabBar::tab:selected {
                background-color: #1E293B;
                color: #38BDF8;
                border-color: #38BDF8;
            }
            QComboBox, QLineEdit {
                background-color: #0F172A;
                color: #F8FAFC;
                border: 1px solid #334155;
                border-radius: 6px;
                padding: 6px 10px;
                font-size: 12px;
            }
            QComboBox:focus, QLineEdit:focus {
                border-color: #38BDF8;
            }
            QCheckBox, QRadioButton {
                color: #F8FAFC;
                font-size: 12px;
                spacing: 6px;
            }
            QSlider::groove:horizontal {
                height: 6px;
                background: #334155;
                border-radius: 3px;
            }
            QSlider::sub-page:horizontal {
                background: #06B6D4;
                border-radius: 3px;
            }
            QSlider::handle:horizontal {
                background: #F8FAFC;
                border: 1px solid #06B6D4;
                width: 14px;
                margin-top: -4px;
                margin-bottom: -4px;
                border-radius: 7px;
            }
            QPushButton {
                background-color: #1E293B;
                color: #F8FAFC;
                border: 1px solid #334155;
                border-radius: 6px;
                padding: 7px 16px;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #334155;
                border-color: #475569;
            }
            QPushButton#primaryBtn {
                background-color: #2563EB;
                border: 1px solid #3B82F6;
                font-weight: bold;
            }
            QPushButton#primaryBtn:hover {
                background-color: #1D4ED8;
            }
            QPushButton#primaryBtn:disabled {
                background-color: #334155;
                color: #94A3B8;
                border-color: #1E293B;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 16)
        layout.setSpacing(14)

        # Title
        title_label = QLabel("GlideScroll Preferences")
        t_font = QFont("Segoe UI", 14)
        t_font.setBold(True)
        title_label.setFont(t_font)
        layout.addWidget(title_label)

        # Tabs
        self._tabs = QTabWidget()

        # Tab 1: General & Vision
        self._tab_general = self._build_general_tab()
        self._tabs.addTab(self._tab_general, "General && Vision")

        # Tab 2: Hand Pinch
        self._tab_pinch = self._build_pinch_tab()
        self._tabs.addTab(self._tab_pinch, "Hand Pinch")

        # Tab 3: Blink Mode
        self._tab_blink = self._build_blink_tab()
        self._tabs.addTab(self._tab_blink, "Blink Mode")

        # Tab 4: Hotkeys
        self._tab_hotkeys = self._build_hotkeys_tab()
        self._tabs.addTab(self._tab_hotkeys, "Hotkeys")

        layout.addWidget(self._tabs, stretch=1)

        # Bottom Buttons
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)

        self._reset_btn = QPushButton("Reset to Defaults")
        self._reset_btn.clicked.connect(self._on_reset_clicked)
        btn_layout.addWidget(self._reset_btn)

        btn_layout.addStretch()

        self._cancel_btn = QPushButton("Cancel")
        self._cancel_btn.clicked.connect(self.reject)
        btn_layout.addWidget(self._cancel_btn)

        self._save_btn = QPushButton("Save && Apply")
        self._save_btn.setObjectName("primaryBtn")
        self._save_btn.clicked.connect(self._on_save_clicked)
        btn_layout.addWidget(self._save_btn)

        layout.addLayout(btn_layout)

    def _build_general_tab(self) -> QWidget:
        widget = QWidget()
        form = QFormLayout(widget)
        form.setSpacing(12)

        # Camera dropdown
        self._combo_camera = QComboBox()
        available_cams = CameraManager.list_available_cameras(max_probe=4)
        if not available_cams:
            self._combo_camera.addItem("Default Camera (Index 0)", 0)
        else:
            for idx in available_cams:
                self._combo_camera.addItem(f"Camera Device {idx}", idx)
        form.addRow("Webcam Device:", self._combo_camera)

        # Startup mode
        self._combo_startup_mode = QComboBox()
        self._combo_startup_mode.addItem("Paused (Webcam Off)", AppMode.PAUSED.value)
        self._combo_startup_mode.addItem("Hand Pinch Mode", AppMode.PINCH.value)
        self._combo_startup_mode.addItem("Blink Mode", AppMode.BLINK.value)
        form.addRow("Startup Mode:", self._combo_startup_mode)

        # Status Pill Enabled
        self._chk_pill_enabled = QCheckBox("Show floating status pill on screen")
        form.addRow("Status Pill:", self._chk_pill_enabled)

        # Pill Corner
        self._combo_pill_corner = QComboBox()
        self._combo_pill_corner.addItem("Bottom Right (Default)", "bottom_right")
        self._combo_pill_corner.addItem("Bottom Left", "bottom_left")
        self._combo_pill_corner.addItem("Top Right", "top_right")
        self._combo_pill_corner.addItem("Top Left", "top_left")
        form.addRow("Pill Position:", self._combo_pill_corner)

        # Vision Enhancement
        self._chk_low_light = QCheckBox("Adaptive Low-Light Boost (YCrCb CLAHE + Gamma)")
        form.addRow("Low Light:", self._chk_low_light)

        self._chk_blur = QCheckBox("Soft-Focus Sharpening (Unsharp Masking)")
        form.addRow("Blur Sharpening:", self._chk_blur)

        return widget

    def _build_pinch_tab(self) -> QWidget:
        widget = QWidget()
        form = QFormLayout(widget)
        form.setSpacing(14)

        # Max Speed
        speed_box = QHBoxLayout()
        self._slider_speed = QSlider(Qt.Orientation.Horizontal)
        self._slider_speed.setRange(600, 3600)
        self._lbl_speed = QLabel("1800 px/s")
        self._slider_speed.valueChanged.connect(lambda v: self._lbl_speed.setText(f"{v} px/s"))
        speed_box.addWidget(self._slider_speed, stretch=1)
        speed_box.addWidget(self._lbl_speed)
        form.addRow("Max Scroll Speed:", speed_box)

        # Deadzone
        dead_box = QHBoxLayout()
        self._slider_deadzone = QSlider(Qt.Orientation.Horizontal)
        self._slider_deadzone.setRange(10, 60)  # 0.010 to 0.060
        self._lbl_deadzone = QLabel("0.025")
        self._slider_deadzone.valueChanged.connect(lambda v: self._lbl_deadzone.setText(f"{v/1000.0:.3f}"))
        dead_box.addWidget(self._slider_deadzone, stretch=1)
        dead_box.addWidget(self._lbl_deadzone)
        form.addRow("Deadzone Threshold:", dead_box)

        # Direction Radio
        dir_box = QHBoxLayout()
        self._radio_joystick = QRadioButton("Virtual Joystick (Hand Down -> Scroll Down)")
        self._radio_natural = QRadioButton("Natural Drag (Hand Down -> Scroll Up)")
        self._dir_group = QButtonGroup(self)
        self._dir_group.addButton(self._radio_joystick)
        self._dir_group.addButton(self._radio_natural)
        dir_box.addWidget(self._radio_joystick)
        dir_box.addWidget(self._radio_natural)
        form.addRow("Scroll Direction:", dir_box)

        # Hysteresis Ratios
        self._lbl_pinch_ratios = QLabel("Engage: 0.280 | Release: 0.400")
        self._lbl_pinch_ratios.setStyleSheet("color: #94A3B8; font-size: 11px;")
        form.addRow("Calibrated Ratios:", self._lbl_pinch_ratios)

        return widget

    def _build_blink_tab(self) -> QWidget:
        widget = QWidget()
        form = QFormLayout(widget)
        form.setSpacing(14)

        # Step size
        step_box = QHBoxLayout()
        self._slider_step = QSlider(Qt.Orientation.Horizontal)
        self._slider_step.setRange(120, 800)
        self._lbl_step = QLabel("180 px")
        self._slider_step.valueChanged.connect(lambda v: self._lbl_step.setText(f"{v} px"))
        step_box.addWidget(self._slider_step, stretch=1)
        step_box.addWidget(self._lbl_step)
        form.addRow("Scroll Step Size:", step_box)

        # Step duration (Glide Speed)
        duration_box = QHBoxLayout()
        self._slider_step_duration = QSlider(Qt.Orientation.Horizontal)
        self._slider_step_duration.setRange(250, 1000)
        self._lbl_step_duration = QLabel("600 ms")
        self._slider_step_duration.valueChanged.connect(lambda v: self._lbl_step_duration.setText(f"{v} ms"))
        duration_box.addWidget(self._slider_step_duration, stretch=1)
        duration_box.addWidget(self._lbl_step_duration)
        form.addRow("Scroll Glide Duration:", duration_box)

        # Head-Pose Guard Checkbox
        self._chk_head_guard = QCheckBox("Suppress blinks when looking down at keyboard (Pitch < -28°)")
        form.addRow("Head-Pose Guard:", self._chk_head_guard)

        # Calibrated Thresholds Info
        self._lbl_blink_info = QLabel("Close: 0.550 | Open: 0.350 | Quick Max: 260ms | Slow Min: 300ms")
        self._lbl_blink_info.setStyleSheet("color: #94A3B8; font-size: 11px;")
        form.addRow("Calibrated Timing:", self._lbl_blink_info)

        # Re-calibrate Button
        self._btn_recalibrate = QPushButton("Launch Live-Preview Setup && Calibration Wizard...")
        self._btn_recalibrate.clicked.connect(self._on_relaunch_wizard_clicked)
        form.addRow("", self._btn_recalibrate)

        return widget

    def _build_hotkeys_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setSpacing(12)

        form = QFormLayout()
        form.setSpacing(10)

        self._edit_hk_pinch = QLineEdit()
        self._edit_hk_pinch.textChanged.connect(self._validate_hotkeys_live)
        form.addRow("Pinch Mode Shortcut:", self._edit_hk_pinch)

        self._edit_hk_blink = QLineEdit()
        self._edit_hk_blink.textChanged.connect(self._validate_hotkeys_live)
        form.addRow("Blink Mode Shortcut:", self._edit_hk_blink)

        self._edit_hk_pause = QLineEdit()
        self._edit_hk_pause.textChanged.connect(self._validate_hotkeys_live)
        form.addRow("Pause / Resume Shortcut:", self._edit_hk_pause)

        layout.addLayout(form)

        # Error label
        self._lbl_hk_error = QLabel("")
        self._lbl_hk_error.setStyleSheet("color: #EF4444; font-size: 11px;")
        self._lbl_hk_error.setWordWrap(True)
        layout.addWidget(self._lbl_hk_error)

        layout.addStretch()
        return widget

    def _populate_fields(self, cfg: AppConfig) -> None:
        """Populate dialog widgets from AppConfig instance."""
        # General
        idx = self._combo_camera.findData(cfg.general.camera_index)
        if idx >= 0:
            self._combo_camera.setCurrentIndex(idx)

        m_idx = self._combo_startup_mode.findData(cfg.general.default_mode)
        if m_idx >= 0:
            self._combo_startup_mode.setCurrentIndex(m_idx)

        self._chk_pill_enabled.setChecked(cfg.general.pill_enabled)

        c_idx = self._combo_pill_corner.findData(cfg.general.pill_corner)
        if c_idx >= 0:
            self._combo_pill_corner.setCurrentIndex(c_idx)

        self._chk_low_light.setChecked(cfg.vision_enhancement.low_light_boost_enabled)
        self._chk_blur.setChecked(cfg.vision_enhancement.blur_sharpen_enabled)

        # Pinch
        self._slider_speed.setValue(int(cfg.pinch.max_speed_px_per_sec))
        self._slider_deadzone.setValue(int(cfg.pinch.deadzone * 1000))
        if cfg.pinch.direction == ScrollDirection.NATURAL.value:
            self._radio_natural.setChecked(True)
        else:
            self._radio_joystick.setChecked(True)

        self._lbl_pinch_ratios.setText(
            f"Engage: {cfg.pinch.engage_ratio:.3f} | Release: {cfg.pinch.release_ratio:.3f}"
        )

        # Blink
        self._slider_step.setValue(cfg.blink.step_pixels)
        self._slider_step_duration.setValue(cfg.blink.step_duration_ms)
        self._chk_head_guard.setChecked(cfg.blink.head_pose_guard_enabled)
        self._chk_head_guard.setText(
            f"Suppress blinks when looking down at keyboard (Pitch < -{int(round(cfg.blink.max_down_pitch_deg))}°)"
        )
        self._lbl_blink_info.setText(
            f"Close: {cfg.blink.close_threshold:.3f} | Open: {cfg.blink.open_threshold:.3f} | "
            f"Quick Max: {cfg.blink.quick_blink_max_ms}ms | Slow Min: {cfg.blink.slow_blink_min_ms}ms"
        )

        # Hotkeys
        self._edit_hk_pinch.setText(cfg.hotkeys.mode_pinch)
        self._edit_hk_blink.setText(cfg.hotkeys.mode_blink)
        self._edit_hk_pause.setText(cfg.hotkeys.toggle_pause)

        self._validate_hotkeys_live()

    def _validate_hotkeys_live(self) -> None:
        """Validate hotkeys in real time and update save button enabled state."""
        hk = HotkeyConfig(
            mode_pinch=self._edit_hk_pinch.text().strip(),
            mode_blink=self._edit_hk_blink.text().strip(),
            toggle_pause=self._edit_hk_pause.text().strip(),
        )
        errors = validate_hotkeys(hk)
        if errors:
            self._lbl_hk_error.setText(errors[0])
            self._save_btn.setEnabled(False)
        else:
            self._lbl_hk_error.setText("")
            self._save_btn.setEnabled(True)

    def _on_relaunch_wizard_clicked(self) -> None:
        self.accept()
        if self._on_relaunch_wizard is not None:
            self._on_relaunch_wizard()

    def _on_reset_clicked(self) -> None:
        """Reset fields to default platform configuration."""
        defaults = AppConfig()
        self._populate_fields(defaults)

    def _on_save_clicked(self) -> None:
        """Apply form values into ConfigStore, saving to disk and notifying listeners."""
        cfg = self._config_store.config

        # General
        cfg.general.camera_index = int(self._combo_camera.currentData())
        cfg.general.default_mode = str(self._combo_startup_mode.currentData())
        cfg.general.pill_enabled = self._chk_pill_enabled.isChecked()
        cfg.general.pill_corner = str(self._combo_pill_corner.currentData())

        # Vision Enhancement
        cfg.vision_enhancement.low_light_boost_enabled = self._chk_low_light.isChecked()
        cfg.vision_enhancement.blur_sharpen_enabled = self._chk_blur.isChecked()

        # Pinch
        cfg.pinch.max_speed_px_per_sec = float(self._slider_speed.value())
        cfg.pinch.deadzone = float(self._slider_deadzone.value()) / 1000.0
        cfg.pinch.direction = (
            ScrollDirection.NATURAL.value
            if self._radio_natural.isChecked()
            else ScrollDirection.JOYSTICK.value
        )

        # Blink
        cfg.blink.step_pixels = int(self._slider_step.value())
        cfg.blink.step_duration_ms = int(self._slider_step_duration.value())
        cfg.blink.head_pose_guard_enabled = self._chk_head_guard.isChecked()

        # Hotkeys
        cfg.hotkeys.mode_pinch = self._edit_hk_pinch.text().strip()
        cfg.hotkeys.mode_blink = self._edit_hk_blink.text().strip()
        cfg.hotkeys.toggle_pause = self._edit_hk_pause.text().strip()

        # Persist and notify listeners
        self._config_store.save()
        logger.info("Preferences saved and hot-reloaded successfully.")
        self.accept()
