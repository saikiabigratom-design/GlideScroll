"""Integration tests for GlideScrollController orchestrator and component wiring."""

from pathlib import Path
from typing import Any

from glidescroll.core.config import ConfigStore
from glidescroll.core.controller import GlideScrollController
from glidescroll.core.models import (
    AppMode,
    PillVisualState,
)
from glidescroll.scroll.backends import ScrollBackend
from glidescroll.vision.blink_detector import BlinkFrameResult
from glidescroll.vision.pinch_detector import PinchFrameResult


class MockIntegrationBackend(ScrollBackend):
    def __init__(self) -> None:
        self.dispatched: list[float] = []
        self.resets = 0

    def scroll_pixels(self, delta_y: float) -> None:
        self.dispatched.append(delta_y)

    def reset(self) -> None:
        self.resets += 1


def test_controller_mode_transitions_and_pause(tmp_path: Path) -> None:
    """Verify mode switches, pause toggles, and listener notifications."""
    test_config = tmp_path / "config.json"
    store = ConfigStore(test_config)
    backend = MockIntegrationBackend()

    controller = GlideScrollController(config_store=store, backend=backend)

    states_recorded: list[AppMode] = []
    pill_states_recorded: list[PillVisualState] = []

    controller.register_state_listener(lambda m: states_recorded.append(m))
    controller.register_pill_listener(lambda s, d: pill_states_recorded.append(s))

    # Initial mode
    current_mode: AppMode = controller.mode
    assert current_mode == AppMode.PAUSED

    # Switch to PINCH
    controller.set_mode(AppMode.PINCH)
    current_mode = controller.mode
    assert current_mode == AppMode.PINCH
    assert states_recorded[-1] == AppMode.PINCH
    assert pill_states_recorded[-1] == PillVisualState.PINCH_ARMED

    # Switch to BLINK
    controller.set_mode(AppMode.BLINK)
    current_mode = controller.mode
    assert current_mode == AppMode.BLINK
    assert states_recorded[-1] == AppMode.BLINK
    assert pill_states_recorded[-1] == PillVisualState.BLINK_ARMED

    # Toggle Pause -> should pause
    controller.toggle_pause()
    current_mode = controller.mode
    assert current_mode == AppMode.PAUSED
    assert states_recorded[-1] == AppMode.PAUSED
    assert pill_states_recorded[-1] == PillVisualState.PAUSED

    # Toggle Pause again -> should resume to BLINK
    controller.toggle_pause()
    current_mode = controller.mode
    assert current_mode == AppMode.BLINK
    assert states_recorded[-1] == AppMode.BLINK

    controller.shutdown()


def test_controller_pinch_result_wiring(tmp_path: Path) -> None:
    """Verify PinchFrameResult dispatches velocity and updates status pill."""
    test_config = tmp_path / "config.json"
    store = ConfigStore(test_config)
    backend = MockIntegrationBackend()
    controller = GlideScrollController(config_store=store, backend=backend)

    controller.set_mode(AppMode.PINCH)

    pill_updates: list[tuple[PillVisualState, dict[str, Any]]] = []
    controller.register_pill_listener(lambda s, d: pill_updates.append((s, d)))

    # Simulate grabbed pinch result with velocity
    pinch_res = PinchFrameResult(
        is_grabbed=True,
        velocity_px_per_sec=800.0,
        normalized_intensity=0.6,
        direction_sign=1,
        pinch_ratio=0.20,
        hand_detected=True,
    )
    controller._handle_pinch_result(pinch_res)

    assert controller.scroll_dispatcher.velocity == 800.0
    assert len(pill_updates) >= 1
    state, data = pill_updates[-1]
    assert state == PillVisualState.PINCH_SCROLLING
    assert data["velocity"] == 800.0
    assert data["is_grabbed"] is True

    controller.shutdown()


def test_controller_blink_result_wiring(tmp_path: Path) -> None:
    """Verify BlinkFrameResult enqueues discrete steps and updates status pill."""
    test_config = tmp_path / "config.json"
    store = ConfigStore(test_config)
    backend = MockIntegrationBackend()
    controller = GlideScrollController(config_store=store, backend=backend)

    controller.set_mode(AppMode.BLINK)

    pill_updates: list[tuple[PillVisualState, dict[str, Any]]] = []
    controller.register_pill_listener(lambda s, d: pill_updates.append((s, d)))

    # Simulate slow blink scroll down result
    blink_res = BlinkFrameResult(
        command="down",
        suppressed=False,
        eye_closed=False,
        bilateral_score=0.1,
        classification_label="Slow Blink -> Scroll Down!",
        face_detected=True,
    )
    controller._handle_blink_result(blink_res)

    assert controller.scroll_dispatcher.has_active_work is True
    assert len(pill_updates) >= 1
    state, data = pill_updates[-1]
    assert state == PillVisualState.BLINK_TRIGGERED
    assert data["command"] == "down"

    # Simulate head down suppression
    supp_res = BlinkFrameResult(
        command=None,
        suppressed=True,
        eye_closed=True,
        classification_label="Head Tilted Down — Suppressed",
        face_detected=True,
    )
    controller._handle_blink_result(supp_res)

    state_supp, _ = pill_updates[-1]
    assert state_supp == PillVisualState.BLINK_SUPPRESSED

    controller.shutdown()


def test_controller_camera_busy_handling(tmp_path: Path) -> None:
    """Verify camera busy event freezes scrolling and notifies listeners."""
    test_config = tmp_path / "config.json"
    store = ConfigStore(test_config)
    backend = MockIntegrationBackend()
    controller = GlideScrollController(config_store=store, backend=backend)

    notifications: list[str] = []
    controller.register_notification_listener(lambda msg: notifications.append(msg))

    controller.set_mode(AppMode.PINCH)
    controller.scroll_dispatcher.set_velocity(600.0)

    # Trigger camera busy
    controller._handle_camera_busy("Simulated device lock by Zoom")

    assert controller.mode == AppMode.CAMERA_BUSY
    assert controller.scroll_dispatcher.velocity == 0.0
    assert len(notifications) == 1
    assert "Simulated device lock by Zoom" in notifications[0]

    controller.shutdown()
