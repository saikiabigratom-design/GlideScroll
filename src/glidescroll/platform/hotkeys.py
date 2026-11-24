"""Cross-platform global hotkey manager powered by pynput."""

from __future__ import annotations

import logging
import sys
import threading
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from pynput import keyboard
from pynput.keyboard import HotKey

from glidescroll.core.models import AppMode, HotkeyConfig

if TYPE_CHECKING:
    from glidescroll.core.controller import GlideScrollController

logger = logging.getLogger(__name__)

PermissionErrorCallback = Callable[[str], None]


def is_accessibility_trusted() -> bool:
    """Check if process has accessibility permissions (macOS only).

    Returns True on non-macOS platforms.
    """
    if sys.platform != "darwin":
        return True
    try:
        from ApplicationServices import AXIsProcessTrusted  # type: ignore[import-not-found]

        return bool(AXIsProcessTrusted())
    except Exception as exc:
        logger.debug("Failed to check AXIsProcessTrusted: %s", exc)
        return True


def validate_hotkeys(cfg: HotkeyConfig) -> list[str]:
    """Validate hotkey configuration syntax and detect duplicate key combinations.

    Returns:
        List of human-readable error descriptions. Empty list if all valid.
    """
    errors: list[str] = []
    parsed_combos: dict[str, frozenset[Any]] = {}

    fields = [
        ("mode_pinch", cfg.mode_pinch),
        ("mode_blink", cfg.mode_blink),
        ("toggle_pause", cfg.toggle_pause),
    ]

    for field_name, combo_str in fields:
        if not combo_str or not combo_str.strip():
            errors.append(f"Hotkey '{field_name}' cannot be empty.")
            continue

        raw = combo_str.strip()
        try:
            keys = HotKey.parse(raw)
            if not keys:
                errors.append(f"Hotkey '{field_name}' parsed to no keys: '{raw}'.")
                continue
            parsed_combos[field_name] = frozenset(keys)
        except Exception as exc:
            errors.append(f"Invalid hotkey syntax for '{field_name}' ('{raw}'): {exc}")

    # Check for collisions / duplicate assignments
    field_names = list(parsed_combos.keys())
    for i in range(len(field_names)):
        for j in range(i + 1, len(field_names)):
            name_a = field_names[i]
            name_b = field_names[j]
            if parsed_combos[name_a] == parsed_combos[name_b]:
                val_a = getattr(cfg, name_a)
                val_b = getattr(cfg, name_b)
                errors.append(
                    f"Hotkey collision: '{name_a}' ({val_a}) and '{name_b}' ({val_b}) "
                    f"resolve to the same key combination."
                )

    return errors


class GlobalHotkeyManager:
    """Manages global keyboard shortcuts across applications with live rebinding."""

    def __init__(
        self,
        controller: GlideScrollController | None = None,
        hotkey_config: HotkeyConfig | None = None,
        on_pinch: Callable[[], None] | None = None,
        on_blink: Callable[[], None] | None = None,
        on_toggle_pause: Callable[[], None] | None = None,
        on_permission_error: PermissionErrorCallback | None = None,
    ) -> None:
        self._controller = controller
        self._on_pinch: Callable[[], None] | None
        self._on_blink: Callable[[], None] | None
        self._on_toggle_pause: Callable[[], None] | None

        if controller is not None:
            self._config = hotkey_config or controller.config.hotkeys
            self._on_pinch = on_pinch if on_pinch is not None else (lambda: controller.set_mode(AppMode.PINCH))
            self._on_blink = on_blink if on_blink is not None else (lambda: controller.set_mode(AppMode.BLINK))
            self._on_toggle_pause = on_toggle_pause if on_toggle_pause is not None else (lambda: controller.toggle_pause())
        else:
            self._config = hotkey_config or HotkeyConfig()
            self._on_pinch = on_pinch
            self._on_blink = on_blink
            self._on_toggle_pause = on_toggle_pause

        self._on_permission_error = on_permission_error
        self._lock = threading.Lock()
        self._listener: keyboard.GlobalHotKeys | None = None
        self._is_running = False

    @property
    def config(self) -> HotkeyConfig:
        with self._lock:
            return self._config

    @property
    def is_running(self) -> bool:
        with self._lock:
            return (
                self._is_running
                and self._listener is not None
                and self._listener.is_alive()
            )

    def start(self) -> bool:
        """Start the background global hotkey listener.

        Returns:
            True if listener started successfully, False otherwise.
        """
        with self._lock:
            if self._is_running and self._listener is not None and self._listener.is_alive():
                return True
            return self._start_listener_locked()

    def stop(self) -> None:
        """Cleanly stop the running global hotkey listener."""
        with self._lock:
            self._stop_listener_locked()

    def restart(self, new_hotkey_cfg: HotkeyConfig) -> bool:
        """Cleanly stop any active listener, apply new bindings, and start again.

        Returns:
            True if new config is valid and listener started (or staged); False if invalid.
        """
        with self._lock:
            validation_errors = validate_hotkeys(new_hotkey_cfg)
            if validation_errors:
                logger.error("Cannot restart hotkeys with invalid config: %s", validation_errors)
                return False

            was_running = (
                self._is_running
                and self._listener is not None
                and self._listener.is_alive()
            )
            self._stop_listener_locked()
            self._config = new_hotkey_cfg

            if was_running:
                return self._start_listener_locked()
            return True

    def _start_listener_locked(self) -> bool:
        """Internal helper to start listener while holding self._lock."""
        # 1. Platform permission check (macOS)
        if sys.platform == "darwin" and not is_accessibility_trusted():
            err_msg = (
                "macOS Accessibility/Input Monitoring permissions are missing. "
                "Global hotkeys will not function until granted in System Settings."
            )
            logger.warning(err_msg)
            if self._on_permission_error:
                self._on_permission_error(err_msg)

        # 2. Validation
        validation_errors = validate_hotkeys(self._config)
        if validation_errors:
            logger.error("Failed to start hotkeys due to invalid config: %s", validation_errors)
            return False

        # 3. Build mapping
        hotkey_map: dict[str, Callable[[], None]] = {}
        if self._on_pinch is not None and self._config.mode_pinch:
            hotkey_map[self._config.mode_pinch] = self._on_pinch
        if self._on_blink is not None and self._config.mode_blink:
            hotkey_map[self._config.mode_blink] = self._on_blink
        if self._on_toggle_pause is not None and self._config.toggle_pause:
            hotkey_map[self._config.toggle_pause] = self._on_toggle_pause

        try:
            self._listener = keyboard.GlobalHotKeys(hotkey_map)
            self._listener.start()
            self._is_running = True
            logger.info("Global hotkeys active: %s", list(hotkey_map.keys()))
            return True
        except Exception as exc:
            logger.error("Failed to initialize GlobalHotKeys listener: %s", exc)
            self._listener = None
            self._is_running = False
            if self._on_permission_error:
                self._on_permission_error(str(exc))
            return False

    def _stop_listener_locked(self) -> None:
        """Internal helper to stop listener while holding self._lock."""
        if self._listener is not None:
            try:
                self._listener.stop()
                self._listener.join(timeout=1.0)
            except Exception as exc:
                logger.warning("Error stopping hotkey listener: %s", exc)
            finally:
                self._listener = None
        self._is_running = False
        logger.debug("Global hotkeys stopped.")
