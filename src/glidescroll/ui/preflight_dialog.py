"""First-run preflight checks and model asset downloader dialog."""

from __future__ import annotations

import logging
import threading
from typing import Any

from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from glidescroll.platform.permissions import (
    check_accessibility_permission,
    check_camera_permission,
    open_accessibility_settings,
    open_camera_settings,
)
from glidescroll.vision.models import ModelAssetManager

logger = logging.getLogger(__name__)


class ModelDownloadWorker(QThread):
    """Background worker thread downloading missing MediaPipe .task models safely."""

    progressUpdated = Signal(int, str)
    downloadComplete = Signal(bool, str)

    def __init__(
        self,
        model_manager: ModelAssetManager,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._manager = model_manager
        self._cancel_token = threading.Event()

    def cancel(self) -> None:
        """Signal thread to cancel download immediately."""
        self._cancel_token.set()

    def run(self) -> None:
        """Download hand and face landmarkers with progress reporting."""
        models = [
            ("hand_landmarker", "Hand Gesture Model"),
            ("face_landmarker", "Blink Detection Model"),
        ]

        total_models = len(models)
        for i, (model_name, label) in enumerate(models):
            if self._cancel_token.is_set():
                self.downloadComplete.emit(False, "Download cancelled by user.")
                return

            if self._manager.is_model_available(model_name):
                pct = int(((i + 1) / total_models) * 100)
                self.progressUpdated.emit(pct, f"{label}: Verified")
                continue

            self.progressUpdated.emit(
                int((i / total_models) * 100),
                f"Downloading {label}...",
            )

            def _on_chunk(
                downloaded: int,
                total: int,
                idx: int = i,
                lbl: str = label,
            ) -> None:
                if total > 0:
                    model_pct = downloaded / total
                    overall = int(((idx + model_pct) / total_models) * 100)
                    self.progressUpdated.emit(overall, f"Downloading {lbl} ({overall}%)...")

            try:
                self._manager.ensure_model(
                    model_name,
                    progress_cb=_on_chunk,
                    cancel_token=self._cancel_token,
                )
            except Exception as exc:
                if self._cancel_token.is_set():
                    self.downloadComplete.emit(False, "Download cancelled.")
                else:
                    logger.error("Failed downloading %s: %s", model_name, exc)
                    self.downloadComplete.emit(False, f"Download failed for {label}: {exc}")
                return

        self.progressUpdated.emit(100, "All models verified and ready!")
        self.downloadComplete.emit(True, "All models ready.")


class PreflightDialog(QDialog):
    """First-run checklist verifying permissions and fetching missing vision models."""

    def __init__(
        self,
        model_manager: ModelAssetManager | None = None,
        camera_index: int = 0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("GlideScroll — System Preflight Checklist")
        self.setFixedSize(540, 480)
        self._manager = model_manager or ModelAssetManager()
        self._camera_index = camera_index
        self._worker: ModelDownloadWorker | None = None

        self._camera_ok = False
        self._access_ok = False
        self._models_ok = False

        self._setup_ui()
        self.run_checks()

    @staticmethod
    def needs_preflight(
        model_manager: ModelAssetManager | None = None,
        camera_index: int = 0,
    ) -> bool:
        """Return True if any permission is missing or models are not yet downloaded."""
        mgr = model_manager or ModelAssetManager()
        if not mgr.is_model_available("hand_landmarker"):
            return True
        if not mgr.is_model_available("face_landmarker"):
            return True
        if not check_accessibility_permission()[0]:
            return True
        if not check_camera_permission(camera_index)[0]:
            return True
        return False

    def _setup_ui(self) -> None:
        self.setStyleSheet("""
            QDialog {
                background-color: #0F172A;
                color: #F8FAFC;
            }
            QLabel {
                color: #F8FAFC;
            }
            QPushButton {
                background-color: #1E293B;
                color: #F8FAFC;
                border: 1px solid #334155;
                border-radius: 6px;
                padding: 6px 14px;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #334155;
                border-color: #475569;
            }
            QPushButton#primaryBtn {
                background-color: #2563EB;
                border: 1px solid #3B82F6;
                font-weight: bold;
            }
            QPushButton#primaryBtn:hover {
                background-color: #1D4ED8;
            }
            QPushButton#primaryBtn:disabled {
                background-color: #334155;
                color: #94A3B8;
                border-color: #1E293B;
            }
            QProgressBar {
                border: 1px solid #334155;
                border-radius: 6px;
                text-align: center;
                background-color: #1E293B;
                color: #F8FAFC;
                height: 18px;
            }
            QProgressBar::chunk {
                background-color: #06B6D4;
                border-radius: 5px;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(16)

        # Title & Subtitle
        title = QLabel("System Preflight & Setup")
        title_font = QFont("Segoe UI", 16)
        title_font.setBold(True)
        title.setFont(title_font)
        layout.addWidget(title)

        desc = QLabel(
            "GlideScroll verifies your camera, OS permissions, and vision models "
            "before launching to guarantee smooth, touchless scrolling."
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #94A3B8; font-size: 12px;")
        layout.addWidget(desc)

        # Checklist Container Cards
        cards_layout = QVBoxLayout()
        cards_layout.setSpacing(10)

        # Card 1: Camera
        self._cam_card, self._cam_badge, self._cam_btn = self._create_check_card(
            title="Webcam Access",
            desc="Required to track hand gestures and blinks.",
            btn_text="Camera Settings",
            btn_handler=open_camera_settings,
        )
        cards_layout.addWidget(self._cam_card)

        # Card 2: Accessibility
        self._acc_card, self._acc_badge, self._acc_btn = self._create_check_card(
            title="OS Accessibility / Input Control",
            desc="Allows injecting vertical scroll events into active windows.",
            btn_text="Accessibility Settings",
            btn_handler=open_accessibility_settings,
        )
        cards_layout.addWidget(self._acc_card)

        # Card 3: Models
        self._mod_card, self._mod_badge, _ = self._create_check_card(
            title="MediaPipe AI Vision Models",
            desc="Offline HandLandmarker and FaceLandmarker (.task).",
        )
        cards_layout.addWidget(self._mod_card)

        layout.addLayout(cards_layout)

        # Progress bar
        self._progress_bar = QProgressBar()
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(0)
        self._progress_bar.setVisible(False)
        layout.addWidget(self._progress_bar)

        self._status_label = QLabel("")
        self._status_label.setStyleSheet("color: #38BDF8; font-size: 11px;")
        layout.addWidget(self._status_label)

        layout.addStretch()

        # Action Buttons
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)

        self._exit_btn = QPushButton("Exit")
        self._exit_btn.clicked.connect(self.reject)
        btn_layout.addWidget(self._exit_btn)

        self._retry_btn = QPushButton("Retry Checks")
        self._retry_btn.clicked.connect(self.run_checks)
        btn_layout.addWidget(self._retry_btn)

        btn_layout.addStretch()

        self._continue_btn = QPushButton("Continue")
        self._continue_btn.setObjectName("primaryBtn")
        self._continue_btn.setEnabled(False)
        self._continue_btn.clicked.connect(self.accept)
        btn_layout.addWidget(self._continue_btn)

        layout.addLayout(btn_layout)

    def _create_check_card(
        self,
        title: str,
        desc: str,
        btn_text: str | None = None,
        btn_handler: Any | None = None,
    ) -> tuple[QFrame, QLabel, QPushButton | None]:
        frame = QFrame()
        frame.setStyleSheet("""
            QFrame {
                background-color: #1E293B;
                border: 1px solid #334155;
                border-radius: 8px;
                padding: 6px;
            }
        """)
        h_layout = QHBoxLayout(frame)
        h_layout.setContentsMargins(12, 8, 12, 8)
        h_layout.setSpacing(12)

        info_layout = QVBoxLayout()
        info_layout.setSpacing(2)

        lbl_title = QLabel(title)
        t_font = QFont("Segoe UI", 11)
        t_font.setBold(True)
        lbl_title.setFont(t_font)
        info_layout.addWidget(lbl_title)

        lbl_desc = QLabel(desc)
        lbl_desc.setStyleSheet("color: #94A3B8; font-size: 10px;")
        info_layout.addWidget(lbl_desc)

        h_layout.addLayout(info_layout, stretch=1)

        btn: QPushButton | None = None
        if btn_text and btn_handler:
            btn = QPushButton(btn_text)
            btn.setVisible(False)
            btn.clicked.connect(btn_handler)
            h_layout.addWidget(btn)

        badge = QLabel("Checking...")
        badge.setStyleSheet("color: #F59E0B; font-weight: bold; font-size: 11px;")
        h_layout.addWidget(badge)

        return frame, badge, btn

    def run_checks(self) -> None:
        """Execute permission and model asset checks."""
        self._continue_btn.setEnabled(False)
        self._status_label.setText("Verifying permissions and assets...")

        # 1. Camera check
        self._camera_ok, cam_msg = check_camera_permission(self._camera_index)
        if self._camera_ok:
            self._cam_badge.setText("Ready")
            self._cam_badge.setStyleSheet("color: #10B981; font-weight: bold;")
            if self._cam_btn:
                self._cam_btn.setVisible(False)
        else:
            self._cam_badge.setText("Action Needed")
            self._cam_badge.setStyleSheet("color: #EF4444; font-weight: bold;")
            if self._cam_btn:
                self._cam_btn.setVisible(True)

        # 2. Accessibility check
        self._access_ok, acc_msg = check_accessibility_permission()
        if self._access_ok:
            self._acc_badge.setText("Ready")
            self._acc_badge.setStyleSheet("color: #10B981; font-weight: bold;")
            if self._acc_btn:
                self._acc_btn.setVisible(False)
        else:
            self._acc_badge.setText("Action Needed")
            self._acc_badge.setStyleSheet("color: #EF4444; font-weight: bold;")
            if self._acc_btn:
                self._acc_btn.setVisible(True)

        # 3. Model check & download
        hand_ok = self._manager.is_model_available("hand_landmarker")
        face_ok = self._manager.is_model_available("face_landmarker")

        if hand_ok and face_ok:
            self._models_ok = True
            self._mod_badge.setText("Verified")
            self._mod_badge.setStyleSheet("color: #10B981; font-weight: bold;")
            self._progress_bar.setVisible(False)
            self._status_label.setText("All checks passed.")
            self._update_continue_state()
        else:
            self._models_ok = False
            self._mod_badge.setText("Downloading...")
            self._mod_badge.setStyleSheet("color: #06B6D4; font-weight: bold;")
            self._progress_bar.setVisible(True)
            self._progress_bar.setValue(0)
            self._start_model_download()

    def _start_model_download(self) -> None:
        """Launch background model download worker."""
        if self._worker is not None and self._worker.isRunning():
            return

        self._worker = ModelDownloadWorker(self._manager, self)
        self._worker.progressUpdated.connect(self._on_download_progress)
        self._worker.downloadComplete.connect(self._on_download_complete)
        self._worker.start()

    def _on_download_progress(self, pct: int, msg: str) -> None:
        self._progress_bar.setValue(pct)
        self._status_label.setText(msg)

    def _on_download_complete(self, success: bool, msg: str) -> None:
        if success:
            self._models_ok = True
            self._mod_badge.setText("Verified")
            self._mod_badge.setStyleSheet("color: #10B981; font-weight: bold;")
            self._progress_bar.setVisible(False)
            self._status_label.setText("Models downloaded and verified successfully.")
        else:
            self._models_ok = False
            self._mod_badge.setText("Failed")
            self._mod_badge.setStyleSheet("color: #EF4444; font-weight: bold;")
            self._status_label.setText(msg)

        self._update_continue_state()

    def _update_continue_state(self) -> None:
        can_continue = self._camera_ok and self._access_ok and self._models_ok
        self._continue_btn.setEnabled(can_continue)

    def closeEvent(self, event: Any) -> None:
        """Cancel running download worker cleanly before closing dialog (REG-03)."""
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self._worker.quit()
            self._worker.wait(1000)
            self._worker = None
        super().closeEvent(event)

    def reject(self) -> None:
        """Cancel worker on rejection/exit."""
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self._worker.quit()
            self._worker.wait(1000)
            self._worker = None
        super().reject()
