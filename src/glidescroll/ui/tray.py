"""System tray icon and context menu for GlideScroll."""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from glidescroll.core.models import AppMode
from glidescroll.ui.bridge import ControllerQtBridge

logger = logging.getLogger(__name__)


def create_tray_icon(mode: str | AppMode) -> QIcon:
    """Render a crisp, multi-resolution high-DPI icon visible on Light/Dark taskbars."""
    mode_val = mode.value if isinstance(mode, AppMode) else str(mode).lower()

    # Base styling per mode
    if mode_val == AppMode.PINCH.value:
        bg_color = QColor("#0F172A")
        border_color = QColor("#38BDF8")
        accent_color = QColor("#06B6D4")
    elif mode_val == AppMode.BLINK.value:
        bg_color = QColor("#1E1B4B")
        border_color = QColor("#A78BFA")
        accent_color = QColor("#10B981")
    elif mode_val == AppMode.CAMERA_BUSY.value:
        bg_color = QColor("#450A0A")
        border_color = QColor("#F87171")
        accent_color = QColor("#EF4444")
    else:  # PAUSED
        bg_color = QColor("#1E293B")
        border_color = QColor("#CBD5E1") if sys.platform == "darwin" else QColor("#64748B")
        accent_color = QColor("#F8FAFC") if sys.platform == "darwin" else QColor("#94A3B8")

    icon = QIcon()
    # Standard sizes + macOS Retina menu bar sizes (22pt @1x, 44px @2x)
    icon_specs: list[tuple[int, float]] = [(s, 1.0) for s in (16, 24, 32, 48, 64)]
    if sys.platform == "darwin":
        icon_specs.extend([(22, 1.0), (44, 2.0)])

    for size, dpr in icon_specs:
        pix = QPixmap(size, size)
        pix.setDevicePixelRatio(dpr)
        pix.fill(Qt.GlobalColor.transparent)

        painter = QPainter(pix)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Draw in logical coordinates (size / dpr) when dpr > 1
        s = float(size) / dpr
        pad = max(1.0, s * 0.06)
        radius = s * 0.28

        # 1. Outer container with contrasting border (crisp on black & white taskbars/menu bars)
        painter.setBrush(bg_color)
        pen = QPen(border_color, max(1.2, s * 0.09))
        painter.setPen(pen)
        rect = QRectF(pad, pad, s - 2 * pad, s - 2 * pad)
        painter.drawRoundedRect(rect, radius, radius)

        # 2. Draw mode-specific glyph
        painter.setBrush(accent_color)
        painter.setPen(Qt.PenStyle.NoPen)
        cx = s / 2.0
        cy = s / 2.0

        if mode_val == AppMode.PINCH.value:
            # Stylized pinch diamond / chevron
            path = QPainterPath()
            w = s * 0.22
            h = s * 0.28
            path.moveTo(cx, cy - h)
            path.lineTo(cx + w, cy)
            path.lineTo(cx, cy + h)
            path.lineTo(cx - w, cy)
            path.closeSubpath()
            painter.drawPath(path)
            # Center touch dot
            painter.setBrush(QColor("#FFFFFF"))
            painter.drawEllipse(QPointF(cx, cy), s * 0.08, s * 0.08)

        elif mode_val == AppMode.BLINK.value:
            # Stylized eye shape
            path = QPainterPath()
            ew = s * 0.32
            eh = s * 0.18
            path.moveTo(cx - ew, cy)
            path.quadTo(cx, cy - eh * 1.5, cx + ew, cy)
            path.quadTo(cx, cy + eh * 1.5, cx - ew, cy)
            path.closeSubpath()
            painter.drawPath(path)
            # Pupil
            painter.setBrush(QColor("#FFFFFF"))
            painter.drawEllipse(QPointF(cx, cy), s * 0.09, s * 0.09)

        elif mode_val == AppMode.CAMERA_BUSY.value:
            # Camera box + diagonal slash
            cam_w = s * 0.44
            cam_h = s * 0.32
            cam_rect = QRectF(cx - cam_w / 2.0, cy - cam_h / 2.0, cam_w, cam_h)
            painter.drawRoundedRect(cam_rect, s * 0.06, s * 0.06)

            # Diagonal slash in bright red
            slash_pen = QPen(QColor("#FFFFFF"), max(1.5, s * 0.1))
            slash_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(slash_pen)
            painter.drawLine(
                QPointF(cx - cam_w * 0.6, cy - cam_h * 0.6),
                QPointF(cx + cam_w * 0.6, cy + cam_h * 0.6),
            )

        else:  # PAUSED
            # Two vertical pause bars
            bw = max(1.5, s * 0.10)
            bh = s * 0.36
            gap = s * 0.09
            painter.drawRoundedRect(
                QRectF(cx - gap - bw, cy - bh / 2.0, bw, bh),
                bw * 0.4,
                bw * 0.4,
            )
            painter.drawRoundedRect(
                QRectF(cx + gap, cy - bh / 2.0, bw, bh),
                bw * 0.4,
                bw * 0.4,
            )

        painter.end()
        icon.addPixmap(pix)

    if sys.platform == "darwin":
        icon.setIsMask(False)

    return icon


class GlideScrollTrayIcon(QSystemTrayIcon):
    """High-DPI System Tray Icon with context menu, mode radio group, and click handlers."""

    def __init__(
        self,
        bridge: ControllerQtBridge,
        parent: QSystemTrayIcon | None = None,
        on_open_guide: Callable[[], None] | None = None,
        on_open_wizard: Callable[[], None] | None = None,
        on_open_settings: Callable[[], None] | None = None,
        on_quit: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._bridge = bridge
        self._on_open_guide = on_open_guide
        self._on_open_wizard = on_open_wizard
        self._on_open_settings = on_open_settings
        self._on_quit = on_quit

        self._menu = QMenu()
        self._setup_menu()
        self.setContextMenu(self._menu)

        # Wire left-click activation
        self.activated.connect(self._handle_activation)

        # Wire bridge signals
        self._bridge.modeChanged.connect(self.update_mode)

        # Initialize with current mode
        self.update_mode(self._bridge.controller.mode.value)

        # Ensure visible
        tray_available = QSystemTrayIcon.isSystemTrayAvailable()
        if not tray_available:
            logger.warning("System tray is not available on this platform.")
        self.show()
        logger.info(
            "Tray initialized (available=%s, visible=%s, platform=%s)",
            tray_available,
            self.isVisible(),
            sys.platform,
        )

    def _setup_menu(self) -> None:
        """Construct the context menu actions."""
        # Header title
        title_action = QAction("GlideScroll", self)
        title_action.setEnabled(False)
        self._menu.addAction(title_action)
        self._menu.addSeparator()

        # Mode radio group
        self._mode_group = QActionGroup(self)
        self._mode_group.setExclusive(True)

        hotkeys = self._bridge.controller.config.hotkeys
        self._action_pinch = QAction(f"Hand Pinch Mode ({hotkeys.mode_pinch})", self)
        self._action_pinch.setCheckable(True)
        self._action_pinch.triggered.connect(
            lambda: self._bridge.set_mode(AppMode.PINCH)
        )
        self._mode_group.addAction(self._action_pinch)
        self._menu.addAction(self._action_pinch)

        self._action_blink = QAction(f"Blink Mode ({hotkeys.mode_blink})", self)
        self._action_blink.setCheckable(True)
        self._action_blink.triggered.connect(
            lambda: self._bridge.set_mode(AppMode.BLINK)
        )
        self._mode_group.addAction(self._action_blink)
        self._menu.addAction(self._action_blink)

        self._action_pause = QAction(f"Paused ({hotkeys.toggle_pause})", self)
        self._action_pause.setCheckable(True)
        self._action_pause.triggered.connect(
            lambda: self._bridge.set_mode(AppMode.PAUSED)
        )
        self._mode_group.addAction(self._action_pause)
        self._menu.addAction(self._action_pause)

        self._menu.addSeparator()

        # Wizard action
        self._action_wizard = QAction("Interactive Setup && Calibrate...", self)
        if self._on_open_wizard:
            self._action_wizard.triggered.connect(self._on_open_wizard)
        self._menu.addAction(self._action_wizard)

        # Quick-Start Guide action
        self._action_guide = QAction("Quick-Start Guide...", self)
        if self._on_open_guide:
            self._action_guide.triggered.connect(self._on_open_guide)
        self._menu.addAction(self._action_guide)

        # Settings action
        self._action_settings = QAction("Settings...", self)
        if self._on_open_settings:
            self._action_settings.triggered.connect(self._on_open_settings)
        self._menu.addAction(self._action_settings)

        self._menu.addSeparator()

        # Quit action
        self._action_quit = QAction("Quit GlideScroll", self)
        if self._on_quit:
            self._action_quit.triggered.connect(self._on_quit)
        self._menu.addAction(self._action_quit)

    def update_mode(self, mode_str: str) -> None:
        """Update icon, checked action, and tooltip based on mode."""
        self.setIcon(create_tray_icon(mode_str))

        if mode_str == AppMode.PINCH.value:
            self._action_pinch.setChecked(True)
            self.setToolTip("GlideScroll — Hand Pinch Mode (Active)")
        elif mode_str == AppMode.BLINK.value:
            self._action_blink.setChecked(True)
            self.setToolTip("GlideScroll — Blink Mode (Active)")
        elif mode_str == AppMode.CAMERA_BUSY.value:
            self._action_pause.setChecked(True)
            self.setToolTip("GlideScroll — Camera Busy (Waiting for release)")
        else:  # PAUSED
            self._action_pause.setChecked(True)
            self.setToolTip("GlideScroll — Paused (Webcam Released)")

    def update_hotkey_labels(self) -> None:
        """Refresh hotkey labels in menu items when configuration changes."""
        hotkeys = self._bridge.controller.config.hotkeys
        self._action_pinch.setText(f"Hand Pinch Mode ({hotkeys.mode_pinch})")
        self._action_blink.setText(f"Blink Mode ({hotkeys.mode_blink})")
        self._action_pause.setText(f"Paused ({hotkeys.toggle_pause})")

    def _handle_activation(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        """Single left-click toggles pause/resume for instant control."""
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self._bridge.toggle_pause()
