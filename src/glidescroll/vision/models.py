"""MediaPipe .task model asset manager, pinned integrity verification, and downloader."""

from __future__ import annotations

import hashlib
import logging
import os
import sys
import threading
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from glidescroll.core.config import get_models_dir

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[int, int], None]  # (bytes_downloaded, total_bytes)


@dataclass(frozen=True, slots=True)
class ModelSpec:
    """Specification for a MediaPipe vision task neural network model."""

    name: str
    filename: str
    url: str
    expected_size: int
    sha256: str


MODEL_REGISTRY: dict[str, ModelSpec] = {
    "hand_landmarker": ModelSpec(
        name="hand_landmarker",
        filename="hand_landmarker.task",
        url="https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task",
        expected_size=7819105,
        sha256="fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1",
    ),
    "face_landmarker": ModelSpec(
        name="face_landmarker",
        filename="face_landmarker.task",
        url="https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task",
        expected_size=3758596,
        sha256="64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff",
    ),
}


def verify_sha256(path: Path, expected_hex: str) -> bool:
    """Verify that the SHA-256 hash of a file matches the expected digest."""
    if not path.is_file():
        return False

    hasher = hashlib.sha256()
    try:
        with path.open("rb") as f:
            while chunk := f.read(65536):
                hasher.update(chunk)
        return hasher.hexdigest().lower() == expected_hex.lower()
    except Exception as exc:
        logger.warning("Error computing SHA-256 for %s: %s", path, exc)
        return False


def resolve_model_path(model_name: str, cache_dir: Path | None = None) -> Path | None:
    """Check bundled paths and local cache for a valid, verified model file."""
    spec = MODEL_REGISTRY.get(model_name)
    if spec is None:
        raise ValueError(f"Unknown model name '{model_name}'. Available: {list(MODEL_REGISTRY.keys())}")

    # 1. Check frozen PyInstaller bundle directory
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        meipass_base = Path(getattr(sys, "_MEIPASS", ""))
        bundled_task = meipass_base / "assets" / "models" / spec.filename
        if bundled_task.is_file() and verify_sha256(bundled_task, spec.sha256):
            return bundled_task

    # 2. Check source tree bundled assets directory
    source_assets = Path(__file__).resolve().parent.parent / "assets" / "models" / spec.filename
    if source_assets.is_file() and verify_sha256(source_assets, spec.sha256):
        return source_assets

    # 3. Check persistent user cache directory
    target_cache_dir = cache_dir or get_models_dir()
    cached_path = target_cache_dir / spec.filename
    if cached_path.is_file() and verify_sha256(cached_path, spec.sha256):
        return cached_path

    return None


class ModelAssetManager:
    """Manages downloading, verifying, and locating MediaPipe Task models."""

    def __init__(self, cache_dir: Path | None = None) -> None:
        self._cache_dir = cache_dir or get_models_dir()
        self._lock = threading.Lock()

    @property
    def cache_dir(self) -> Path:
        """Return the model storage directory."""
        return self._cache_dir

    def is_model_available(self, model_name: str) -> bool:
        """Return True if the model exists and passes integrity check."""
        return resolve_model_path(model_name, self._cache_dir) is not None

    def get_model_path(self, model_name: str) -> Path | None:
        """Return the path to an already verified model, or None if missing."""
        return resolve_model_path(model_name, self._cache_dir)

    def ensure_model(
        self,
        model_name: str,
        progress_cb: ProgressCallback | None = None,
        cancel_token: threading.Event | None = None,
    ) -> Path:
        """Ensure a model is available locally, downloading and verifying it if needed.

        Args:
            model_name: "hand_landmarker" or "face_landmarker"
            progress_cb: Optional callback receiving (bytes_downloaded, total_bytes)
            cancel_token: Optional threading.Event to abort download

        Returns:
            The Path to the verified .task file.

        Raises:
            ValueError: If the model is unknown or SHA-256 verification fails.
            RuntimeError: If download was cancelled or network error occurred.
        """
        spec = MODEL_REGISTRY.get(model_name)
        if spec is None:
            raise ValueError(f"Unknown model: '{model_name}'. Available: {list(MODEL_REGISTRY.keys())}")

        with self._lock:
            existing = resolve_model_path(model_name, self._cache_dir)
            if existing is not None:
                if progress_cb:
                    progress_cb(spec.expected_size, spec.expected_size)
                return existing

            self._cache_dir.mkdir(parents=True, exist_ok=True)
            final_path = self._cache_dir / spec.filename
            part_path = self._cache_dir / f"{spec.filename}.part"

            logger.info("Downloading %s from %s to %s", spec.filename, spec.url, part_path)
            req = urllib.request.Request(spec.url, headers={"User-Agent": "GlideScroll/1.0"})

            try:
                with urllib.request.urlopen(req, timeout=30) as resp, part_path.open("wb") as out_f:
                    total_bytes = int(resp.headers.get("Content-Length", spec.expected_size))
                    downloaded = 0
                    chunk_size = 65536

                    while True:
                        if cancel_token is not None and cancel_token.is_set():
                            raise RuntimeError(f"Download of {spec.filename} was cancelled.")

                        chunk = resp.read(chunk_size)
                        if not chunk:
                            break

                        out_f.write(chunk)
                        downloaded += len(chunk)

                        if progress_cb:
                            progress_cb(downloaded, total_bytes)

                # Verify SHA-256 before committing
                if not verify_sha256(part_path, spec.sha256):
                    part_path.unlink(missing_ok=True)
                    raise ValueError(
                        f"Integrity check failed for {spec.filename}: SHA-256 mismatch against {spec.sha256}"
                    )

                # Atomic rename
                os.replace(part_path, final_path)
                logger.info("Successfully installed %s to %s", spec.filename, final_path)
                return final_path

            except Exception:
                part_path.unlink(missing_ok=True)
                raise
