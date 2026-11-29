"""Hand Pinch Mode detector using MediaPipe Tasks HandLandmarker and OneEuroFilter."""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import mediapipe as mp
from mediapipe.tasks.python import BaseOptions
from mediapipe.tasks.python.vision import (
    HandLandmarker,
    HandLandmarkerOptions,
    RunningMode,
)
from numpy.typing import NDArray

from glidescroll.core.models import PinchConfig, ScrollDirection
from glidescroll.vision.models import ModelAssetManager
from glidescroll.vision.signals import HysteresisGate, OneEuroFilter, select_primary_subject_index

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class PinchFrameResult:
    """Detailed output telemetry of a single processed frame in Hand Pinch Mode."""

    is_grabbed: bool = False
    velocity_px_per_sec: float = 0.0
    normalized_intensity: float = 0.0  # 0.0 to 1.0
    direction_sign: int = 0  # +1 (down), -1 (up), 0 (neutral)
    pinch_ratio: float = 1.0
    anchor_y: float | None = None
    current_y: float | None = None
    landmarks_2d: list[tuple[float, float]] = field(default_factory=list)
    hand_detected: bool = False


class PinchStateMachine:
    """Pure signal processing state machine for pinch engagement, anchoring, and velocity."""

    def __init__(self, config: PinchConfig | None = None, tracking_grace_ms: int = 200) -> None:
        self._config = config or PinchConfig()
        self._tracking_grace_ms = tracking_grace_ms

        self._filter = OneEuroFilter(
            min_cutoff=self._config.one_euro_min_cutoff,
            beta=self._config.one_euro_beta,
        )
        self._gate = HysteresisGate(
            low_threshold=self._config.engage_ratio,
            high_threshold=self._config.release_ratio,
            activate_below=True,
            consecutive_frames_to_activate=2,
            consecutive_frames_to_deactivate=2,
        )

        self._is_grabbed: bool = False
        self._anchor_y: float | None = None
        self._lost_since_ts_ms: int | None = None
        self._last_valid_result = PinchFrameResult()

    def update_config(self, config: PinchConfig, tracking_grace_ms: int | None = None) -> None:
        """Update sensitivity and filter thresholds without resetting tracking state."""
        self._config = config
        if tracking_grace_ms is not None:
            self._tracking_grace_ms = tracking_grace_ms

        self._filter.min_cutoff = self._config.one_euro_min_cutoff
        self._filter.beta = self._config.one_euro_beta
        self._gate.low_threshold = self._config.engage_ratio
        self._gate.high_threshold = self._config.release_ratio

    def reset(self) -> None:
        """Reset state machine, releasing anchor and filters."""
        self._filter.reset()
        self._gate.reset()
        self._is_grabbed = False
        self._anchor_y = None
        self._lost_since_ts_ms = None
        self._last_valid_result = PinchFrameResult()

    def process_landmarks(
        self,
        landmarks: list[Any] | None,
        timestamp_ms: int,
    ) -> PinchFrameResult:
        """Process extracted hand landmarks and return the current pinch state.

        Args:
            landmarks: 21 MediaPipe hand landmark points (or None if no hand detected).
            timestamp_ms: Monotonic millisecond timestamp.
        """
        # Case 1: No hand detected in this frame
        if not landmarks or len(landmarks) < 21:
            if self._is_grabbed:
                if self._lost_since_ts_ms is None:
                    self._lost_since_ts_ms = timestamp_ms

                elapsed_lost = timestamp_ms - self._lost_since_ts_ms
                if elapsed_lost <= self._tracking_grace_ms:
                    # In grace window: preserve grabbed status and last valid anchor
                    return PinchFrameResult(
                        is_grabbed=True,
                        velocity_px_per_sec=self._last_valid_result.velocity_px_per_sec,
                        normalized_intensity=self._last_valid_result.normalized_intensity,
                        direction_sign=self._last_valid_result.direction_sign,
                        pinch_ratio=self._last_valid_result.pinch_ratio,
                        anchor_y=self._anchor_y,
                        current_y=self._last_valid_result.current_y,
                        landmarks_2d=[],
                        hand_detected=False,
                    )

            # Beyond grace timeout or not grabbed
            self.reset()
            return PinchFrameResult(hand_detected=False)

        # Case 2: Hand detected -> reset lost tracking timer
        self._lost_since_ts_ms = None
        landmarks_2d = [(float(p.x), float(p.y)) for p in landmarks]

        # Landmark points:
        # 0: Wrist, 4: Thumb tip, 8: Index tip, 9: Middle MCP
        p0 = landmarks[0]
        p4 = landmarks[4]
        p8 = landmarks[8]
        p9 = landmarks[9]

        # Compute palm-normalized pinch distance ratio
        pinch_dist = math.hypot(p4.x - p8.x, p4.y - p8.y)
        palm_dist = max(1e-4, math.hypot(p0.x - p9.x, p0.y - p9.y))
        pinch_ratio = pinch_dist / palm_dist

        # Update hysteresis gate
        is_pinched = self._gate.update(pinch_ratio)

        # Vertical pinch midpoint
        raw_y = (p4.y + p8.y) / 2.0
        filtered_y = self._filter.filter(raw_y, timestamp_sec=timestamp_ms / 1000.0)

        # Engagement state transition
        if is_pinched and not self._is_grabbed:
            # Engage pinch: lock anchor
            self._is_grabbed = True
            self._anchor_y = filtered_y
        elif not is_pinched and self._is_grabbed:
            # Release pinch
            self._is_grabbed = False
            self._anchor_y = None

        velocity = 0.0
        intensity = 0.0
        direction_sign = 0

        if self._is_grabbed and self._anchor_y is not None:
            # delta_y: positive when hand moves down, negative when hand moves up
            delta_y = filtered_y - self._anchor_y
            abs_delta = abs(delta_y)
            deadzone = self._config.deadzone
            max_exc = self._config.max_excursion

            if abs_delta > deadzone:
                # Quadratic velocity curve
                # u in [0.0, 1.0]
                u = min(1.0, max(0.0, (abs_delta - deadzone) / max(1e-4, max_exc - deadzone)))
                intensity = u

                sign = 1 if delta_y > 0 else -1
                dir_factor = 1.0 if self._config.direction == ScrollDirection.JOYSTICK.value else -1.0

                velocity = dir_factor * float(sign) * self._config.max_speed_px_per_sec * (u**2)
                direction_sign = 1 if velocity > 0 else -1

        result = PinchFrameResult(
            is_grabbed=self._is_grabbed,
            velocity_px_per_sec=velocity,
            normalized_intensity=intensity,
            direction_sign=direction_sign,
            pinch_ratio=pinch_ratio,
            anchor_y=self._anchor_y,
            current_y=filtered_y,
            landmarks_2d=landmarks_2d,
            hand_detected=True,
        )
        self._last_valid_result = result
        return result


class HandPinchDetector:
    """Wraps MediaPipe Tasks HandLandmarker with lifecycle management and monotonic clock."""

    def __init__(
        self,
        config: PinchConfig | None = None,
        tracking_grace_ms: int = 200,
        model_path: Path | None = None,
    ) -> None:
        self._config = config or PinchConfig()
        self._tracking_grace_ms = tracking_grace_ms
        self._model_path = model_path
        self._landmarker: HandLandmarker | None = None
        self._fsm = PinchStateMachine(self._config, tracking_grace_ms=self._tracking_grace_ms)
        self._last_timestamp_ms: int = -1

    @property
    def is_loaded(self) -> bool:
        """Return True if MediaPipe HandLandmarker is actively loaded."""
        return self._landmarker is not None

    def update_config(self, config: PinchConfig, tracking_grace_ms: int | None = None) -> None:
        """Update detector thresholds live."""
        self._config = config
        if tracking_grace_ms is not None:
            self._tracking_grace_ms = tracking_grace_ms
        self._fsm.update_config(config, tracking_grace_ms)

    def load(self) -> None:
        """Instantiate and load MediaPipe HandLandmarker."""
        if self._landmarker is not None:
            return

        if self._model_path is None:
            mgr = ModelAssetManager()
            resolved = mgr.get_model_path("hand_landmarker")
            if resolved is None:
                resolved = mgr.ensure_model("hand_landmarker")
            self._model_path = resolved

        logger.info("Loading HandLandmarker with model from %s", self._model_path)
        options = HandLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(self._model_path)),
            running_mode=RunningMode.VIDEO,
            num_hands=1,
            min_hand_detection_confidence=0.42,
            min_hand_presence_confidence=0.42,
            min_tracking_confidence=0.42,
        )
        self._landmarker = HandLandmarker.create_from_options(options)
        self._last_timestamp_ms = -1
        self._fsm.reset()

    def close(self) -> None:
        """Release HandLandmarker model from memory."""
        if self._landmarker is not None:
            try:
                self._landmarker.close()
            except Exception as exc:
                logger.warning("Error closing HandLandmarker: %s", exc)
            self._landmarker = None
        self._fsm.reset()
        self._last_timestamp_ms = -1
        logger.info("HandLandmarker closed and unloaded.")

    def process_frame(
        self,
        rgb_frame: NDArray[Any],
        timestamp_ms: int,
    ) -> PinchFrameResult:
        """Infer hand landmarks and update pinch state machine.

        Args:
            rgb_frame: RGB frame as uint8 ndarray.
            timestamp_ms: Monotonic millisecond timestamp.
        """
        if self._landmarker is None:
            raise RuntimeError("HandPinchDetector.load() must be called before process_frame()")

        # REG-02: Enforce strictly monotonically increasing integer millisecond timestamps
        safe_ts = max(int(timestamp_ms), self._last_timestamp_ms + 1)
        self._last_timestamp_ms = safe_ts

        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame)
        detection_result = self._landmarker.detect_for_video(mp_image, safe_ts)

        primary_landmarks: list[Any] | None = None
        if detection_result.hand_landmarks:
            primary_idx = select_primary_subject_index(detection_result.hand_landmarks)
            if primary_idx >= 0:
                primary_landmarks = detection_result.hand_landmarks[primary_idx]

        return self._fsm.process_landmarks(primary_landmarks, safe_ts)
