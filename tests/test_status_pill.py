"""Unit and widget tests for StatusPillWidget."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication

from glidescroll.core.models import PillVisualState
from glidescroll.ui.status_pill import StatusPillWidget


def test_status_pill_window_flags(qtbot: object) -> None:
    pill = StatusPillWidget(corner="bottom_right", always_show_pill=True)
    flags = pill.windowFlags()

    assert bool(flags & Qt.WindowType.FramelessWindowHint)
    assert bool(flags & Qt.WindowType.WindowStaysOnTopHint)
    assert bool(flags & Qt.WindowType.Tool)
    assert bool(flags & Qt.WindowType.WindowTransparentForInput)
    assert bool(flags & Qt.WindowType.WindowDoesNotAcceptFocus)

    assert pill.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert pill.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    assert pill.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    pill.close()


def test_status_pill_corner_repositioning(qtbot: object) -> None:
    pill = StatusPillWidget(corner="bottom_right", always_show_pill=True)
    screen = pill.screen() or QGuiApplication.primaryScreen()
    assert screen is not None
    geo = screen.availableGeometry()

    # Top-Left
    pill.set_corner("top_left")
    assert pill.x() == geo.left() + 24
    assert pill.y() == geo.top() + 24

    # Top-Right
    pill.set_corner("top_right")
    assert pill.x() == geo.right() - pill.width() - 24
    assert pill.y() == geo.top() + 24

    # Bottom-Left
    pill.set_corner("bottom_left")
    assert pill.x() == geo.left() + 24
    assert pill.y() == geo.bottom() - pill.height() - 24

    # Bottom-Right
    pill.set_corner("bottom_right")
    assert pill.x() == geo.right() - pill.width() - 24
    assert pill.y() == geo.bottom() - pill.height() - 24

    pill.close()


def test_status_pill_all_7_states_rendering(qtbot: object) -> None:
    pill = StatusPillWidget(corner="bottom_right", always_show_pill=True)
    pill.show()

    all_states = [
        (PillVisualState.PINCH_ARMED, {}),
        (PillVisualState.PINCH_SCROLLING, {"intensity": 0.8, "direction": "down"}),
        (PillVisualState.PINCH_SCROLLING, {"intensity": 0.5, "direction": "up"}),
        (PillVisualState.BLINK_ARMED, {}),
        (PillVisualState.BLINK_TRIGGERED, {"direction": "down"}),
        (PillVisualState.BLINK_SUPPRESSED, {}),
        (PillVisualState.CAMERA_BUSY, {"reason": "Device in use"}),
        (PillVisualState.PAUSED, {}),
    ]

    for state, data in all_states:
        pill.update_state(state, data)
        assert pill.visual_state == state
        # Force a repaint to verify custom paintEvent
        pill.repaint()

    pill.close()


def test_status_pill_pulse_and_flash_timers(qtbot: object) -> None:
    pill = StatusPillWidget(corner="bottom_right", always_show_pill=True)

    # Pinch scrolling activates pulse timer
    pill.update_state(PillVisualState.PINCH_SCROLLING, {"intensity": 1.0, "direction": "down"})
    assert pill._pulse_timer.isActive()

    # Switching to armed stops pulse timer
    pill.update_state(PillVisualState.PINCH_ARMED)
    assert not pill._pulse_timer.isActive()

    # Blink triggered starts flash timer and reverts upon timeout
    pill.update_state(PillVisualState.BLINK_TRIGGERED, {"direction": "up"})
    assert pill.visual_state == PillVisualState.BLINK_TRIGGERED
    assert pill._flash_timer.isActive()

    # Simulate flash timeout
    pill._on_flash_timeout()
    assert pill.visual_state == PillVisualState.BLINK_ARMED

    pill.close()


def test_status_pill_paused_hidden_by_default(qtbot: object) -> None:
    pill = StatusPillWidget(corner="bottom_right", always_show_pill=False)

    # Armed -> shown
    pill.update_state(PillVisualState.PINCH_ARMED)
    assert pill.isVisible()

    # Paused -> hidden
    pill.update_state(PillVisualState.PAUSED)
    assert not pill.isVisible()

    pill.close()
