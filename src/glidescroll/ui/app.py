"""PySide6 application shell and main lifecycle coordinator."""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from glidescroll.core.config import ConfigStore
from glidescroll.core.controller import GlideScrollController
from glidescroll.core.models import AppConfig, AppMode
from glidescroll.platform.hotkeys import GlobalHotkeyManager
from glidescroll.platform.lifecycle import SystemLifecycleMonitor
from glidescroll.ui.bridge import ControllerQtBridge
from glidescroll.ui.status_pill import StatusPillWidget
from glidescroll.ui.tray import GlideScrollTrayIcon

logger = logging.getLogger(__name__)


class GlideScrollApp:
    """Manages the PySide6 desktop lifecycle, tray shell, bridge, and background services."""

    def __init__(
        self,
        config_store: ConfigStore | None = None,
        controller: GlideScrollController | None = None,
        on_open_guide: Callable[[], None] | None = None,
        on_open_wizard: Callable[[], None] | None = None,
        on_open_settings: Callable[[], None] | None = None,
    ) -> None:
        # 1. Initialize Qt Application
        existing = QApplication.instance()
        if isinstance(existing, QApplication):
            self._qapp: QApplication = existing
        else:
            self._qapp = QApplication(sys.argv)
        self._qapp.setApplicationName("GlideScroll")
        self._qapp.setQuitOnLastWindowClosed(False)

        # 2. Config & Core Controller
        self._config_store = config_store or ConfigStore()
        self._controller = controller or GlideScrollController(config_store=self._config_store)

        # 3. Qt Signal Bridge
        self._bridge = ControllerQtBridge(self._controller)

        # 4. Global Hotkeys
        self._hotkeys = GlobalHotkeyManager(
            controller=self._controller,
            on_permission_error=self._bridge.report_permission_warning,
        )

        # 5. Callbacks for Guide, Wizard & Settings dialogs
        self._on_open_guide: Callable[[], None] | None = on_open_guide or self.open_guide
        self._on_open_wizard: Callable[[], None] | None = on_open_wizard or self.open_wizard
        self._on_open_settings: Callable[[], None] | None = on_open_settings or self.open_settings

        # 6. System Tray Icon
        self._tray = GlideScrollTrayIcon(
            bridge=self._bridge,
            on_open_guide=self._handle_open_guide,
            on_open_wizard=self._handle_open_wizard,
            on_open_settings=self._handle_open_settings,
            on_quit=self.quit,
        )

        # 7. Floating Status Pill Widget
        general_cfg = self._config_store.config.general
        self._pill: StatusPillWidget | None = None
        if general_cfg.pill_enabled:
            self._pill = StatusPillWidget(corner=general_cfg.pill_corner)
            self._bridge.pillUpdated.connect(self._pill.update_state)

        # 8. OS Lifecycle, Sleep/Wake & Hardware Resilience Monitor
        self._lifecycle = SystemLifecycleMonitor(
            controller=self._controller,
            bridge=self._bridge,
            pill=self._pill,
            tray=self._tray,
        )

        # 9. Register config listener for live UI hot-reload
        self._config_unregister = self._config_store.register_listener(self._on_config_updated)

        # Connect application aboutToQuit for deterministic shutdown (REG-03)
        self._qapp.aboutToQuit.connect(self._on_about_to_quit)

        self._is_running = False

    @property
    def qapp(self) -> QApplication:
        return self._qapp

    @property
    def controller(self) -> GlideScrollController:
        return self._controller

    @property
    def bridge(self) -> ControllerQtBridge:
        return self._bridge

    @property
    def tray(self) -> GlideScrollTrayIcon:
        return self._tray

    @property
    def hotkeys(self) -> GlobalHotkeyManager:
        return self._hotkeys

    @property
    def pill(self) -> StatusPillWidget | None:
        return self._pill

    @property
    def lifecycle(self) -> SystemLifecycleMonitor:
        return self._lifecycle

    def open_guide(self) -> None:
        """Launch the Quick-Start User Guide Dialog."""
        from glidescroll.ui.user_guide_dialog import UserGuideDialog

        dialog = UserGuideDialog(
            config_store=self._config_store,
            on_open_settings=self.open_settings,
        )
        dialog.exec()

    def open_wizard(self) -> None:
        """Launch the Interactive Live-Camera-Preview Setup & Calibration Wizard."""
        from PySide6.QtWidgets import QDialog

        from glidescroll.ui.setup_wizard import SetupWizardDialog

        self._bridge.ensure_preview_listener()
        wizard = SetupWizardDialog(
            controller=self._controller,
            bridge=self._bridge,
            config_store=self._config_store,
        )
        res = wizard.exec()
        if res == QDialog.DialogCode.Accepted:
            def_mode = self._config_store.config.general.default_mode
            if def_mode in AppMode._value2member_map_:
                self._controller.set_mode(AppMode(def_mode))

    def open_settings(self) -> None:
        """Launch the Preferences & Settings Dialog."""
        from glidescroll.ui.settings_dialog import SettingsDialog

        dialog = SettingsDialog(
            config_store=self._config_store,
            on_relaunch_wizard=self.open_wizard,
        )
        dialog.exec()

    def _on_config_updated(self, new_config: AppConfig) -> None:
        """Hot-reload hotkeys, tray tooltips, and floating status pill on config change."""
        self._hotkeys.restart(new_config.hotkeys)
        self._tray.update_hotkey_labels()
        if self._pill is not None:
            self._pill.set_corner(new_config.general.pill_corner)
            if not new_config.general.pill_enabled:
                self._pill.hide()

    def set_wizard_handler(self, handler: Callable[[], None]) -> None:
        """Set or update the calibration wizard opening callback."""
        self._on_open_wizard = handler

    def set_settings_handler(self, handler: Callable[[], None]) -> None:
        """Set or update the settings dialog opening callback."""
        self._on_open_settings = handler

    def _handle_open_guide(self) -> None:
        if self._on_open_guide is not None:
            self._on_open_guide()
        else:
            self.open_guide()

    def _handle_open_wizard(self) -> None:
        if self._on_open_wizard is not None:
            self._on_open_wizard()
        else:
            logger.info("Setup & Calibration wizard requested (handler pending Phase 4).")

    def _handle_open_settings(self) -> None:
        if self._on_open_settings is not None:
            self._on_open_settings()
        else:
            logger.info("Settings dialog requested (handler pending Phase 4).")

    def start(self) -> None:
        """Start all engine components and display the tray shell."""
        if self._is_running:
            return

        logger.info("Starting GlideScroll desktop application shell.")
        self._controller.start()
        self._hotkeys.start()
        self._tray.show()
        if sys.platform == "darwin":
            # Ensure AppKit mounts the menu bar status item cleanly alongside startup dialogs
            self._qapp.processEvents()
            QTimer.singleShot(0, self._ensure_tray_visible)
            QTimer.singleShot(300, self._ensure_tray_visible)
        self._is_running = True

    def _ensure_tray_visible(self) -> None:
        """Verify and assert system tray icon visibility after event loop starts."""
        from PySide6.QtWidgets import QSystemTrayIcon

        if not self._is_running:
            return
        if not self._tray.isVisible():
            self._tray.show()
        logger.info(
            "Tray status check: available=%s, visible=%s",
            QSystemTrayIcon.isSystemTrayAvailable(),
            self._tray.isVisible(),
        )

    def quit(self) -> None:
        """Deterministically tear down background workers and quit QApplication (REG-03)."""
        if not self._is_running:
            return

        logger.info("Quitting GlideScroll desktop application.")
        self._is_running = False

        # 1. Stop hotkeys
        self._hotkeys.stop()

        # 2. Cleanup lifecycle monitor
        self._lifecycle.cleanup()

        # 3. Unregister config listener
        self._config_unregister()

        # 4. Disconnect bridge signals
        self._bridge.cleanup()

        # 5. Hide tray icon
        self._tray.hide()

        # 6. Close floating status pill
        if self._pill is not None:
            self._pill.close()

        # 7. Shut down controller (stops vision worker and scroll dispatcher)
        self._controller.shutdown()

        # 8. Quit Qt event loop
        self._qapp.quit()

    def _on_about_to_quit(self) -> None:
        """Ensure clean shutdown when Qt triggers aboutToQuit."""
        if self._is_running:
            self.quit()

    def run(self) -> int:
        """Start the app and enter the Qt event loop."""
        self.start()
        if self._config_store.config.general.show_guide_on_startup:
            self.open_guide()
        return self._qapp.exec()
