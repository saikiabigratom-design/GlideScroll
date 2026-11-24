"""Diagnostic metrics, rate trackers, timing utilities, and robust worker lifecycles."""

from __future__ import annotations

import collections
import logging
import threading
import time
from collections.abc import Callable
from types import TracebackType

logger = logging.getLogger(__name__)


class RollingRateTracker:
    """Computes a sliding-window event rate (e.g., frames per second) using monotonic timestamps."""

    def __init__(self, window_size: int = 30) -> None:
        self._window_size = max(2, window_size)
        self._timestamps: collections.deque[float] = collections.deque(maxlen=self._window_size)
        self._lock = threading.Lock()

    def tick(self, timestamp_sec: float | None = None) -> float:
        """Record an event timestamp and return the current rate estimate in Hz."""
        ts = timestamp_sec if timestamp_sec is not None else time.perf_counter()
        with self._lock:
            self._timestamps.append(ts)
            return self._calculate_rate()

    @property
    def rate(self) -> float:
        """Return the current estimated frequency in Hz."""
        with self._lock:
            return self._calculate_rate()

    def reset(self) -> None:
        """Clear all recorded timestamps."""
        with self._lock:
            self._timestamps.clear()

    def _calculate_rate(self) -> float:
        if len(self._timestamps) < 2:
            return 0.0
        elapsed = self._timestamps[-1] - self._timestamps[0]
        if elapsed <= 0.0:
            return 0.0
        return (len(self._timestamps) - 1) / elapsed


class LatencyTimer:
    """High-resolution monotonic timer supporting context manager and manual stop/start."""

    def __init__(self) -> None:
        self._start_ns: int = 0
        self._stop_ns: int = 0
        self._running: bool = False

    def start(self) -> None:
        """Start or restart the timer."""
        self._start_ns = time.perf_counter_ns()
        self._stop_ns = 0
        self._running = True

    def stop(self) -> float:
        """Stop the timer and return elapsed milliseconds."""
        self._stop_ns = time.perf_counter_ns()
        self._running = False
        return self.elapsed_ms

    @property
    def elapsed_ms(self) -> float:
        """Elapsed duration in milliseconds."""
        if self._start_ns == 0:
            return 0.0
        end = time.perf_counter_ns() if self._running else self._stop_ns
        return (end - self._start_ns) / 1_000_000.0

    @property
    def elapsed_us(self) -> float:
        """Elapsed duration in microseconds."""
        if self._start_ns == 0:
            return 0.0
        end = time.perf_counter_ns() if self._running else self._stop_ns
        return (end - self._start_ns) / 1_000.0

    def __enter__(self) -> LatencyTimer:
        self.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.stop()


class StoppableWorker(threading.Thread):
    """Base threading worker with cooperative stop token and explicit exception capture.

    Ensures worker errors are never silently swallowed and thread stops are deterministic.
    """

    def __init__(
        self,
        name: str,
        daemon: bool = True,
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        super().__init__(name=name, daemon=daemon)
        self._stop_event = threading.Event()
        self._exception: Exception | None = None
        self._on_error = on_error

    @property
    def is_stopping(self) -> bool:
        """Return True if a stop has been requested."""
        return self._stop_event.is_set()

    @property
    def exception(self) -> Exception | None:
        """Return the exception encountered during execution, if any."""
        return self._exception

    def request_stop(self) -> None:
        """Signal the worker to terminate cooperatively."""
        self._stop_event.set()

    def stop(self, timeout: float = 2.0) -> bool:
        """Request stop and wait up to timeout seconds for the thread to exit.

        Returns:
            True if the thread cleanly terminated within timeout, False otherwise.
        """
        self.request_stop()
        if self.is_alive():
            self.join(timeout=timeout)
        return not self.is_alive()

    def run(self) -> None:
        """Thread entry point executing work_loop with robust error capture."""
        logger.debug("Worker '%s' started.", self.name)
        try:
            self.work_loop()
        except Exception as exc:
            self._exception = exc
            logger.exception("Worker '%s' terminated with error: %s", self.name, exc)
            if self._on_error is not None:
                try:
                    self._on_error(exc)
                except Exception as cb_exc:
                    logger.error("Error in on_error callback for worker '%s': %s", self.name, cb_exc)
        finally:
            logger.debug("Worker '%s' stopped.", self.name)

    def work_loop(self) -> None:
        """Override in subclasses to implement the worker's processing loop."""
        raise NotImplementedError("Subclasses must implement work_loop()")

    def check_exception(self) -> None:
        """Raise the captured worker exception if one occurred."""
        if self._exception is not None:
            raise self._exception
