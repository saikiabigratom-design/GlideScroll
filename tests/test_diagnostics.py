"""Unit tests for diagnostics, rate tracking, latency timing, workers, and logging."""

import time
from pathlib import Path

import pytest

from glidescroll.core.diagnostics import LatencyTimer, RollingRateTracker, StoppableWorker
from glidescroll.core.logging_setup import setup_logging


def test_rolling_rate_tracker_accuracy() -> None:
    """Verify rate tracker calculates frequency accurately with simulated timestamps."""
    tracker = RollingRateTracker(window_size=10)
    assert tracker.rate == 0.0

    # 1 tick is insufficient for rate
    tracker.tick(100.0)
    assert tracker.rate == 0.0

    # Simulate 5 ticks at 50 ms intervals (20 Hz)
    for i in range(1, 6):
        rate = tracker.tick(100.0 + i * 0.05)

    assert pytest.approx(rate, rel=1e-3) == 20.0
    assert pytest.approx(tracker.rate, rel=1e-3) == 20.0

    # Reset
    tracker.reset()
    assert tracker.rate == 0.0


def test_latency_timer_context_and_manual() -> None:
    """Verify LatencyTimer measures elapsed duration in ms and us."""
    timer = LatencyTimer()
    assert timer.elapsed_ms == 0.0

    # Context manager usage
    with LatencyTimer() as ctx_timer:
        time.sleep(0.02)

    assert ctx_timer.elapsed_ms >= 15.0  # At least 15 ms
    assert ctx_timer.elapsed_us >= 15_000.0

    # Manual start/stop
    timer.start()
    time.sleep(0.01)
    duration = timer.stop()
    assert duration >= 8.0
    assert timer.elapsed_ms == duration


class DummyWorker(StoppableWorker):
    """Test worker that counts loops until stopped."""

    def __init__(self) -> None:
        super().__init__(name="DummyWorker")
        self.count = 0

    def work_loop(self) -> None:
        while not self.is_stopping:
            self.count += 1
            time.sleep(0.005)


class FailingWorker(StoppableWorker):
    """Test worker that deliberately raises an exception."""

    def work_loop(self) -> None:
        time.sleep(0.005)
        raise RuntimeError("Simulated worker failure")


def test_stoppable_worker_clean_shutdown() -> None:
    """Verify worker terminates cleanly within timeout."""
    worker = DummyWorker()
    worker.start()
    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline and worker.count == 0:
        time.sleep(0.005)

    assert worker.count > 0
    clean = worker.stop(timeout=1.0)
    assert clean is True
    assert not worker.is_alive()
    assert worker.exception is None


def test_stoppable_worker_captures_exceptions() -> None:
    """Verify worker captures fatal errors without crashing host thread."""
    error_captured: list[Exception] = []

    def on_error(exc: Exception) -> None:
        error_captured.append(exc)

    worker = FailingWorker(name="FailingWorker", on_error=on_error)
    worker.start()
    worker.join(timeout=1.0)

    assert not worker.is_alive()
    assert worker.exception is not None
    assert isinstance(worker.exception, RuntimeError)
    assert "Simulated worker failure" in str(worker.exception)
    assert len(error_captured) == 1

    with pytest.raises(RuntimeError, match="Simulated worker failure"):
        worker.check_exception()


def test_logging_setup_creates_file(tmp_path: Path) -> None:
    """Verify setup_logging writes to rotating file."""
    log_dir = tmp_path / "logs"
    logger = setup_logging(log_dir=log_dir, debug=True, log_to_console=False)

    test_message = "GlideScroll diagnostic log message test"
    logger.info(test_message)

    # Flush handlers
    for h in logger.handlers:
        h.flush()

    log_file = log_dir / "glidescroll.log"
    assert log_file.exists()
    content = log_file.read_text(encoding="utf-8")
    assert test_message in content

    # Clean up handlers so file is not locked on Windows
    for h in list(logger.handlers):
        logger.removeHandler(h)
        h.close()
