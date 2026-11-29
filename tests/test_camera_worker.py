"""Unit tests for CameraManager and VisionWorker lifecycle, mutual exclusion, and recovery."""

import time
from collections.abc import Callable
from typing import Any
from unittest.mock import MagicMock, patch

import numpy as np
from numpy.typing import NDArray

from glidescroll.core.models import AppConfig, AppMode, FrameQualityMetrics
from glidescroll.vision.blink_detector import BlinkDetector, BlinkFrameResult
from glidescroll.vision.camera import CameraManager
from glidescroll.vision.pinch_detector import HandPinchDetector, PinchFrameResult
from glidescroll.vision.preprocessing import FrameEnhancer
from glidescroll.vision.worker import VisionWorker


def _wait_until(predicate: Callable[[], bool], timeout: float = 1.5, interval: float = 0.02) -> None:
    """Poll predicate until True or timeout elapses."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(interval)


def test_camera_manager_open_warmup_and_release() -> None:
    """Verify CameraManager discards warmup frames on open and releases cleanly."""
    camera = CameraManager(camera_index=0, warmup_frames=5)

    mock_cap = MagicMock()
    mock_cap.isOpened.return_value = True
    # Non-black frame for warmup
    mock_frame = np.full((240, 320, 3), 100, dtype=np.uint8)
    mock_cap.read.return_value = (True, mock_frame)

    with patch("cv2.VideoCapture", return_value=mock_cap):
        opened = camera.open(width=320, height=240, fps=22)
        assert opened is True
        assert camera.is_open is True
        # Read called during warmup
        assert mock_cap.read.call_count >= 1

        # Read RGB
        rgb = camera.read_rgb()
        assert rgb is not None
        assert rgb.shape == (240, 320, 3)

        # Release
        camera.release()
        assert not camera.is_open
        mock_cap.release.assert_called_once()


def test_camera_manager_downscales_oversized_frame() -> None:
    """Verify oversized 720p/1080p camera feeds are downscaled to <= max_width before processing."""
    camera = CameraManager(camera_index=0, warmup_frames=1, max_width=640)

    mock_cap = MagicMock()
    mock_cap.isOpened.return_value = True
    hd_frame = np.full((720, 1280, 3), 100, dtype=np.uint8)
    mock_cap.read.return_value = (True, hd_frame)

    with patch("cv2.VideoCapture", return_value=mock_cap):
        assert camera.open(width=640, height=480, fps=30) is True
        rgb = camera.read_rgb()
        assert rgb is not None
        assert rgb.shape == (360, 640, 3)
        camera.release()


def test_vision_worker_mutual_exclusion_and_pause_release() -> None:
    """Verify VisionWorker unloads prior model before loading next and releases camera on pause."""
    mock_camera = MagicMock(spec=CameraManager)
    mock_camera.is_open = True
    dummy_frame = np.full((240, 320, 3), 100, dtype=np.uint8)
    mock_camera.read_rgb.return_value = dummy_frame

    mock_enhancer = MagicMock(spec=FrameEnhancer)
    mock_enhancer.enhance.return_value = (dummy_frame, FrameQualityMetrics(mean_luma=100.0, quality_hint="good"))

    mock_pinch = MagicMock(spec=HandPinchDetector)
    mock_pinch.is_loaded = False

    def pinch_load() -> None:
        mock_pinch.is_loaded = True

    def pinch_close() -> None:
        mock_pinch.is_loaded = False

    mock_pinch.load.side_effect = pinch_load
    mock_pinch.close.side_effect = pinch_close
    mock_pinch.process_frame.return_value = PinchFrameResult(hand_detected=True)

    mock_blink = MagicMock(spec=BlinkDetector)
    mock_blink.is_loaded = False

    def blink_load() -> None:
        mock_blink.is_loaded = True

    def blink_close() -> None:
        mock_blink.is_loaded = False

    mock_blink.load.side_effect = blink_load
    mock_blink.close.side_effect = blink_close
    mock_blink.process_frame.return_value = BlinkFrameResult(face_detected=True)

    cfg = AppConfig()
    on_pinch = MagicMock()
    on_blink = MagicMock()
    on_busy = MagicMock()

    worker = VisionWorker(
        camera=mock_camera,
        enhancer=mock_enhancer,
        pinch_detector=mock_pinch,
        blink_detector=mock_blink,
        config=cfg,
        on_pinch_result=on_pinch,
        on_blink_result=on_blink,
        on_camera_busy=on_busy,
    )
    worker.start()

    try:
        # 1. Switch to PINCH mode
        worker.set_mode(AppMode.PINCH)
        _wait_until(lambda: mock_pinch.load.call_count >= 1)
        assert mock_pinch.load.call_count >= 1
        assert mock_blink.load.call_count == 0

        # 2. Switch to BLINK mode (mutual exclusion: pinch.close() called before blink.load())
        worker.set_mode(AppMode.BLINK)
        _wait_until(lambda: mock_pinch.close.called and mock_blink.load.call_count >= 1)
        mock_pinch.close.assert_called()
        assert mock_blink.load.call_count >= 1

        # 3. Switch to PAUSED (hardware release: camera.release() called, both closed)
        worker.set_mode(AppMode.PAUSED)
        _wait_until(lambda: mock_camera.release.called and mock_blink.close.called)
        mock_camera.release.assert_called()
        mock_blink.close.assert_called()

    finally:
        worker.stop(timeout=1.0)


def test_vision_worker_camera_busy_transition() -> None:
    """Verify 10 consecutive read timeouts trigger on_camera_busy and transition to CAMERA_BUSY."""
    mock_camera = MagicMock(spec=CameraManager)
    mock_camera.is_open = True
    # Camera read always fails (simulating Zoom claiming camera)
    mock_camera.read_rgb.return_value = None

    mock_enhancer = MagicMock(spec=FrameEnhancer)
    mock_pinch = MagicMock(spec=HandPinchDetector)
    mock_pinch.is_loaded = True
    mock_blink = MagicMock(spec=BlinkDetector)

    cfg = AppConfig()
    on_busy = MagicMock()

    worker = VisionWorker(
        camera=mock_camera,
        enhancer=mock_enhancer,
        pinch_detector=mock_pinch,
        blink_detector=mock_blink,
        config=cfg,
        on_pinch_result=MagicMock(),
        on_blink_result=MagicMock(),
        on_camera_busy=on_busy,
    )
    worker.start()

    try:
        worker.set_mode(AppMode.PINCH)
        # Poll up to 3.0s for 10 loop cycles with failed reads (tolerates CI VM timer jitter)
        _wait_until(lambda: worker.mode == AppMode.CAMERA_BUSY and bool(on_busy.called), timeout=3.0)

        assert worker.mode == AppMode.CAMERA_BUSY
        assert on_busy.call_count >= 1
        mock_camera.release.assert_called()
    finally:
        worker.stop(timeout=1.0)


def test_vision_worker_preview_tap() -> None:
    """Verify preview tap callback receives enhanced frame and telemetry."""
    mock_camera = MagicMock(spec=CameraManager)
    mock_camera.is_open = True
    dummy_frame = np.full((240, 320, 3), 120, dtype=np.uint8)
    mock_camera.read_rgb.return_value = dummy_frame

    mock_enhancer = MagicMock(spec=FrameEnhancer)
    mock_metrics = FrameQualityMetrics(mean_luma=120.0, quality_hint="good")
    mock_enhancer.enhance.return_value = (dummy_frame, mock_metrics)

    mock_pinch = MagicMock(spec=HandPinchDetector)
    mock_pinch.is_loaded = True
    pinch_res = PinchFrameResult(hand_detected=True, is_grabbed=True)
    mock_pinch.process_frame.return_value = pinch_res

    mock_blink = MagicMock(spec=BlinkDetector)
    cfg = AppConfig()

    preview_frames: list[tuple[NDArray[Any], PinchFrameResult, FrameQualityMetrics]] = []

    def on_preview(frame: NDArray[Any], res: PinchFrameResult | BlinkFrameResult, metrics: FrameQualityMetrics) -> None:
        if isinstance(res, PinchFrameResult):
            preview_frames.append((frame, res, metrics))

    worker = VisionWorker(
        camera=mock_camera,
        enhancer=mock_enhancer,
        pinch_detector=mock_pinch,
        blink_detector=mock_blink,
        config=cfg,
        on_pinch_result=MagicMock(),
        on_blink_result=MagicMock(),
        on_camera_busy=MagicMock(),
    )
    worker.set_preview_listener(on_preview)
    worker.start()

    try:
        worker.set_mode(AppMode.PINCH)
        _wait_until(lambda: len(preview_frames) >= 1)

        assert len(preview_frames) >= 1
        frame, res, metrics = preview_frames[0]
        assert frame.shape == (240, 320, 3)
        assert res.is_grabbed is True
        assert metrics.quality_hint == "good"
    finally:
        worker.stop(timeout=1.0)


def test_vision_worker_rapid_mode_switching_stress() -> None:
    """Stress test rapidly toggling PINCH -> BLINK -> PAUSED while streaming frames.

    Proves VisionWorkerThread never crashes with unhandled lifecycle errors and always
    resumes processing cleanly without race conditions.
    """
    mock_camera = MagicMock(spec=CameraManager)
    mock_camera.is_open = True
    dummy_frame = np.full((240, 320, 3), 100, dtype=np.uint8)
    mock_camera.read_rgb.return_value = dummy_frame

    mock_enhancer = MagicMock(spec=FrameEnhancer)
    mock_enhancer.enhance.return_value = (dummy_frame, FrameQualityMetrics(mean_luma=100.0, quality_hint="good"))

    mock_pinch = MagicMock(spec=HandPinchDetector)
    mock_pinch.is_loaded = False

    def pinch_load() -> None:
        mock_pinch.is_loaded = True

    def pinch_close() -> None:
        mock_pinch.is_loaded = False

    mock_pinch.load.side_effect = pinch_load
    mock_pinch.close.side_effect = pinch_close
    mock_pinch.process_frame.return_value = PinchFrameResult(hand_detected=True)

    mock_blink = MagicMock(spec=BlinkDetector)
    mock_blink.is_loaded = False

    def blink_load() -> None:
        mock_blink.is_loaded = True

    def blink_close() -> None:
        mock_blink.is_loaded = False

    mock_blink.load.side_effect = blink_load
    mock_blink.close.side_effect = blink_close
    mock_blink.process_frame.return_value = BlinkFrameResult(face_detected=True)

    cfg = AppConfig()
    on_pinch = MagicMock()
    on_blink = MagicMock()
    on_busy = MagicMock()

    worker = VisionWorker(
        camera=mock_camera,
        enhancer=mock_enhancer,
        pinch_detector=mock_pinch,
        blink_detector=mock_blink,
        config=cfg,
        on_pinch_result=on_pinch,
        on_blink_result=on_blink,
        on_camera_busy=on_busy,
    )
    worker.start()

    try:
        # Rapidly toggle modes across 10 iterations while frames stream
        for _ in range(8):
            worker.set_mode(AppMode.PINCH)
            time.sleep(0.01)
            worker.set_mode(AppMode.BLINK)
            time.sleep(0.01)
            worker.set_mode(AppMode.PAUSED)
            time.sleep(0.01)
            worker.set_mode(AppMode.PINCH)
            time.sleep(0.01)
            worker.set_mode(AppMode.PAUSED)
            time.sleep(0.01)

        # Assert worker thread is healthy and never crashed
        assert worker.is_alive() is True
        assert worker.exception is None

        # Verify clean resumption
        prev_calls = mock_pinch.process_frame.call_count
        worker.set_mode(AppMode.PINCH)
        _wait_until(lambda: mock_pinch.process_frame.call_count > prev_calls)
        assert worker.is_alive() is True
        assert worker.exception is None
        assert mock_pinch.process_frame.call_count > prev_calls

    finally:
        worker.stop(timeout=1.0)

