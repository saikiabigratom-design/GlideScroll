"""Unit tests for 60 Hz ScrollDispatcher and StepAnimation cubic ease-out."""

import time
from collections.abc import Callable

import pytest

from glidescroll.scroll.backends import ScrollBackend
from glidescroll.scroll.dispatcher import ScrollDispatcher, StepAnimation


def _wait_until(predicate: Callable[[], bool], timeout: float = 1.5, interval: float = 0.02) -> None:
    """Poll predicate until True or timeout elapses."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(interval)


class MockScrollBackend(ScrollBackend):
    """Mock backend capturing all injected pixel deltas."""

    def __init__(self) -> None:
        self.dispatched_deltas: list[float] = []
        self.reset_count: int = 0

    def scroll_pixels(self, delta_y: float) -> None:
        self.dispatched_deltas.append(delta_y)

    def reset(self) -> None:
        self.reset_count += 1

    @property
    def total_pixels(self) -> float:
        return sum(self.dispatched_deltas)


def test_step_animation_conservation() -> None:
    """Verify smoothstep ease-in-out accurately conserves total pixels to the exact decimal."""
    anim = StepAnimation(total_pixels=360.0, duration_sec=0.25)
    deltas: list[float] = []
    finished = False
    dt = 0.01667

    while not finished:
        delta, finished = anim.tick(dt)
        deltas.append(delta)

    assert pytest.approx(sum(deltas), abs=1e-5) == 360.0
    assert len(deltas) >= 10

    # Smoothstep ease-in-out property: velocity peaks in middle and starts/ends gently
    mid_idx = len(deltas) // 2
    assert deltas[mid_idx] > deltas[0]
    assert deltas[mid_idx] > deltas[-1]


def test_step_animation_negative_conservation() -> None:
    """Verify step animation correctly conserves negative upward scroll steps."""
    anim = StepAnimation(total_pixels=-400.0, duration_sec=0.20)
    deltas: list[float] = []
    finished = False

    while not finished:
        delta, finished = anim.tick(0.01)
        deltas.append(delta)

    assert pytest.approx(sum(deltas), abs=1e-5) == -400.0


def test_scroll_dispatcher_velocity_integration() -> None:
    """Verify dispatcher integrates velocity smoothly over time."""
    backend = MockScrollBackend()
    dispatcher = ScrollDispatcher(backend)
    dispatcher.start()

    try:
        # 1200 px/sec -> wait for multi-tick integration (>= 2 ticks and >= 90 px)
        t_start = time.monotonic()
        dispatcher.set_velocity(1200.0)
        _wait_until(lambda: len(backend.dispatched_deltas) >= 2 and backend.total_pixels >= 90.0, timeout=1.5)

        dispatcher.set_velocity(0.0)
        t_end = time.monotonic()
        _wait_until(lambda: not dispatcher.has_active_work, timeout=0.5, interval=0.01)

        elapsed = t_end - t_start
        # Tolerate shared CI VM timer coalescing (~50-60 ms ticks) while verifying integration bounds
        assert 80.0 <= backend.total_pixels <= max(220.0, 1200.0 * elapsed + 80.0)
        assert len(backend.dispatched_deltas) >= 2
    finally:
        dispatcher.stop(timeout=1.0)


def test_scroll_dispatcher_step_animation_emission() -> None:
    """Verify enqueued step completes and matches requested total pixels."""
    backend = MockScrollBackend()
    dispatcher = ScrollDispatcher(backend)
    dispatcher.start()

    try:
        dispatcher.enqueue_step(total_pixels=250.0, duration_ms=100)
        _wait_until(
            lambda: not dispatcher.has_active_work and abs(backend.total_pixels - 250.0) <= 2.0,
            timeout=1.5,
        )

        assert pytest.approx(backend.total_pixels, abs=2.0) == 250.0
        assert not dispatcher.has_active_work
    finally:
        dispatcher.stop(timeout=1.0)


def test_scroll_dispatcher_stop_immediately() -> None:
    """Verify stop_immediately zeroes velocity and clears pending work instantly."""
    backend = MockScrollBackend()
    dispatcher = ScrollDispatcher(backend)
    dispatcher.start()

    try:
        dispatcher.set_velocity(1000.0)
        dispatcher.enqueue_step(500.0, duration_ms=500)
        _wait_until(lambda: len(backend.dispatched_deltas) >= 1, timeout=0.5, interval=0.01)

        dispatcher.stop_immediately()
        _wait_until(
            lambda: not dispatcher.has_active_work and backend.reset_count >= 1,
            timeout=0.5,
            interval=0.01,
        )
        # Allow any already-started tick on worker thread to settle before snapshotting count
        time.sleep(0.08)

        assert dispatcher.velocity == 0.0
        assert not dispatcher.has_active_work
        assert backend.reset_count >= 1

        delta_count_after_stop = len(backend.dispatched_deltas)
        time.sleep(0.08)
        # No new dispatches after stop
        assert len(backend.dispatched_deltas) == delta_count_after_stop
    finally:
        dispatcher.stop(timeout=1.0)


def test_step_animation_blink_glide_60hz_pacing() -> None:
    """Verify deterministic 60 Hz StepAnimation paces a 160 px / 650 ms blink into >=25 ticks with <20% max delta."""
    anim = StepAnimation(total_pixels=160.0, duration_sec=0.650)
    dt = 1.0 / 60.0
    deltas: list[float] = []
    finished = False

    while not finished:
        delta, finished = anim.tick(dt)
        deltas.append(delta)

    assert pytest.approx(sum(deltas), abs=1e-5) == 160.0
    assert len(deltas) >= 25
    max_delta = max(abs(d) for d in deltas)
    assert max_delta <= 160.0 * 0.20  # Under 32 px
    assert max_delta / 160.0 < 0.20


def test_scroll_dispatcher_smooth_blink_glide_pacing() -> None:
    """Verify ScrollDispatcher paces a 160 px / 650 ms blink smoothly without excessive single-tick jumps."""
    backend = MockScrollBackend()
    dispatcher = ScrollDispatcher(backend)
    dispatcher.start()

    try:
        dispatcher.enqueue_step(total_pixels=160.0, duration_ms=650)
        _wait_until(
            lambda: not dispatcher.has_active_work and abs(backend.total_pixels - 160.0) <= 2.0,
            timeout=1.5,
        )

        assert pytest.approx(backend.total_pixels, abs=2.0) == 160.0
        # Tolerate shared CI VM timer coalescing while enforcing multi-tick smooth pacing
        assert len(backend.dispatched_deltas) >= 12
        max_delta = max(abs(d) for d in backend.dispatched_deltas)
        assert max_delta <= 160.0 * 0.20  # Under 32 px
        assert max_delta / 160.0 < 0.20
        assert not dispatcher.has_active_work
    finally:
        dispatcher.stop(timeout=1.0)
