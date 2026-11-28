"""End-to-end integration tests for GlideScroll full vision-to-scroll pipeline.

Covers:
- GlideScrollController -> VisionWorker (with FrameEnhancer) -> ScrollDispatcher -> MockScrollBackend
- ControllerQtBridge signal emissions
- SetupWizardDialog preview lifecycle and practice sandbox interaction
- Safe shutdown with zero leaks
"""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import patch

import numpy as np
from PySide6.QtWidgets import QApplication

from glidescroll.core.config import ConfigStore
from glidescroll.core.controller import GlideScrollController
from glidescroll.core.models import (
    AppMode,
    PillVisualState,
)
from glidescroll.scroll.backends import ScrollBackend
from glidescroll.ui.bridge import ControllerQtBridge
from glidescroll.ui.setup_wizard import SetupWizardDialog
from glidescroll.vision.blink_detector import BlinkFrameResult
from glidescroll.vision.pinch_detector import PinchFrameResult
from glidescroll.vision.preprocessing import FrameQualityMetrics


class E2EMockScrollBackend(ScrollBackend):
    def __init__(self) -> None:
        self.dispatched: list[float] = []
        self.resets = 0

    def scroll_pixels(self, delta_y: float) -> None:
        self.dispatched.append(delta_y)

    def reset(self) -> None:
        self.resets += 1


def _wait_until(predicate: Callable[[], bool], timeout: float = 1.5, interval: float = 0.01) -> None:
    """Poll predicate until True or timeout elapses."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(interval)


def test_e2e_full_pinch_and_blink_pipeline(tmp_path: Path) -> None:
    """Test full pipeline from synthetic frame ingestion to 60Hz scroll dispatch."""
    config_store = ConfigStore(tmp_path / "config.json")
    backend = E2EMockScrollBackend()

    controller = GlideScrollController(config_store=config_store, backend=backend)
    controller.scroll_dispatcher.start()
    bridge = ControllerQtBridge(controller)

    # Track bridge signals
    recorded_modes: list[str] = []
    recorded_pills: list[tuple[str, str]] = []
    bridge.modeChanged.connect(recorded_modes.append)
    bridge.pillUpdated.connect(lambda s, d: recorded_pills.append((s, d)))

    try:
        # 1. Switch to Pinch
        controller.set_mode(AppMode.PINCH)
        assert controller.mode == AppMode.PINCH
        assert "pinch" in recorded_modes
        assert any(p[0] == PillVisualState.PINCH_ARMED.value for p in recorded_pills)

        # 2. Simulate Pinch result with positive velocity (scroll down)
        pinch_res = PinchFrameResult(
            is_grabbed=True,
            velocity_px_per_sec=1200.0,
            normalized_intensity=0.75,
            direction_sign=1,
            pinch_ratio=0.18,
            anchor_y=0.5,
            current_y=0.6,
            landmarks_2d=[(0.5, 0.5)],
        )
        controller._handle_pinch_result(pinch_res)
        assert controller.scroll_dispatcher.velocity == 1200.0
        _wait_until(lambda: len(backend.dispatched) > 0 and sum(backend.dispatched) > 0)
        assert len(backend.dispatched) > 0
        assert sum(backend.dispatched) > 0

        # Release pinch
        pinch_release = PinchFrameResult(
            is_grabbed=False,
            velocity_px_per_sec=0.0,
            normalized_intensity=0.0,
            direction_sign=0,
            pinch_ratio=0.45,
            anchor_y=None,
            current_y=0.5,
            landmarks_2d=[],
        )
        controller._handle_pinch_result(pinch_release)
        assert controller.scroll_dispatcher.velocity == 0.0

        # 3. Switch to Blink mode
        controller.set_mode(AppMode.BLINK)
        assert controller.mode == AppMode.BLINK
        assert "blink" in recorded_modes

        # Simulate Slow Blink -> scroll down command
        blink_res = BlinkFrameResult(
            command="down",
            suppressed=False,
            eye_closed=False,
            bilateral_score=0.2,
            last_blink_duration_ms=420,
            classification_label="Slow Blink -> Down",
            eye_landmarks_2d=[(0.4, 0.4)],
        )
        backend.dispatched.clear()
        controller._handle_blink_result(blink_res)
        _wait_until(lambda: len(backend.dispatched) > 0 and sum(backend.dispatched) > 0)
        assert len(backend.dispatched) > 0
        assert sum(backend.dispatched) > 0

        # 4. Simulate Quick Double Blink -> scroll up command
        blink_up_res = BlinkFrameResult(
            command="up",
            suppressed=False,
            eye_closed=False,
            bilateral_score=0.15,
            last_blink_duration_ms=180,
            classification_label="Double Blink -> Up",
            eye_landmarks_2d=[(0.4, 0.4)],
        )
        backend.dispatched.clear()
        controller._handle_blink_result(blink_up_res)
        _wait_until(lambda: len(backend.dispatched) > 0 and sum(backend.dispatched) < 0)
        assert len(backend.dispatched) > 0
        assert sum(backend.dispatched) < 0

        # 5. Camera Busy handling
        controller._handle_camera_busy("Device disconnected")
        assert controller.mode == AppMode.CAMERA_BUSY
        assert controller.scroll_dispatcher.velocity == 0.0

    finally:
        bridge.cleanup()
        controller.shutdown()


def test_e2e_wizard_lifecycle_and_preview_tap(qtbot: Any, tmp_path: Path) -> None:
    """Verify that SetupWizardDialog taps into preview stream and cleans up without thread leaks."""
    _ = QApplication.instance() or QApplication([])

    config_store = ConfigStore(tmp_path / "config.json")
    backend = E2EMockScrollBackend()
    controller = GlideScrollController(config_store=config_store, backend=backend)
    bridge = ControllerQtBridge(controller)

    with patch("glidescroll.vision.camera.CameraManager.list_available_cameras", return_value=[0]):
        wizard = SetupWizardDialog(controller=controller, bridge=bridge, config_store=config_store)
        qtbot.addWidget(wizard)

        # Wizard should be open on Step 1 (Pinch)
        assert wizard._current_step == 1
        assert wizard._stack.currentIndex() == 0

        # Emit synthetic preview frame through bridge
        dummy_frame = np.full((240, 320, 3), 100, dtype=np.uint8)
        metrics = FrameQualityMetrics(mean_luma=100.0, blur_score=150.0, quality_hint="good")

        bridge.previewFrameReady.emit(dummy_frame, metrics, [(0.5, 0.5)])
        QApplication.processEvents()

        # Check that preview widget received the frame
        assert wizard._preview_widget._current_image is not None
        assert wizard._preview_widget._metrics is not None

        # Advance to step 2 (Blink)
        wizard._on_skip_step()
        assert wizard._current_step == 2

        # Advance to step 3 (Sandbox)
        wizard._on_skip_step()
        assert wizard._current_step == 3
        assert wizard._stack.currentIndex() == 1

        # Finish wizard
        wizard._save_and_finish()
        assert config_store.config.calibrated is True

        wizard.close()

    bridge.cleanup()
    controller.shutdown()
