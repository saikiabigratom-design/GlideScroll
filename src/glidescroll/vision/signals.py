"""Signal processing primitives: One-Euro Filter, HysteresisGate, and Euler pose extraction."""

from __future__ import annotations

import math
from typing import Any

import numpy as np


class OneEuroFilter:
    """1€ filter for jitter reduction with adaptive cutoff frequency (Casiez et al., 2012)."""

    def __init__(
        self,
        min_cutoff: float = 1.0,
        beta: float = 0.05,
        d_cutoff: float = 1.0,
    ) -> None:
        self.min_cutoff = float(min_cutoff)
        self.beta = float(beta)
        self.d_cutoff = float(d_cutoff)

        self._x_prev: float | None = None
        self._dx_prev: float = 0.0
        self._t_prev: float | None = None

    def reset(self) -> None:
        """Reset internal filter state."""
        self._x_prev = None
        self._dx_prev = 0.0
        self._t_prev = None

    def filter(self, x: float, timestamp_sec: float | None = None) -> float:
        """Filter input value with adaptive cutoff based on velocity."""
        if self._x_prev is None or self._t_prev is None:
            self._x_prev = x
            self._t_prev = timestamp_sec
            self._dx_prev = 0.0
            return x

        t = timestamp_sec if timestamp_sec is not None else (self._t_prev + 0.01667)
        dt = t - self._t_prev
        self._t_prev = t

        if dt <= 1e-5:
            return self._x_prev

        # Estimate derivative
        dx = (x - self._x_prev) / dt
        edx = self._alpha(self.d_cutoff, dt) * dx + (1.0 - self._alpha(self.d_cutoff, dt)) * self._dx_prev
        self._dx_prev = edx

        # Adaptive cutoff based on speed
        cutoff = self.min_cutoff + self.beta * abs(edx)
        alpha = self._alpha(cutoff, dt)
        hat_x = alpha * x + (1.0 - alpha) * self._x_prev
        self._x_prev = hat_x
        return hat_x

    @staticmethod
    def _alpha(cutoff: float, dt: float) -> float:
        tau = 1.0 / (2.0 * math.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)


class HysteresisGate:
    """Schmitt trigger gate with debounce frames to eliminate boundary chatter."""

    def __init__(
        self,
        low_threshold: float,
        high_threshold: float,
        activate_below: bool = True,
        consecutive_frames_to_activate: int = 1,
        consecutive_frames_to_deactivate: int = 1,
    ) -> None:
        self.low_threshold = float(low_threshold)
        self.high_threshold = float(high_threshold)
        self.activate_below = activate_below
        self.consecutive_frames_to_activate = max(1, consecutive_frames_to_activate)
        self.consecutive_frames_to_deactivate = max(1, consecutive_frames_to_deactivate)

        self._is_active: bool = False
        self._activate_count: int = 0
        self._deactivate_count: int = 0

    @property
    def is_active(self) -> bool:
        """Return current gate status."""
        return self._is_active

    def reset(self, initial_state: bool = False) -> None:
        """Reset gate state and debounce counters."""
        self._is_active = initial_state
        self._activate_count = 0
        self._deactivate_count = 0

    def update(self, value: float) -> bool:
        """Update gate with new signal sample and return active state."""
        if self.activate_below:
            # Active when value <= low_threshold; inactive when value >= high_threshold
            should_activate = value <= self.low_threshold
            should_deactivate = value >= self.high_threshold
        else:
            # Active when value >= high_threshold; inactive when value <= low_threshold
            should_activate = value >= self.high_threshold
            should_deactivate = value <= self.low_threshold

        if not self._is_active:
            if should_activate:
                self._activate_count += 1
                if self._activate_count >= self.consecutive_frames_to_activate:
                    self._is_active = True
                    self._activate_count = 0
                    self._deactivate_count = 0
            else:
                self._activate_count = 0
        else:
            if should_deactivate:
                self._deactivate_count += 1
                if self._deactivate_count >= self.consecutive_frames_to_deactivate:
                    self._is_active = False
                    self._deactivate_count = 0
                    self._activate_count = 0
            else:
                self._deactivate_count = 0

        return self._is_active


def extract_head_euler_deg(
    transform_matrix: Any,
) -> tuple[float, float, float]:
    """Extract Euler angles (pitch, yaw, roll) in degrees from MediaPipe facial transform matrix.

    Sign conventions:
        pitch_deg: Downward pitch < 0 deg (looking down at keyboard), Upward > 0 deg.
        yaw_deg: Turning head left/right.
        roll_deg: Tilting head sideways.
    """
    arr = np.asarray(transform_matrix, dtype=np.float32)
    if arr.size == 16:
        arr = arr.reshape((4, 4))
    elif arr.shape != (4, 4) and arr.shape != (3, 3):
        return 0.0, 0.0, 0.0

    R = arr[:3, :3]

    # Decompose rotation matrix into Tait-Bryan Euler angles (pitch, yaw, roll)
    # Using ZYX convention: R = Rz(roll) * Ry(yaw) * Rx(pitch)
    # Pitch around X-axis: tilting down produces negative pitch in our convention
    sy = math.sqrt(R[0, 0] * R[0, 0] + R[1, 0] * R[1, 0])
    singular = sy < 1e-6

    if not singular:
        pitch = math.atan2(R[2, 1], R[2, 2])
        yaw = math.atan2(-R[2, 0], sy)
        roll = math.atan2(R[1, 0], R[0, 0])
    else:
        pitch = math.atan2(-R[1, 2], R[1, 1])
        yaw = math.atan2(-R[2, 0], sy)
        roll = 0.0

    # Invert pitch sign if needed so looking down is negative (< 0)
    pitch_deg = math.degrees(pitch)
    yaw_deg = math.degrees(yaw)
    roll_deg = math.degrees(roll)

    return pitch_deg, yaw_deg, roll_deg


def select_primary_subject_index(landmark_lists: list[Any]) -> int:
    """Return the index of the landmark set with the largest bounding box area.

    Prioritizes the subject closest to the webcam. Returns -1 if empty.
    """
    if not landmark_lists:
        return -1
    if len(landmark_lists) == 1:
        return 0

    max_area = -1.0
    best_idx = 0

    for idx, landmarks in enumerate(landmark_lists):
        try:
            xs = [p.x for p in landmarks]
            ys = [p.y for p in landmarks]
            width = max(xs) - min(xs)
            height = max(ys) - min(ys)
            area = width * height
            if area > max_area:
                max_area = area
                best_idx = idx
        except Exception:
            continue

    return best_idx
