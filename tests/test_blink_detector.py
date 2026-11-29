"""Unit tests for Blink Mode duration FSM, head-pose suppression, and FaceLandmarker integration."""

from dataclasses import dataclass

from glidescroll.core.models import BlinkConfig
from glidescroll.vision.blink_detector import BlinkDetector, BlinkFSM, compute_bilateral_blink_score


def test_single_natural_blink_ignored() -> None:
    """Verify that a single natural blink (150 ms) without a follow-up is ignored."""
    fsm = BlinkFSM(BlinkConfig())

    # Eyes open at t=1000
    cmd, supp, _ = fsm.update(0.1, 1000)
    assert cmd is None

    # Eyes close at t=1033 (closure = 0.8 >= 0.55)
    fsm.update(0.8, 1033)

    # Eyes open at t=1183 (150 ms duration)
    cmd, supp, label = fsm.update(0.1, 1183)
    assert cmd is None
    assert "Armed for 2nd" in label or "Natural Blink" in label

    # Wait 600 ms (> 500 ms double_blink_window)
    cmd2, _, label2 = fsm.update(0.1, 1800)
    assert cmd2 is None
    assert "Natural Blink [Ignored]" in label2


def test_quick_double_blink_scrolls_up() -> None:
    """Verify two quick blinks within 500 ms trigger Scroll Up."""
    fsm = BlinkFSM(BlinkConfig())

    # Blink 1: 1033 to 1183 (150 ms)
    fsm.update(0.8, 1033)
    fsm.update(0.1, 1183)

    # Eyes open for 150 ms (t=1333)
    fsm.update(0.1, 1333)

    # Blink 2: 1350 to 1500 (150 ms)
    fsm.update(0.8, 1350)
    cmd, supp, label = fsm.update(0.1, 1500)

    assert cmd == "up"
    assert supp is False
    assert "Scroll Up" in label


def test_slow_blink_scrolls_down() -> None:
    """Verify a deliberate slow blink (400 ms) triggers Scroll Down immediately."""
    fsm = BlinkFSM(BlinkConfig())

    # Eyes close at t=1000
    fsm.update(0.85, 1000)

    # Eyes stay closed for 400 ms
    fsm.update(0.85, 1200)

    # Eyes open at t=1400 (400 ms total)
    cmd, supp, label = fsm.update(0.15, 1400)

    assert cmd == "down"
    assert supp is False
    assert "Scroll Down" in label


def test_resting_eyes_ignored() -> None:
    """Verify extended eye closure (> 750 ms) does not trigger any scroll."""
    fsm = BlinkFSM(BlinkConfig(long_close_ignore_ms=750))

    # Eyes close at t=1000
    fsm.update(0.9, 1000)
    fsm.update(0.9, 1500)

    # Eyes open at t=1900 (900 ms total)
    cmd, supp, label = fsm.update(0.1, 1900)

    assert cmd is None
    assert "Resting Eyes" in label


def test_head_pose_downward_suppression() -> None:
    """Verify looking down at the keyboard suppresses blink commands."""
    fsm = BlinkFSM(BlinkConfig(max_down_pitch_deg=18.0))

    # Head tilted down at -25 degrees
    fsm.update(0.9, 1000, pitch_deg=-25.0)
    fsm.update(0.9, 1400, pitch_deg=-25.0)

    # Eyes open
    cmd, supp, label = fsm.update(0.1, 1450, pitch_deg=-25.0)

    assert cmd is None
    assert supp is True
    assert "Suppressed" in label


def test_cooldown_lockout() -> None:
    """Verify blinks during the 400 ms cooldown period are locked out."""
    fsm = BlinkFSM(BlinkConfig(cooldown_ms=400))

    # Trigger slow blink down at t=1400
    fsm.update(0.8, 1000)
    cmd1, _, _ = fsm.update(0.1, 1400)
    assert cmd1 == "down"

    # Attempt another quick blink during cooldown (t=1500 to 1650, delta from 1400 is 250 ms < 400 ms)
    fsm.update(0.8, 1500)
    cmd2, _, label2 = fsm.update(0.1, 1650)

    assert cmd2 is None
    assert "Cooldown" in label2


def test_blink_detector_lifecycle() -> None:
    """Verify BlinkDetector loads and unloads cleanly."""
    detector = BlinkDetector()
    assert not detector.is_loaded

    detector.load()
    assert detector.is_loaded

    detector.close()
    assert not detector.is_loaded


def test_blink_laptop_posture_pitch_tolerance_and_slow_range() -> None:
    """Verify normal laptop viewing pitch (-15 to -22 deg) works while keyboard gaze (-32 deg) suppresses."""
    fsm = BlinkFSM(BlinkConfig())  # Default max_down_pitch_deg=28.0, slow_blink_max_ms=850

    # Normal MacBook posture (-18 deg and -22 deg) must NOT suppress a slow 700 ms blink
    fsm.update(0.85, 1000, pitch_deg=-18.0)
    fsm.update(0.85, 1350, pitch_deg=-22.0)
    cmd, supp, label = fsm.update(0.15, 1700, pitch_deg=-18.0)

    assert cmd == "down"
    assert supp is False
    assert "Scroll Down" in label

    # Clear downward keyboard glance (-32 deg) MUST suppress
    fsm.update(0.90, 2500, pitch_deg=-32.0)
    cmd_supp, supp2, label2 = fsm.update(0.10, 2900, pitch_deg=-32.0)
    assert cmd_supp is None
    assert supp2 is True
    assert "Suppressed" in label2


@dataclass
class _MeshPt:
    x: float
    y: float


def _make_eye_landmarks(left_ear: float, right_ear: float) -> list[_MeshPt]:
    pts = [_MeshPt(0.5, 0.5) for _ in range(400)]
    # Left eye horizontal corners (33, 133), vertical (159, 145)
    pts[33] = _MeshPt(0.30, 0.40)
    pts[133] = _MeshPt(0.40, 0.40)
    pts[159] = _MeshPt(0.35, 0.40 - (0.10 * left_ear) / 2.0)
    pts[145] = _MeshPt(0.35, 0.40 + (0.10 * left_ear) / 2.0)

    # Right eye horizontal corners (362, 263), vertical (386, 374)
    pts[362] = _MeshPt(0.60, 0.40)
    pts[263] = _MeshPt(0.70, 0.40)
    pts[386] = _MeshPt(0.65, 0.40 - (0.10 * right_ear) / 2.0)
    pts[374] = _MeshPt(0.65, 0.40 + (0.10 * right_ear) / 2.0)
    return pts


def test_compute_bilateral_blink_score_ear_fusion_and_wink_rejection() -> None:
    """Verify EAR fusion catches dim-light bilateral blinks while rejecting single-eye winks."""
    # Dim-light muted blendshapes (0.45 / 0.48) with closed geometric eyes (EAR=0.10)
    closed_landmarks = _make_eye_landmarks(left_ear=0.10, right_ear=0.10)
    score_closed = compute_bilateral_blink_score(closed_landmarks, 0.45, 0.48)
    assert score_closed >= 0.80

    # Open eyes (EAR=0.28, low blendshapes)
    open_landmarks = _make_eye_landmarks(left_ear=0.28, right_ear=0.28)
    score_open = compute_bilateral_blink_score(open_landmarks, 0.08, 0.10)
    assert score_open < 0.20

    # Single-eye wink (left closed, right open) -> rejected
    wink_landmarks = _make_eye_landmarks(left_ear=0.10, right_ear=0.28)
    score_wink = compute_bilateral_blink_score(wink_landmarks, 0.85, 0.08)
    assert score_wink < 0.20
