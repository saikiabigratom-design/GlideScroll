"""Unit and widget tests for SettingsDialog and live hot-reload."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

from glidescroll.core.config import ConfigStore
from glidescroll.core.models import ScrollDirection
from glidescroll.ui.settings_dialog import SettingsDialog


def test_settings_dialog_initialization_and_fields(qtbot: Any, tmp_path: object) -> None:
    config_store = ConfigStore(config_path=tmp_path / "config.json")  # type: ignore[operator]
    on_wizard = MagicMock()

    with patch("glidescroll.vision.camera.CameraManager.list_available_cameras", return_value=[0]):
        dlg = SettingsDialog(config_store=config_store, on_relaunch_wizard=on_wizard)
        qtbot.addWidget(dlg)

        # Verify tabs exist
        assert dlg._tabs.count() == 4

        # Verify values match config
        cfg = config_store.config
        assert dlg._slider_speed.value() == int(cfg.pinch.max_speed_px_per_sec)
        assert dlg._slider_step.value() == cfg.blink.step_pixels
        assert dlg._slider_step_duration.value() == cfg.blink.step_duration_ms
        assert dlg._chk_pill_enabled.isChecked() == cfg.general.pill_enabled
        assert dlg._edit_hk_pinch.text() == cfg.hotkeys.mode_pinch

        dlg.close()


def test_settings_dialog_hotkey_validation(qtbot: Any, tmp_path: object) -> None:
    config_store = ConfigStore(config_path=tmp_path / "config.json")  # type: ignore[operator]
    with patch("glidescroll.vision.camera.CameraManager.list_available_cameras", return_value=[0]):
        dlg = SettingsDialog(config_store=config_store)
        qtbot.addWidget(dlg)

        assert dlg._save_btn.isEnabled() is True

        # 1. Invalid syntax
        dlg._edit_hk_pinch.setText("<invalid_key_combo>")
        assert dlg._save_btn.isEnabled() is False
        assert len(dlg._lbl_hk_error.text()) > 0

        # 2. Collision
        dlg._edit_hk_pinch.setText("<ctrl>+<shift>+2")  # Same as blink
        dlg._edit_hk_blink.setText("<ctrl>+<shift>+2")
        assert dlg._save_btn.isEnabled() is False
        assert "collision" in dlg._lbl_hk_error.text().lower()

        # 3. Restore valid
        dlg._edit_hk_pinch.setText("<ctrl>+<shift>+1")
        assert dlg._save_btn.isEnabled() is True
        assert dlg._lbl_hk_error.text() == ""

        dlg.close()


def test_settings_dialog_save_and_apply(qtbot: Any, tmp_path: object) -> None:
    config_store = ConfigStore(config_path=tmp_path / "config.json")  # type: ignore[operator]
    listener_called = False

    def on_change(cfg):
        nonlocal listener_called
        listener_called = True

    config_store.register_listener(on_change)

    with patch("glidescroll.vision.camera.CameraManager.list_available_cameras", return_value=[0]):
        dlg = SettingsDialog(config_store=config_store)
        qtbot.addWidget(dlg)

        # Modify parameters
        dlg._slider_speed.setValue(2500)
        dlg._slider_step.setValue(450)
        dlg._slider_step_duration.setValue(750)
        dlg._radio_natural.setChecked(True)
        dlg._combo_pill_corner.setCurrentIndex(dlg._combo_pill_corner.findData("top_left"))

        dlg._on_save_clicked()

        # Verify persistence into ConfigStore
        updated = config_store.config
        assert updated.pinch.max_speed_px_per_sec == 2500.0
        assert updated.blink.step_pixels == 450
        assert updated.blink.step_duration_ms == 750
        assert updated.pinch.direction == ScrollDirection.NATURAL.value
        assert updated.general.pill_corner == "top_left"
        assert listener_called is True
        dlg.close()


def test_settings_dialog_reset_to_defaults(qtbot: Any, tmp_path: object) -> None:
    config_store = ConfigStore(config_path=tmp_path / "config.json")  # type: ignore[operator]
    with patch("glidescroll.vision.camera.CameraManager.list_available_cameras", return_value=[0]):
        dlg = SettingsDialog(config_store=config_store)
        qtbot.addWidget(dlg)

        dlg._slider_speed.setValue(3200)
        assert dlg._slider_speed.value() == 3200

        dlg._on_reset_clicked()
        assert dlg._slider_speed.value() == 1800  # Default
        dlg.close()


def test_settings_dialog_relaunch_wizard(qtbot: Any, tmp_path: object) -> None:
    config_store = ConfigStore(config_path=tmp_path / "config.json")  # type: ignore[operator]
    on_wizard = MagicMock()

    with patch("glidescroll.vision.camera.CameraManager.list_available_cameras", return_value=[0]):
        dlg = SettingsDialog(config_store=config_store, on_relaunch_wizard=on_wizard)
        qtbot.addWidget(dlg)
        dlg._btn_recalibrate.click()
        on_wizard.assert_called_once()
        dlg.close()
