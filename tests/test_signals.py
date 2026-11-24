"""Unit tests for signal processing, One-Euro filter, hysteresis gate, and Euler extraction."""

import math
from unittest.mock import MagicMock

import numpy as np

from glidescroll.vision.signals import (
    HysteresisGate,
    OneEuroFilter,
    extract_head_euler_deg,
    select_primary_subject_index,
)


def test_one_euro_filter_smoothing() -> None:
    """Verify 1€ filter reduces noise on a steady signal and tracks sudden steps."""
    euro = OneEuroFilter(min_cutoff=1.0, beta=0.05)

    # Constant signal
    for i in range(10):
        val = euro.filter(0.5, timestamp_sec=i * 0.033)
        assert abs(val - 0.5) < 1e-4

    # Noisy signal oscillating rapidly around 0.5
    filtered_vals: list[float] = []
    for i in range(30):
        noise = 0.05 if (i % 2 == 0) else -0.05
        filtered = euro.filter(0.5 + noise, timestamp_sec=0.33 + i * 0.033)
        filtered_vals.append(filtered)

    # Variance of filtered values should be significantly lower than raw noise (0.05)
    assert max(abs(v - 0.5) for v in filtered_vals[-15:]) < 0.03

    # Reset
    euro.reset()
    assert euro._x_prev is None


def test_hysteresis_gate_activate_below() -> None:
    """Verify Schmitt trigger with activate_below=True (Hand Pinch Mode)."""
    # engage_ratio = 0.28, release_ratio = 0.40, 2 debounce frames
    gate = HysteresisGate(
        low_threshold=0.28,
        high_threshold=0.40,
        activate_below=True,
        consecutive_frames_to_activate=2,
        consecutive_frames_to_deactivate=2,
    )
    assert not gate.is_active

    # 1 frame below threshold -> should not engage yet (needs 2)
    assert not gate.update(0.25)
    assert not gate.is_active

    # 2nd frame below threshold -> should engage!
    assert gate.update(0.24)
    assert gate.is_active

    # In deadband between low and high (0.35) -> remains active
    assert gate.update(0.35)
    assert gate.is_active

    # 1 frame above high threshold (0.42) -> should not release yet (needs 2)
    assert gate.update(0.42)
    assert gate.is_active

    # 2nd frame above high threshold -> releases!
    assert not gate.update(0.45)
    assert not gate.is_active


def test_hysteresis_gate_activate_above() -> None:
    """Verify Schmitt trigger with activate_below=False (Blink Mode closure)."""
    # close_threshold = 0.55, open_threshold = 0.35
    gate = HysteresisGate(
        low_threshold=0.35,
        high_threshold=0.55,
        activate_below=False,
        consecutive_frames_to_activate=1,
        consecutive_frames_to_deactivate=1,
    )
    assert not gate.is_active

    # Below close threshold -> inactive
    assert not gate.update(0.40)

    # Above close threshold -> engages immediately
    assert gate.update(0.60)
    assert gate.is_active

    # Between open and close -> remains active
    assert gate.update(0.45)
    assert gate.is_active

    # Below open threshold -> releases immediately
    assert not gate.update(0.30)
    assert not gate.is_active


def test_extract_head_euler_deg() -> None:
    """Verify Euler decomposition gives consistent pitch and yaw angles."""
    # Identity matrix: 0 pitch, 0 yaw, 0 roll
    ident = np.eye(4, dtype=np.float32)
    pitch, yaw, roll = extract_head_euler_deg(ident)
    assert abs(pitch) < 1e-3
    assert abs(yaw) < 1e-3
    assert abs(roll) < 1e-3

    # Rotation by -25 degrees around X-axis (looking down)
    rad = math.radians(-25.0)
    Rx = np.eye(4, dtype=np.float32)
    Rx[1, 1] = math.cos(rad)
    Rx[1, 2] = -math.sin(rad)
    Rx[2, 1] = math.sin(rad)
    Rx[2, 2] = math.cos(rad)

    pitch_down, _, _ = extract_head_euler_deg(Rx)
    assert pitch_down < 0.0
    assert abs(pitch_down - (-25.0)) < 1.0


def test_select_primary_subject_index() -> None:
    """Verify selection of largest subject bounding box."""
    assert select_primary_subject_index([]) == -1

    # Single subject
    p1 = MagicMock(x=0.1, y=0.1)
    p2 = MagicMock(x=0.2, y=0.2)
    assert select_primary_subject_index([[p1, p2]]) == 0

    # Two subjects: box 0 is small (0.1 x 0.1 = 0.01), box 1 is larger (0.4 x 0.4 = 0.16)
    box0 = [MagicMock(x=0.1, y=0.1), MagicMock(x=0.2, y=0.2)]
    box1 = [MagicMock(x=0.2, y=0.2), MagicMock(x=0.6, y=0.6)]
    assert select_primary_subject_index([box0, box1]) == 1
