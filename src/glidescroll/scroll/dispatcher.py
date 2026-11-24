"""60 Hz scroll event dispatcher, velocity integrator, and cubic ease-out step animator."""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass

from glidescroll.core.diagnostics import StoppableWorker
from glidescroll.platform.timer import disable_high_resolution_timer, enable_high_resolution_timer
from glidescroll.scroll.backends import ScrollBackend

logger = logging.getLogger(__name__)

TARGET_FPS = 60.0
TICK_INTERVAL_SEC = 1.0 / TARGET_FPS  # ~0.01667 s


@dataclass(slots=True)
class StepAnimation:
    """Manages state for an eased reading scroll step."""

    total_pixels: float
    duration_sec: float
    elapsed_sec: float = 0.0
    emitted_pixels: float = 0.0

    def tick(self, dt: float) -> tuple[float, bool]:
        """Advance animation by dt and return (delta_pixels, is_finished)."""
        if self.duration_sec <= 0.0:
            remaining = self.total_pixels - self.emitted_pixels
            self.emitted_pixels = self.total_pixels
            return remaining, True

        t_prev = min(1.0, max(0.0, self.elapsed_sec / self.duration_sec))
        self.elapsed_sec += dt
        t_now = min(1.0, max(0.0, self.elapsed_sec / self.duration_sec))

        # Smoothstep ease-in-out: f(t) = 3t^2 - 2t^3
        # Starts gently with zero velocity shock, glides smoothly through center, and stops softly
        f_prev = (t_prev**2) * (3.0 - 2.0 * t_prev)
        f_now = (t_now**2) * (3.0 - 2.0 * t_now)

        if t_now >= 1.0:
            # Final frame: emit exact remainder to prevent rounding drift
            delta = self.total_pixels - self.emitted_pixels
            self.emitted_pixels = self.total_pixels
            return delta, True

        delta = self.total_pixels * (f_now - f_prev)
        self.emitted_pixels += delta
        return delta, False


class ScrollDispatcher(StoppableWorker):
    """Paces and integrates scroll output at 60 Hz independent of camera capture FPS."""

    def __init__(self, backend: ScrollBackend) -> None:
        super().__init__(name="ScrollDispatcherWorker", daemon=True)
        self._backend = backend
        self._lock = threading.Lock()
        self._condition = threading.Condition(self._lock)

        self._velocity: float = 0.0  # px/sec
        self._active_steps: list[StepAnimation] = []

    def start(self) -> None:
        """Start worker thread and request 1 ms timer precision on Windows."""
        enable_high_resolution_timer()
        super().start()

    @property
    def velocity(self) -> float:
        """Return current continuous velocity."""
        with self._lock:
            return self._velocity

    @property
    def has_active_work(self) -> bool:
        """Return True if velocity is non-zero or step animations are in flight."""
        with self._lock:
            return abs(self._velocity) > 1e-4 or len(self._active_steps) > 0

    def set_velocity(self, px_per_sec: float) -> None:
        """Update continuous velocity for Hand Pinch Mode."""
        with self._condition:
            self._velocity = float(px_per_sec)
            self._condition.notify_all()

    def enqueue_step(self, total_pixels: float, duration_ms: int = 650) -> None:
        """Enqueue an eased discrete scroll step for Blink Mode."""
        if total_pixels == 0.0:
            return
        duration_sec = max(0.01, duration_ms / 1000.0)
        anim = StepAnimation(total_pixels=float(total_pixels), duration_sec=duration_sec)
        with self._condition:
            # Drop conflicting steps in opposite direction to prevent direction contention
            self._active_steps = [s for s in self._active_steps if s.total_pixels * total_pixels > 0]
            self._active_steps.append(anim)
            self._condition.notify_all()

    def stop_immediately(self) -> None:
        """Zero velocity, drop pending step animations, and reset backend accumulators."""
        with self._condition:
            self._velocity = 0.0
            self._active_steps.clear()
            self._condition.notify_all()
        self._backend.reset()

    def work_loop(self) -> None:
        """Execute 60 Hz integration loop with condition-variable sleep when idle."""
        last_time = time.perf_counter()

        while not self.is_stopping:
            was_idle = False
            with self._condition:
                while not self.is_stopping and abs(self._velocity) <= 1e-4 and not self._active_steps:
                    was_idle = True
                    self._condition.wait(timeout=0.25)

                if self.is_stopping:
                    break

                current_velocity = self._velocity
                steps_to_process = list(self._active_steps)

            now = time.perf_counter()
            if was_idle:
                dt = TICK_INTERVAL_SEC
            else:
                dt = now - last_time
            last_time = now

            # Clamp dt to 50 ms to prevent massive jumps if thread was descheduled
            clamped_dt = min(0.05, max(0.001, dt))

            # Integrate velocity: delta = velocity * dt
            step_delta = 0.0
            finished_steps: list[StepAnimation] = []

            for step in steps_to_process:
                delta, is_finished = step.tick(clamped_dt)
                step_delta += delta
                if is_finished:
                    finished_steps.append(step)

            if finished_steps:
                with self._lock:
                    for finished in finished_steps:
                        if finished in self._active_steps:
                            self._active_steps.remove(finished)

            total_tick_pixels = (current_velocity * clamped_dt) + step_delta

            if abs(total_tick_pixels) > 1e-4:
                try:
                    self._backend.scroll_pixels(total_tick_pixels)
                except Exception as exc:
                    logger.error("Failed to inject scroll pixels: %s", exc)

            # Sleep remainder of 60 Hz tick interval
            elapsed = time.perf_counter() - now
            sleep_time = TICK_INTERVAL_SEC - elapsed
            if sleep_time > 0.001:
                time.sleep(sleep_time)

        # Cleanup on exit
        self.stop_immediately()
        disable_high_resolution_timer()
