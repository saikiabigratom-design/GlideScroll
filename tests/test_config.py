"""Unit tests for configuration models, validation, and persistent ConfigStore."""

import json
from pathlib import Path

from glidescroll.core.config import (
    ConfigStore,
    get_app_data_dir,
    get_config_path,
    get_models_dir,
    validate_config,
)
from glidescroll.core.models import (
    AppConfig,
    AppMode,
    ScrollDirection,
)


def test_default_config_matches_prd() -> None:
    """Verify default values match PRD specifications exactly."""
    cfg = AppConfig()
    assert cfg.version == 1
    assert not cfg.calibrated
    assert cfg.general.camera_index == 0
    assert cfg.general.default_mode == AppMode.PAUSED.value
    assert cfg.general.active_fps == 22
    assert cfg.general.idle_fps == 5
    assert cfg.general.idle_timeout_sec == 5.0
    assert cfg.general.show_guide_on_startup is True

    # Vision enhancement
    assert cfg.vision_enhancement.low_light_boost_enabled is True
    assert cfg.vision_enhancement.low_light_luma_threshold == 85.0
    assert cfg.vision_enhancement.clahe_clip_limit == 2.2
    assert cfg.vision_enhancement.adaptive_gamma_max == 1.65
    assert cfg.vision_enhancement.blur_sharpen_enabled is True
    assert cfg.vision_enhancement.blur_laplacian_threshold == 55.0
    assert cfg.vision_enhancement.unsharp_strength == 0.65
    assert cfg.vision_enhancement.tracking_grace_ms == 200

    # Pinch
    assert cfg.pinch.engage_ratio == 0.28
    assert cfg.pinch.release_ratio == 0.40
    assert cfg.pinch.deadzone == 0.025
    assert cfg.pinch.max_excursion == 0.18
    assert cfg.pinch.max_speed_px_per_sec == 1800.0
    assert cfg.pinch.direction == ScrollDirection.JOYSTICK.value
    assert cfg.pinch.one_euro_min_cutoff == 1.0
    assert cfg.pinch.one_euro_beta == 0.05

    # Blink
    assert cfg.blink.close_threshold == 0.55
    assert cfg.blink.open_threshold == 0.35
    assert cfg.blink.quick_blink_min_ms == 80
    assert cfg.blink.quick_blink_max_ms == 260
    assert cfg.blink.slow_blink_min_ms == 300
    assert cfg.blink.slow_blink_max_ms == 850
    assert cfg.blink.long_close_ignore_ms == 1000
    assert cfg.blink.double_blink_window_ms == 500
    assert cfg.blink.cooldown_ms == 400
    assert cfg.blink.step_pixels == 160
    assert cfg.blink.step_duration_ms == 650
    assert cfg.blink.head_pose_guard_enabled is True
    assert cfg.blink.max_down_pitch_deg == 28.0
    assert cfg.blink.max_yaw_deg == 25.0


def test_roundtrip_dict_serialization() -> None:
    """Verify that to_dict and from_dict preserve all properties."""
    cfg = AppConfig()
    cfg.general.active_fps = 30
    cfg.pinch.max_speed_px_per_sec = 2500.0
    cfg.vision_enhancement.tracking_grace_ms = 250

    data = cfg.to_dict()
    assert isinstance(data, dict)
    restored = AppConfig.from_dict(data)

    assert restored.general.active_fps == 30
    assert restored.pinch.max_speed_px_per_sec == 2500.0
    assert restored.vision_enhancement.tracking_grace_ms == 250
    assert restored == cfg


def test_config_paths_no_airscroll_collision() -> None:
    """Verify paths strictly target GlideScroll and never AirScroll."""
    app_data = get_app_data_dir()
    config_path = get_config_path()
    models_dir = get_models_dir()

    assert "GlideScroll" in str(app_data) or "glidescroll" in str(app_data)
    assert "AirScroll" not in str(app_data)
    assert "AirScroll" not in str(config_path)
    assert "AirScroll" not in str(models_dir)
    assert config_path.name == "config.json"
    assert models_dir.name == "models"


def test_config_validation_clamping() -> None:
    """Verify out-of-bound or inverted configurations are sanitized."""
    cfg = AppConfig()
    cfg.general.active_fps = -10
    cfg.general.idle_fps = 100
    cfg.pinch.engage_ratio = 0.50
    cfg.pinch.release_ratio = 0.40  # Inverted: release < engage
    cfg.blink.open_threshold = 0.80
    cfg.blink.close_threshold = 0.60  # Inverted: close < open

    sanitized = validate_config(cfg)
    assert sanitized.general.active_fps == 10
    assert sanitized.general.idle_fps <= sanitized.general.active_fps
    assert sanitized.pinch.release_ratio > sanitized.pinch.engage_ratio
    assert sanitized.blink.close_threshold > sanitized.blink.open_threshold


def test_config_store_save_load_lifecycle(tmp_path: Path) -> None:
    """Verify ConfigStore file creation, save, and reload."""
    test_file = tmp_path / "config.json"
    store = ConfigStore(test_file)

    assert test_file.exists()
    assert store.config.version == 1

    # Modify and save
    current = store.config
    current.general.camera_index = 2
    current.pinch.max_speed_px_per_sec = 2200.0
    store.save(current)

    # Re-open with a new instance
    store2 = ConfigStore(test_file)
    assert store2.config.general.camera_index == 2
    assert store2.config.pinch.max_speed_px_per_sec == 2200.0


def test_config_store_corrupt_file_recovery(tmp_path: Path) -> None:
    """Verify corrupt JSON triggers automatic backup to .bak and regenerates safe defaults."""
    test_file = tmp_path / "config.json"
    test_file.write_text("{ this is corrupt json !!!", encoding="utf-8")

    store = ConfigStore(test_file)
    bak_file = tmp_path / "config.bak"

    assert bak_file.exists()
    assert "{ this is corrupt json !!!" in bak_file.read_text(encoding="utf-8")

    # New config file should now be valid JSON defaults
    assert test_file.exists()
    data = json.loads(test_file.read_text(encoding="utf-8"))
    assert data["version"] == 1
    assert store.config.version == 1


def test_config_store_listener_subscription(tmp_path: Path) -> None:
    """Verify live config change notifications and unregister."""
    test_file = tmp_path / "config.json"
    store = ConfigStore(test_file)

    notifications: list[AppConfig] = []

    def on_change(new_cfg: AppConfig) -> None:
        notifications.append(new_cfg)

    unregister = store.register_listener(on_change)

    # Trigger update
    cfg = store.config
    cfg.general.camera_index = 3
    store.save(cfg)

    assert len(notifications) == 1
    assert notifications[0].general.camera_index == 3

    # Unregister and trigger another update
    unregister()
    cfg.general.camera_index = 4
    store.save(cfg)

    assert len(notifications) == 1  # No new notification
