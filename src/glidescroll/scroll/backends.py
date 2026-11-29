"""Native OS and fallback scroll backends with fractional sub-pixel accumulation."""

from __future__ import annotations

import logging
import sys
from typing import Any, Protocol, runtime_checkable

logger = logging.getLogger(__name__)

# Constants
WHEEL_DELTA = 120
DEFAULT_PIXELS_PER_NOTCH = 120.0  # 1 px == 1.0 mouseData unit for smooth 60 Hz gliding


class SubPixelAccumulator:
    """Accumulates fractional scroll offsets and emits quantized units.

    Resets residual remainder upon direction reversal to prevent overshoot hysteresis.
    """

    def __init__(self, unit_scale: float = 1.0) -> None:
        """Initialize accumulator.

        Args:
            unit_scale: Number of output units per pixel (e.g., 120 / 120.0 = 1.0 for Win32).
        """
        self._unit_scale = unit_scale
        self._remainder: float = 0.0
        self._last_sign: int = 0

    def add(self, delta_pixels: float) -> int:
        """Add pixel delta and return whole integer units to dispatch.

        Args:
            delta_pixels: Positive = scroll down (reading forward), Negative = scroll up.

        Returns:
            Whole integer delta units to dispatch.
        """
        if delta_pixels == 0.0:
            return 0

        current_sign = 1 if delta_pixels > 0 else -1

        # Reset accumulator if direction abruptly reverses
        if self._last_sign != 0 and current_sign != self._last_sign:
            self._remainder = 0.0
        self._last_sign = current_sign

        self._remainder += delta_pixels * self._unit_scale
        units = int(self._remainder)
        self._remainder -= float(units)
        return units

    def reset(self) -> None:
        """Reset remainder and direction tracking."""
        self._remainder = 0.0
        self._last_sign = 0


@runtime_checkable
class ScrollBackend(Protocol):
    """Protocol implemented by all platform-specific scroll injectors."""

    def scroll_pixels(self, delta_y: float) -> None:
        """Inject vertical scroll delta.

        Args:
            delta_y: Pixels to scroll. Positive = scroll down, Negative = scroll up.
        """
        ...

    def reset(self) -> None:
        """Reset sub-pixel accumulators and pending state."""
        ...


class Win32ScrollBackend:
    """Native Windows 10/11 scroll backend using user32.SendInput for smooth sub-notch scrolling."""

    def __init__(self, pixels_per_notch: float = DEFAULT_PIXELS_PER_NOTCH) -> None:
        import ctypes
        from ctypes import wintypes

        self._ctypes = ctypes
        self._wintypes = wintypes
        windll: Any = getattr(ctypes, "windll", None)
        if windll is None:
            raise RuntimeError("Win32ScrollBackend is only supported on Windows.")
        self._user32: Any = windll.user32

        # Structure definitions
        ulong_ptr = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [
                ("dx", wintypes.LONG),
                ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ulong_ptr),
            ]

        class _INPUTunion(ctypes.Union):
            _fields_ = [("mi", MOUSEINPUT)]

        class INPUT(ctypes.Structure):
            _anonymous_ = ("_input",)
            _fields_ = [
                ("type", wintypes.DWORD),
                ("_input", _INPUTunion),
            ]

        self._INPUT = INPUT
        self._MOUSEINPUT = MOUSEINPUT
        self._INPUT_MOUSE = 0
        self._MOUSEEVENTF_WHEEL = 0x0800

        unit_scale = WHEEL_DELTA / max(1.0, pixels_per_notch)
        self._accumulator = SubPixelAccumulator(unit_scale=unit_scale)

    def scroll_pixels(self, delta_y: float) -> None:
        """Dispatch native Windows mouse wheel input via SendInput."""
        units = self._accumulator.add(delta_y)
        if units == 0:
            return

        # On Windows SendInput:
        # Negative mouseData scrolls DOWN (reading down);
        # Positive mouseData scrolls UP (reading up).
        wheel_data = -units

        # Cast signed 32-bit integer into unsigned DWORD
        raw_dword = wheel_data & 0xFFFFFFFF

        inp = self._INPUT()
        inp.type = self._INPUT_MOUSE
        inp.mi.dx = 0
        inp.mi.dy = 0
        inp.mi.mouseData = raw_dword
        inp.mi.dwFlags = self._MOUSEEVENTF_WHEEL
        inp.mi.time = 0
        inp.mi.dwExtraInfo = 0

        self._user32.SendInput(1, self._ctypes.byref(inp), self._ctypes.sizeof(self._INPUT))

    def reset(self) -> None:
        """Reset sub-pixel accumulator."""
        self._accumulator.reset()


class QuartzScrollBackend:
    """Native macOS scroll backend using CoreGraphics / Quartz CGEventPost."""

    def __init__(self) -> None:
        import Quartz

        self._quartz = Quartz
        self._event_source: Any = None
        if hasattr(Quartz, "CGEventSourceCreate") and hasattr(Quartz, "kCGEventSourceStateHIDSystemState"):
            self._event_source = Quartz.CGEventSourceCreate(Quartz.kCGEventSourceStateHIDSystemState)
        self._accumulator = SubPixelAccumulator(unit_scale=1.0)

    def scroll_pixels(self, delta_y: float) -> None:
        """Dispatch native macOS scroll event in pixels."""
        units = self._accumulator.add(delta_y)
        if units == 0:
            return

        # On macOS Quartz:
        # Negative units scroll down; positive units scroll up
        event = self._quartz.CGEventCreateScrollWheelEvent(
            self._event_source,
            self._quartz.kCGScrollEventUnitPixel,
            1,
            -units,
        )
        if event is not None:
            self._quartz.CGEventPost(self._quartz.kCGHIDEventTap, event)

    def reset(self) -> None:
        """Reset sub-pixel accumulator."""
        self._accumulator.reset()


class PyAutoGUIScrollBackend:
    """Cross-platform fallback backend using pyautogui.scroll()."""

    def __init__(self, pixels_per_notch: float = DEFAULT_PIXELS_PER_NOTCH) -> None:
        import pyautogui

        self._pyautogui = pyautogui
        # PyAutoGUI takes integer wheel clicks, so unit_scale is 1 / pixels_per_notch
        self._accumulator = SubPixelAccumulator(unit_scale=1.0 / max(1.0, pixels_per_notch))

    def scroll_pixels(self, delta_y: float) -> None:
        """Dispatch wheel clicks via PyAutoGUI."""
        clicks = self._accumulator.add(delta_y)
        if clicks == 0:
            return

        # PyAutoGUI: negative clicks scroll down, positive clicks scroll up
        try:
            self._pyautogui.scroll(-clicks)
        except Exception as exc:
            logger.warning("PyAutoGUI scroll failed: %s", exc)

    def reset(self) -> None:
        """Reset sub-pixel accumulator."""
        self._accumulator.reset()


def create_scroll_backend(prefer_native: bool = True) -> ScrollBackend:
    """Factory creating the appropriate native ScrollBackend with automatic fallback.

    Args:
        prefer_native: If True, prefer Win32SendInput on Windows and Quartz on macOS.

    Returns:
        A ready-to-use ScrollBackend instance.
    """
    if prefer_native:
        if sys.platform == "win32":
            try:
                logger.info("Initializing native Win32 SendInput scroll backend.")
                return Win32ScrollBackend()
            except Exception as exc:
                logger.warning("Failed to initialize Win32ScrollBackend: %s. Falling back to PyAutoGUI.", exc)

        elif sys.platform == "darwin":
            try:
                logger.info("Initializing native macOS Quartz scroll backend.")
                return QuartzScrollBackend()
            except Exception as exc:
                logger.warning("Failed to initialize QuartzScrollBackend: %s. Falling back to PyAutoGUI.", exc)

    logger.info("Initializing PyAutoGUIScrollBackend fallback.")
    return PyAutoGUIScrollBackend()
