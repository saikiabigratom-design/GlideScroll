"""Interactive Setup & Calibration Wizard with live mirrored preview and gesture coaching."""

from __future__ import annotations

import logging
from typing import Any

from PySide6.QtCore import QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from glidescroll.core.calibration import CalibrationMath
from glidescroll.core.config import ConfigStore
from glidescroll.core.controller import GlideScrollController
from glidescroll.core.models import AppMode, FrameQualityMetrics
from glidescroll.ui.bridge import ControllerQtBridge
from glidescroll.ui.camera_preview import LiveCameraPreviewWidget
from glidescroll.vision.blink_detector import BlinkFrameResult
from glidescroll.vision.pinch_detector import PinchFrameResult

logger = logging.getLogger(__name__)


SAMPLE_SANDBOX_TEXT = """=== GlideScroll Practice Sandbox ===

Welcome to touchless scrolling! Test your newly calibrated gestures right here.

--- Hand Pinch Mode ---
1. Raise your hand in front of your webcam.
2. Pinch your thumb and index finger together.
3. Move your pinched hand up or down to scroll this text box smoothly!
4. Release your pinch to stop scrolling instantly.

--- Blink Mode ---
1. Keep your head level facing the screen.
2. Close your eyes for about half a second (a deliberate slow blink) -> Scrolls DOWN!
3. Perform two quick blinks in rapid succession -> Scrolls UP!
4. Looking down at your keyboard suppresses blinks so you won't accidentally scroll while typing.

--- About Smooth 60 Hz Scrolling ---
GlideScroll uses sub-pixel kinetic ease-out animation combined with native OS input injection (SendInput on Windows and Quartz on macOS) to ensure that scrolling feels as crisp and natural as an Apple Magic Trackpad.

Lorem ipsum dolor sit amet, consectetur adipiscing elit. Sed do eiusmod tempor incididunt ut labore et dolore magna aliqua. Ut enim ad minim veniam, quis nostrud exercitation ullamco laboris nisi ut aliquip ex ea commodo consequat. Duis aute irure dolor in reprehenderit in voluptate velit esse cillum dolore eu fugiat nulla pariatur.

Excepteur sint occaecat cupidatat non proident, sunt in culpa qui officia deserunt mollit anim id est laborum. Curabitur pretium tincidunt lacus. Nulla gravida orci a odio. Nullam varius, turpis et commodo pharetra, est eros bibendum elit, nec luctus magna felis sollicitudin mauris.

GlideScroll v1.0 — Free your hands.
"""


class SetupWizardDialog(QDialog):
    """3-step live-preview onboarding wizard: Hand Pinch -> Blink -> Practice Sandbox."""

    def __init__(
        self,
        controller: GlideScrollController,
        bridge: ControllerQtBridge,
        config_store: ConfigStore | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("GlideScroll — Interactive Setup & Calibration Wizard")
        self.setFixedSize(780, 580)
        self._controller = controller
        self._bridge = bridge
        self._config_store = config_store or controller.config_store

        # Saved baseline to restore on cancel
        self._initial_config = self._config_store.config

        # Calibration Sample Buffers
        self._open_hand_ratios: list[float] = []
        self._pinched_ratios: list[float] = []
        self._open_eye_scores: list[float] = []
        self._closed_eye_scores: list[float] = []
        self._natural_blink_durations: list[int] = []
        self._slow_blink_durations: list[int] = []

        # Step FSM state
        self._current_step: int = 1  # 1: Pinch, 2: Blink, 3: Sandbox
        self._pinch_substep: int = 0  # 0: Open Hand, 1: Pinch Hand, 2: Done
        self._blink_natural_count: int = 0
        self._blink_slow_count: int = 0
        self._frames_received: int = 0
        self._ticks_without_frames: int = 0

        # Calibration collection timer
        self._preview_cleaned_up: bool = False
        self._sample_timer = QTimer(self)
        self._sample_timer.setInterval(100)  # 10 Hz sample collection
        self._sample_timer.timeout.connect(self._collect_step_sample)

        self._substep_countdown_timer = QTimer(self)
        self._substep_countdown_timer.setInterval(1000)
        self._substep_countdown_timer.timeout.connect(self._on_substep_tick)
        self._countdown_sec = 0

        self._setup_ui()

        # Connect preview feed
        self._bridge.ensure_preview_listener()
        self._bridge.previewFrameReady.connect(self._handle_preview_frame)

        # Enter Step 1
        self._enter_step_1_pinch()

    def _setup_ui(self) -> None:
        self.setStyleSheet("""
            QDialog {
                background-color: #0F172A;
                color: #F8FAFC;
            }
            QLabel {
                color: #F8FAFC;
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
                background-color: #1E293B;
                color: #64748B;
                border-color: #334155;
            }
            QRadioButton {
                color: #F1F5F9;
                font-size: 13px;
                font-weight: 500;
                spacing: 8px;
            }
            QProgressBar {
                border: 1px solid #334155;
                border-radius: 6px;
                text-align: center;
                background-color: #1E293B;
                color: #F8FAFC;
                height: 16px;
            }
            QProgressBar::chunk {
                background-color: #10B981;
                border-radius: 5px;
            }
            QTextEdit {
                background-color: #1E293B;
                color: #F8FAFC;
                border: 1px solid #334155;
                border-radius: 8px;
                font-family: 'Segoe UI', sans-serif;
                font-size: 13px;
                line-height: 1.5;
                padding: 12px;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        # Step indicator header
        self._header_label = QLabel("Step 1 of 3: Hand Pinch Calibration & Coaching")
        h_font = QFont("Segoe UI", 14)
        h_font.setBold(True)
        self._header_label.setFont(h_font)
        layout.addWidget(self._header_label)

        self._instruction_label = QLabel(
            "Raise your hand in front of your camera. Hold an open hand for 2 seconds."
        )
        self._instruction_label.setStyleSheet("color: #38BDF8; font-size: 13px; font-weight: bold;")
        layout.addWidget(self._instruction_label)

        # Main Center Stack (Preview on steps 1 & 2; Practice Sandbox on step 3)
        self._stack = QStackedWidget()

        # Page 0: Camera Preview Widget
        self._preview_widget = LiveCameraPreviewWidget()
        self._stack.addWidget(self._preview_widget)

        # Page 1: Practice Sandbox
        self._sandbox_widget = self._create_sandbox_widget()
        self._stack.addWidget(self._sandbox_widget)

        layout.addWidget(self._stack, stretch=1)

        # Progress / Status strip
        self._step_progress = QProgressBar()
        self._step_progress.setRange(0, 100)
        self._step_progress.setValue(0)
        layout.addWidget(self._step_progress)

        self._feedback_label = QLabel("Waiting for gesture...")
        self._feedback_label.setStyleSheet("color: #94A3B8; font-size: 11px;")
        layout.addWidget(self._feedback_label)

        # Bottom Navigation Buttons
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)

        self._cancel_btn = QPushButton("Cancel")
        self._cancel_btn.clicked.connect(self.reject)
        btn_layout.addWidget(self._cancel_btn)

        self._skip_btn = QPushButton("Skip Step")
        self._skip_btn.clicked.connect(self._on_skip_step)
        btn_layout.addWidget(self._skip_btn)

        btn_layout.addStretch()

        self._next_btn = QPushButton("Next Step")
        self._next_btn.setObjectName("primaryBtn")
        self._next_btn.setEnabled(False)
        self._next_btn.clicked.connect(self._on_next_clicked)
        btn_layout.addWidget(self._next_btn)

        layout.addLayout(btn_layout)

    def _create_sandbox_widget(self) -> QWidget:
        widget = QWidget()
        vbox = QVBoxLayout(widget)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(10)

        mode_bar = QHBoxLayout()
        mode_label = QLabel("Test Gesture Mode:")
        mode_label.setStyleSheet("font-weight: bold; font-size: 12px;")
        mode_bar.addWidget(mode_label)

        self._radio_pinch = QRadioButton("Hand Pinch Mode")
        self._radio_blink = QRadioButton("Blink Mode")
        self._radio_pinch.setChecked(True)

        self._sandbox_group = QButtonGroup(self)
        self._sandbox_group.addButton(self._radio_pinch)
        self._sandbox_group.addButton(self._radio_blink)
        self._radio_pinch.toggled.connect(self._on_sandbox_mode_toggle)

        mode_bar.addWidget(self._radio_pinch)
        mode_bar.addWidget(self._radio_blink)
        mode_bar.addStretch()
        vbox.addLayout(mode_bar)

        self._sandbox_text = QTextEdit()
        self._sandbox_text.setPlainText(SAMPLE_SANDBOX_TEXT)
        self._sandbox_text.setReadOnly(True)
        vbox.addWidget(self._sandbox_text, stretch=1)

        return widget

    def _handle_preview_frame(
        self,
        rgb_frame: Any,
        preview_data: Any,
        metrics: FrameQualityMetrics,
    ) -> None:
        """Forward live frame to preview widget and inspect gesture feedback."""
        self._bridge.mark_preview_consumed()
        self._frames_received += 1
        self._preview_widget.update_frame(rgb_frame, preview_data, metrics)

        # Inspect live gestures for user feedback
        if isinstance(preview_data, PinchFrameResult):
            self._handle_pinch_frame(preview_data)
        elif isinstance(preview_data, BlinkFrameResult):
            self._handle_blink_frame(preview_data)

    def _enter_step_1_pinch(self) -> None:
        """Configure Step 1: Hand Pinch Calibration."""
        self._current_step = 1
        self._header_label.setText("Step 1 of 3: Hand Pinch Calibration & Coaching")
        self._instruction_label.setText("Hold an OPEN hand in camera view (2 seconds).")
        self._stack.setCurrentIndex(0)
        self._preview_widget.set_overlay_mode("pinch")
        self._next_btn.setEnabled(False)
        self._next_btn.setText("Next: Blink Mode")
        self._step_progress.setValue(0)
        self._feedback_label.setText("Connecting webcam preview...")

        # Ensure preview feed and set controller mode to PINCH
        self._bridge.ensure_preview_listener()
        self._controller.set_mode(AppMode.PINCH)

        self._pinch_substep = 0  # Open hand
        self._countdown_sec = 2
        self._ticks_without_frames = 0
        self._substep_countdown_timer.start()
        self._sample_timer.start()

    def _enter_step_2_blink(self) -> None:
        """Configure Step 2: Blink Calibration."""
        self._current_step = 2
        self._header_label.setText("Step 2 of 3: Blink Calibration & Coaching")
        self._instruction_label.setText("Blink naturally 2 times while looking at the screen.")
        self._stack.setCurrentIndex(0)
        self._preview_widget.set_overlay_mode("blink")
        self._next_btn.setEnabled(False)
        self._next_btn.setText("Next: Practice Sandbox")
        self._step_progress.setValue(0)
        self._feedback_label.setText("Waiting for blink gesture...")

        # Ensure preview feed and set controller mode to BLINK
        self._bridge.ensure_preview_listener()
        self._controller.set_mode(AppMode.BLINK)

        self._blink_natural_count = 0
        self._blink_slow_count = 0
        self._sample_timer.start()

    def _enter_step_3_sandbox(self) -> None:
        """Configure Step 3: Interactive Practice Sandbox."""
        self._current_step = 3
        self._header_label.setText("Step 3 of 3: Practice Scrolling")
        self._instruction_label.setText(
            "Scroll the sample document below using Hand Pinch or Blink mode to verify comfort!"
        )
        self._stack.setCurrentIndex(1)
        self._sample_timer.stop()
        self._substep_countdown_timer.stop()

        self._next_btn.setEnabled(True)
        self._next_btn.setText("Finish && Save")
        self._step_progress.setValue(100)
        self._feedback_label.setText("Practice as long as you like. Click Finish when satisfied.")

        # Default to selected radio mode
        self._controller.set_mode(
            AppMode.PINCH if self._radio_pinch.isChecked() else AppMode.BLINK
        )

    def _on_sandbox_mode_toggle(self, checked: bool) -> None:
        if checked:
            self._controller.set_mode(AppMode.PINCH)
        else:
            self._controller.set_mode(AppMode.BLINK)

    def _on_substep_tick(self) -> None:
        """Tick 1-second countdown for open-hand and pinched-hand phases."""
        if self._current_step != 1:
            return

        # Check if frames are arriving from camera
        if self._frames_received == 0:
            self._ticks_without_frames += 1
            if self._ticks_without_frames >= 3:
                self._feedback_label.setText("Camera connecting or unavailable... Check camera access.")
            else:
                self._feedback_label.setText("Connecting webcam preview...")
            return

        res = self._preview_widget._pinch_result
        if res is None or not res.hand_detected:
            self._feedback_label.setText("Move your hand into the camera frame.")
            return

        if self._pinch_substep == 0:
            if res.is_grabbed or res.pinch_ratio < 0.28:
                self._feedback_label.setText("Hold an open hand flat facing the camera.")
                return

            self._countdown_sec -= 1
            self._step_progress.setValue(25 if self._countdown_sec == 1 else 50)
            self._instruction_label.setText(
                f"Hold an OPEN hand in camera view ({max(0, self._countdown_sec)}s)..."
            )
            self._feedback_label.setText("Open hand detected. Hold steady...")
            if self._countdown_sec <= 0:
                self._pinch_substep = 1  # Transition to pinch
                self._countdown_sec = 2
                self._step_progress.setValue(50)
                self._instruction_label.setText(
                    "Now PINCH your thumb & index finger together (2s)!"
                )
                self._feedback_label.setText("Pinch thumb and index finger together.")

        elif self._pinch_substep == 1:
            if not res.is_grabbed and res.pinch_ratio > 0.35:
                self._feedback_label.setText("Pinch your thumb & index finger closer together.")
                return

            self._countdown_sec -= 1
            self._step_progress.setValue(75 if self._countdown_sec == 1 else 100)
            self._instruction_label.setText(
                f"Hold PINCH together ({max(0, self._countdown_sec)}s)..."
            )
            self._feedback_label.setText("Pinch detected! Hold steady...")
            if self._countdown_sec <= 0:
                self._pinch_substep = 2
                self._substep_countdown_timer.stop()
                self._sample_timer.stop()
                self._step_progress.setValue(100)
                self._instruction_label.setText("Hand pinch calibrated successfully!")
                self._feedback_label.setText("Excellent pinch contrast detected.")
                self._next_btn.setEnabled(True)

    def _collect_step_sample(self) -> None:
        """Collect ratio/score samples at 10 Hz during active calibration steps."""
        if self._current_step == 1:
            res = self._preview_widget._pinch_result
            if res and res.landmarks_2d:
                if self._pinch_substep == 0:
                    self._open_hand_ratios.append(res.pinch_ratio)
                elif self._pinch_substep == 1:
                    self._pinched_ratios.append(res.pinch_ratio)
        elif self._current_step == 2:
            bres = self._preview_widget._blink_result
            if bres and not bres.suppressed:
                if bres.eye_closed:
                    self._closed_eye_scores.append(bres.bilateral_score)
                else:
                    self._open_eye_scores.append(bres.bilateral_score)

    def _handle_pinch_frame(self, res: PinchFrameResult) -> None:
        if self._current_step == 1:
            if self._pinch_substep == 2:
                return
            if not res.landmarks_2d:
                self._feedback_label.setText("Move your hand into the camera frame.")
            elif res.is_grabbed:
                if self._pinch_substep == 0:
                    self._feedback_label.setText("Hold an open hand flat facing the camera.")
                else:
                    self._feedback_label.setText("Good pinch detected! Hold steady...")
            else:
                if self._pinch_substep == 0:
                    self._feedback_label.setText("Open hand detected. Hold steady...")
                else:
                    self._feedback_label.setText("Pinch your thumb & index finger together.")

    def _handle_blink_frame(self, res: BlinkFrameResult) -> None:
        if self._current_step == 2:
            if not res.face_detected:
                self._feedback_label.setText("Position your face in front of the camera.")
                return

            if res.suppressed:
                self._feedback_label.setText("Head tilted down — blinks suppressed.")
                return

            if "Down" in res.classification_label and res.last_blink_duration_ms > 0:
                self._slow_blink_durations.append(res.last_blink_duration_ms)
                self._blink_slow_count += 1
                self._feedback_label.setText(
                    f"Captured deliberate slow blink ({self._blink_slow_count})!"
                )
            elif "Up" in res.classification_label:
                self._feedback_label.setText("Captured double-blink (Scroll Up)!")
            elif "Natural" in res.classification_label and res.last_blink_duration_ms > 0:
                self._natural_blink_durations.append(res.last_blink_duration_ms)
                self._blink_natural_count += 1
                self._feedback_label.setText(
                    f"Captured natural blink ({self._blink_natural_count})!"
                )

            # Update progress
            total_blinks = self._blink_natural_count + self._blink_slow_count
            progress = min(100, int((total_blinks / 2.0) * 100))
            self._step_progress.setValue(progress)

            if total_blinks >= 2:
                self._next_btn.setEnabled(True)
                self._instruction_label.setText("Blink gesture thresholds calibrated successfully!")
                self._feedback_label.setText("Blinks captured! Click Next to test scrolling.")

    def _on_skip_step(self) -> None:
        """Skip current step with default thresholds."""
        if self._current_step == 1:
            self._enter_step_2_blink()
        elif self._current_step == 2:
            self._enter_step_3_sandbox()
        else:
            self.accept()

    def _on_next_clicked(self) -> None:
        if self._current_step == 1:
            self._enter_step_2_blink()
        elif self._current_step == 2:
            self._enter_step_3_sandbox()
        elif self._current_step == 3:
            self._save_and_finish()

    def _save_and_finish(self) -> None:
        """Compute final personalized thresholds, persist to config, and teardown preview."""
        # 1. Pinch calibration
        pinch_thresh = CalibrationMath.compute_pinch_thresholds(
            self._open_hand_ratios,
            self._pinched_ratios,
        )
        self._config_store.config.pinch.engage_ratio = pinch_thresh.engage_ratio
        self._config_store.config.pinch.release_ratio = pinch_thresh.release_ratio

        # 2. Blink calibration
        blink_thresh = CalibrationMath.compute_blink_thresholds(
            self._open_eye_scores,
            self._closed_eye_scores,
            self._natural_blink_durations,
            self._slow_blink_durations,
        )
        self._config_store.config.blink.close_threshold = blink_thresh.close_threshold
        self._config_store.config.blink.open_threshold = blink_thresh.open_threshold
        self._config_store.config.blink.quick_blink_max_ms = blink_thresh.quick_blink_max_ms
        self._config_store.config.blink.slow_blink_min_ms = blink_thresh.slow_blink_min_ms

        # 3. Mark calibrated
        self._config_store.config.calibrated = True
        self._config_store.save()

        logger.info(
            "Calibration finished & saved: pinch(%.2f, %.2f), blink(%.2f, %.2f, %dms, %dms)",
            pinch_thresh.engage_ratio,
            pinch_thresh.release_ratio,
            blink_thresh.close_threshold,
            blink_thresh.open_threshold,
            blink_thresh.quick_blink_max_ms,
            blink_thresh.slow_blink_min_ms,
        )

        self.accept()

    def _cleanup_preview(self) -> None:
        """Immediately release camera and teardown preview tap (REG-03 / privacy)."""
        if self._preview_cleaned_up:
            return
        self._preview_cleaned_up = True
        self._sample_timer.stop()
        self._substep_countdown_timer.stop()
        try:
            self._bridge.previewFrameReady.disconnect(self._handle_preview_frame)
        except Exception:
            pass
        self._controller.set_preview_listener(None)
        # Release webcam LED immediately into PAUSED
        self._controller.set_mode(AppMode.PAUSED)

    def closeEvent(self, event: Any) -> None:
        self._cleanup_preview()
        super().closeEvent(event)

    def reject(self) -> None:
        self._cleanup_preview()
        super().reject()

    def accept(self) -> None:
        self._cleanup_preview()
        super().accept()
