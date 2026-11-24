"""Unit and widget tests for UserGuideDialog."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

from glidescroll.core.config import ConfigStore
from glidescroll.ui.user_guide_dialog import UserGuideDialog


def test_user_guide_dialog_initialization_and_content(qtbot: Any, tmp_path: object) -> None:
    config_store = ConfigStore(config_path=tmp_path / "config.json")  # type: ignore[operator]
    on_settings = MagicMock()

    dlg = UserGuideDialog(config_store=config_store, on_open_settings=on_settings)
    qtbot.addWidget(dlg)

    assert dlg.windowTitle() == "GlideScroll — Quick-Start Guide"
    assert dlg.width() == 680
    assert dlg.height() == 620

    # Verify "Don't show this guide on startup" checkbox reflects config
    assert config_store.config.general.show_guide_on_startup is True
    assert dlg._chk_dont_show.isChecked() is False

    # Toggle checkbox to hide on startup
    dlg._chk_dont_show.setChecked(True)
    assert config_store.config.general.show_guide_on_startup is False

    # Untoggle to re-enable
    dlg._chk_dont_show.setChecked(False)
    assert config_store.config.general.show_guide_on_startup is True

    # Test Open Settings button
    dlg._on_settings_clicked()
    on_settings.assert_called_once()

    dlg.close()
