"""Blink Mode detector using MediaPipe Tasks FaceLandmarker, blendshapes, and duration FSM."""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import mediapipe as mp
from mediapipe.tasks.python import BaseOptions
from mediapipe.tasks.python.vision import (
    FaceLandmarker,
    FaceLandmarkerOptions,
    RunningMode,
)
from numpy.typing import NDArray

from glidescroll.core.models import BlinkConfig
from glidescroll.vision.models import ModelAssetManager
from glidescroll.vision.signals import (
    HysteresisGate,
    extract_head_euler_deg,
    select_primary_subject_index,
)

logger = logging.getLogger(__name__)

# Key landmark indices for eyes in MediaPipe 478-point face mesh
LEFT_EYE_INDICES = [33, 133, 159, 145, 153, 144]
RIGHT_EYE_INDICES = [362, 263, 386, 374, 380, 373]


def _eye_ear_closure(landmarks: list[Any], outer_idx: int, inner_idx: int, top_idx: int, bottom_idx: int) -> float | None:
    """Compute normalized [0, 1] geometric eye closure from Eye Aspect Ratio (EAR)."""
    max_idx = max(outer_idx, inner_idx, top_idx, bottom_idx)
    if len(landmarks) <= max_idx:
        return None
    horiz = math.hypot(
        float(landmarks[outer_idx].x) - float(landmarks[inner_idx].x),
        float(landmarks[outer_idx].y) - float(landmarks[inner_idx].y),
    )
    if horiz < 1e-4:
        return None
    vert = math.hypot(
        float(landmarks[top_idx].x) - float(landmarks[bottom_idx].x),
        float(landmarks[top_idx].y) - float(landmarks[bottom_idx].y),
    )
    ear = vert / horiz
    # Open eyes typically yield EAR >= 0.22; closed eyes collapse below ~0.12
    return min(1.0, max(0.0, (0.22 - ear) / (0.22 - 0.08)))


def compute_bilateral_blink_score(
    landmarks: list[Any] | None,
    left_blendshape: float,
    right_blendshape: float,
) -> float:
    """Fuse MediaPipe blendshape scores with geometric EAR while rejecting single-eye winks."""
    left_closure = float(left_blendshape)
    right_closure = float(right_blendshape)

    if landmarks:
        ear_l = _eye_ear_closure(landmarks, 33, 133, 159, 145)
        ear_r = _eye_ear_closure(landmarks, 362, 263, 386, 374)
        if ear_l is not None and ear_r is not None:
            left_closure = max(left_closure, ear_l)
            right_closure = max(right_closure, ear_r)

    # Bilateral min rejects single-eye winks cleanly while catching dim-light bilateral blinks
    return min(1.0, max(0.0, min(left_closure, right_closure)))


@dataclass(slots=True)
class BlinkFrameResult:
    """Output telemetry of a single processed frame in Blink Mode."""

    command: str | None = None  # "up", "down", or None
    suppressed: bool = False
    eye_closed: bool = False
    bilateral_score: float = 0.0
    last_blink_duration_ms: int = 0
    classification_label: str = "Eyes Open"
    eye_landmarks_2d: list[tuple[float, float]] = field(default_factory=list)
    face_detected: bool = False
    pitch_deg: float = 0.0
    yaw_deg: float = 0.0


class BlinkFSM:
    """Finite state machine for classifying eye blink durations and head pose suppression."""

    def __init__(self, config: BlinkConfig | None = None) -> None:
        self._config = config or BlinkConfig()
        self._gate = HysteresisGate(
            low_threshold=self._config.open_threshold,
            high_threshold=self._config.close_threshold,
            activate_below=False,  # Active when closure >= close_threshold
            consecutive_frames_to_activate=1,
            consecutive_frames_to_deactivate=1,
        )

        self._eye_closed_ts_ms: int | None = None
        self._pending_first_blink_ts_ms: int | None = None
        self._cooldown_until_ms: int = 0
        self._last_duration_ms: int = 0
        self._last_label: str = "Eyes Open"

    def update_config(self, config: BlinkConfig) -> None:
        """Update detection thresholds and timing parameters live."""
        self._config = config
        self._gate.low_threshold = self._config.open_threshold
        self._gate.high_threshold = self._config.close_threshold

    def reset(self) -> None:
        """Reset internal timers and gate."""
        self._gate.reset()
        self._eye_closed_ts_ms = None
        self._pending_first_blink_ts_ms = None
        self._cooldown_until_ms = 0
        self._last_duration_ms = 0
        self._last_label = "Eyes Open"

    def update(
        self,
        bilateral_score: float,
        timestamp_ms: int,
        pitch_deg: float = 0.0,
        yaw_deg: float = 0.0,
        face_detected: bool = True,
    ) -> tuple[str | None, bool, str]:
        """Update FSM with current frame metrics.

        Returns:
            Tuple of (command, is_suppressed, classification_label).
            command is "up", "down", or None.
        """
        if not face_detected:
            self.reset()
            return None, False, "No Face Detected"

        # Check Head Pose Suppression Guard
        suppressed = False
        if self._config.head_pose_guard_enabled:
            if pitch_deg < -self._config.max_down_pitch_deg:
                suppressed = True
                self._last_label = "Head Tilted Down — Suppressed"
            elif abs(yaw_deg) > self._config.max_yaw_deg:
                suppressed = True
                self._last_label = "Head Turned Away — Suppressed"

        if suppressed:
            # Abort any active blink timing or pending double-blink window
            self._eye_closed_ts_ms = None
            self._pending_first_blink_ts_ms = None
            self._gate.reset()
            return None, True, self._last_label

        was_closed = self._gate.is_active
        is_closed = self._gate.update(bilateral_score)
        command: str | None = None

        # Transition 1: Eyes just closed
        if is_closed and not was_closed:
            self._eye_closed_ts_ms = timestamp_ms
            self._last_label = "Closing Eyes..."

        # State: Eyes stay closed
        elif is_closed and was_closed:
            if self._eye_closed_ts_ms is not None:
                duration = timestamp_ms - self._eye_closed_ts_ms
                if duration > self._config.long_close_ignore_ms:
                    self._last_label = "Resting Eyes [Ignored]"
                elif duration >= self._config.slow_blink_min_ms:
                    self._last_label = "Slow Blink In-Progress..."
                else:
                    self._last_label = "Eyes Closed"

        # Transition 2: Eyes just opened -> evaluate closure duration
        elif not is_closed and was_closed:
            if self._eye_closed_ts_ms is not None:
                duration = max(0, timestamp_ms - self._eye_closed_ts_ms)
                self._last_duration_ms = duration
                self._eye_closed_ts_ms = None

                # Check cooldown lockout
                if timestamp_ms < self._cooldown_until_ms:
                    self._last_label = "Cooldown Lockout [Ignored]"
                    return None, False, self._last_label

                # 1. Noise (< 80 ms)
                if duration < self._config.quick_blink_min_ms:
                    self._last_label = f"Noise Blink ({duration}ms) [Ignored]"

                # 2. Quick Blink (80 ms <= duration <= 260 ms)
                elif self._config.quick_blink_min_ms <= duration <= self._config.quick_blink_max_ms:
                    if (
                        self._pending_first_blink_ts_ms is not None
                        and (timestamp_ms - self._pending_first_blink_ts_ms) <= self._config.double_blink_window_ms
                    ):
                        # Second quick blink within window -> Scroll Up!
                        command = "up"
                        self._last_label = "Double Blink -> Scroll Up!"
                        self._pending_first_blink_ts_ms = None
                        self._cooldown_until_ms = timestamp_ms + self._config.cooldown_ms
                    else:
                        # First quick blink -> arm double-blink window
                        self._pending_first_blink_ts_ms = timestamp_ms
                        self._last_label = "Natural Blink [Armed for 2nd...]"

                # 3. Deadband 1 (260 ms to 300 ms)
                elif self._config.quick_blink_max_ms < duration < self._config.slow_blink_min_ms:
                    self._last_label = f"Natural Blink ({duration}ms) [Ignored]"

                # 4. Slow Blink (300 ms <= duration <= 650 ms) -> Scroll Down!
                elif self._config.slow_blink_min_ms <= duration <= self._config.slow_blink_max_ms:
                    command = "down"
                    self._last_label = "Slow Blink -> Scroll Down!"
                    self._pending_first_blink_ts_ms = None
                    self._cooldown_until_ms = timestamp_ms + self._config.cooldown_ms

                # 5. Deadband 2 (650 ms to 750 ms)
                elif self._config.slow_blink_max_ms < duration <= self._config.long_close_ignore_ms:
                    self._last_label = f"Extended Blink ({duration}ms) [Ignored]"

                # 6. Resting Eyes (> 750 ms)
                else:
                    self._last_label = f"Resting Eyes ({duration}ms) [Ignored]"

        # State: Eyes open -> check double-blink window expiration
        else:
            if self._pending_first_blink_ts_ms is not None:
                if (timestamp_ms - self._pending_first_blink_ts_ms) > self._config.double_blink_window_ms:
                    self._pending_first_blink_ts_ms = None
                    self._last_label = "Natural Blink [Ignored]"
            elif timestamp_ms >= self._cooldown_until_ms and self._last_label in {
                "Slow Blink -> Scroll Down!",
                "Double Blink -> Scroll Up!",
            }:
                self._last_label = "Eyes Open"

        return command, False, self._last_label


class BlinkDetector:
    """Wraps MediaPipe Tasks FaceLandmarker and runs the Blink duration FSM."""

    def __init__(
        self,
        config: BlinkConfig | None = None,
        model_path: Path | None = None,
    ) -> None:
        self._config = config or BlinkConfig()
        self._model_path = model_path
        self._landmarker: FaceLandmarker | None = None
        self._fsm = BlinkFSM(self._config)
        self._last_timestamp_ms: int = -1

    @property
    def is_loaded(self) -> bool:
        """Return True if MediaPipe FaceLandmarker is currently loaded."""
        return self._landmarker is not None

    def update_config(self, config: BlinkConfig) -> None:
        """Update detector parameters live."""
        self._config = config
        self._fsm.update_config(config)

    def load(self) -> None:
        """Instantiate and load MediaPipe FaceLandmarker."""
        if self._landmarker is not None:
            return

        if self._model_path is None:
            mgr = ModelAssetManager()
            resolved = mgr.get_model_path("face_landmarker")
            if resolved is None:
                resolved = mgr.ensure_model("face_landmarker")
            self._model_path = resolved

        logger.info("Loading FaceLandmarker with model from %s", self._model_path)
        options = FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(self._model_path)),
            running_mode=RunningMode.VIDEO,
            num_faces=1,
            min_face_detection_confidence=0.42,
            min_face_presence_confidence=0.42,
            min_tracking_confidence=0.42,
            output_face_blendshapes=True,
            output_facial_transformation_matrixes=True,
        )
        self._landmarker = FaceLandmarker.create_from_options(options)
        self._last_timestamp_ms = -1
        self._fsm.reset()

    def close(self) -> None:
        """Release FaceLandmarker model from memory."""
        if self._landmarker is not None:
            try:
                self._landmarker.close()
            except Exception as exc:
                logger.warning("Error closing FaceLandmarker: %s", exc)
            self._landmarker = None
        self._fsm.reset()
        self._last_timestamp_ms = -1
        logger.info("FaceLandmarker closed and unloaded.")

    def process_frame(
        self,
        rgb_frame: NDArray[Any],
        timestamp_ms: int,
    ) -> BlinkFrameResult:
        """Infer face blendshapes, extract head pose Euler angles, and update blink FSM.

        Args:
            rgb_frame: RGB frame as uint8 ndarray.
            timestamp_ms: Monotonic millisecond timestamp.
        """
        if self._landmarker is None:
            raise RuntimeError("BlinkDetector.load() must be called before process_frame()")

        # REG-02: Enforce strictly monotonically increasing timestamps
        safe_ts = max(int(timestamp_ms), self._last_timestamp_ms + 1)
        self._last_timestamp_ms = safe_ts

        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame)
        detection_result = self._landmarker.detect_for_video(mp_image, safe_ts)

        if not detection_result.face_landmarks:
            command, suppressed, label = self._fsm.update(
                bilateral_score=0.0,
                timestamp_ms=safe_ts,
                face_detected=False,
            )
            return BlinkFrameResult(
                command=command,
                suppressed=suppressed,
                classification_label=label,
                face_detected=False,
            )

        primary_idx = select_primary_subject_index(detection_result.face_landmarks)
        if primary_idx < 0:
            primary_idx = 0

        landmarks = detection_result.face_landmarks[primary_idx]

        # Extract eye coordinates for preview UI
        eye_points: list[tuple[float, float]] = []
        for idx in LEFT_EYE_INDICES + RIGHT_EYE_INDICES:
            if idx < len(landmarks):
                p = landmarks[idx]
                eye_points.append((float(p.x), float(p.y)))

        # Extract head pose Euler angles
        pitch_deg = 0.0
        yaw_deg = 0.0
        if detection_result.facial_transformation_matrixes and primary_idx < len(
            detection_result.facial_transformation_matrixes
        ):
            matrix = detection_result.facial_transformation_matrixes[primary_idx]
            pitch_deg, yaw_deg, _ = extract_head_euler_deg(matrix)

        # Extract blendshapes
        left_score = 0.0
        right_score = 0.0
        if detection_result.face_blendshapes and primary_idx < len(detection_result.face_blendshapes):
            face_cats = detection_result.face_blendshapes[primary_idx]
            for cat in face_cats:
                if cat.category_name == "eyeBlinkLeft":
                    left_score = float(cat.score)
                elif cat.category_name == "eyeBlinkRight":
                    right_score = float(cat.score)

        # Fuse blendshapes with geometric EAR (rejects single-eye winks while boosting dim-light reliability)
        bilateral_score = compute_bilateral_blink_score(landmarks, left_score, right_score)

        command, suppressed, label = self._fsm.update(
            bilateral_score=bilateral_score,
            timestamp_ms=safe_ts,
            pitch_deg=pitch_deg,
            yaw_deg=yaw_deg,
            face_detected=True,
        )

        return BlinkFrameResult(
            command=command,
            suppressed=suppressed,
            eye_closed=self._fsm._gate.is_active,
            bilateral_score=bilateral_score,
            last_blink_duration_ms=self._fsm._last_duration_ms,
            classification_label=label,
            eye_landmarks_2d=eye_points,
            face_detected=True,
            pitch_deg=pitch_deg,
            yaw_deg=yaw_deg,
        )
