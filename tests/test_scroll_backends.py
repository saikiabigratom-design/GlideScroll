"""Unit tests for SubPixelAccumulator and native/fallback ScrollBackends."""

import sys
from unittest.mock import MagicMock, patch

from glidescroll.scroll.backends import (
    PyAutoGUIScrollBackend,
    QuartzScrollBackend,
    ScrollBackend,
    SubPixelAccumulator,
    Win32ScrollBackend,
    create_scroll_backend,
)


def test_subpixel_accumulator_basic_and_carry() -> None:
    """Verify accumulator emits integer units and preserves fractional remainder."""
    acc = SubPixelAccumulator(unit_scale=4.0)

    # 0.2 pixels * 4.0 = 0.8 units -> 0 emitted, remainder 0.8
    assert acc.add(0.2) == 0

    # 0.1 pixels * 4.0 = 0.4 units + 0.8 remainder = 1.2 -> 1 emitted, remainder 0.2
    assert acc.add(0.1) == 1

    # 0.2 pixels * 4.0 = 0.8 units + 0.2 remainder = 1.0 -> 1 emitted, remainder 0.0
    assert acc.add(0.2) == 1

    # zero delta returns 0
    assert acc.add(0.0) == 0


def test_subpixel_accumulator_direction_reversal_reset() -> None:
    """Verify accumulator resets remainder when direction abruptly flips."""
    acc = SubPixelAccumulator(unit_scale=4.0)

    # Accumulate positive remainder
    assert acc.add(0.2) == 0  # remainder = 0.8

    # Reversal to negative: should reset remainder
    # -0.1 pixels * 4.0 = -0.4 units -> 0 emitted, remainder -0.4
    assert acc.add(-0.1) == 0

    # -0.2 pixels * 4.0 = -0.8 units + -0.4 = -1.2 -> -1 emitted
    assert acc.add(-0.2) == -1


def test_subpixel_accumulator_reset() -> None:
    """Verify explicit reset zeroes internal state."""
    acc = SubPixelAccumulator(unit_scale=4.0)
    acc.add(0.2)
    acc.reset()
    assert acc._remainder == 0.0
    assert acc._last_sign == 0


def test_win32_scroll_backend_mock() -> None:
    """Verify Win32ScrollBackend formats SendInput payload correctly."""
    if sys.platform != "win32":
        return

    backend = Win32ScrollBackend(pixels_per_notch=30.0)
    assert isinstance(backend, ScrollBackend)

    mock_send_input = MagicMock()
    with patch.object(backend, "_user32") as mock_user32:
        mock_user32.SendInput = mock_send_input

        # Scroll down 30 pixels (1 notch = 120 units on Win32, SendInput expects negative for down)
        backend.scroll_pixels(30.0)

        assert mock_send_input.call_count == 1
        args, _ = mock_send_input.call_args
        assert args[0] == 1  # 1 input

        # Scroll up 30 pixels
        backend.scroll_pixels(-30.0)
        assert mock_send_input.call_count == 2


def test_quartz_scroll_backend_mock() -> None:
    """Verify QuartzScrollBackend uses CGEventSource, pixel units, and SubPixelAccumulator."""
    mock_source = MagicMock()
    mock_quartz = MagicMock()
    mock_quartz.kCGScrollEventUnitPixel = 0
    mock_quartz.kCGHIDEventTap = 0
    mock_quartz.kCGEventSourceStateHIDSystemState = 1
    mock_quartz.CGEventSourceCreate.return_value = mock_source
    mock_quartz.CGEventCreateScrollWheelEvent.return_value = "mock_event"

    with patch.dict(sys.modules, {"Quartz": mock_quartz}):
        backend = QuartzScrollBackend()
        mock_quartz.CGEventSourceCreate.assert_called_once_with(
            mock_quartz.kCGEventSourceStateHIDSystemState
        )

        # Sub-pixel accumulation: 0.4 + 0.4 -> 0 events, + 0.4 -> 1 px scroll down (-1)
        backend.scroll_pixels(0.4)
        backend.scroll_pixels(0.4)
        mock_quartz.CGEventCreateScrollWheelEvent.assert_not_called()
        backend.scroll_pixels(0.4)
        mock_quartz.CGEventCreateScrollWheelEvent.assert_called_once_with(
            mock_source,
            mock_quartz.kCGScrollEventUnitPixel,
            1,
            -1,
        )

        mock_quartz.CGEventCreateScrollWheelEvent.reset_mock()
        mock_quartz.CGEventPost.reset_mock()
        backend.reset()

        backend.scroll_pixels(10.0)

        mock_quartz.CGEventCreateScrollWheelEvent.assert_called_once_with(
            mock_source,
            mock_quartz.kCGScrollEventUnitPixel,
            1,
            -10,
        )
        mock_quartz.CGEventPost.assert_called_once_with(
            mock_quartz.kCGHIDEventTap,
            "mock_event",
        )


def test_pyautogui_scroll_backend() -> None:
    """Verify PyAutoGUIScrollBackend quantizes pixels to notch clicks."""
    backend = PyAutoGUIScrollBackend(pixels_per_notch=30.0)
    assert isinstance(backend, ScrollBackend)

    with patch.object(backend, "_pyautogui") as mock_pyautogui:
        # 15 pixels is half a notch -> 0 clicks
        backend.scroll_pixels(15.0)
        mock_pyautogui.scroll.assert_not_called()

        # Another 15 pixels completes the notch (30 total) -> -1 click (scroll down)
        backend.scroll_pixels(15.0)
        mock_pyautogui.scroll.assert_called_once_with(-1)


def test_create_scroll_backend_factory() -> None:
    """Verify factory returns appropriate platform backend."""
    backend = create_scroll_backend(prefer_native=True)
    assert isinstance(backend, ScrollBackend)
    if sys.platform == "win32":
        assert isinstance(backend, Win32ScrollBackend)

    fallback = create_scroll_backend(prefer_native=False)
    assert isinstance(fallback, PyAutoGUIScrollBackend)


def test_live_win32_smoke_call() -> None:
    """Live smoke test on Windows host OS executing a safe 0-pixel reset call."""
    if sys.platform == "win32":
        backend = Win32ScrollBackend()
        backend.scroll_pixels(0.0)
        backend.reset()


def test_win32_scroll_backend_blink_glide_smoothness() -> None:
    """Verify single Blink step emits >=25 distinct SendInput calls, no tick >20%, exact sum."""
    if sys.platform != "win32":
        return

    from glidescroll.scroll.dispatcher import StepAnimation

    backend = Win32ScrollBackend()  # default 1.0 unit scale
    anim = StepAnimation(total_pixels=160.0, duration_sec=0.650)

    captured_mouse_data: list[int] = []
    orig_add = backend._accumulator.add

    def spy_add(delta_px: float) -> int:
        u = orig_add(delta_px)
        if u != 0:
            captured_mouse_data.append(-u)
        return u

    backend._accumulator.add = spy_add  # type: ignore[assignment]

    with patch.object(backend._user32, "SendInput", return_value=1) as mock_send_input:
        dt = 1.0 / 60.0
        finished = False
        while not finished:
            delta_px, finished = anim.tick(dt)
            backend.scroll_pixels(delta_px)

    # 1. At least 25 distinct SendInput calls spread over duration
    assert mock_send_input.call_count >= 25
    assert len(captured_mouse_data) == mock_send_input.call_count
    # 2. Total delta exact conservation (160 px == -160 mouseData units)
    assert sum(captured_mouse_data) == -160
    # 3. No single tick exceeds 20% of total delta (20% of 160 is 32 units)
    max_single_tick = max(abs(x) for x in captured_mouse_data)
    assert max_single_tick <= 32
    assert max_single_tick / 160.0 < 0.20
