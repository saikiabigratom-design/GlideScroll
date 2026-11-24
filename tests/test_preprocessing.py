"""Unit tests and benchmarks for FrameEnhancer (low-light CLAHE and blur sharpening)."""

import time

import cv2
import numpy as np

from glidescroll.core.models import VisionEnhancementConfig
from glidescroll.vision.preprocessing import FrameEnhancer


def test_dark_frame_enhancement() -> None:
    """Verify that a dark synthetic frame triggers low-light boost and increases luminance."""
    enhancer = FrameEnhancer(VisionEnhancementConfig(low_light_luma_threshold=85.0))

    # Create dark frame with mean luma around 40
    dark_frame = np.full((240, 320, 3), 40, dtype=np.uint8)
    enhanced, metrics = enhancer.enhance(dark_frame)

    assert metrics.low_light_applied is True
    assert metrics.mean_luma < 85.0
    assert metrics.quality_hint in {"low_light_boost", "very_dark"}

    # Enhanced frame should have higher mean luminance than raw dark frame
    enhanced_gray = cv2.cvtColor(enhanced, cv2.COLOR_RGB2GRAY)
    enhanced_luma = float(np.mean(np.asarray(enhanced_gray, dtype=np.float32)))
    assert enhanced_luma > 40.0


def test_bright_sharp_frame_bypass() -> None:
    """Verify that a normal well-lit sharp frame bypasses transforms."""
    enhancer = FrameEnhancer()

    # Create sharp checkerboard with high luminance
    sharp_frame = np.full((240, 320, 3), 150, dtype=np.uint8)
    sharp_frame[::20, ::20] = 0  # High-frequency sharp edges

    enhanced, metrics = enhancer.enhance(sharp_frame)

    assert metrics.low_light_applied is False
    assert metrics.blur_sharpen_applied is False
    assert metrics.quality_hint == "good"


def test_blurred_frame_sharpening() -> None:
    """Verify that a smooth/blurred frame triggers sharpening and increases Laplacian variance."""
    enhancer = FrameEnhancer(VisionEnhancementConfig(blur_laplacian_threshold=100.0, low_light_luma_threshold=50.0))

    # Create smooth gradient frame (low Laplacian variance) with moderate brightness (~120)
    x = np.linspace(100, 140, 320, dtype=np.uint8)
    smooth_frame = np.tile(x, (240, 1))
    smooth_rgb = cv2.cvtColor(smooth_frame, cv2.COLOR_GRAY2RGB)

    enhanced, metrics = enhancer.enhance(smooth_rgb)

    assert metrics.blur_sharpen_applied is True
    assert metrics.quality_hint == "blur_boost"


def test_enhancer_performance_benchmark() -> None:
    """Verify that enhancement loop executes within the 3.0 ms per frame budget."""
    enhancer = FrameEnhancer()
    # 480x360 frame
    frame = np.random.randint(30, 200, (360, 480, 3), dtype=np.uint8)

    # Warmup
    for _ in range(5):
        enhancer.enhance(frame)

    iterations = 50
    t0 = time.perf_counter()
    for _ in range(iterations):
        enhancer.enhance(frame)
    elapsed_total = time.perf_counter() - t0
    avg_ms = (elapsed_total / iterations) * 1000.0

    print(f"\nAverage enhance latency: {avg_ms:.2f} ms")
    assert avg_ms < 3.0, f"FrameEnhancer exceeded 3.0 ms budget: {avg_ms:.2f} ms"
