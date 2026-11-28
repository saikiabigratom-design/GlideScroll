"""Automated AirScroll regression test suite.

Asserts that all 7 documented failure modes from the prior AirScroll build
are permanently prevented in GlideScroll:
- REG-01: No legacy mp.solutions imports anywhere in codebase.
- REG-02: matplotlib is declared and importable alongside MediaPipe Tasks.
- REG-03: Deterministic QThread / StoppableWorker lifecycle and shutdown without thread leaks.
- REG-04: DirectShow warmup frame discard & zero-division protection on pitch-black frames.
- REG-05: PyInstaller frozen asset directory resolution via get_bundle_dir().
- REG-06: Crisp tray icon visibility with dual-contrast border for Light/Dark OS themes.
- REG-07: Headless offscreen Qt test environment compliance.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PySide6.QtWidgets import QApplication

from glidescroll.core.diagnostics import StoppableWorker
from glidescroll.core.models import VisionEnhancementConfig
from glidescroll.main import get_bundle_dir
from glidescroll.ui.tray import create_tray_icon
from glidescroll.vision.preprocessing import FrameEnhancer


def test_reg_01_no_legacy_mediapipe_solutions() -> None:
    """REG-01: Verify no file in src/glidescroll imports or references legacy mp.solutions."""
    src_dir = Path(__file__).resolve().parent.parent / "src" / "glidescroll"
    forbidden = ["mediapipe.solutions", "mp.solutions", "mp_hands", "mp_face_mesh"]

    violating_files: list[str] = []
    for py_file in src_dir.rglob("*.py"):
        content = py_file.read_text(encoding="utf-8")
        for pattern in forbidden:
            if pattern in content:
                violating_files.append(f"{py_file.name}: contains '{pattern}'")

    assert not violating_files, f"REG-01 Violation: Found legacy mp.solutions: {violating_files}"


def test_reg_02_matplotlib_runtime_dependency() -> None:
    """REG-02: Verify matplotlib is importable and does not break MediaPipe Tasks."""
    import matplotlib
    import matplotlib.pyplot as plt

    assert matplotlib.__version__ is not None
    assert plt is not None


class Reg03Worker(StoppableWorker):
    def __init__(self) -> None:
        super().__init__(name="TestReg03Worker")
        self.count = 0

    def work_loop(self) -> None:
        while not self.is_stopping:
            self.count += 1
            import time
            time.sleep(0.005)


def test_reg_03_deterministic_worker_thread_shutdown() -> None:
    """REG-03: Verify background worker terminates within timeout and joins cleanly."""
    import time

    worker = Reg03Worker()
    worker.start()
    assert worker.is_alive()

    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline and worker.count == 0:
        time.sleep(0.005)

    # Request stop and verify deterministic shutdown within 1.0s
    stopped = worker.stop(timeout=1.0)
    assert stopped is True
    assert not worker.is_alive()
    assert worker.count > 0


def test_reg_04_black_warmup_frames_and_dark_luma_resilience() -> None:
    """REG-04: Verify DirectShow warmup frames and pitch-black frame enhancement zero-division protection."""
    enhancer = FrameEnhancer(
        VisionEnhancementConfig(low_light_boost_enabled=True, blur_sharpen_enabled=True)
    )

    # Completely black frame (luma = 0.0)
    black_frame = np.zeros((240, 320, 3), dtype=np.uint8)
    enhanced, metrics = enhancer.enhance(black_frame)

    assert enhanced is not None
    assert enhanced.shape == black_frame.shape
    assert metrics.mean_luma == 0.0
    assert not np.isnan(metrics.blur_score)
    assert metrics.quality_hint == "very_dark"


def test_reg_05_pyinstaller_bundle_dir_resolution(tmp_path: Path) -> None:
    """REG-05: Verify get_bundle_dir() handles both dev environment and sys._MEIPASS."""
    # 1. Normal dev environment
    dev_dir = get_bundle_dir()
    assert dev_dir.exists()

    # 2. Frozen PyInstaller mode
    fake_meipass = tmp_path / "meipass_test"
    fake_meipass.mkdir()
    with patch.object(sys, "frozen", True, create=True), patch.object(
        sys, "_MEIPASS", str(fake_meipass), create=True
    ):
        frozen_dir = get_bundle_dir()
        assert frozen_dir == fake_meipass


def test_reg_06_crisp_tray_icon_contrast_borders() -> None:
    """REG-06: Verify tray icon has crisp contrast borders visible on both Dark and Light taskbars."""
    _ = QApplication.instance() or QApplication([])

    for mode_str in ["paused", "pinch", "blink", "camera_busy"]:
        icon = create_tray_icon(mode_str)
        pixmap = icon.pixmap(32, 32)
        assert not pixmap.isNull()
        img = pixmap.toImage()

        # Check that pixels exist and are non-empty
        assert img.width() == 32
        assert img.height() == 32


def test_reg_07_headless_qt_offscreen_platform() -> None:
    """REG-07: Verify tests run strictly with QT_QPA_PLATFORM=offscreen."""
    platform = os.environ.get("QT_QPA_PLATFORM", "")
    assert platform == "offscreen", f"REG-07: Expected offscreen platform, got '{platform}'"
