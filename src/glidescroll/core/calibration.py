"""Personalized threshold calibration math using robust statistics (median / IQR)."""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class CalibratedPinchThresholds:
    engage_ratio: float = 0.28
    release_ratio: float = 0.40


@dataclass(slots=True)
class CalibratedBlinkThresholds:
    close_threshold: float = 0.55
    open_threshold: float = 0.35
    quick_blink_max_ms: int = 260
    slow_blink_min_ms: int = 300


class CalibrationMath:
    """Computes robust personalized gesture thresholds clamped to safe bounds."""

    @staticmethod
    def compute_pinch_thresholds(
        open_ratios: list[float],
        pinched_ratios: list[float],
    ) -> CalibratedPinchThresholds:
        """Derive personalized engage and release ratios from calibration samples."""
        if not open_ratios or not pinched_ratios:
            logger.warning("Empty pinch samples provided; using default thresholds.")
            return CalibratedPinchThresholds()

        med_open = float(np.median(open_ratios))
        med_pinch = float(np.median(pinched_ratios))

        # If user did not distinguish open from pinch, fallback to safe defaults
        if med_open <= med_pinch + 0.05:
            logger.warning("Insufficient separation between open (%.2f) and pinch (%.2f).", med_open, med_pinch)
            return CalibratedPinchThresholds()

        gap = med_open - med_pinch
        raw_engage = med_pinch + 0.35 * gap
        raw_release = med_pinch + 0.65 * gap

        # Clamp to safe operating range
        engage = float(np.clip(raw_engage, 0.18, 0.35))
        release = float(np.clip(raw_release, 0.26, 0.48))

        # Enforce minimum hysteresis gap
        if release < engage + 0.06:
            release = engage + 0.06

        return CalibratedPinchThresholds(
            engage_ratio=round(engage, 3),
            release_ratio=round(release, 3),
        )

    @staticmethod
    def compute_blink_thresholds(
        open_scores: list[float],
        closed_scores: list[float],
        natural_blink_durations_ms: list[int] | None = None,
        slow_blink_durations_ms: list[int] | None = None,
    ) -> CalibratedBlinkThresholds:
        """Derive personalized eye closure and timing thresholds."""
        if not open_scores or not closed_scores:
            logger.warning("Empty blink samples provided; using default thresholds.")
            return CalibratedBlinkThresholds()

        med_open = float(np.median(open_scores))
        med_close = float(np.median(closed_scores))

        if med_close <= med_open + 0.15:
            logger.warning("Insufficient blink separation (open: %.2f, close: %.2f).", med_open, med_close)
            return CalibratedBlinkThresholds()

        gap = med_close - med_open
        raw_close = med_open + 0.55 * gap
        raw_open = med_open + 0.25 * gap

        close_thresh = float(np.clip(raw_close, 0.45, 0.75))
        open_thresh = float(np.clip(raw_open, 0.20, 0.45))

        if close_thresh < open_thresh + 0.12:
            close_thresh = open_thresh + 0.12

        # Timing bands
        quick_max = 260
        if natural_blink_durations_ms:
            p90_nat = float(np.percentile(natural_blink_durations_ms, 90))
            quick_max = int(np.clip(p90_nat + 30, 200, 280))

        slow_min = 300
        if slow_blink_durations_ms:
            p10_slow = float(np.percentile(slow_blink_durations_ms, 10))
            slow_min = int(np.clip(p10_slow - 30, 280, 360))

        if slow_min < quick_max + 40:
            slow_min = quick_max + 40

        return CalibratedBlinkThresholds(
            close_threshold=round(close_thresh, 3),
            open_threshold=round(open_thresh, 3),
            quick_blink_max_ms=quick_max,
            slow_blink_min_ms=slow_min,
        )
