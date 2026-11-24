"""Unit tests for SystemLifecycleMonitor, sleep/wake recovery, and display resilience."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from glidescroll.core.models import AppMode
from glidescroll.platform.lifecycle import SystemLifecycleMonitor
from glidescroll.ui.bridge import ControllerQtBridge


def test_lifecycle_display_change_repositions_pill(qtbot: object) -> None:
    mock_controller = MagicMock()
    mock_controller.mode = AppMode.PAUSED

    bridge = ControllerQtBridge(mock_controller)
    mock_pill = MagicMock()

    monitor = SystemLifecycleMonitor(
        controller=mock_controller,
        bridge=bridge,
        pill=mock_pill,
    )

    monitor._handle_display_change()
    mock_pill.reposition_to_corner.assert_called_once()

    monitor.cleanup()
    bridge.cleanup()


def test_lifecycle_sleep_suspend_and_resume(qtbot: object) -> None:
    mock_controller = MagicMock()
    mock_controller.mode = AppMode.PINCH

    bridge = ControllerQtBridge(mock_controller)
    monitor = SystemLifecycleMonitor(
        controller=mock_controller,
        bridge=bridge,
    )

    # 1. System Suspend
    monitor._handle_suspend()
    mock_controller.set_mode.assert_called_with(AppMode.PAUSED)
    assert monitor._resume_mode == AppMode.PINCH

    # 2. System Resume
    with patch("PySide6.QtCore.QTimer.singleShot") as mock_singleshot:
        monitor._handle_resume()
        assert mock_singleshot.called
        # Execute scheduled restore callback
        restore_cb = mock_singleshot.call_args[0][1]
        restore_cb()
        mock_controller.set_mode.assert_called_with(AppMode.PINCH)

    monitor.cleanup()
    bridge.cleanup()


def test_lifecycle_heartbeat_watchdog(qtbot: object) -> None:
    mock_controller = MagicMock()
    mock_controller.mode = AppMode.PAUSED

    bridge = ControllerQtBridge(mock_controller)
    monitor = SystemLifecycleMonitor(
        controller=mock_controller,
        bridge=bridge,
    )

    # Simulate 8-second sleep gap
    monitor._last_heartbeat = 100.0
    with (
        patch("time.monotonic", return_value=108.5),
        patch.object(monitor, "_handle_resume") as mock_resume,
    ):
        monitor._check_heartbeat()
        mock_resume.assert_called_once()

    monitor.cleanup()
    bridge.cleanup()


def test_lifecycle_camera_busy_timer_and_reprobe(qtbot: object) -> None:
    mock_controller = MagicMock()
    mock_controller.mode = AppMode.CAMERA_BUSY
    mock_controller.config.general.camera_index = 0

    bridge = ControllerQtBridge(mock_controller)
    monitor = SystemLifecycleMonitor(
        controller=mock_controller,
        bridge=bridge,
    )

    # Transition to CAMERA_BUSY starts re-probe timer
    bridge.modeChanged.emit("camera_busy")
    assert monitor._camera_busy_timer.isActive()

    # Re-probe with mock camera success
    mock_cap = MagicMock()
    mock_cap.isOpened.return_value = True
    mock_cap.read.return_value = (True, "frame")

    with patch("cv2.VideoCapture", return_value=mock_cap):
        monitor._reprobe_camera()
        mock_controller.toggle_pause.assert_called_once()
        assert not monitor._camera_busy_timer.isActive()

    # Transition to PAUSED stops re-probe timer
    bridge.modeChanged.emit("paused")
    assert not monitor._camera_busy_timer.isActive()

    monitor.cleanup()
    bridge.cleanup()


def test_lifecycle_darwin_accessibility_check(qtbot: object) -> None:
    mock_controller = MagicMock()
    mock_controller.mode = AppMode.PAUSED

    bridge = ControllerQtBridge(mock_controller)
    perm_cb = MagicMock()
    bridge.permissionWarning.connect(perm_cb)

    monitor = SystemLifecycleMonitor(
        controller=mock_controller,
        bridge=bridge,
    )

    with (
        patch("sys.platform", "darwin"),
        patch("glidescroll.platform.lifecycle.is_accessibility_trusted", return_value=False),
    ):
        bridge.modeChanged.emit("pinch")
        assert perm_cb.called
        assert "Accessibility" in perm_cb.call_args[0][0]

    monitor.cleanup()
    bridge.cleanup()
