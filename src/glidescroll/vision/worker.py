"""Vision Worker background thread coordinating capture, enhancement, and inference.

Enforces strict single-thread ownership of camera and neural model lifecycles
to guarantee zero thread race conditions across mode switches and pause/resume.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from numpy.typing import NDArray

from glidescroll.core.diagnostics import RollingRateTracker, StoppableWorker
from glidescroll.core.models import AppConfig, AppMode, FrameQualityMetrics
from glidescroll.vision.blink_detector import BlinkDetector, BlinkFrameResult
from glidescroll.vision.camera import CameraManager
from glidescroll.vision.pinch_detector import HandPinchDetector, PinchFrameResult
from glidescroll.vision.preprocessing import FrameEnhancer

logger = logging.getLogger(__name__)

PreviewCallback = Callable[[NDArray[Any], PinchFrameResult | BlinkFrameResult, FrameQualityMetrics], None]


class VisionWorker(StoppableWorker):
    """Background worker thread running adaptive camera capture and single-model inference.

    Design Rule: All camera open/read/release and detector load/close calls MUST occur
    strictly within work_loop() on VisionWorkerThread. set_mode() only updates target mode
    and signals the condition variable.
    """

    def __init__(
        self,
        camera: CameraManager,
        enhancer: FrameEnhancer,
        pinch_detector: HandPinchDetector,
        blink_detector: BlinkDetector,
        config: AppConfig,
        on_pinch_result: Callable[[PinchFrameResult], None],
        on_blink_result: Callable[[BlinkFrameResult], None],
        on_camera_busy: Callable[[str], None],
        on_metrics_updated: Callable[[FrameQualityMetrics], None] | None = None,
    ) -> None:
        super().__init__(name="VisionWorkerThread", daemon=True)
        self._camera = camera
        self._enhancer = enhancer
        self._pinch_detector = pinch_detector
        self._blink_detector = blink_detector
        self._config = config

        self._on_pinch_result = on_pinch_result
        self._on_blink_result = on_blink_result
        self._on_camera_busy = on_camera_busy
        self._on_metrics_updated = on_metrics_updated

        self._lock = threading.Lock()
        self._condition = threading.Condition(self._lock)

        # Thread-safe target vs active mode states
        self._target_mode: AppMode = AppMode.PAUSED
        self._active_mode: AppMode = AppMode.PAUSED

        self._preview_listener: PreviewCallback | None = None
        self._last_preview_emit_ts: float = 0.0
        self._preview_min_interval: float = 1.0 / 20.0  # Cap preview callbacks at ~20 FPS
        self._rate_tracker = RollingRateTracker(window_size=30)
        self._consecutive_read_failures: int = 0
        self._last_subject_seen_ts: float = 0.0

    @property
    def mode(self) -> AppMode:
        """Return the current target mode requested by controller/UI."""
        with self._lock:
            return self._target_mode

    @property
    def active_mode(self) -> AppMode:
        """Return the mode currently active inside VisionWorkerThread."""
        with self._lock:
            return self._active_mode

    @property
    def fps(self) -> float:
        """Return current measured camera capture FPS."""
        return self._rate_tracker.rate

    def set_mode(self, new_mode: AppMode) -> None:
        """Signal a requested mode transition to VisionWorkerThread (thread-safe, non-blocking)."""
        with self._condition:
            if self._target_mode == new_mode:
                return

            logger.info("VisionWorker requested mode change: %s -> %s", self._target_mode.value, new_mode.value)
            self._target_mode = new_mode
            self._consecutive_read_failures = 0
            self._condition.notify_all()

    def set_preview_listener(self, callback: PreviewCallback | None) -> None:
        """Register or clear live camera preview tap (zero copy overhead when None)."""
        with self._lock:
            self._preview_listener = callback
            self._last_preview_emit_ts = 0.0

    def update_config(self, config: AppConfig) -> None:
        """Update configuration parameters live."""
        with self._lock:
            self._config = config
            self._enhancer.update_config(config.vision_enhancement)
            self._pinch_detector.update_config(config.pinch, config.vision_enhancement.tracking_grace_ms)
            self._blink_detector.update_config(config.blink)

    def _apply_mode_transition(self, old_mode: AppMode, new_mode: AppMode) -> None:
        """Apply hardware and model transitions strictly on VisionWorkerThread."""
        if old_mode == new_mode:
            return

        logger.info("VisionWorkerThread applying mode transition: %s -> %s", old_mode.value, new_mode.value)

        # 1. Unload old detector if switching away
        if old_mode == AppMode.PINCH and new_mode != AppMode.PINCH:
            self._pinch_detector.close()
        elif old_mode == AppMode.BLINK and new_mode != AppMode.BLINK:
            self._blink_detector.close()

        # 2. Release hardware if entering PAUSED or CAMERA_BUSY
        if new_mode in {AppMode.PAUSED, AppMode.CAMERA_BUSY}:
            self._pinch_detector.close()
            self._blink_detector.close()
            self._camera.release()

        self._active_mode = new_mode
        self._last_subject_seen_ts = time.perf_counter()

    def work_loop(self) -> None:
        """Execute capture, enhancement, and inference loop strictly on VisionWorkerThread."""
        try:
            while not self.is_stopping:
                with self._condition:
                    # If in or transitioning to PAUSED or CAMERA_BUSY, apply transition and sleep
                    while not self.is_stopping and self._target_mode in {AppMode.PAUSED, AppMode.CAMERA_BUSY}:
                        if self._active_mode != self._target_mode:
                            self._apply_mode_transition(self._active_mode, self._target_mode)
                        self._condition.wait(timeout=0.25)

                    if self.is_stopping:
                        break

                    target = self._target_mode
                    active = self._active_mode

                # Apply active mode change if target differs
                if active != target:
                    self._apply_mode_transition(active, target)
                    active = self._active_mode
                    if active in {AppMode.PAUSED, AppMode.CAMERA_BUSY}:
                        continue

                # Determine resolution
                # Request lightweight 640x480 @ 30 FPS (CameraManager downscales larger feeds)
                width, height = 640, 480
                open_fps = max(30, int(self._config.general.active_fps))

                # 1. Ensure camera is open
                if not self._camera.is_open:
                    ok = self._camera.open(width=width, height=height, fps=open_fps)
                    if not ok:
                        self._consecutive_read_failures += 1
                        if self._consecutive_read_failures >= 10:
                            logger.warning("Camera open failed 10 times. Transitioning to CAMERA_BUSY.")
                            self._on_camera_busy("Failed to claim camera handle (camera busy or disconnected)")
                            with self._condition:
                                self._target_mode = AppMode.CAMERA_BUSY
                        time.sleep(0.1)
                        continue
                    self._consecutive_read_failures = 0

                # Check if target mode changed while camera was opening
                with self._lock:
                    if self._target_mode != self._active_mode:
                        continue

                # 2. Ensure active detector is loaded
                if active == AppMode.PINCH and not self._pinch_detector.is_loaded:
                    self._pinch_detector.load()
                elif active == AppMode.BLINK and not self._blink_detector.is_loaded:
                    self._blink_detector.load()

                # 3. Read camera frame
                loop_start = time.perf_counter()
                rgb_frame = self._camera.read_rgb()

                # Check if target mode changed while reading
                with self._lock:
                    if self._target_mode != self._active_mode:
                        continue

                if rgb_frame is None:
                    self._consecutive_read_failures += 1
                    if self._consecutive_read_failures >= 10:
                        logger.warning("10 consecutive read timeouts. Camera contention detected.")
                        self._camera.release()
                        self._on_camera_busy("Lost webcam access (video call contention or camera unplugged)")
                        with self._condition:
                            self._target_mode = AppMode.CAMERA_BUSY
                    time.sleep(0.05)
                    continue

                self._consecutive_read_failures = 0
                self._rate_tracker.tick(loop_start)

                # 4. Enhance frame inline (YCrCb CLAHE + gamma + sharpening)
                enhanced_frame, metrics = self._enhancer.enhance(rgb_frame)
                if self._on_metrics_updated is not None:
                    self._on_metrics_updated(metrics)

                now_ms = int(time.perf_counter() * 1000)

                # 5. Execute model inference strictly on current active mode
                with self._lock:
                    preview_cb = self._preview_listener

                if active == AppMode.PINCH:
                    if self._pinch_detector.is_loaded:
                        pinch_result = self._pinch_detector.process_frame(enhanced_frame, now_ms)
                        if pinch_result.hand_detected:
                            self._last_subject_seen_ts = time.perf_counter()
                        self._on_pinch_result(pinch_result)
                        if preview_cb is not None and (loop_start - self._last_preview_emit_ts) >= self._preview_min_interval:
                            self._last_preview_emit_ts = loop_start
                            preview_cb(enhanced_frame, pinch_result, metrics)

                elif active == AppMode.BLINK:
                    if self._blink_detector.is_loaded:
                        blink_result = self._blink_detector.process_frame(enhanced_frame, now_ms)
                        if blink_result.face_detected:
                            self._last_subject_seen_ts = time.perf_counter()
                        self._on_blink_result(blink_result)
                        if preview_cb is not None and (loop_start - self._last_preview_emit_ts) >= self._preview_min_interval:
                            self._last_preview_emit_ts = loop_start
                            preview_cb(enhanced_frame, blink_result, metrics)

                # 6. Adaptive FPS pacing with accurate deadline sleeping
                now = time.perf_counter()
                idle_elapsed = now - self._last_subject_seen_ts
                is_idle = idle_elapsed > self._config.general.idle_timeout_sec
                target_fps = self._config.general.idle_fps if is_idle else self._config.general.active_fps
                target_interval = 1.0 / max(1.0, float(target_fps))

                processing_time = now - loop_start
                sleep_time = target_interval - processing_time
                if sleep_time > 0.001:
                    time.sleep(sleep_time)

        finally:
            logger.info("VisionWorkerThread exiting; releasing all camera and model handles.")
            self._pinch_detector.close()
            self._blink_detector.close()
            self._camera.release()
            self._active_mode = AppMode.PAUSED
