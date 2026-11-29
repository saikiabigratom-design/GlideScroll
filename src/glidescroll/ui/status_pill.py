"""Click-through floating status pill widget displaying engine state and gesture telemetry."""

from __future__ import annotations

import logging
import sys
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import QWidget

from glidescroll.core.models import PillVisualState

logger = logging.getLogger(__name__)


def configure_macos_overlay_window(view_id: int) -> bool:
    """Configure native Cocoa NSWindow flags so the pill stays visible across all Spaces & apps."""
    if sys.platform != "darwin":
        return False

    try:
        platform_name = QGuiApplication.platformName()
        if platform_name in {"offscreen", "minimal"}:
            return False

        import AppKit
        import objc

        ns_view = objc.objc_object(c_void_p=int(view_id))
        ns_window = ns_view.window() if ns_view is not None else None
        if ns_window is None:
            return False

        ns_window.setHidesOnDeactivate_(False)
        ns_window.setLevel_(AppKit.NSFloatingWindowLevel)
        behavior = (
            AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
            | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary
            | AppKit.NSWindowCollectionBehaviorStationary
        )
        ns_window.setCollectionBehavior_(behavior)
        ns_window.setIgnoresMouseEvents_(True)
        return True
    except Exception as exc:
        logger.debug("Failed to configure macOS NSWindow overlay behavior: %s", exc)
        return False


class StatusPillWidget(QWidget):
    """Semi-transparent, always-on-top, click-through corner status overlay."""

    WIDTH = 132
    HEIGHT = 34

    def __init__(
        self,
        corner: str = "bottom_right",
        always_show_pill: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._corner = corner
        self._always_show = always_show_pill
        self._state: PillVisualState = PillVisualState.PAUSED
        self._intensity: float = 0.0
        self._direction: str = ""
        self._anim_phase: float = 0.0

        # Configure click-through, non-focus-stealing window flags.
        # Omit Qt.Tool on macOS because Qt maps Qt.Tool to NSPanel(hidesOnDeactivate=True).
        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        if sys.platform != "darwin":
            flags |= Qt.WindowType.Tool
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self.setFixedSize(self.WIDTH, self.HEIGHT)

        # Flash reversion timer for Blink Triggered (250 ms)
        self._flash_timer = QTimer(self)
        self._flash_timer.setSingleShot(True)
        self._flash_timer.timeout.connect(self._on_flash_timeout)

        # Pulse animation timer for active scrolling
        self._pulse_timer = QTimer(self)
        self._pulse_timer.setInterval(50)  # 20 Hz lightweight pulse
        self._pulse_timer.timeout.connect(self._on_pulse_tick)

        self.reposition_to_corner(self._corner)

    def showEvent(self, event: Any) -> None:
        """Enforce OS-level click-through transparency and overlay persistence upon show."""
        super().showEvent(event)
        self._apply_win32_click_through()
        self._apply_macos_overlay_behavior()

    def _apply_macos_overlay_behavior(self) -> None:
        """Apply native NSWindow overlay attributes on macOS so pill stays above all apps."""
        if sys.platform == "darwin":
            try:
                configure_macos_overlay_window(int(self.winId()))
            except Exception as exc:
                logger.debug("Failed to retrieve winId for macOS overlay behavior: %s", exc)

    def _apply_win32_click_through(self) -> None:
        """Apply WS_EX_TRANSPARENT and WS_EX_NOACTIVATE styles via Win32 user32."""
        if sys.platform == "win32":
            try:
                import ctypes

                hwnd = int(self.winId())
                gwl_exstyle = -20
                ws_ex_transparent = 0x00000020
                ws_ex_noactivate = 0x08000000
                style = ctypes.windll.user32.GetWindowLongW(hwnd, gwl_exstyle)
                ctypes.windll.user32.SetWindowLongW(
                    hwnd, gwl_exstyle, style | ws_ex_transparent | ws_ex_noactivate
                )
            except Exception as exc:
                logger.debug("Failed to set Win32 click-through style: %s", exc)

    @property
    def visual_state(self) -> PillVisualState:
        return self._state

    @property
    def corner(self) -> str:
        return self._corner

    def set_corner(self, corner: str) -> None:
        """Update corner alignment and reposition widget."""
        self._corner = corner
        self.reposition_to_corner(corner)

    def reposition_to_corner(self, corner: str | None = None) -> None:
        """Align widget to specified corner of current screen's available geometry."""
        target_corner = corner or self._corner
        screen = self.screen() or QGuiApplication.primaryScreen()
        if not screen:
            return

        geo = screen.availableGeometry()
        margin = 24
        w = self.width()
        h = self.height()

        if target_corner == "top_left":
            x = geo.left() + margin
            y = geo.top() + margin
        elif target_corner == "top_right":
            x = geo.right() - w - margin
            y = geo.top() + margin
        elif target_corner == "bottom_left":
            x = geo.left() + margin
            y = geo.bottom() - h - margin
        else:  # bottom_right (default)
            x = geo.right() - w - margin
            y = geo.bottom() - h - margin

        # Clamp safely within available display geometry (including Retina displays)
        min_x = geo.left() + margin
        max_x = max(min_x, geo.right() - w - margin)
        min_y = geo.top() + margin
        max_y = max(min_y, geo.bottom() - h - margin)
        x = max(min_x, min(max_x, x))
        y = max(min_y, min(max_y, y))

        self.move(int(x), int(y))

    def update_state(self, state: PillVisualState | str, data: dict[str, Any] | None = None) -> None:
        """Update telemetry data and visual state."""
        info = data or {}
        if isinstance(state, str):
            try:
                self._state = PillVisualState(state)
            except ValueError:
                self._state = PillVisualState.PAUSED
        else:
            self._state = state

        self._intensity = float(info.get("intensity", 0.0))
        self._direction = str(info.get("direction", ""))

        if self._state == PillVisualState.PINCH_SCROLLING:
            if not self._pulse_timer.isActive():
                self._pulse_timer.start()
        else:
            if self._pulse_timer.isActive():
                self._pulse_timer.stop()

        if self._state == PillVisualState.BLINK_TRIGGERED:
            self._flash_timer.start(250)

        # Show or hide based on state and user preference
        if self._state == PillVisualState.PAUSED and not self._always_show:
            if self.isVisible():
                self.hide()
        else:
            if not self.isVisible():
                self.show()
            self.update()

    def _on_flash_timeout(self) -> None:
        """Reset from BLINK_TRIGGERED to BLINK_ARMED after 250 ms flash."""
        if self._state == PillVisualState.BLINK_TRIGGERED:
            self._state = PillVisualState.BLINK_ARMED
            self.update()

    def _on_pulse_tick(self) -> None:
        """Tick animation phase for chevron pulsing."""
        self._anim_phase = (self._anim_phase + 0.15) % 1.0
        self.update()

    def paintEvent(self, event: Any) -> None:
        """Render pill container, state-colored badge, directional chevrons, and label."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        w = float(self.width())
        h = float(self.height())
        radius = h / 2.0

        # Background palette per state
        # 78% opacity = alpha 199
        bg_alpha = 199
        if self._state == PillVisualState.PINCH_ARMED:
            accent_hex = "#3B82F6"
            label = "Pinch"
        elif self._state == PillVisualState.PINCH_SCROLLING:
            accent_hex = "#06B6D4"
            label = "Scrolling"
        elif self._state == PillVisualState.BLINK_ARMED:
            accent_hex = "#8B5CF6"
            label = "Blink"
        elif self._state == PillVisualState.BLINK_TRIGGERED:
            accent_hex = "#10B981"
            label = "Scrolled!"
        elif self._state == PillVisualState.BLINK_SUPPRESSED:
            accent_hex = "#F59E0B"
            label = "Suppressed"
        elif self._state == PillVisualState.CAMERA_BUSY:
            accent_hex = "#EF4444"
            label = "Cam Busy"
        else:  # PAUSED
            accent_hex = "#6B7280"
            label = "Paused"

        accent_color = QColor(accent_hex)
        container_bg = QColor(15, 23, 42, bg_alpha)  # Slate-900 with 78% opacity

        # 1. Draw outer pill capsule
        painter.setBrush(container_bg)
        border_pen = QPen(QColor(accent_hex), 1.5)
        border_pen.setColor(QColor(accent_color.red(), accent_color.green(), accent_color.blue(), 140))
        painter.setPen(border_pen)
        pill_rect = QRectF(1.0, 1.0, w - 2.0, h - 2.0)
        painter.drawRoundedRect(pill_rect, radius, radius)

        # 2. Draw status indicator circle or chevron
        dot_cx = radius + 2.0
        dot_cy = h / 2.0
        dot_radius = 5.0

        if self._state == PillVisualState.PINCH_SCROLLING:
            # Directional pulsating chevron
            painter.setBrush(Qt.BrushStyle.NoBrush)
            pulse_alpha = int(180 + 75 * abs(0.5 - self._anim_phase) * 2)
            chev_color = QColor(accent_color.red(), accent_color.green(), accent_color.blue(), pulse_alpha)
            chev_pen = QPen(chev_color, 2.0)
            chev_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(chev_pen)

            chev_path = QPainterPath()
            if self._direction == "up":
                chev_path.moveTo(dot_cx - 4.5, dot_cy + 2.5)
                chev_path.lineTo(dot_cx, dot_cy - 3.5)
                chev_path.lineTo(dot_cx + 4.5, dot_cy + 2.5)
            else:  # down or default
                chev_path.moveTo(dot_cx - 4.5, dot_cy - 2.5)
                chev_path.lineTo(dot_cx, dot_cy + 3.5)
                chev_path.lineTo(dot_cx + 4.5, dot_cy - 2.5)
            painter.drawPath(chev_path)

        elif self._state == PillVisualState.CAMERA_BUSY:
            # Slashed warning dot
            painter.setBrush(accent_color)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(dot_cx, dot_cy), dot_radius, dot_radius)
            slash_pen = QPen(QColor("#FFFFFF"), 1.8)
            slash_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(slash_pen)
            painter.drawLine(
                QPointF(dot_cx - 4.0, dot_cy - 4.0),
                QPointF(dot_cx + 4.0, dot_cy + 4.0),
            )
        else:
            # Solid glowing status dot
            painter.setBrush(accent_color)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(dot_cx, dot_cy), dot_radius, dot_radius)

        # 3. Draw text label
        font_family = "SF Pro Text" if sys.platform == "darwin" else "Segoe UI"
        font = QFont(font_family, 9)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor("#F8FAFC"))  # Crisp white text
        text_rect = QRectF(dot_cx + dot_radius + 6.0, 0.0, w - dot_cx - dot_radius - 12.0, h)
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)

        painter.end()
