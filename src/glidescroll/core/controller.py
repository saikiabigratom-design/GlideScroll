"""Core GlideScroll Orchestrator coordinating vision worker, scroll dispatcher, and FSM."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any

from glidescroll.core.config import ConfigStore
from glidescroll.core.models import (
    AppConfig,
    AppMode,
    FrameQualityMetrics,
    PillVisualState,
)
from glidescroll.platform.timer import disable_high_resolution_timer, enable_high_resolution_timer
from glidescroll.scroll.backends import ScrollBackend, create_scroll_backend
from glidescroll.scroll.dispatcher import ScrollDispatcher
from glidescroll.vision.blink_detector import BlinkDetector, BlinkFrameResult
from glidescroll.vision.camera import CameraManager
from glidescroll.vision.pinch_detector import HandPinchDetector, PinchFrameResult
from glidescroll.vision.preprocessing import FrameEnhancer
from glidescroll.vision.worker import PreviewCallback, VisionWorker

logger = logging.getLogger(__name__)

StateChangeCallback = Callable[[AppMode], None]
PillUpdateCallback = Callable[[PillVisualState, dict[str, Any]], None]
NotificationCallback = Callable[[str], None]
MetricsCallback = Callable[[FrameQualityMetrics], None]


class GlideScrollController:
    """Central engine orchestrator decoupled from PySide6 for CLI and GUI use."""

    def __init__(
        self,
        config_store: ConfigStore | None = None,
        backend: ScrollBackend | None = None,
    ) -> None:
        self._config_store = config_store or ConfigStore()
        self._config: AppConfig = self._config_store.config

        # Scroll Engine
        self._scroll_backend: ScrollBackend = backend or create_scroll_backend()
        self._scroll_dispatcher = ScrollDispatcher(self._scroll_backend)

        # Vision Pipeline
        self._camera_manager = CameraManager(
            camera_index=self._config.general.camera_index,
            warmup_frames=8,
        )
        self._enhancer = FrameEnhancer(self._config.vision_enhancement)
        self._pinch_detector = HandPinchDetector(
            config=self._config.pinch,
            tracking_grace_ms=self._config.vision_enhancement.tracking_grace_ms,
        )
        self._blink_detector = BlinkDetector(config=self._config.blink)

        # Vision Background Worker
        self._vision_worker = VisionWorker(
            camera=self._camera_manager,
            enhancer=self._enhancer,
            pinch_detector=self._pinch_detector,
            blink_detector=self._blink_detector,
            config=self._config,
            on_pinch_result=self._handle_pinch_result,
            on_blink_result=self._handle_blink_result,
            on_camera_busy=self._handle_camera_busy,
            on_metrics_updated=self._handle_metrics_updated,
        )

        self._lock = threading.Lock()
        self._mode: AppMode = AppMode.PAUSED
        self._previous_active_mode: AppMode = AppMode.PINCH

        # Observer callback hooks
        self._state_listeners: list[StateChangeCallback] = []
        self._pill_listeners: list[PillUpdateCallback] = []
        self._notification_listeners: list[NotificationCallback] = []
        self._metrics_listeners: list[MetricsCallback] = []

        # Subscribe to live config updates
        self._config_unregister = self._config_store.register_listener(self._on_config_changed)

    @property
    def config(self) -> AppConfig:
        return self._config

    @property
    def config_store(self) -> ConfigStore:
        return self._config_store

    @property
    def mode(self) -> AppMode:
        with self._lock:
            return self._mode

    @property
    def fps(self) -> float:
        return self._vision_worker.fps

    @property
    def camera_manager(self) -> CameraManager:
        return self._camera_manager

    @property
    def scroll_dispatcher(self) -> ScrollDispatcher:
        return self._scroll_dispatcher

    def register_state_listener(self, cb: StateChangeCallback) -> Callable[[], None]:
        with self._lock:
            self._state_listeners.append(cb)
        return lambda: self._unregister_listener(self._state_listeners, cb)

    def register_pill_listener(self, cb: PillUpdateCallback) -> Callable[[], None]:
        with self._lock:
            self._pill_listeners.append(cb)
        return lambda: self._unregister_listener(self._pill_listeners, cb)

    def register_notification_listener(self, cb: NotificationCallback) -> Callable[[], None]:
        with self._lock:
            self._notification_listeners.append(cb)
        return lambda: self._unregister_listener(self._notification_listeners, cb)

    def register_metrics_listener(self, cb: MetricsCallback) -> Callable[[], None]:
        with self._lock:
            self._metrics_listeners.append(cb)
        return lambda: self._unregister_listener(self._metrics_listeners, cb)

    def set_preview_listener(self, cb: PreviewCallback | None) -> None:
        """Register live camera preview callback for the Setup Wizard."""
        self._vision_worker.set_preview_listener(cb)

    def start(self) -> None:
        """Start scroll dispatcher and vision worker threads (idempotent)."""
        logger.info("Starting GlideScrollController.")
        enable_high_resolution_timer()
        if not self._scroll_dispatcher.is_alive():
            self._scroll_dispatcher.start()
        if not self._vision_worker.is_alive():
            self._vision_worker.start()

        # Initial mode from configuration
        default_mode_str = self._config.general.default_mode
        initial_mode = AppMode(default_mode_str) if default_mode_str in AppMode._value2member_map_ else AppMode.PAUSED
        self.set_mode(initial_mode)

    def set_mode(self, mode: AppMode) -> None:
        """Switch active engine mode with immediate scroll stop and mutual exclusion."""
        with self._lock:
            if self._mode == mode:
                return

            old_mode = self._mode
            self._mode = mode
            if mode in {AppMode.PINCH, AppMode.BLINK}:
                self._previous_active_mode = mode

        logger.info("Controller mode change: %s -> %s", old_mode.value, mode.value)

        # 1. Immediately freeze scroll output
        self._scroll_dispatcher.stop_immediately()

        # 2. Inform vision worker (switches models and releases camera if paused/busy)
        self._vision_worker.set_mode(mode)

        # 3. Emit state and initial pill updates
        self._emit_state_change(mode)

        initial_pill = self._get_initial_pill_state(mode)
        self._emit_pill_update(initial_pill, {"mode": mode.value})

    def toggle_pause(self) -> None:
        """Toggle between PAUSED and the most recent active vision mode."""
        with self._lock:
            current = self._mode
            prev = self._previous_active_mode

        if current == AppMode.PAUSED:
            self.set_mode(prev)
        else:
            self.set_mode(AppMode.PAUSED)

    def shutdown(self) -> None:
        """Shut down background threads cleanly and release all hardware handles."""
        logger.info("Shutting down GlideScrollController.")
        self.set_mode(AppMode.PAUSED)
        self._scroll_dispatcher.stop(timeout=1.0)
        self._vision_worker.stop(timeout=1.5)
        self._config_unregister()
        disable_high_resolution_timer()

    def _handle_pinch_result(self, res: PinchFrameResult) -> None:
        """Handle Hand Pinch Mode frame results from VisionWorker."""
        with self._lock:
            if self._mode != AppMode.PINCH:
                return

        # Feed continuous velocity to 60 Hz dispatcher
        self._scroll_dispatcher.set_velocity(res.velocity_px_per_sec)

        # Update floating pill visual state
        if res.is_grabbed or abs(res.velocity_px_per_sec) > 1e-4:
            pill_state = PillVisualState.PINCH_SCROLLING
        else:
            pill_state = PillVisualState.PINCH_ARMED

        data = {
            "is_grabbed": res.is_grabbed,
            "velocity": res.velocity_px_per_sec,
            "intensity": res.normalized_intensity,
            "direction": res.direction_sign,
            "pinch_ratio": res.pinch_ratio,
            "hand_detected": res.hand_detected,
        }
        self._emit_pill_update(pill_state, data)

    def _handle_blink_result(self, res: BlinkFrameResult) -> None:
        """Handle Blink Mode frame results from VisionWorker."""
        with self._lock:
            if self._mode != AppMode.BLINK:
                return

        # Discrete eased steps
        if res.command == "down":
            self._scroll_dispatcher.enqueue_step(
                total_pixels=float(self._config.blink.step_pixels),
                duration_ms=self._config.blink.step_duration_ms,
            )
        elif res.command == "up":
            self._scroll_dispatcher.enqueue_step(
                total_pixels=-float(self._config.blink.step_pixels),
                duration_ms=self._config.blink.step_duration_ms,
            )

        # Update floating pill visual state
        if res.suppressed:
            pill_state = PillVisualState.BLINK_SUPPRESSED
        elif res.command is not None:
            pill_state = PillVisualState.BLINK_TRIGGERED
        else:
            pill_state = PillVisualState.BLINK_ARMED

        data = {
            "command": res.command,
            "suppressed": res.suppressed,
            "eye_closed": res.eye_closed,
            "bilateral_score": res.bilateral_score,
            "label": res.classification_label,
            "pitch": res.pitch_deg,
            "yaw": res.yaw_deg,
        }
        self._emit_pill_update(pill_state, data)

    def _handle_camera_busy(self, reason: str) -> None:
        """Handle camera contention or read failure."""
        logger.warning("Camera busy event: %s", reason)
        self._scroll_dispatcher.stop_immediately()

        with self._lock:
            self._mode = AppMode.CAMERA_BUSY

        self._emit_state_change(AppMode.CAMERA_BUSY)
        self._emit_pill_update(PillVisualState.CAMERA_BUSY, {"reason": reason})
        self._emit_notification(f"Webcam unavailable: {reason}")

    def _handle_metrics_updated(self, metrics: FrameQualityMetrics) -> None:
        with self._lock:
            listeners = list(self._metrics_listeners)
        for cb in listeners:
            try:
                cb(metrics)
            except Exception as exc:
                logger.error("Error in metrics listener callback: %s", exc)

    def _on_config_changed(self, new_config: AppConfig) -> None:
        """Propagate live configuration updates to workers and detectors."""
        with self._lock:
            self._config = new_config
        self._vision_worker.update_config(new_config)

    def _emit_state_change(self, mode: AppMode) -> None:
        with self._lock:
            listeners = list(self._state_listeners)
        for cb in listeners:
            try:
                cb(mode)
            except Exception as exc:
                logger.error("Error in state change listener: %s", exc)

    def _emit_pill_update(self, state: PillVisualState, data: dict[str, Any]) -> None:
        with self._lock:
            listeners = list(self._pill_listeners)
        for cb in listeners:
            try:
                cb(state, data)
            except Exception as exc:
                logger.error("Error in pill update listener: %s", exc)

    def _emit_notification(self, message: str) -> None:
        with self._lock:
            listeners = list(self._notification_listeners)
        for cb in listeners:
            try:
                cb(message)
            except Exception as exc:
                logger.error("Error in notification listener: %s", exc)

    @staticmethod
    def _get_initial_pill_state(mode: AppMode) -> PillVisualState:
        if mode == AppMode.PINCH:
            return PillVisualState.PINCH_ARMED
        elif mode == AppMode.BLINK:
            return PillVisualState.BLINK_ARMED
        elif mode == AppMode.CAMERA_BUSY:
            return PillVisualState.CAMERA_BUSY
        return PillVisualState.PAUSED

    @staticmethod
    def _unregister_listener(listener_list: list[Any], cb: Any) -> None:
        if cb in listener_list:
            listener_list.remove(cb)
