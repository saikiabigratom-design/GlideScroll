"""Qt Signal/Slot bridge connecting GlideScrollController to PySide6 UI."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, Signal

from glidescroll.core.models import AppMode, FrameQualityMetrics, PillVisualState

if TYPE_CHECKING:
    from glidescroll.core.controller import GlideScrollController

logger = logging.getLogger(__name__)


class ControllerQtBridge(QObject):
    """Bridges non-Qt thread callbacks from GlideScrollController into queued Qt signals."""

    modeChanged = Signal(str)
    pillUpdated = Signal(str, dict)
    previewFrameReady = Signal(object, object, object)
    cameraBusy = Signal(str)
    notification = Signal(str)
    permissionWarning = Signal(str)

    def __init__(self, controller: GlideScrollController, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._unregisters: list[Callable[[], None]] = []
        self._preview_lock = threading.Lock()
        self._preview_in_flight: bool = False
        self._last_preview_ts: float = 0.0
        self._preview_min_interval: float = 1.0 / 20.0  # ~20 FPS UI preview cap
        self._preview_stale_timeout: float = 0.25

        # Wire controller callbacks to Qt signals
        self._unregisters.append(
            self._controller.register_state_listener(self._handle_state_changed)
        )
        self._unregisters.append(
            self._controller.register_pill_listener(self._handle_pill_updated)
        )
        self._unregisters.append(
            self._controller.register_notification_listener(self._handle_notification)
        )

        # Wire preview frame listener
        self._controller.set_preview_listener(self._handle_preview_frame)

    def ensure_preview_listener(self) -> None:
        """Ensure preview frame callback is registered with the controller."""
        self._controller.set_preview_listener(self._handle_preview_frame)

    @property
    def controller(self) -> GlideScrollController:
        return self._controller

    def set_mode(self, mode: AppMode) -> None:
        """Forward mode change request to controller."""
        self._controller.set_mode(mode)

    def toggle_pause(self) -> None:
        """Forward pause/resume toggle to controller."""
        self._controller.toggle_pause()

    def _handle_state_changed(self, mode: AppMode) -> None:
        self.modeChanged.emit(mode.value)

    def _handle_pill_updated(self, state: PillVisualState, data: dict[str, Any]) -> None:
        self.pillUpdated.emit(state.value, data)

    def _handle_notification(self, msg: str) -> None:
        self.notification.emit(msg)

    def mark_preview_consumed(self) -> None:
        """Mark the latest preview frame as consumed by the UI thread."""
        with self._preview_lock:
            self._preview_in_flight = False

    def _handle_preview_frame(
        self,
        rgb_frame: Any,
        preview_data: Any,
        metrics: FrameQualityMetrics,
    ) -> None:
        now = time.perf_counter()
        with self._preview_lock:
            elapsed = now - self._last_preview_ts
            if elapsed < self._preview_min_interval:
                return
            if self._preview_in_flight and elapsed < self._preview_stale_timeout:
                # Drop stale preview frame while UI is still rendering previous one
                return
            self._preview_in_flight = True
            self._last_preview_ts = now

        safe_frame = rgb_frame.copy() if hasattr(rgb_frame, "copy") else rgb_frame
        self.previewFrameReady.emit(safe_frame, preview_data, metrics)

    def report_camera_busy(self, reason: str) -> None:
        """Emit camera busy notification signal."""
        self.cameraBusy.emit(reason)

    def report_permission_warning(self, warning: str) -> None:
        """Emit permission warning signal."""
        self.permissionWarning.emit(warning)

    def cleanup(self) -> None:
        """Disconnect all registered observer hooks from the controller."""
        for unregister in self._unregisters:
            try:
                unregister()
            except Exception as exc:
                logger.debug("Error unregistering controller listener: %s", exc)
        self._unregisters.clear()
        self._controller.set_preview_listener(None)
