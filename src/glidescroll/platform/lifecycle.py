"""OS lifecycle monitoring, sleep/wake recovery, display changes, and camera busy resilience."""

from __future__ import annotations

import logging
import sys
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import (
    QAbstractNativeEventFilter,
    QByteArray,
    QObject,
    QTimer,
)
from PySide6.QtGui import QGuiApplication, QScreen

from glidescroll.core.models import AppMode
from glidescroll.platform.hotkeys import is_accessibility_trusted

if TYPE_CHECKING:
    from glidescroll.core.controller import GlideScrollController
    from glidescroll.ui.bridge import ControllerQtBridge
    from glidescroll.ui.status_pill import StatusPillWidget
    from glidescroll.ui.tray import GlideScrollTrayIcon

logger = logging.getLogger(__name__)


class WindowsPowerEventFilter(QAbstractNativeEventFilter):
    """Native Win32 event filter capturing WM_POWERBROADCAST for instant sleep/wake response."""

    def __init__(
        self,
        on_suspend: Callable[[], None],
        on_resume: Callable[[], None],
    ) -> None:
        super().__init__()
        self._on_suspend = on_suspend
        self._on_resume = on_resume

    def nativeEventFilter(
        self,
        event_type: QByteArray | bytes | bytearray | memoryview,
        message: int | Any,
    ) -> tuple[bool, int]:
        if sys.platform != "win32":
            return False, 0

        # Qt returns b"windows_generic_MSG" on Windows
        try:
            if isinstance(event_type, QByteArray):
                type_bytes = bytes(event_type.data())
            elif isinstance(event_type, (bytes, bytearray, memoryview)):
                type_bytes = bytes(event_type)
            else:
                type_bytes = str(event_type).encode("utf-8")

            if b"windows_generic_MSG" in type_bytes:
                import ctypes
                from ctypes import wintypes

                class MSG(ctypes.Structure):
                    _fields_ = [
                        ("hwnd", wintypes.HWND),
                        ("message", wintypes.UINT),
                        ("wParam", wintypes.WPARAM),
                        ("lParam", wintypes.LPARAM),
                        ("time", wintypes.DWORD),
                        ("pt", wintypes.POINT),
                    ]

                msg = MSG.from_address(int(message))
                # WM_POWERBROADCAST = 0x0218
                if msg.message == 0x0218:
                    # PBT_APMSUSPEND = 0x0004
                    if msg.wParam == 0x0004:
                        logger.info("Win32 PBT_APMSUSPEND detected.")
                        self._on_suspend()
                    # PBT_APMRESUMESUSPEND = 0x0007, PBT_APMRESUMEAUTOMATIC = 0x0012
                    elif msg.wParam in (0x0007, 0x0012):
                        logger.info("Win32 PBT_APMRESUME detected.")
                        self._on_resume()
        except Exception as exc:
            logger.debug("Error processing native power event: %s", exc)

        return False, 0


class SystemLifecycleMonitor(QObject):
    """Monitors OS sleep/wake cycles, multi-monitor display changes, and CAMERA_BUSY recovery."""

    def __init__(
        self,
        controller: GlideScrollController,
        bridge: ControllerQtBridge,
        pill: StatusPillWidget | None = None,
        tray: GlideScrollTrayIcon | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._controller = controller
        self._bridge = bridge
        self._pill = pill
        self._tray = tray

        self._resume_mode: AppMode | None = None
        self._last_heartbeat: float = time.monotonic()

        # 1. Native Windows Power Filter
        self._native_filter: WindowsPowerEventFilter | None = None
        qapp = QGuiApplication.instance()
        if qapp is not None and sys.platform == "win32":
            try:
                self._native_filter = WindowsPowerEventFilter(
                    on_suspend=self._handle_suspend,
                    on_resume=self._handle_resume,
                )
                qapp.installNativeEventFilter(self._native_filter)
            except Exception as exc:
                logger.debug("Failed to install native power filter: %s", exc)

        # 2. Cross-Platform Heartbeat Watchdog for Sleep/Wake Detection
        self._heartbeat_timer = QTimer(self)
        self._heartbeat_timer.setInterval(2000)  # Check every 2s
        self._heartbeat_timer.timeout.connect(self._check_heartbeat)
        self._heartbeat_timer.start()

        # 3. Screen and Display Geometry Watchdog
        self._subscribed_screens: list[QScreen] = []
        qgui = QGuiApplication.instance()
        if isinstance(qgui, QGuiApplication):
            qgui.screenAdded.connect(self._handle_screen_added)
            qgui.screenRemoved.connect(self._handle_screen_removed)
            for screen in QGuiApplication.screens():
                self._subscribe_screen(screen)

        # 4. Camera Busy Auto-Recovery Timer (5-second re-probe)
        self._camera_busy_timer = QTimer(self)
        self._camera_busy_timer.setInterval(5000)
        self._camera_busy_timer.timeout.connect(self._reprobe_camera)

        # 5. Mode change observation
        self._bridge.modeChanged.connect(self._handle_mode_changed)

    def set_pill(self, pill: StatusPillWidget | None) -> None:
        """Update pill reference for screen repositioning."""
        self._pill = pill

    def set_tray(self, tray: GlideScrollTrayIcon | None) -> None:
        """Update tray reference."""
        self._tray = tray

    def _subscribe_screen(self, screen: QScreen) -> None:
        if screen not in self._subscribed_screens:
            self._subscribed_screens.append(screen)
            screen.geometryChanged.connect(self._handle_display_change)
            screen.availableGeometryChanged.connect(self._handle_display_change)

    def _handle_screen_added(self, screen: QScreen) -> None:
        logger.info("Screen connected: %s", screen.name())
        self._subscribe_screen(screen)
        self._handle_display_change()

    def _handle_screen_removed(self, screen: QScreen) -> None:
        logger.info("Screen removed: %s", screen.name())
        if screen in self._subscribed_screens:
            self._subscribed_screens.remove(screen)
        self._handle_display_change()

    def _handle_display_change(self) -> None:
        """Re-anchor StatusPillWidget on screen resolution/DPI/taskbar changes."""
        logger.debug("Display geometry changed. Re-anchoring StatusPillWidget.")
        if self._pill is not None:
            self._pill.reposition_to_corner()

    def _check_heartbeat(self) -> None:
        """Detect OS sleep/wake when clock delta exceeds 6 seconds."""
        now = time.monotonic()
        delta = now - self._last_heartbeat
        self._last_heartbeat = now

        if delta > 6.0:
            logger.info("Sleep gap of %.2fs detected via heartbeat watchdog. Resuming...", delta)
            self._handle_resume()

    def _handle_suspend(self) -> None:
        """Release hardware immediately prior to sleep."""
        current = self._controller.mode
        if current in (AppMode.PINCH, AppMode.BLINK):
            self._resume_mode = current
            logger.info("System suspending. Releasing camera and setting mode to PAUSED.")
            self._controller.set_mode(AppMode.PAUSED)

    def _handle_resume(self) -> None:
        """Schedule safe camera re-opening after wake."""
        if self._resume_mode is not None:
            mode_to_restore = self._resume_mode
            self._resume_mode = None
            logger.info("Restoring active mode %s after 1.5s hardware stabilization delay.", mode_to_restore.value)
            QTimer.singleShot(1500, lambda: self._controller.set_mode(mode_to_restore))

    def _handle_mode_changed(self, mode_str: str) -> None:
        """Handle CAMERA_BUSY timer and macOS accessibility checks."""
        if mode_str == AppMode.CAMERA_BUSY.value:
            if not self._camera_busy_timer.isActive():
                logger.info("Entering CAMERA_BUSY state. Scheduling 5s re-probe timer.")
                self._camera_busy_timer.start()
        else:
            if self._camera_busy_timer.isActive():
                self._camera_busy_timer.stop()

        # macOS mid-session Accessibility check
        if mode_str in (AppMode.PINCH.value, AppMode.BLINK.value):
            if sys.platform == "darwin" and not is_accessibility_trusted():
                warn_msg = (
                    "macOS Accessibility permission is missing. Clicks and scrolls will be blocked. "
                    "Open System Settings -> Privacy & Security -> Accessibility to grant permission."
                )
                logger.warning(warn_msg)
                self._bridge.report_permission_warning(warn_msg)

    def _reprobe_camera(self) -> None:
        """Check if camera has become available after being in CAMERA_BUSY."""
        if self._controller.mode != AppMode.CAMERA_BUSY:
            self._camera_busy_timer.stop()
            return

        cam_idx = self._controller.config.general.camera_index
        logger.debug("Re-probing camera index %d after contention...", cam_idx)

        # Attempt quick non-intrusive probe
        try:
            import cv2

            cap = cv2.VideoCapture(cam_idx)
            if cap.isOpened():
                ret, _ = cap.read()
                cap.release()
                if ret:
                    logger.info("Camera %d became available again! Resuming previous mode.", cam_idx)
                    self._camera_busy_timer.stop()
                    self._controller.toggle_pause()
                    return
        except Exception as exc:
            logger.debug("Camera probe failed: %s", exc)

    def cleanup(self) -> None:
        """Clean up timers and native event filters."""
        self._heartbeat_timer.stop()
        self._camera_busy_timer.stop()

        qapp = QGuiApplication.instance()
        if qapp is not None and self._native_filter is not None:
            try:
                qapp.removeNativeEventFilter(self._native_filter)
            except Exception as exc:
                logger.debug("Error removing native power filter: %s", exc)
            self._native_filter = None
