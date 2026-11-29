"""Unit and widget tests for StatusPillWidget."""

from __future__ import annotations

import sys
from unittest.mock import MagicMock, patch

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication

from glidescroll.core.models import PillVisualState
from glidescroll.ui.status_pill import StatusPillWidget, configure_macos_overlay_window


def test_status_pill_window_flags(qtbot: object) -> None:
    pill = StatusPillWidget(corner="bottom_right", always_show_pill=True)
    flags = pill.windowFlags()

    assert bool(flags & Qt.WindowType.FramelessWindowHint)
    assert bool(flags & Qt.WindowType.WindowStaysOnTopHint)
    if sys.platform == "darwin":
        assert (flags & Qt.WindowType.WindowType_Mask) != Qt.WindowType.Tool
    else:
        assert (flags & Qt.WindowType.WindowType_Mask) == Qt.WindowType.Tool
    assert bool(flags & Qt.WindowType.WindowTransparentForInput)
    assert bool(flags & Qt.WindowType.WindowDoesNotAcceptFocus)

    assert pill.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert pill.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    assert pill.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    pill.close()


def test_status_pill_macos_window_flags_and_native_nswindow(qtbot: object) -> None:
    """Verify macOS omits Qt.Tool and configures native NSWindow overlay attributes."""
    with patch("sys.platform", "darwin"):
        pill = StatusPillWidget(corner="bottom_right", always_show_pill=True)
        flags = pill.windowFlags()
        assert bool(flags & Qt.WindowType.FramelessWindowHint)
        assert bool(flags & Qt.WindowType.WindowStaysOnTopHint)
        assert (flags & Qt.WindowType.WindowType_Mask) != Qt.WindowType.Tool
        assert bool(flags & Qt.WindowType.WindowDoesNotAcceptFocus)
        pill.close()

        # Offscreen guard returns False without crashing
        with patch.object(QGuiApplication, "platformName", return_value="offscreen"):
            assert configure_macos_overlay_window(12345) is False

        # Mocked AppKit / objc under cocoa QPA configures NSWindow cleanly
        mock_ns_window = MagicMock()
        mock_ns_view = MagicMock()
        mock_ns_view.window.return_value = mock_ns_window

        mock_objc = MagicMock()
        mock_objc.objc_object.return_value = mock_ns_view

        mock_appkit = MagicMock()
        mock_appkit.NSFloatingWindowLevel = 3
        mock_appkit.NSWindowCollectionBehaviorCanJoinAllSpaces = 1 << 0
        mock_appkit.NSWindowCollectionBehaviorFullScreenAuxiliary = 1 << 8
        mock_appkit.NSWindowCollectionBehaviorStationary = 1 << 4

        with (
            patch.object(QGuiApplication, "platformName", return_value="cocoa"),
            patch.dict(sys.modules, {"AppKit": mock_appkit, "objc": mock_objc}),
        ):
            assert configure_macos_overlay_window(99999) is True

        mock_objc.objc_object.assert_called_once_with(c_void_p=99999)
        mock_ns_window.setHidesOnDeactivate_.assert_called_once_with(False)
        mock_ns_window.setLevel_.assert_called_once_with(3)
        expected_behavior = (
            mock_appkit.NSWindowCollectionBehaviorCanJoinAllSpaces
            | mock_appkit.NSWindowCollectionBehaviorFullScreenAuxiliary
            | mock_appkit.NSWindowCollectionBehaviorStationary
        )
        mock_ns_window.setCollectionBehavior_.assert_called_once_with(expected_behavior)
        mock_ns_window.setIgnoresMouseEvents_.assert_called_once_with(True)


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
