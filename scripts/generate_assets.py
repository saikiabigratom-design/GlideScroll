"""Generate application icons (ICO and PNG) for GlideScroll packaging."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QGuiApplication,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)


def render_icon_pixmap(size: int) -> QPixmap:
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    s = float(size)
    pad = max(1.0, s * 0.06)
    radius = s * 0.26

    # 1. Dark pill background
    bg_rect = QRectF(pad, pad, s - 2 * pad, s - 2 * pad)
    painter.setBrush(QColor("#0F172A"))
    painter.setPen(QPen(QColor("#38BDF8"), max(1.5, s * 0.05)))
    painter.drawRoundedRect(bg_rect, radius, radius)

    # 2. Sleek dual scroll chevrons (Cyan / Emerald)
    cx, cy = s * 0.5, s * 0.5
    w_ch = s * 0.22
    h_ch = s * 0.12

    pen_up = QPen(QColor("#38BDF8"), max(1.5, s * 0.065))
    pen_up.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen_up.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen_up)

    # Upward chevron
    path_up = QPainterPath()
    path_up.moveTo(cx - w_ch, cy - s * 0.06)
    path_up.lineTo(cx, cy - s * 0.06 - h_ch)
    path_up.lineTo(cx + w_ch, cy - s * 0.06)
    painter.drawPath(path_up)

    # Downward chevron (Emerald)
    pen_down = QPen(QColor("#10B981"), max(1.5, s * 0.065))
    pen_down.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen_down.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen_down)

    path_down = QPainterPath()
    path_down.moveTo(cx - w_ch, cy + s * 0.06)
    path_down.lineTo(cx, cy + s * 0.06 + h_ch)
    path_down.lineTo(cx + w_ch, cy + s * 0.06)
    painter.drawPath(path_down)

    painter.end()
    return pix


def generate_all_assets() -> None:
    _ = QGuiApplication.instance() or QGuiApplication([])
    assets_dir = Path(__file__).resolve().parent.parent / "src" / "glidescroll" / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)

    # Generate 256x256 PNG
    pix256 = render_icon_pixmap(256)
    png_path = assets_dir / "app_icon.png"
    pix256.save(str(png_path), "PNG")
    print(f"Saved {png_path}")

    # Generate multi-size ICO
    ico_path = assets_dir / "app_icon.ico"
    # PySide6 QPixmap.save with ICO format
    pix256.save(str(ico_path), "ICO")
    print(f"Saved {ico_path}")


if __name__ == "__main__":
    generate_all_assets()
