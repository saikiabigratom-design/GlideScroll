"""Crisp, high-contrast Quick-Start User Guide Dialog for GlideScroll."""

from __future__ import annotations

import logging
from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from glidescroll.core.config import ConfigStore

logger = logging.getLogger(__name__)


class UserGuideDialog(QDialog):
    """Clean, high-contrast, dark-themed quick-start guide explaining GlideScroll features."""

    def __init__(
        self,
        config_store: ConfigStore,
        on_open_settings: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("GlideScroll — Quick-Start Guide")
        self.setFixedSize(680, 620)
        self._config_store = config_store
        self._on_open_settings = on_open_settings

        self._setup_ui()

    def _setup_ui(self) -> None:
        self.setStyleSheet("""
            QDialog {
                background-color: #0F172A;
                color: #F8FAFC;
            }
            QLabel {
                color: #F8FAFC;
            }
            QCheckBox {
                color: #F1F5F9;
                font-size: 13px;
                font-weight: 500;
                spacing: 8px;
            }
            QCheckBox::indicator {
                width: 18px;
                height: 18px;
                border-radius: 4px;
                border: 1px solid #475569;
                background-color: #1E293B;
            }
            QCheckBox::indicator:checked {
                background-color: #2563EB;
                border-color: #38BDF8;
            }
            QPushButton {
                background-color: #1E293B;
                color: #F8FAFC;
                border: 1px solid #334155;
                border-radius: 6px;
                padding: 8px 18px;
                font-size: 13px;
                font-weight: 500;
            }
            QPushButton:hover {
                background-color: #334155;
                border-color: #475569;
            }
            QPushButton#primaryBtn {
                background-color: #2563EB;
                border: 1px solid #3B82F6;
                color: #FFFFFF;
                font-weight: bold;
            }
            QPushButton#primaryBtn:hover {
                background-color: #1D4ED8;
            }
            QScrollArea {
                border: none;
                background-color: transparent;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 20)
        layout.setSpacing(16)

        # Header
        header_layout = QVBoxLayout()
        header_layout.setSpacing(4)

        title = QLabel("Welcome to GlideScroll v1.0")
        t_font = QFont("Segoe UI", 16)
        t_font.setBold(True)
        title.setFont(t_font)
        title.setStyleSheet("color: #F8FAFC;")
        header_layout.addWidget(title)

        subtitle = QLabel("Touchless AI Scrolling for Windows 10/11 — Powered by MediaPipe")
        subtitle.setStyleSheet("color: #38BDF8; font-size: 12px; font-weight: 600;")
        header_layout.addWidget(subtitle)

        layout.addLayout(header_layout)

        # Scrollable content area
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        content = QWidget()
        c_layout = QVBoxLayout(content)
        c_layout.setContentsMargins(0, 4, 8, 4)
        c_layout.setSpacing(12)

        # Card 1: Hand Pinch Mode
        card_pinch = self._create_card(
            title="Hand Pinch Mode  ·  Ctrl + Shift + 1",
            badge_color="#38BDF8",
            bullets=[
                ("Raise Hand:", "Hold your hand in front of your webcam."),
                ("Pinch to Grab:", "Pinch your thumb && index finger together to engage."),
                ("Virtual Joystick:", "Move your hand up or down to scroll continuously with sub-pixel precision."),
                ("Release to Stop:", "Open fingers to freeze scrolling instantly."),
            ],
        )
        c_layout.addWidget(card_pinch)

        # Card 2: Blink Mode
        card_blink = self._create_card(
            title="Blink Mode  ·  Ctrl + Shift + 2",
            badge_color="#8B5CF6",
            bullets=[
                ("Natural Blinking Ignored:", "Resting blinks are ignored so you can read naturally."),
                ("1 Deliberate Slow Blink (~0.4s):", "Glides DOWN gently line-by-line."),
                ("2 Quick Double-Blinks (<0.5s):", "Glides UP gently."),
                ("Head-Pose Guard:", "Looking down at keyboard pauses blink triggers automatically."),
            ],
        )
        c_layout.addWidget(card_blink)

        # Card 3: Pause & Privacy
        card_pause = self._create_card(
            title="Pause && Hardware Privacy  ·  Ctrl + Shift + P",
            badge_color="#F59E0B",
            bullets=[
                ("Webcam LED Off:", "Pausing immediately releases camera hardware — LED turns OFF."),
                ("Instant Resume:", "Press Ctrl + Shift + 1, Ctrl + Shift + 2, or Ctrl + Shift + P anytime."),
                ("Smart Hardware Resilience:", "Camera yields instantly when Zoom or Teams starts."),
            ],
        )
        c_layout.addWidget(card_pause)

        # Card 4: Floating Status Pill
        card_pill = self._create_pill_legend_card()
        c_layout.addWidget(card_pill)

        scroll.setWidget(content)
        layout.addWidget(scroll, stretch=1)

        # Bottom Bar: Checkbox + Actions
        bottom_layout = QHBoxLayout()
        bottom_layout.setContentsMargins(0, 4, 0, 0)
        bottom_layout.setSpacing(12)

        self._chk_dont_show = QCheckBox("Don't show this guide on startup")
        self._chk_dont_show.setChecked(not self._config_store.config.general.show_guide_on_startup)
        self._chk_dont_show.toggled.connect(self._on_dont_show_toggled)
        bottom_layout.addWidget(self._chk_dont_show)

        bottom_layout.addStretch()

        self._btn_settings = QPushButton("Open Settings...")
        self._btn_settings.clicked.connect(self._on_settings_clicked)
        bottom_layout.addWidget(self._btn_settings)

        self._btn_got_it = QPushButton("Got It — Start Using GlideScroll")
        self._btn_got_it.setObjectName("primaryBtn")
        self._btn_got_it.clicked.connect(self.accept)
        bottom_layout.addWidget(self._btn_got_it)

        layout.addLayout(bottom_layout)

    def _create_card(self, title: str, badge_color: str, bullets: list[tuple[str, str]]) -> QFrame:
        card = QFrame()
        card.setStyleSheet("""
            QFrame {
                background-color: #1E293B;
                border: 1px solid #334155;
                border-radius: 8px;
            }
        """)
        vbox = QVBoxLayout(card)
        vbox.setContentsMargins(16, 12, 16, 12)
        vbox.setSpacing(8)

        # Title with color accent bar
        header = QHBoxLayout()
        header.setSpacing(8)

        dot = QLabel()
        dot.setFixedSize(8, 8)
        dot.setStyleSheet(f"background-color: {badge_color}; border-radius: 4px;")
        header.addWidget(dot)

        card_title = QLabel(title)
        c_font = QFont("Segoe UI", 12)
        c_font.setBold(True)
        card_title.setFont(c_font)
        card_title.setStyleSheet("color: #F8FAFC;")
        header.addWidget(card_title)
        header.addStretch()

        vbox.addLayout(header)

        # Bullets
        for lead, body in bullets:
            row = QHBoxLayout()
            row.setSpacing(6)

            lead_lbl = QLabel(f"• {lead}")
            lead_lbl.setStyleSheet(f"color: {badge_color}; font-size: 12px; font-weight: bold;")
            row.addWidget(lead_lbl)

            body_lbl = QLabel(body)
            body_lbl.setStyleSheet("color: #E2E8F0; font-size: 12px;")
            body_lbl.setWordWrap(True)
            row.addWidget(body_lbl, stretch=1)

            vbox.addLayout(row)

        return card

    def _create_pill_legend_card(self) -> QFrame:
        card = QFrame()
        card.setStyleSheet("""
            QFrame {
                background-color: #1E293B;
                border: 1px solid #334155;
                border-radius: 8px;
            }
        """)
        vbox = QVBoxLayout(card)
        vbox.setContentsMargins(16, 12, 16, 12)
        vbox.setSpacing(8)

        # Header
        header = QHBoxLayout()
        header.setSpacing(8)
        dot = QLabel()
        dot.setFixedSize(8, 8)
        dot.setStyleSheet("background-color: #10B981; border-radius: 4px;")
        header.addWidget(dot)

        title = QLabel("Floating Status Pill Visual Legend")
        c_font = QFont("Segoe UI", 12)
        c_font.setBold(True)
        title.setFont(c_font)
        title.setStyleSheet("color: #F8FAFC;")
        header.addWidget(title)
        header.addStretch()
        vbox.addLayout(header)

        # Pill badges grid
        badges = [
            ("Blue", "#38BDF8", "Pinch Armed (Hand visible)"),
            ("Cyan", "#06B6D4", "Pinch Scrolling Active"),
            ("Violet", "#8B5CF6", "Blink Armed (Face ready)"),
            ("Emerald", "#10B981", "Blink Scroll Triggered"),
            ("Amber", "#F59E0B", "Head-Down Suppressed"),
            ("Slate", "#64748B", "Paused / Camera LED Off"),
        ]

        grid_layout = QVBoxLayout()
        grid_layout.setSpacing(5)

        for i in range(0, len(badges), 2):
            row = QHBoxLayout()
            row.setSpacing(14)
            for j in range(2):
                if i + j < len(badges):
                    name, color, desc = badges[i + j]
                    item = QHBoxLayout()
                    item.setSpacing(6)
                    pill_dot = QLabel()
                    pill_dot.setFixedSize(10, 10)
                    pill_dot.setStyleSheet(f"background-color: {color}; border-radius: 5px;")
                    item.addWidget(pill_dot)

                    lbl = QLabel(f"{name}: {desc}")
                    lbl.setStyleSheet("color: #E2E8F0; font-size: 11px;")
                    item.addWidget(lbl)
                    item.addStretch()
                    row.addLayout(item, stretch=1)
            grid_layout.addLayout(row)

        vbox.addLayout(grid_layout)
        return card

    def _on_dont_show_toggled(self, checked: bool) -> None:
        """Persist user preference to show or hide guide on future app launches."""
        self._config_store.config.general.show_guide_on_startup = not checked
        self._config_store.save()
        logger.info("Updated show_guide_on_startup: %s", not checked)

    def _on_settings_clicked(self) -> None:
        self.accept()
        if self._on_open_settings:
            self._on_open_settings()
