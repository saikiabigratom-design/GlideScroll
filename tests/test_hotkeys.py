"""Unit tests for GlobalHotkeyManager and hotkey validation."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from glidescroll.core.models import HotkeyConfig
from glidescroll.platform.hotkeys import (
    GlobalHotkeyManager,
    validate_hotkeys,
)


def test_validate_hotkeys_default() -> None:
    cfg = HotkeyConfig()
    errors = validate_hotkeys(cfg)
    assert errors == []


def test_validate_hotkeys_empty_or_whitespace() -> None:
    cfg = HotkeyConfig(mode_pinch="", mode_blink="   ", toggle_pause="<ctrl>+<shift>+p")
    errors = validate_hotkeys(cfg)
    assert len(errors) == 2
    assert any("mode_pinch" in err for err in errors)
    assert any("mode_blink" in err for err in errors)


def test_validate_hotkeys_invalid_syntax() -> None:
    cfg = HotkeyConfig(
        mode_pinch="<ctrl>+<nonexistent_key_xyz>",
        mode_blink="<ctrl>+<shift>+2",
        toggle_pause="<ctrl>+<shift>+p",
    )
    errors = validate_hotkeys(cfg)
    assert len(errors) == 1
    assert "mode_pinch" in errors[0]


def test_validate_hotkeys_collision_exact_and_permuted() -> None:
    # Exact duplicate
    cfg_exact = HotkeyConfig(
        mode_pinch="<ctrl>+<shift>+1",
        mode_blink="<ctrl>+<shift>+1",
        toggle_pause="<ctrl>+<shift>+p",
    )
    errors = validate_hotkeys(cfg_exact)
    assert len(errors) == 1
    assert "collision" in errors[0].lower()

    # Permuted keys representing identical combination
    cfg_perm = HotkeyConfig(
        mode_pinch="<ctrl>+<shift>+1",
        mode_blink="<shift>+<ctrl>+1",
        toggle_pause="<ctrl>+<shift>+p",
    )
    errors_perm = validate_hotkeys(cfg_perm)
    assert len(errors_perm) == 1
    assert "collision" in errors_perm[0].lower()


def test_hotkey_manager_lifecycle() -> None:
    on_pinch = MagicMock()
    on_blink = MagicMock()
    on_pause = MagicMock()

    mgr = GlobalHotkeyManager(
        on_pinch=on_pinch,
        on_blink=on_blink,
        on_toggle_pause=on_pause,
        hotkey_config=HotkeyConfig(),
    )

    started = mgr.start()
    assert started is True
    assert mgr.is_running is True

    # Calling start while already running should be idempotent
    assert mgr.start() is True

    mgr.stop()
    assert mgr.is_running is False


def test_hotkey_manager_with_controller() -> None:
    controller = MagicMock()
    controller.config.hotkeys = HotkeyConfig()

    mgr = GlobalHotkeyManager(controller=controller)
    started = mgr.start()
    assert started is True
    mgr.stop()


def test_hotkey_manager_restart() -> None:
    mgr = GlobalHotkeyManager(
        on_pinch=MagicMock(),
        on_blink=MagicMock(),
        on_toggle_pause=MagicMock(),
        hotkey_config=HotkeyConfig(mode_pinch="<ctrl>+<shift>+1"),
    )

    mgr.start()
    assert mgr.is_running is True

    # Valid restart
    new_cfg = HotkeyConfig(
        mode_pinch="<ctrl>+<alt>+1",
        mode_blink="<ctrl>+<alt>+2",
        toggle_pause="<ctrl>+<alt>+p",
    )
    restarted = mgr.restart(new_cfg)
    assert restarted is True
    assert mgr.config.mode_pinch == "<ctrl>+<alt>+1"
    assert mgr.is_running is True

    # Invalid restart should reject and not break state
    invalid_cfg = HotkeyConfig(mode_pinch="<invalid_key>")
    failed = mgr.restart(invalid_cfg)
    assert failed is False
    assert mgr.config.mode_pinch == "<ctrl>+<alt>+1"

    mgr.stop()


def test_hotkey_manager_permission_error_handling() -> None:
    perm_cb = MagicMock()
    mgr = GlobalHotkeyManager(
        on_pinch=MagicMock(),
        on_permission_error=perm_cb,
    )

    with patch("pynput.keyboard.GlobalHotKeys", side_effect=RuntimeError("Permission Denied")):
        success = mgr.start()
        assert success is False
        assert mgr.is_running is False
        perm_cb.assert_called_once_with("Permission Denied")


def test_hotkey_manager_darwin_accessibility_warning() -> None:
    perm_cb = MagicMock()
    mgr = GlobalHotkeyManager(
        on_pinch=MagicMock(),
        on_permission_error=perm_cb,
    )

    with (
        patch("sys.platform", "darwin"),
        patch("glidescroll.platform.hotkeys.is_accessibility_trusted", return_value=False),
        patch("pynput.keyboard.GlobalHotKeys") as mock_ghk,
    ):
        mock_instance = MagicMock()
        mock_ghk.return_value = mock_instance
        mgr.start()
        assert perm_cb.called
        assert "Accessibility" in perm_cb.call_args[0][0]
