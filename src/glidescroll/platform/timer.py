"""High-resolution system timer utilities for accurate 60 Hz and 22 FPS pacing."""

from __future__ import annotations

import logging
import sys

logger = logging.getLogger(__name__)

_timer_period_active = False


def enable_high_resolution_timer() -> None:
    """Request 1 ms system timer precision on Windows.

    By default, Windows uses a ~15.6 ms timer tick, which causes time.sleep()
    to severely throttle loop rates (e.g., capping 60 Hz to ~32 Hz and 22 FPS to ~14 FPS).
    Enabling 1 ms precision allows sub-millisecond sleep pacing.
    """
    global _timer_period_active
    if sys.platform == "win32" and not _timer_period_active:
        try:
            import ctypes

            # timeBeginPeriod(1) sets 1 ms system timer resolution
            ret = ctypes.windll.winmm.timeBeginPeriod(1)
            if ret == 0:
                _timer_period_active = True
                logger.debug("Windows 1 ms timer precision enabled via timeBeginPeriod(1).")
            else:
                logger.warning("timeBeginPeriod(1) returned error code: %d", ret)
        except Exception as exc:
            logger.warning("Failed to enable Windows 1 ms timer precision: %s", exc)


def disable_high_resolution_timer() -> None:
    """Restore default system timer precision on Windows."""
    global _timer_period_active
    if sys.platform == "win32" and _timer_period_active:
        try:
            import ctypes

            ctypes.windll.winmm.timeEndPeriod(1)
            _timer_period_active = False
            logger.debug("Windows timer precision restored via timeEndPeriod(1).")
        except Exception as exc:
            logger.warning("Failed to restore Windows timer precision: %s", exc)
