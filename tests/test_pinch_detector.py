"""Unit tests for Hand Pinch Mode state machine, deadzone, quadratic curve, and grace window."""

from dataclasses import dataclass

from glidescroll.core.models import PinchConfig, ScrollDirection
from glidescroll.vision.pinch_detector import (
    HandPinchDetector,
    PinchStateMachine,
)


@dataclass
class Point:
    x: float
    y: float


def create_hand_landmarks(thumb_dist: float = 0.08, wrist_mid_dist: float = 0.30, center_y: float = 0.5) -> list[Point]:
    """Helper to generate 21 synthetic hand landmarks with precise pinch distance."""
    # 0: Wrist (0.5, center_y + wrist_mid_dist / 2)
    # 9: Middle MCP (0.5, center_y - wrist_mid_dist / 2)
    # 4: Thumb tip (0.5 - thumb_dist / 2, center_y)
    # 8: Index tip (0.5 + thumb_dist / 2, center_y)
    landmarks = [Point(0.5, center_y) for _ in range(21)]
    landmarks[0] = Point(0.5, center_y + wrist_mid_dist / 2.0)
    landmarks[9] = Point(0.5, center_y - wrist_mid_dist / 2.0)
    landmarks[4] = Point(0.5 - thumb_dist / 2.0, center_y)
    landmarks[8] = Point(0.5 + thumb_dist / 2.0, center_y)
    return landmarks


def test_pinch_fsm_engagement_and_release() -> None:
    """Verify Schmitt trigger engages on 2 consecutive frames and releases cleanly."""
    fsm = PinchStateMachine(PinchConfig(engage_ratio=0.28, release_ratio=0.40))

    # Open hand: pinch_dist / palm_dist = 0.15 / 0.30 = 0.50 (above release_ratio)
    open_hand = create_hand_landmarks(thumb_dist=0.15, wrist_mid_dist=0.30)
    res = fsm.process_landmarks(open_hand, 100)
    assert not res.is_grabbed
    assert res.velocity_px_per_sec == 0.0

    # Pinched hand: pinch_dist / palm_dist = 0.06 / 0.30 = 0.20 (below engage_ratio)
    pinched_hand = create_hand_landmarks(thumb_dist=0.06, wrist_mid_dist=0.30)

    # Frame 1: debounce pending
    res1 = fsm.process_landmarks(pinched_hand, 133)
    assert not res1.is_grabbed

    # Frame 2: engaged!
    res2 = fsm.process_landmarks(pinched_hand, 166)
    assert res2.is_grabbed
    assert res2.anchor_y is not None
    assert abs(res2.anchor_y - 0.5) < 0.05

    # Release on open hand (2 frames)
    fsm.process_landmarks(open_hand, 200)
    res_released = fsm.process_landmarks(open_hand, 233)
    assert not res_released.is_grabbed
    assert res_released.anchor_y is None


def test_pinch_deadzone_and_quadratic_velocity() -> None:
    """Verify deadzone produces 0 velocity and excursion ramps quadratically."""
    cfg = PinchConfig(
        deadzone=0.025,
        max_excursion=0.18,
        max_speed_px_per_sec=1800.0,
        direction=ScrollDirection.JOYSTICK.value,
    )
    fsm = PinchStateMachine(cfg)

    # Engage pinch at center_y = 0.50
    pinched = create_hand_landmarks(thumb_dist=0.05, center_y=0.50)
    fsm.process_landmarks(pinched, 100)
    fsm.process_landmarks(pinched, 133)

    # Move hand within deadzone (y = 0.515 -> delta = +0.015 <= 0.025)
    in_deadzone = create_hand_landmarks(thumb_dist=0.05, center_y=0.515)
    res_dz = fsm.process_landmarks(in_deadzone, 166)
    assert res_dz.is_grabbed
    assert res_dz.velocity_px_per_sec == 0.0
    assert res_dz.normalized_intensity == 0.0

    # Move hand down to half excursion: delta = 0.1025 -> (0.1025 - 0.025) / (0.18 - 0.025) = 0.5
    # Feed frames until 1€ filter converges to steady hand position
    half_exc = create_hand_landmarks(thumb_dist=0.05, center_y=0.6025)
    for t_ms in range(200, 1800, 33):
        res_half = fsm.process_landmarks(half_exc, t_ms)

    assert res_half.is_grabbed
    assert abs(res_half.normalized_intensity - 0.5) < 0.05
    # Quadratic: 0.5^2 = 0.25 -> ~450 px/sec
    assert 350.0 <= res_half.velocity_px_per_sec <= 550.0
    assert res_half.direction_sign == 1

    # Move hand up: negative velocity
    up_exc = create_hand_landmarks(thumb_dist=0.05, center_y=0.3975)
    for t_ms in range(1800, 3400, 33):
        res_up = fsm.process_landmarks(up_exc, t_ms)

    assert res_up.velocity_px_per_sec < -300.0
    assert res_up.direction_sign == -1


def test_pinch_direction_toggle_natural() -> None:
    """Verify Natural Drag direction inverts velocity sign."""
    cfg = PinchConfig(direction=ScrollDirection.NATURAL.value)
    fsm = PinchStateMachine(cfg)

    pinched = create_hand_landmarks(thumb_dist=0.05, center_y=0.50)
    fsm.process_landmarks(pinched, 100)
    fsm.process_landmarks(pinched, 133)

    # Pulling hand down in natural mode should scroll up (negative velocity)
    down_hand = create_hand_landmarks(thumb_dist=0.05, center_y=0.65)
    for t_ms in range(166, 300, 33):
        res = fsm.process_landmarks(down_hand, t_ms)

    assert res.velocity_px_per_sec < 0.0
    assert res.direction_sign == -1


def test_pinch_momentary_blur_grace_window() -> None:
    """Verify that brief tracking loss (< 200 ms) preserves grip and expires after 200 ms."""
    fsm = PinchStateMachine(PinchConfig(), tracking_grace_ms=200)

    # Engage pinch at anchor 0.50
    pinched = create_hand_landmarks(thumb_dist=0.05, center_y=0.50)
    fsm.process_landmarks(pinched, 1000)
    fsm.process_landmarks(pinched, 1033)

    # Move hand to produce non-zero velocity
    moved = create_hand_landmarks(thumb_dist=0.05, center_y=0.65)
    for t_ms in range(1066, 1150, 33):
        res_moved = fsm.process_landmarks(moved, t_ms)

    assert res_moved.is_grabbed
    assert res_moved.velocity_px_per_sec > 0.0

    # 1. Landmark dropout at 1180 ms (+30 ms): within 200 ms grace
    res_drop1 = fsm.process_landmarks(None, 1180)
    assert res_drop1.is_grabbed is True
    assert res_drop1.hand_detected is False
    assert res_drop1.velocity_px_per_sec == res_moved.velocity_px_per_sec

    # 2. Landmark dropout at 1280 ms (+130 ms): still within grace
    res_drop2 = fsm.process_landmarks(None, 1280)
    assert res_drop2.is_grabbed is True

    # 3. Landmark dropout at 1390 ms (+240 ms): grace expired!
    res_drop3 = fsm.process_landmarks(None, 1390)
    assert res_drop3.is_grabbed is False
    assert res_drop3.velocity_px_per_sec == 0.0
    assert res_drop3.anchor_y is None


def test_hand_pinch_detector_lifecycle() -> None:
    """Verify HandPinchDetector loads and unloads cleanly."""
    detector = HandPinchDetector()
    assert not detector.is_loaded

    # Load with cached model
    detector.load()
    assert detector.is_loaded

    # Unload
    detector.close()
    assert not detector.is_loaded
