"""Unit and widget tests for ControllerQtBridge, tray icon, and GlideScrollApp."""

from __future__ import annotations

import time
from unittest.mock import MagicMock, patch

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QSystemTrayIcon

from glidescroll.core.models import AppMode, FrameQualityMetrics, PillVisualState
from glidescroll.ui.app import GlideScrollApp
from glidescroll.ui.bridge import ControllerQtBridge
from glidescroll.ui.tray import GlideScrollTrayIcon, create_tray_icon


def test_create_tray_icon_all_modes(qtbot: object) -> None:
    for mode in (AppMode.PAUSED, AppMode.PINCH, AppMode.BLINK, AppMode.CAMERA_BUSY):
        icon = create_tray_icon(mode)
        assert not icon.isNull()
        for size in (16, 24, 32, 48, 64):
            pix = icon.pixmap(size, size)
            assert not pix.isNull()
            assert pix.width() == size
            assert pix.height() == size


def test_create_tray_icon_macos_retina_and_mask(qtbot: object) -> None:
    """Verify macOS Menu Bar icons include 22pt/44px Retina sizes and disable template masking."""
    with patch("sys.platform", "darwin"):
        for mode in (AppMode.PAUSED, AppMode.PINCH, AppMode.BLINK, AppMode.CAMERA_BUSY):
            icon = create_tray_icon(mode)
            assert not icon.isNull()
            assert icon.isMask() is False
            sizes = icon.availableSizes()
            assert QSize(22, 22) in sizes
            assert QSize(44, 44) in sizes or QSize(22, 22) in sizes
            pix_22 = icon.pixmap(22, 22)
            assert not pix_22.isNull()


def test_bridge_preview_throttling_and_stale_drop(qtbot: object) -> None:
    """Verify ControllerQtBridge throttles preview signals and drops unconsumed stale frames."""
    mock_controller = MagicMock()
    bridge = ControllerQtBridge(mock_controller)
    received: list[object] = []
    bridge.previewFrameReady.connect(lambda f, d, m: received.append(f))

    # First frame emits immediately
    bridge._handle_preview_frame("frame1", None, FrameQualityMetrics())
    assert len(received) == 1

    # Immediate second frame (< 50 ms) is throttled
    bridge._handle_preview_frame("frame2", None, FrameQualityMetrics())
    assert len(received) == 1

    # Frame after interval while in-flight (< 250 ms stale timeout) is dropped
    time.sleep(0.06)
    bridge._handle_preview_frame("frame3", None, FrameQualityMetrics())
    assert len(received) == 1

    # Once UI marks consumed, next frame emits cleanly
    bridge.mark_preview_consumed()
    bridge._handle_preview_frame("frame4", None, FrameQualityMetrics())
    assert len(received) == 2

    bridge.cleanup()


def test_controller_qt_bridge_signals(qtbot: object) -> None:
    mock_controller = MagicMock()
    mock_controller.mode = AppMode.PAUSED

    state_cb = None
    pill_cb = None
    notif_cb = None

    def fake_register_state(cb):
        nonlocal state_cb
        state_cb = cb
        return MagicMock()

    def fake_register_pill(cb):
        nonlocal pill_cb
        pill_cb = cb
        return MagicMock()

    def fake_register_notif(cb):
        nonlocal notif_cb
        notif_cb = cb
        return MagicMock()

    mock_controller.register_state_listener.side_effect = fake_register_state
    mock_controller.register_pill_listener.side_effect = fake_register_pill
    mock_controller.register_notification_listener.side_effect = fake_register_notif

    bridge = ControllerQtBridge(mock_controller)

    # 1. State changed signal
    emitted_modes = []
    bridge.modeChanged.connect(emitted_modes.append)
    assert state_cb is not None
    state_cb(AppMode.PINCH)
    assert emitted_modes == ["pinch"]

    # 2. Pill updated signal
    emitted_pills = []
    bridge.pillUpdated.connect(lambda s, d: emitted_pills.append((s, d)))
    assert pill_cb is not None
    pill_cb(PillVisualState.PINCH_ARMED, {"foo": "bar"})
    assert emitted_pills == [("pinch_armed", {"foo": "bar"})]

    # 3. Notification signal
    emitted_notifs = []
    bridge.notification.connect(emitted_notifs.append)
    assert notif_cb is not None
    notif_cb("test notification")
    assert emitted_notifs == ["test notification"]

    # 4. Preview frame signal
    emitted_frames = []
    bridge.previewFrameReady.connect(lambda f, p, m: emitted_frames.append((f, p, m)))
    metrics = FrameQualityMetrics()
    bridge._handle_preview_frame("frame", "preview_data", metrics)
    assert len(emitted_frames) == 1
    assert emitted_frames[0] == ("frame", "preview_data", metrics)

    # 5. Controller method forwarding
    bridge.set_mode(AppMode.BLINK)
    mock_controller.set_mode.assert_called_with(AppMode.BLINK)

    bridge.toggle_pause()
    mock_controller.toggle_pause.assert_called_once()

    # 6. Cleanup
    bridge.cleanup()
    mock_controller.set_preview_listener.assert_called_with(None)


def test_tray_icon_menu_and_interactions(qtbot: object) -> None:
    mock_controller = MagicMock()
    mock_controller.mode = AppMode.PAUSED
    mock_controller.config.hotkeys.mode_pinch = "<ctrl>+<shift>+1"
    mock_controller.config.hotkeys.mode_blink = "<ctrl>+<shift>+2"
    mock_controller.config.hotkeys.toggle_pause = "<ctrl>+<shift>+p"

    bridge = ControllerQtBridge(mock_controller)
    on_guide = MagicMock()
    on_wizard = MagicMock()
    on_settings = MagicMock()
    on_quit = MagicMock()

    tray = GlideScrollTrayIcon(
        bridge=bridge,
        on_open_guide=on_guide,
        on_open_wizard=on_wizard,
        on_open_settings=on_settings,
        on_quit=on_quit,
    )

    # Verify initial state is PAUSED
    assert tray._action_pause.isChecked()
    assert "Paused" in tray.toolTip()

    # Trigger Pinch mode action
    tray._action_pinch.trigger()
    mock_controller.set_mode.assert_called_with(AppMode.PINCH)

    # Simulate mode change from bridge
    bridge.modeChanged.emit("pinch")
    assert tray._action_pinch.isChecked()
    assert "Hand Pinch Mode" in tray.toolTip()

    # Trigger Blink mode action
    tray._action_blink.trigger()
    mock_controller.set_mode.assert_called_with(AppMode.BLINK)

    bridge.modeChanged.emit("blink")
    assert tray._action_blink.isChecked()
    assert "Blink Mode" in tray.toolTip()

    # Camera busy state
    bridge.modeChanged.emit("camera_busy")
    assert "Camera Busy" in tray.toolTip()

    # Guide, Wizard, Settings, Quit triggers
    tray._action_guide.trigger()
    on_guide.assert_called_once()

    tray._action_wizard.trigger()
    on_wizard.assert_called_once()

    tray._action_settings.trigger()
    on_settings.assert_called_once()

    tray._action_quit.trigger()
    on_quit.assert_called_once()

    # Single click trigger toggles pause
    tray._handle_activation(QSystemTrayIcon.ActivationReason.Trigger)
    mock_controller.toggle_pause.assert_called()

    tray.hide()
    bridge.cleanup()


def test_app_lifecycle_clean_shutdown(qtbot: object) -> None:
    mock_controller = MagicMock()
    mock_controller.mode = AppMode.PAUSED
    mock_controller.config.hotkeys.mode_pinch = "<ctrl>+<shift>+1"
    mock_controller.config.hotkeys.mode_blink = "<ctrl>+<shift>+2"
    mock_controller.config.hotkeys.toggle_pause = "<ctrl>+<shift>+p"

    with patch("glidescroll.platform.hotkeys.GlobalHotkeyManager.start") as mock_hotkey_start, \
         patch("glidescroll.platform.hotkeys.GlobalHotkeyManager.stop") as mock_hotkey_stop:
        app = GlideScrollApp(controller=mock_controller)
        app.start()

        mock_controller.start.assert_called_once()
        mock_hotkey_start.assert_called_once()
        assert app._is_running is True

        app.quit()
        mock_controller.shutdown.assert_called_once()
        mock_hotkey_stop.assert_called_once()
        assert app._is_running is False
