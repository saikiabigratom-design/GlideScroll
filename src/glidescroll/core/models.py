"""Domain models, enums, and data contracts for GlideScroll."""

from __future__ import annotations

import sys
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class AppMode(str, Enum):
    """Mutually exclusive runtime modes of the GlideScroll engine."""

    PAUSED = "paused"
    PINCH = "pinch"
    BLINK = "blink"
    CAMERA_BUSY = "camera_busy"


class PillVisualState(str, Enum):
    """The 7 distinct visual states displayed by the floating status pill."""

    PINCH_ARMED = "pinch_armed"
    PINCH_SCROLLING = "pinch_scrolling"
    BLINK_ARMED = "blink_armed"
    BLINK_TRIGGERED = "blink_triggered"
    BLINK_SUPPRESSED = "blink_suppressed"
    PAUSED = "paused"
    CAMERA_BUSY = "camera_busy"


class ScrollDirection(str, Enum):
    """Scroll direction mapping for hand excursion."""

    JOYSTICK = "joystick"  # Hand down -> scroll down (content moves up)
    NATURAL = "natural"  # Hand down -> scroll up (natural drag)


@dataclass(slots=True)
class FrameQualityMetrics:
    """Lighting and sharpness telemetry computed on webcam frames."""

    mean_luma: float = 0.0
    blur_score: float = 0.0
    low_light_applied: bool = False
    blur_sharpen_applied: bool = False
    quality_hint: str = "good"  # "good", "low_light_boost", "very_dark", "blur_boost"


@dataclass(slots=True)
class GeneralConfig:
    """General engine and UI parameters."""

    camera_index: int = 0
    default_mode: str = AppMode.PAUSED.value
    idle_timeout_sec: float = 5.0
    active_fps: int = 22
    idle_fps: int = 5
    pill_enabled: bool = True
    pill_corner: str = "bottom_right"  # "top_left", "top_right", "bottom_left", "bottom_right"
    show_guide_on_startup: bool = True


@dataclass(slots=True)
class VisionEnhancementConfig:
    """Adaptive low-light and soft-focus / blur preprocessing parameters."""

    low_light_boost_enabled: bool = True
    low_light_luma_threshold: float = 85.0
    clahe_clip_limit: float = 2.2
    adaptive_gamma_max: float = 1.65
    blur_sharpen_enabled: bool = True
    blur_laplacian_threshold: float = 55.0
    unsharp_strength: float = 0.65
    tracking_grace_ms: int = 200


@dataclass(slots=True)
class HotkeyConfig:
    """Global keyboard shortcut combinations."""

    mode_pinch: str = "<ctrl>+<shift>+1"
    mode_blink: str = "<ctrl>+<shift>+2"
    toggle_pause: str = "<ctrl>+<shift>+p"

    @classmethod
    def default_for_platform(cls) -> HotkeyConfig:
        """Return platform-adapted hotkeys (Cmd on macOS, Ctrl elsewhere)."""
        if sys.platform == "darwin":
            return cls(
                mode_pinch="<cmd>+<shift>+1",
                mode_blink="<cmd>+<shift>+2",
                toggle_pause="<cmd>+<shift>+p",
            )
        return cls(
            mode_pinch="<ctrl>+<shift>+1",
            mode_blink="<ctrl>+<shift>+2",
            toggle_pause="<ctrl>+<shift>+p",
        )


@dataclass(slots=True)
class PinchConfig:
    """Hand pinch mode gesture sensitivity and filter parameters."""

    engage_ratio: float = 0.28
    release_ratio: float = 0.40
    deadzone: float = 0.025
    max_excursion: float = 0.18
    max_speed_px_per_sec: float = 1800.0
    direction: str = ScrollDirection.JOYSTICK.value
    one_euro_min_cutoff: float = 1.0
    one_euro_beta: float = 0.05


@dataclass(slots=True)
class BlinkConfig:
    """Blink mode classification thresholds, FSM timing, and ease-out settings."""

    close_threshold: float = 0.55
    open_threshold: float = 0.35
    quick_blink_min_ms: int = 80
    quick_blink_max_ms: int = 260
    slow_blink_min_ms: int = 300
    slow_blink_max_ms: int = 850
    long_close_ignore_ms: int = 1000
    double_blink_window_ms: int = 500
    cooldown_ms: int = 400
    step_pixels: int = 160
    step_duration_ms: int = 650
    head_pose_guard_enabled: bool = True
    max_down_pitch_deg: float = 28.0
    max_yaw_deg: float = 25.0


@dataclass(slots=True)
class AppConfig:
    """Root application configuration schema matching PRD specifications."""

    version: int = 1
    calibrated: bool = False
    general: GeneralConfig = field(default_factory=GeneralConfig)
    vision_enhancement: VisionEnhancementConfig = field(default_factory=VisionEnhancementConfig)
    hotkeys: HotkeyConfig = field(default_factory=HotkeyConfig.default_for_platform)
    pinch: PinchConfig = field(default_factory=PinchConfig)
    blink: BlinkConfig = field(default_factory=BlinkConfig)

    def to_dict(self) -> dict[str, Any]:
        """Convert configuration to JSON-serializable dictionary."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AppConfig:
        """Instantiate AppConfig from a nested dictionary with safe key fallbacks."""
        general_raw = data.get("general", {})
        general = GeneralConfig(
            camera_index=int(general_raw.get("camera_index", 0)),
            default_mode=str(general_raw.get("default_mode", AppMode.PAUSED.value)),
            idle_timeout_sec=float(general_raw.get("idle_timeout_sec", 5.0)),
            active_fps=int(general_raw.get("active_fps", 22)),
            idle_fps=int(general_raw.get("idle_fps", 5)),
            pill_enabled=bool(general_raw.get("pill_enabled", True)),
            pill_corner=str(general_raw.get("pill_corner", "bottom_right")),
        )

        ve_raw = data.get("vision_enhancement", {})
        vision_enhancement = VisionEnhancementConfig(
            low_light_boost_enabled=bool(ve_raw.get("low_light_boost_enabled", True)),
            low_light_luma_threshold=float(ve_raw.get("low_light_luma_threshold", 85.0)),
            clahe_clip_limit=float(ve_raw.get("clahe_clip_limit", 2.2)),
            adaptive_gamma_max=float(ve_raw.get("adaptive_gamma_max", 1.65)),
            blur_sharpen_enabled=bool(ve_raw.get("blur_sharpen_enabled", True)),
            blur_laplacian_threshold=float(ve_raw.get("blur_laplacian_threshold", 55.0)),
            unsharp_strength=float(ve_raw.get("unsharp_strength", 0.65)),
            tracking_grace_ms=int(ve_raw.get("tracking_grace_ms", 200)),
        )

        hk_raw = data.get("hotkeys", {})
        default_hk = HotkeyConfig.default_for_platform()
        hotkeys = HotkeyConfig(
            mode_pinch=str(hk_raw.get("mode_pinch", default_hk.mode_pinch)),
            mode_blink=str(hk_raw.get("mode_blink", default_hk.mode_blink)),
            toggle_pause=str(hk_raw.get("toggle_pause", default_hk.toggle_pause)),
        )

        pinch_raw = data.get("pinch", {})
        pinch = PinchConfig(
            engage_ratio=float(pinch_raw.get("engage_ratio", 0.28)),
            release_ratio=float(pinch_raw.get("release_ratio", 0.40)),
            deadzone=float(pinch_raw.get("deadzone", 0.025)),
            max_excursion=float(pinch_raw.get("max_excursion", 0.18)),
            max_speed_px_per_sec=float(pinch_raw.get("max_speed_px_per_sec", 1800.0)),
            direction=str(pinch_raw.get("direction", ScrollDirection.JOYSTICK.value)),
            one_euro_min_cutoff=float(pinch_raw.get("one_euro_min_cutoff", 1.0)),
            one_euro_beta=float(pinch_raw.get("one_euro_beta", 0.05)),
        )

        blink_raw = data.get("blink", {})
        blink = BlinkConfig(
            close_threshold=float(blink_raw.get("close_threshold", 0.55)),
            open_threshold=float(blink_raw.get("open_threshold", 0.35)),
            quick_blink_min_ms=int(blink_raw.get("quick_blink_min_ms", 80)),
            quick_blink_max_ms=int(blink_raw.get("quick_blink_max_ms", 260)),
            slow_blink_min_ms=int(blink_raw.get("slow_blink_min_ms", 300)),
            slow_blink_max_ms=int(blink_raw.get("slow_blink_max_ms", 850)),
            long_close_ignore_ms=int(blink_raw.get("long_close_ignore_ms", 1000)),
            double_blink_window_ms=int(blink_raw.get("double_blink_window_ms", 500)),
            cooldown_ms=int(blink_raw.get("cooldown_ms", 400)),
            step_pixels=int(blink_raw.get("step_pixels", 160)),
            step_duration_ms=int(blink_raw.get("step_duration_ms", 650)),
            head_pose_guard_enabled=bool(blink_raw.get("head_pose_guard_enabled", True)),
            max_down_pitch_deg=float(blink_raw.get("max_down_pitch_deg", 28.0)),
            max_yaw_deg=float(blink_raw.get("max_yaw_deg", 25.0)),
        )

        return cls(
            version=int(data.get("version", 1)),
            calibrated=bool(data.get("calibrated", False)),
            general=general,
            vision_enhancement=vision_enhancement,
            hotkeys=hotkeys,
            pinch=pinch,
            blink=blink,
        )
