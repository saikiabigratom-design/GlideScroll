"""Configuration store, schema validation, and atomic persistence for GlideScroll."""

from __future__ import annotations

import json
import logging
import os
import shutil
import sys
import threading
from collections.abc import Callable
from pathlib import Path

from glidescroll.core.models import (
    AppConfig,
    AppMode,
    ScrollDirection,
)

logger = logging.getLogger(__name__)


def get_app_data_dir() -> Path:
    """Return the platform-specific directory where GlideScroll stores data."""
    if sys.platform == "win32":
        app_data = os.environ.get("APPDATA")
        if app_data:
            base = Path(app_data)
        else:
            base = Path.home() / "AppData" / "Roaming"
        return base / "GlideScroll"
    elif sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "GlideScroll"
    else:
        return Path.home() / ".config" / "glidescroll"


def get_config_path(override_dir: Path | None = None) -> Path:
    """Return the absolute path to config.json."""
    base_dir = override_dir or get_app_data_dir()
    return base_dir / "config.json"


def get_models_dir(override_dir: Path | None = None) -> Path:
    """Return the path to the directory caching MediaPipe .task models."""
    base_dir = override_dir or get_app_data_dir()
    return base_dir / "models"


def clamp_val(val: float, min_val: float, max_val: float) -> float:
    """Clamp a float value within bounds."""
    return max(min_val, min(max_val, val))


def clamp_int(val: int, min_val: int, max_val: int) -> int:
    """Clamp an int value within bounds."""
    return max(min_val, min(max_val, val))


def validate_config(cfg: AppConfig) -> AppConfig:
    """Validate and sanitize configuration parameters against safety boundaries."""
    # General
    g = cfg.general
    g.camera_index = max(0, g.camera_index)
    if g.default_mode not in {AppMode.PAUSED.value, AppMode.PINCH.value, AppMode.BLINK.value}:
        g.default_mode = AppMode.PAUSED.value
    g.idle_timeout_sec = clamp_val(g.idle_timeout_sec, 1.0, 60.0)
    g.active_fps = clamp_int(g.active_fps, 10, 60)
    g.idle_fps = clamp_int(g.idle_fps, 1, min(30, g.active_fps))
    valid_corners = {"top_left", "top_right", "bottom_left", "bottom_right"}
    if g.pill_corner not in valid_corners:
        g.pill_corner = "bottom_right"

    # Vision Enhancement
    ve = cfg.vision_enhancement
    ve.low_light_luma_threshold = clamp_val(ve.low_light_luma_threshold, 10.0, 200.0)
    ve.clahe_clip_limit = clamp_val(ve.clahe_clip_limit, 1.0, 10.0)
    ve.adaptive_gamma_max = clamp_val(ve.adaptive_gamma_max, 1.0, 3.0)
    ve.blur_laplacian_threshold = clamp_val(ve.blur_laplacian_threshold, 10.0, 200.0)
    ve.unsharp_strength = clamp_val(ve.unsharp_strength, 0.1, 2.0)
    ve.tracking_grace_ms = clamp_int(ve.tracking_grace_ms, 50, 1000)

    # Pinch
    p = cfg.pinch
    p.engage_ratio = clamp_val(p.engage_ratio, 0.05, 0.60)
    p.release_ratio = clamp_val(p.release_ratio, p.engage_ratio + 0.02, 0.80)
    p.deadzone = clamp_val(p.deadzone, 0.005, 0.10)
    p.max_excursion = clamp_val(p.max_excursion, p.deadzone + 0.02, 0.50)
    p.max_speed_px_per_sec = clamp_val(p.max_speed_px_per_sec, 100.0, 8000.0)
    if p.direction not in {ScrollDirection.JOYSTICK.value, ScrollDirection.NATURAL.value}:
        p.direction = ScrollDirection.JOYSTICK.value
    p.one_euro_min_cutoff = clamp_val(p.one_euro_min_cutoff, 0.1, 10.0)
    p.one_euro_beta = clamp_val(p.one_euro_beta, 0.0001, 1.0)

    # Blink
    b = cfg.blink
    b.open_threshold = clamp_val(b.open_threshold, 0.10, 0.60)
    b.close_threshold = clamp_val(b.close_threshold, b.open_threshold + 0.05, 0.95)
    b.quick_blink_min_ms = clamp_int(b.quick_blink_min_ms, 30, 150)
    b.quick_blink_max_ms = clamp_int(b.quick_blink_max_ms, b.quick_blink_min_ms + 20, 350)
    b.slow_blink_min_ms = clamp_int(b.slow_blink_min_ms, b.quick_blink_max_ms, 500)
    b.slow_blink_max_ms = clamp_int(b.slow_blink_max_ms, b.slow_blink_min_ms + 50, 900)
    b.long_close_ignore_ms = clamp_int(b.long_close_ignore_ms, b.slow_blink_max_ms + 50, 2000)
    b.double_blink_window_ms = clamp_int(b.double_blink_window_ms, 200, 1000)
    b.cooldown_ms = clamp_int(b.cooldown_ms, 100, 1000)
    b.step_pixels = clamp_int(b.step_pixels, 50, 2000)
    b.step_duration_ms = clamp_int(b.step_duration_ms, 50, 1000)
    b.max_down_pitch_deg = clamp_val(b.max_down_pitch_deg, 5.0, 45.0)
    b.max_yaw_deg = clamp_val(b.max_yaw_deg, 5.0, 60.0)

    return cfg


ConfigChangeListener = Callable[[AppConfig], None]


class ConfigStore:
    """Thread-safe persistent store for AppConfig with atomic write and corrupt-file recovery."""

    def __init__(self, config_path: Path | None = None) -> None:
        self._path = config_path or get_config_path()
        self._lock = threading.Lock()
        self._listeners: list[ConfigChangeListener] = []
        self._config: AppConfig = self.load()

    @property
    def config(self) -> AppConfig:
        """Return the current active configuration."""
        with self._lock:
            return self._config

    @property
    def path(self) -> Path:
        """Return the target file path of config.json."""
        return self._path

    def register_listener(self, callback: ConfigChangeListener) -> Callable[[], None]:
        """Subscribe to live configuration updates. Returns an unregister function."""
        with self._lock:
            self._listeners.append(callback)

        def unregister() -> None:
            with self._lock:
                if callback in self._listeners:
                    self._listeners.remove(callback)

        return unregister

    def load(self) -> AppConfig:
        """Load configuration from disk. Recovers from corruption or creates defaults if missing."""
        with self._lock:
            if not self._path.exists():
                logger.info("Config file does not exist at %s; creating default.", self._path)
                cfg = AppConfig()
                self._save_unlocked(cfg)
                self._config = cfg
                return cfg

            try:
                content = self._path.read_text(encoding="utf-8")
                raw_data = json.loads(content)
                if not isinstance(raw_data, dict):
                    raise ValueError("Root JSON element must be an object")
                cfg = AppConfig.from_dict(raw_data)
                cfg = validate_config(cfg)
                self._config = cfg
                return cfg
            except Exception as exc:
                logger.warning(
                    "Failed to load config from %s (%s). Backing up to .bak and regenerating defaults.",
                    self._path,
                    exc,
                )
                self._recover_corrupt_file()
                cfg = AppConfig()
                self._save_unlocked(cfg)
                self._config = cfg
                return cfg

    def save(self, new_config: AppConfig | None = None) -> None:
        """Validate, atomically write configuration to disk, and notify subscribers."""
        with self._lock:
            cfg = new_config if new_config is not None else self._config
            cfg = validate_config(cfg)
            self._save_unlocked(cfg)
            self._config = cfg
            listeners = list(self._listeners)

        for listener in listeners:
            try:
                listener(cfg)
            except Exception as cb_exc:
                logger.error("Error in config update listener callback: %s", cb_exc)

    def reset_to_defaults(self) -> AppConfig:
        """Reset configuration to pristine defaults and persist."""
        cfg = AppConfig()
        self.save(cfg)
        return cfg

    def _save_unlocked(self, cfg: AppConfig) -> None:
        """Internal helper writing to a temp file and atomically replacing target."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self._path.with_suffix(".tmp")
        payload = json.dumps(cfg.to_dict(), indent=2)
        tmp_path.write_text(payload, encoding="utf-8")
        # os.replace is atomic across Windows and POSIX
        os.replace(tmp_path, self._path)

    def _recover_corrupt_file(self) -> None:
        """Backup the corrupted configuration file to .bak."""
        bak_path = self._path.with_suffix(".bak")
        try:
            if self._path.exists():
                shutil.copy2(self._path, bak_path)
                logger.info("Corrupted config backed up to %s", bak_path)
        except Exception as exc:
            logger.error("Failed to back up corrupted config: %s", exc)
