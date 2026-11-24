"""Unit tests for MediaPipe .task ModelAssetManager and integrity checking."""

import hashlib
import threading
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from glidescroll.vision.models import (
    MODEL_REGISTRY,
    ModelAssetManager,
    ModelSpec,
    resolve_model_path,
    verify_sha256,
)


def test_registry_contains_required_models() -> None:
    """Verify both Hand and Face landmarker models are present in registry."""
    assert "hand_landmarker" in MODEL_REGISTRY
    assert "face_landmarker" in MODEL_REGISTRY

    for name, spec in MODEL_REGISTRY.items():
        assert spec.name == name
        assert spec.filename.endswith(".task")
        assert spec.url.startswith("https://")
        assert len(spec.sha256) == 64
        assert spec.expected_size > 1_000_000


def test_verify_sha256(tmp_path: Path) -> None:
    """Verify SHA-256 checking against valid, corrupted, and non-existent files."""
    dummy_file = tmp_path / "test.bin"
    content = b"GlideScroll MediaPipe Test Payload"
    dummy_file.write_bytes(content)
    expected_hash = hashlib.sha256(content).hexdigest()

    assert verify_sha256(dummy_file, expected_hash) is True
    assert verify_sha256(dummy_file, "0" * 64) is False
    assert verify_sha256(tmp_path / "nonexistent.bin", expected_hash) is False


def test_resolve_model_path_cache_hit(tmp_path: Path) -> None:
    """Verify resolve_model_path recognizes pre-existing verified files."""
    spec = MODEL_REGISTRY["hand_landmarker"]
    cached_file = tmp_path / spec.filename
    content = b"mock content"
    cached_file.write_bytes(content)

    # With bad hash (and ignoring source assets), resolve_model_path returns None
    orig_is_file = Path.is_file
    with patch.object(
        Path,
        "is_file",
        autospec=True,
        side_effect=lambda self: False if "assets" in str(self) else orig_is_file(self),
    ):
        assert resolve_model_path("hand_landmarker", cache_dir=tmp_path) is None

    # With matching hash in spec
    test_spec = ModelSpec(
        name="test_model",
        filename="test_model.task",
        url="https://example.com/test_model.task",
        expected_size=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
    )
    with patch.dict(MODEL_REGISTRY, {"test_model": test_spec}):
        test_file = tmp_path / "test_model.task"
        test_file.write_bytes(content)
        resolved = resolve_model_path("test_model", cache_dir=tmp_path)
        assert resolved == test_file


def test_ensure_model_mock_download(tmp_path: Path) -> None:
    """Verify ensure_model downloads, checks progress, and saves verified model."""
    content = b"Verified binary content for model stream"
    digest = hashlib.sha256(content).hexdigest()

    mock_spec = ModelSpec(
        name="mock_task",
        filename="mock_task.task",
        url="https://example.com/mock.task",
        expected_size=len(content),
        sha256=digest,
    )

    mock_resp = MagicMock()
    mock_resp.read.side_effect = [content[:10], content[10:], b""]
    mock_resp.headers = {"Content-Length": str(len(content))}
    mock_resp.__enter__.return_value = mock_resp

    progress_events: list[tuple[int, int]] = []

    def on_progress(downloaded: int, total: int) -> None:
        progress_events.append((downloaded, total))

    manager = ModelAssetManager(cache_dir=tmp_path)

    with patch.dict(MODEL_REGISTRY, {"mock_task": mock_spec}):
        with patch("urllib.request.urlopen", return_value=mock_resp):
            final_path = manager.ensure_model("mock_task", progress_cb=on_progress)

            assert final_path.exists()
            assert final_path.name == "mock_task.task"
            assert final_path.read_bytes() == content
            assert len(progress_events) >= 2
            assert progress_events[-1] == (len(content), len(content))

            # Second call should be a cache hit without urlopen
            with patch("urllib.request.urlopen") as unused_urlopen:
                cached = manager.ensure_model("mock_task")
                assert cached == final_path
                unused_urlopen.assert_not_called()


def test_ensure_model_corrupt_rejected(tmp_path: Path) -> None:
    """Verify corrupt download payload raises ValueError and removes part file."""
    content = b"Corrupted bytes"
    mock_spec = ModelSpec(
        name="mock_corrupt",
        filename="mock_corrupt.task",
        url="https://example.com/corrupt.task",
        expected_size=len(content),
        sha256="f" * 64,  # Intentional mismatch
    )

    mock_resp = MagicMock()
    mock_resp.read.side_effect = [content, b""]
    mock_resp.headers = {"Content-Length": str(len(content))}
    mock_resp.__enter__.return_value = mock_resp

    manager = ModelAssetManager(cache_dir=tmp_path)

    with patch.dict(MODEL_REGISTRY, {"mock_corrupt": mock_spec}):
        with patch("urllib.request.urlopen", return_value=mock_resp):
            with pytest.raises(ValueError, match="Integrity check failed"):
                manager.ensure_model("mock_corrupt")

    # Verify no leaked .part or final files
    assert not (tmp_path / "mock_corrupt.task").exists()
    assert not (tmp_path / "mock_corrupt.task.part").exists()


def test_ensure_model_cancellation(tmp_path: Path) -> None:
    """Verify cancel_token stops in-progress download."""
    cancel_token = threading.Event()
    cancel_token.set()  # Cancelled before read

    mock_spec = ModelSpec(
        name="mock_cancel",
        filename="mock_cancel.task",
        url="https://example.com/cancel.task",
        expected_size=100,
        sha256="a" * 64,
    )

    mock_resp = MagicMock()
    mock_resp.headers = {"Content-Length": "100"}
    mock_resp.__enter__.return_value = mock_resp

    manager = ModelAssetManager(cache_dir=tmp_path)

    with patch.dict(MODEL_REGISTRY, {"mock_cancel": mock_spec}):
        with patch("urllib.request.urlopen", return_value=mock_resp):
            with pytest.raises(RuntimeError, match="cancelled"):
                manager.ensure_model("mock_cancel", cancel_token=cancel_token)
