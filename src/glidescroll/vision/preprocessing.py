"""Adaptive low-light enhancement (CLAHE + gamma LUT) and blur sharpening preprocessor."""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np
from numpy.typing import NDArray

from glidescroll.core.models import FrameQualityMetrics, VisionEnhancementConfig


class FrameEnhancer:
    """Preprocesses camera frames with conditional YCrCb CLAHE and unsharp masking.

    Keeps CPU overhead under 2 ms per frame by periodically updating telemetry
    and using precomputed gamma lookup tables.
    """

    def __init__(self, config: VisionEnhancementConfig | None = None) -> None:
        self._config = config or VisionEnhancementConfig()
        self._frame_counter: int = 0
        self._cached_metrics = FrameQualityMetrics()
        self._clahe = cv2.createCLAHE(
            clipLimit=self._config.clahe_clip_limit,
            tileGridSize=(4, 4),
        )
        self._gamma_luts: dict[int, NDArray[np.uint8]] = self._precompute_gamma_luts()

    def update_config(self, config: VisionEnhancementConfig) -> None:
        """Update enhancer settings live without reconstructing the pipeline."""
        self._config = config
        self._clahe = cv2.createCLAHE(
            clipLimit=self._config.clahe_clip_limit,
            tileGridSize=(4, 4),
        )

    @property
    def latest_metrics(self) -> FrameQualityMetrics:
        """Return the most recently computed frame quality metrics."""
        return self._cached_metrics

    def enhance(self, rgb_frame: NDArray[Any]) -> tuple[NDArray[Any], FrameQualityMetrics]:
        """Apply conditional low-light boost and sharpening to an RGB frame.

        Args:
            rgb_frame: Input image in RGB uint8 format.

        Returns:
            Tuple of (enhanced_rgb_frame, quality_metrics).
        """
        self._frame_counter += 1

        # Check telemetry every 5 frames
        if self._frame_counter % 5 == 1 or self._cached_metrics.mean_luma == 0.0:
            self._update_telemetry(rgb_frame)

        need_low_light = (
            self._config.low_light_boost_enabled
            and self._cached_metrics.mean_luma < self._config.low_light_luma_threshold
        )
        need_blur_sharpen = (
            self._config.blur_sharpen_enabled
            and self._cached_metrics.blur_score < self._config.blur_laplacian_threshold
        )

        # Fast-Path: when lighting and sharpness are already good, return input frame directly with zero copies
        if not need_low_light and not need_blur_sharpen:
            return rgb_frame, self._cached_metrics

        metrics = FrameQualityMetrics(
            mean_luma=self._cached_metrics.mean_luma,
            blur_score=self._cached_metrics.blur_score,
            low_light_applied=False,
            blur_sharpen_applied=False,
            quality_hint=self._cached_metrics.quality_hint,
        )

        output_frame: NDArray[Any] = rgb_frame

        # 1. Conditional Low-Light Boost
        if need_low_light:
            output_frame = self._apply_low_light_boost(output_frame, metrics.mean_luma)
            metrics.low_light_applied = True

        # 2. Conditional Blur / Soft-Focus Sharpening
        if need_blur_sharpen:
            output_frame = self._apply_unsharp_mask(output_frame)
            metrics.blur_sharpen_applied = True

        return output_frame, metrics

    def _update_telemetry(self, rgb_frame: NDArray[Any]) -> None:
        """Measure frame luminance via fast strided subsample and Laplacian sharpness variance."""
        h, w = rgb_frame.shape[:2]
        # Fast strided subsample for O(1)-like brightness evaluation
        luma_sample = rgb_frame[::4, ::4] if (h >= 16 and w >= 16) else rgb_frame
        sample_gray: NDArray[Any] = cv2.cvtColor(luma_sample, cv2.COLOR_RGB2GRAY)
        mean_luma = float(cv2.mean(sample_gray)[0])

        # Downscale before grayscale conversion for fast Laplacian blur check
        if w > 160 or h > 120:
            small_rgb = cv2.resize(rgb_frame, (160, 120), interpolation=cv2.INTER_NEAREST)
            lap_gray: NDArray[Any] = cv2.cvtColor(small_rgb, cv2.COLOR_RGB2GRAY)
        else:
            lap_gray = cv2.cvtColor(rgb_frame, cv2.COLOR_RGB2GRAY)

        laplacian = cv2.Laplacian(lap_gray, cv2.CV_16S)
        blur_score = float(laplacian.var())

        if mean_luma < 35.0:
            hint = "very_dark"
        elif mean_luma < self._config.low_light_luma_threshold:
            hint = "low_light_boost"
        elif blur_score < self._config.blur_laplacian_threshold:
            hint = "blur_boost"
        else:
            hint = "good"

        self._cached_metrics = FrameQualityMetrics(
            mean_luma=mean_luma,
            blur_score=blur_score,
            quality_hint=hint,
        )

    def _apply_low_light_boost(self, rgb_frame: NDArray[Any], mean_luma: float) -> NDArray[Any]:
        """Apply gamma boost and CLAHE strictly on Y (luma) channel in YCrCb space."""
        ycrcb: NDArray[Any] = cv2.cvtColor(rgb_frame, cv2.COLOR_RGB2YCrCb)
        y, cr, cb = cv2.split(ycrcb)

        # Calculate adaptive gamma based on deficit from threshold
        # Max deficit gives adaptive_gamma_max
        deficit = max(0.0, (self._config.low_light_luma_threshold - mean_luma) / self._config.low_light_luma_threshold)
        gamma = 1.0 + deficit * (self._config.adaptive_gamma_max - 1.0)

        # Quantize gamma to nearest 0.05 step for LUT lookup
        gamma_key = int(round(gamma * 20))
        lut = self._gamma_luts.get(gamma_key)
        if lut is None:
            lut = self._generate_lut(gamma)

        boosted_y = cv2.LUT(y, lut)
        clahe_y = self._clahe.apply(boosted_y)

        merged = cv2.merge([clahe_y, cr, cb])
        res: NDArray[Any] = cv2.cvtColor(merged, cv2.COLOR_YCrCb2RGB)
        return res

    def _apply_unsharp_mask(self, rgb_frame: NDArray[Any]) -> NDArray[Any]:
        """Apply fast single-pass 3x3 Gaussian unsharp mask."""
        blurred = cv2.GaussianBlur(rgb_frame, (3, 3), sigmaX=1.0)
        strength = self._config.unsharp_strength
        # Output = (1 + strength) * original - strength * blurred
        sharpened: NDArray[Any] = cv2.addWeighted(rgb_frame, 1.0 + strength, blurred, -strength, 0)
        return sharpened

    @staticmethod
    def _generate_lut(gamma: float) -> NDArray[np.uint8]:
        inv_gamma = 1.0 / max(0.1, gamma)
        table = np.array([((i / 255.0) ** inv_gamma) * 255 for i in range(256)], dtype=np.uint8)
        return table

    @classmethod
    def _precompute_gamma_luts(cls) -> dict[int, NDArray[np.uint8]]:
        """Precompute LUTs for gamma in range [1.0, 3.0] with step 0.05."""
        luts: dict[int, NDArray[np.uint8]] = {}
        for key in range(20, 61):  # 1.0 (20) to 3.0 (60)
            gamma = key / 20.0
            luts[key] = cls._generate_lut(gamma)
        return luts
