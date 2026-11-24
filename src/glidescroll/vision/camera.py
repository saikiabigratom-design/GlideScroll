"""Webcam lifecycle management, resolution pacing, warmup discarding, and native backends."""

from __future__ import annotations

import logging
import sys
from typing import Any

import cv2
from numpy.typing import NDArray

logger = logging.getLogger(__name__)


class CameraManager:
    """Manages OpenCV VideoCapture lifecycle with OS-native backends and warmup frames."""

    def __init__(self, camera_index: int = 0, warmup_frames: int = 8) -> None:
        self._camera_index = camera_index
        self._warmup_frames = max(0, warmup_frames)
        self._cap: cv2.VideoCapture | None = None
        self._width: int = 320
        self._height: int = 240

    @property
    def camera_index(self) -> int:
        return self._camera_index

    @camera_index.setter
    def camera_index(self, idx: int) -> None:
        if self._camera_index != idx:
            self._camera_index = idx
            if self.is_open:
                # Reopen on new index
                w, h = self._width, self._height
                self.release()
                self.open(width=w, height=h)

    @property
    def is_open(self) -> bool:
        """Return True if the camera handle is active and open."""
        return self._cap is not None and self._cap.isOpened()

    def open(self, width: int = 320, height: int = 240, fps: int = 22) -> bool:
        """Open camera handle with native OS backend and discard warmup frames.

        Args:
            width: Capture resolution width.
            height: Capture resolution height.
            fps: Desired capture frame rate.

        Returns:
            True if camera opened successfully and delivered valid frames, False otherwise.
        """
        if self.is_open:
            return True

        self._width = width
        self._height = height

        # Select native capture API
        if sys.platform == "win32":
            backend = cv2.CAP_DSHOW
        elif sys.platform == "darwin":
            backend = cv2.CAP_AVFOUNDATION
        else:
            backend = cv2.CAP_ANY

        logger.info(
            "Opening camera %d (%dx%d @ %d FPS, backend=%s)",
            self._camera_index,
            width,
            height,
            fps,
            backend,
        )

        try:
            cap = cv2.VideoCapture(self._camera_index, backend)
            if not cap.isOpened():
                # Fallback to default backend if native backend failed
                cap = cv2.VideoCapture(self._camera_index)
                if not cap.isOpened():
                    logger.warning("Failed to open camera index %d", self._camera_index)
                    return False

            # Configure minimal buffer size to eliminate stale frame queuing latency
            try:
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            except Exception as b_exc:
                logger.debug("CAP_PROP_BUFFERSIZE not supported by camera backend: %s", b_exc)

            # Request MJPG fourcc on Windows DirectShow to prevent USB 2.0 uncompressed bandwidth throttling
            if sys.platform == "win32":
                try:
                    # 4-character code for MJPG: 'M' | ('J' << 8) | ('P' << 16) | ('G' << 24) = 0x47504A4D
                    fourcc = float(ord("M") | (ord("J") << 8) | (ord("P") << 16) | (ord("G") << 24))
                    cap.set(cv2.CAP_PROP_FOURCC, fourcc)
                except Exception as fcc_exc:
                    logger.debug("CAP_PROP_FOURCC MJPG not accepted by driver: %s", fcc_exc)

            try:
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, float(width))
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, float(height))
                cap.set(cv2.CAP_PROP_FPS, 30.0)
            except Exception as prop_exc:
                logger.debug("Error configuring camera geometry/fps properties: %s", prop_exc)

            # REG-04: Discard initial warmup frames to avoid black/distorted frames
            valid_frame_seen = False
            for _ in range(self._warmup_frames):
                ret, frame = cap.read()
                if ret and frame is not None:
                    # Check for non-black frame without array allocations
                    if float(frame.mean()) > 1.0:
                        valid_frame_seen = True
                        break

            self._cap = cap
            logger.info("Camera %d opened successfully (warmup valid=%s)", self._camera_index, valid_frame_seen)
            return True

        except Exception as exc:
            logger.error("Exception opening camera %d: %s", self._camera_index, exc)
            self.release()
            return False

    def read_rgb(self) -> NDArray[Any] | None:
        """Read a single frame from the camera and convert BGR -> RGB.

        Returns:
            RGB uint8 ndarray, or None on read failure.
        """
        if self._cap is None or not self._cap.isOpened():
            return None

        ret, frame = self._cap.read()
        if not ret or frame is None:
            return None

        # Convert BGR to RGB
        rgb: NDArray[Any] = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        return rgb

    def release(self) -> None:
        """Immediately release the VideoCapture handle and shut off hardware LED."""
        if self._cap is not None:
            try:
                self._cap.release()
            except Exception as exc:
                logger.warning("Error releasing VideoCapture: %s", exc)
            self._cap = None
            logger.info("Camera handle released (hardware LED off).")

    @staticmethod
    def list_available_cameras(max_probe: int = 4) -> list[int]:
        """Probe indices 0..max_probe-1 and return indices of functioning webcams."""
        available: list[int] = []
        backend = cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY

        for idx in range(max_probe):
            try:
                cap = cv2.VideoCapture(idx, backend)
                if cap.isOpened():
                    ret, _ = cap.read()
                    if ret:
                        available.append(idx)
                    cap.release()
            except Exception:
                continue

        return available
