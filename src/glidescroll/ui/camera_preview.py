"""Live mirrored camera preview widget rendering QImage frames with gesture overlays."""

from __future__ import annotations

import logging
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QImage,
    QPainter,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QWidget

from glidescroll.core.models import FrameQualityMetrics
from glidescroll.vision.blink_detector import BlinkFrameResult
from glidescroll.vision.pinch_detector import PinchFrameResult

logger = logging.getLogger(__name__)


class LiveCameraPreviewWidget(QWidget):
    """Zero-overhead PySide6 live camera preview with mirroring and gesture coaching overlays."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(480, 360)
        self._current_image: QImage | None = None
        self._metrics: FrameQualityMetrics = FrameQualityMetrics()
        self._overlay_mode: str = "none"  # "pinch", "blink", "none"
        self._pinch_result: PinchFrameResult | None = None
        self._blink_result: BlinkFrameResult | None = None

        # Style
        self.setStyleSheet("background-color: #090D16; border-radius: 8px;")

    def set_overlay_mode(self, mode: str) -> None:
        """Switch overlay rendering mode ('pinch', 'blink', or 'none')."""
        self._overlay_mode = mode
        self.update()

    def update_frame(
        self,
        rgb_frame: Any,
        preview_data: Any,
        metrics: FrameQualityMetrics | None = None,
    ) -> None:
        """Process incoming RGB frame and telemetry, convert to mirrored QImage, and schedule repaint."""
        if metrics is not None:
            self._metrics = metrics

        if isinstance(preview_data, PinchFrameResult):
            self._pinch_result = preview_data
        elif isinstance(preview_data, BlinkFrameResult):
            self._blink_result = preview_data

        if rgb_frame is not None and hasattr(rgb_frame, "shape"):
            import cv2

            flipped = cv2.flip(rgb_frame, 1)
            h, w, ch = flipped.shape
            bytes_per_line = ch * w
            qimg = QImage(
                flipped.data,
                w,
                h,
                bytes_per_line,
                QImage.Format.Format_RGB888,
            ).copy()
            self._current_image = qimg
            self.update()

    def paintEvent(self, event: Any) -> None:
        """Render mirrored webcam image, quality pill, and gesture coaching overlays."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        widget_w = float(self.width())
        widget_h = float(self.height())

        # 1. Render Video Frame (or dark placeholder if waiting)
        if self._current_image is not None and not self._current_image.isNull():
            # Scale preserving aspect ratio (FastTransformation avoids Retina main-thread lag)
            scaled_pix = QPixmap.fromImage(self._current_image).scaled(
                int(widget_w),
                int(widget_h),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.FastTransformation,
            )
            # Center crop
            sx = (scaled_pix.width() - int(widget_w)) // 2
            sy = (scaled_pix.height() - int(widget_h)) // 2
            painter.drawPixmap(0, 0, scaled_pix, sx, sy, int(widget_w), int(widget_h))
        else:
            painter.fillRect(0, 0, int(widget_w), int(widget_h), QColor("#0B0F19"))
            painter.setPen(QColor("#64748B"))
            font = QFont("Segoe UI", 12)
            painter.setFont(font)
            painter.drawText(
                QRectF(0, 0, widget_w, widget_h),
                Qt.AlignmentFlag.AlignCenter,
                "Connecting Webcam Preview...",
            )

        # 2. Lighting & Clarity Quality Pill (Top-Right)
        self._draw_quality_pill(painter, widget_w)

        # 3. Gesture Coaching Overlays
        if self._overlay_mode == "pinch" and self._pinch_result is not None:
            self._draw_pinch_overlay(painter, widget_w, widget_h)
        elif self._overlay_mode == "blink" and self._blink_result is not None:
            self._draw_blink_overlay(painter, widget_w, widget_h)

        painter.end()

    def _draw_quality_pill(self, painter: QPainter, widget_w: float) -> None:
        """Render top-right real-time Lighting & Clarity telemetry badge."""
        if self._current_image is None:
            badge_text = "Connecting..."
            badge_color = QColor("#64748B")
        elif self._metrics.quality_hint == "very_dark":
            badge_text = "Very Dark — Add Light"
            badge_color = QColor("#EF4444")
        elif self._metrics.quality_hint == "low_light_boost":
            badge_text = "Low-Light Boost Active"
            badge_color = QColor("#F59E0B")
        elif self._metrics.quality_hint == "blur_boost":
            badge_text = "Blurry — Move Closer"
            badge_color = QColor("#F97316")
        else:
            badge_text = "Good Lighting"
            badge_color = QColor("#10B981")

        font = QFont("Segoe UI", 9)
        font.setBold(True)
        painter.setFont(font)

        pill_w = 160.0
        pill_h = 24.0
        pill_x = widget_w - pill_w - 14.0
        pill_y = 14.0

        painter.setBrush(QColor(15, 23, 42, 210))
        painter.setPen(QPen(badge_color, 1.2))
        pill_rect = QRectF(pill_x, pill_y, pill_w, pill_h)
        painter.drawRoundedRect(pill_rect, 12.0, 12.0)

        # Indicator dot
        dot_cx = pill_x + 12.0
        dot_cy = pill_y + 12.0
        painter.setBrush(badge_color)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QPointF(dot_cx, dot_cy), 4.0, 4.0)

        # Text
        painter.setPen(QColor("#F8FAFC"))
        text_rect = QRectF(dot_cx + 8.0, pill_y, pill_w - 24.0, pill_h)
        painter.drawText(
            text_rect,
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            badge_text,
        )

    def _draw_pinch_overlay(self, painter: QPainter, widget_w: float, widget_h: float) -> None:
        """Render mirrored hand landmarks, thumb-index pinch distance, and anchor line."""
        res = self._pinch_result
        if res is None:
            return

        landmarks = res.landmarks_2d
        if landmarks and len(landmarks) >= 21:
            # Map normalized coords to mirrored widget coords: x_mirrored = (1.0 - x) * widget_w
            pts = [
                QPointF((1.0 - lm[0]) * widget_w, lm[1] * widget_h)
                for lm in landmarks
            ]

            # Draw thumb tip (4) and index tip (8)
            p_thumb = pts[4]
            p_index = pts[8]

            # Connecting pinch line
            is_pinched = res.is_grabbed
            line_color = QColor("#10B981") if is_pinched else QColor("#38BDF8")
            line_pen = QPen(line_color, 3.0 if is_pinched else 1.8)
            painter.setPen(line_pen)
            painter.drawLine(p_thumb, p_index)

            # Landmarks dots
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(line_color)
            painter.drawEllipse(p_thumb, 7.0 if is_pinched else 5.0, 7.0 if is_pinched else 5.0)
            painter.drawEllipse(p_index, 7.0 if is_pinched else 5.0, 7.0 if is_pinched else 5.0)

            # Midpoint & ratio text
            mid_x = (p_thumb.x() + p_index.x()) / 2.0
            mid_y = (p_thumb.y() + p_index.y()) / 2.0
            ratio_text = f"Pinch: {res.pinch_ratio:.2f} ({'PINCHED' if is_pinched else 'OPEN'})"
            painter.setPen(QColor("#FFFFFF"))
            font = QFont("Segoe UI", 10)
            font.setBold(True)
            painter.setFont(font)
            painter.drawText(QPointF(mid_x + 12.0, mid_y), ratio_text)

        # Anchor line & directional travel when grabbed
        if res.is_grabbed and res.anchor_y is not None and res.anchor_y > 0.0:
            anchor_screen_y = res.anchor_y * widget_h
            anchor_pen = QPen(QColor(6, 182, 212, 180), 1.5, Qt.PenStyle.DashLine)
            painter.setPen(anchor_pen)
            painter.drawLine(QPointF(20, anchor_screen_y), QPointF(widget_w - 20, anchor_screen_y))

            # Directional travel arrow
            cur_y = res.current_y if res.current_y is not None else res.anchor_y
            cur_screen_y = cur_y * widget_h
            travel_pen = QPen(QColor("#06B6D4"), 2.5)
            painter.setPen(travel_pen)
            cx = widget_w / 2.0
            painter.drawLine(QPointF(cx, anchor_screen_y), QPointF(cx, cur_screen_y))

    def _draw_blink_overlay(self, painter: QPainter, widget_w: float, widget_h: float) -> None:
        """Render eye closure gauge and live event classification badge."""
        res = self._blink_result
        if res is None:
            return

        # 1. Bilateral Closure Gauge (Bottom Center)
        gauge_w = 240.0
        gauge_h = 14.0
        gx = (widget_w - gauge_w) / 2.0
        gy = widget_h - 40.0

        # Background track
        painter.setBrush(QColor(15, 23, 42, 220))
        painter.setPen(QPen(QColor("#334155"), 1.0))
        painter.drawRoundedRect(QRectF(gx, gy, gauge_w, gauge_h), 7.0, 7.0)

        # Fill bar
        score = max(0.0, min(1.0, res.bilateral_score))
        fill_w = gauge_w * score
        bar_color = QColor("#10B981") if res.eye_closed else QColor("#8B5CF6")
        painter.setBrush(bar_color)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(QRectF(gx, gy, fill_w, gauge_h), 7.0, 7.0)

        # Threshold markers
        open_x = gx + gauge_w * 0.35
        close_x = gx + gauge_w * 0.55
        marker_pen = QPen(QColor("#F8FAFC"), 1.5)
        painter.setPen(marker_pen)
        painter.drawLine(QPointF(open_x, gy - 2), QPointF(open_x, gy + gauge_h + 2))
        painter.drawLine(QPointF(close_x, gy - 2), QPointF(close_x, gy + gauge_h + 2))

        # 2. Live Classification Feedback Badge (Bottom-Center above gauge)
        lbl = res.classification_label
        badge_w = 260.0
        badge_h = 26.0
        bx = (widget_w - badge_w) / 2.0
        by = gy - 36.0

        if res.suppressed:
            badge_bg = QColor(245, 158, 11, 230)
            text = "Looking Down — Suppressed"
        elif "Down" in lbl:
            badge_bg = QColor(16, 185, 129, 240)
            text = "Slow Blink — Scroll Down!"
        elif "Up" in lbl:
            badge_bg = QColor(6, 182, 212, 240)
            text = "Double Blink — Scroll Up!"
        elif res.eye_closed:
            badge_bg = QColor(139, 92, 246, 230)
            text = "Eye Closed"
        else:
            badge_bg = QColor(30, 41, 59, 210)
            text = "Eyes Open (Ready)"

        painter.setBrush(badge_bg)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(QRectF(bx, by, badge_w, badge_h), 13.0, 13.0)

        painter.setPen(QColor("#FFFFFF"))
        font = QFont("Segoe UI", 10)
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(
            QRectF(bx, by, badge_w, badge_h),
            Qt.AlignmentFlag.AlignCenter,
            text,
        )
