"""Unit and widget tests for CalibrationMath, camera preview, and SetupWizardDialog."""

from __future__ import annotations

from unittest.mock import MagicMock

import numpy as np

from glidescroll.core.calibration import CalibrationMath
from glidescroll.core.config import ConfigStore
from glidescroll.core.models import AppMode, FrameQualityMetrics
from glidescroll.ui.bridge import ControllerQtBridge
from glidescroll.ui.camera_preview import LiveCameraPreviewWidget
from glidescroll.ui.setup_wizard import SetupWizardDialog
from glidescroll.vision.blink_detector import BlinkFrameResult
from glidescroll.vision.pinch_detector import PinchFrameResult


def test_calibration_math_pinch_typical() -> None:
    open_samples = [0.48, 0.50, 0.52, 0.55, 0.49]
    pinch_samples = [0.18, 0.20, 0.21, 0.19, 0.22]

    thresh = CalibrationMath.compute_pinch_thresholds(open_samples, pinch_samples)
    assert 0.18 <= thresh.engage_ratio <= 0.35
    assert 0.26 <= thresh.release_ratio <= 0.48
    assert thresh.release_ratio >= thresh.engage_ratio + 0.06


def test_calibration_math_pinch_noisy_fallback() -> None:
    # Insufficient gap between open and pinched
    open_samples = [0.25, 0.26]
    pinch_samples = [0.24, 0.25]
    thresh = CalibrationMath.compute_pinch_thresholds(open_samples, pinch_samples)
    assert thresh.engage_ratio == 0.28
    assert thresh.release_ratio == 0.40


def test_calibration_math_blink_typical_and_glasses() -> None:
    # Standard eye baseline
    open_samples = [0.08, 0.10, 0.12, 0.11]
    closed_samples = [0.75, 0.80, 0.85, 0.90]
    nat_blinks = [120, 140, 160]
    slow_blinks = [350, 400, 450]

    thresh = CalibrationMath.compute_blink_thresholds(
        open_samples, closed_samples, nat_blinks, slow_blinks
    )
    assert 0.45 <= thresh.close_threshold <= 0.75
    assert 0.20 <= thresh.open_threshold <= 0.45
    assert thresh.close_threshold >= thresh.open_threshold + 0.12
    assert thresh.slow_blink_min_ms >= thresh.quick_blink_max_ms + 40

    # Glasses wearer with higher baseline closure
    glasses_open = [0.28, 0.30, 0.32]
    glasses_closed = [0.85, 0.90, 0.92]
    glasses_thresh = CalibrationMath.compute_blink_thresholds(glasses_open, glasses_closed)
    assert glasses_thresh.close_threshold > thresh.close_threshold


def test_live_camera_preview_rendering(qtbot: object) -> None:
    widget = LiveCameraPreviewWidget()
    widget.show()

    # Initial state without frames should repaint cleanly with "Connecting..." badge
    assert widget._current_image is None
    widget.repaint()

    # Synthetic RGB frame
    frame = np.zeros((240, 320, 3), dtype=np.uint8)
    metrics = FrameQualityMetrics(quality_hint="low_light_boost")

    # Pinch overlay
    pinch_res = PinchFrameResult(
        is_grabbed=True,
        pinch_ratio=0.22,
        anchor_y=0.45,
        current_y=0.55,
        landmarks_2d=[(0.5, 0.5)] * 21,
    )
    widget.set_overlay_mode("pinch")
    widget.update_frame(frame, pinch_res, metrics)
    widget.repaint()

    # Blink overlay
    blink_res = BlinkFrameResult(
        command="down",
        suppressed=False,
        eye_closed=True,
        bilateral_score=0.82,
        classification_label="Slow Blink -> Down",
    )
    widget.set_overlay_mode("blink")
    widget.update_frame(frame, blink_res, metrics)
    widget.repaint()

    widget.close()


def test_setup_wizard_dialog_step_progression(qtbot: object, tmp_path: object) -> None:
    config_store = ConfigStore(config_path=tmp_path / "config.json")  # type: ignore[operator]
    mock_controller = MagicMock()
    mock_controller.mode = AppMode.PAUSED
    mock_controller.config_store = config_store
    mock_controller.config = config_store.config

    bridge = ControllerQtBridge(mock_controller)

    wizard = SetupWizardDialog(
        controller=mock_controller,
        bridge=bridge,
        config_store=config_store,
    )

    # Initial state is Step 1 (Pinch)
    assert wizard._current_step == 1
    mock_controller.set_mode.assert_called_with(AppMode.PINCH)

    # Skip to Step 2 (Blink)
    wizard._on_skip_step()
    assert wizard._current_step == 2
    mock_controller.set_mode.assert_called_with(AppMode.BLINK)

    # Skip to Step 3 (Practice Sandbox)
    wizard._on_skip_step()
    assert wizard._current_step == 3
    assert wizard._stack.currentIndex() == 1

    # Toggle radio in sandbox
    wizard._radio_blink.setChecked(True)
    mock_controller.set_mode.assert_called_with(AppMode.BLINK)
    wizard._radio_pinch.setChecked(True)
    mock_controller.set_mode.assert_called_with(AppMode.PINCH)

    # Finish & Save
    wizard._open_hand_ratios = [0.50, 0.52]
    wizard._pinched_ratios = [0.20, 0.22]
    wizard._open_eye_scores = [0.10, 0.12]
    wizard._closed_eye_scores = [0.80, 0.85]

    wizard._save_and_finish()
    assert config_store.config.calibrated is True
    # Confirm camera is released to PAUSED upon exit
    mock_controller.set_mode.assert_called_with(AppMode.PAUSED)

    bridge.cleanup()


def test_setup_wizard_no_fake_complete_without_frames(tmp_path: object) -> None:
    """Verify that wizard does NOT fake-complete Step 1 when zero camera frames arrive."""
    config_store = ConfigStore(config_path=tmp_path / "config.json")  # type: ignore[operator]
    mock_controller = MagicMock()
    mock_controller.mode = AppMode.PAUSED
    mock_controller.config_store = config_store
    mock_controller.config = config_store.config

    bridge = ControllerQtBridge(mock_controller)
    wizard = SetupWizardDialog(controller=mock_controller, bridge=bridge, config_store=config_store)

    assert wizard._frames_received == 0
    assert wizard._next_btn.isEnabled() is False
    assert wizard._step_progress.value() == 0

    # Tick 5 times with zero frames
    for _ in range(5):
        wizard._on_substep_tick()

    # Must stay at 0% and disabled, showing connection notice
    assert wizard._frames_received == 0
    assert wizard._step_progress.value() == 0
    assert wizard._next_btn.isEnabled() is False
    assert "connecting or unavailable" in wizard._feedback_label.text().lower()

    bridge.cleanup()


def test_setup_wizard_step_1_and_step_2_frame_progression(tmp_path: object) -> None:
    """Verify Step 1 and Step 2 strictly advance upon receiving actual valid gesture frames."""
    config_store = ConfigStore(config_path=tmp_path / "config.json")  # type: ignore[operator]
    mock_controller = MagicMock()
    mock_controller.mode = AppMode.PAUSED
    mock_controller.config_store = config_store
    mock_controller.config = config_store.config

    bridge = ControllerQtBridge(mock_controller)
    wizard = SetupWizardDialog(controller=mock_controller, bridge=bridge, config_store=config_store)

    dummy_frame = np.zeros((240, 320, 3), dtype=np.uint8)
    metrics = FrameQualityMetrics()

    # Step 1: Open hand phase
    open_hand = PinchFrameResult(
        is_grabbed=False,
        pinch_ratio=0.50,
        hand_detected=True,
        landmarks_2d=[(0.5, 0.5)] * 21,
    )
    wizard._handle_preview_frame(dummy_frame, open_hand, metrics)
    assert wizard._frames_received == 1

    wizard._on_substep_tick()  # countdown 2 -> 1
    assert wizard._step_progress.value() == 25
    wizard._on_substep_tick()  # countdown 1 -> 0 -> transitions to substep 1 (pinch)
    assert wizard._pinch_substep == 1
    assert wizard._step_progress.value() == 50

    # Step 1: Pinch hand phase
    pinched_hand = PinchFrameResult(
        is_grabbed=True,
        pinch_ratio=0.20,
        hand_detected=True,
        landmarks_2d=[(0.5, 0.5)] * 21,
    )
    wizard._handle_preview_frame(dummy_frame, pinched_hand, metrics)
    wizard._on_substep_tick()  # countdown 2 -> 1
    assert wizard._step_progress.value() == 75
    wizard._on_substep_tick()  # countdown 1 -> 0 -> completes Step 1!
    assert wizard._pinch_substep == 2
    assert wizard._step_progress.value() == 100
    assert wizard._next_btn.isEnabled() is True

    # Advance to Step 2
    wizard._on_next_clicked()
    assert wizard._current_step == 2
    assert wizard._step_progress.value() == 0
    assert wizard._next_btn.isEnabled() is False
    assert "waiting for blink" in wizard._feedback_label.text().lower()

    # Deliver natural blinks
    blink_natural = BlinkFrameResult(
        face_detected=True,
        suppressed=False,
        last_blink_duration_ms=150,
        classification_label="Natural Blink",
    )
    wizard._handle_preview_frame(dummy_frame, blink_natural, metrics)
    assert wizard._blink_natural_count == 1
    assert wizard._step_progress.value() == 50
    assert wizard._next_btn.isEnabled() is False

    # Deliver slow blink
    blink_slow = BlinkFrameResult(
        face_detected=True,
        suppressed=False,
        last_blink_duration_ms=450,
        classification_label="Slow Blink -> Down",
    )
    wizard._handle_preview_frame(dummy_frame, blink_slow, metrics)
    assert wizard._blink_slow_count == 1
    assert wizard._step_progress.value() == 100
    assert wizard._next_btn.isEnabled() is True
    assert wizard._next_btn.text() == "Next: Practice Sandbox"

    bridge.cleanup()
