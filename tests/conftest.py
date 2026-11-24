"""Pytest configuration and global fixtures for GlideScroll test suite."""

from __future__ import annotations

import os

# Enforce offscreen Qt rendering for headless test environments (REG-07)
os.environ["QT_QPA_PLATFORM"] = "offscreen"


def pytest_sessionfinish(session: object, exitstatus: int) -> None:
    """Ensure clean QApplication teardown preventing C++ static destructor race (REG-03)."""
    try:
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance()
        if app is not None:
            app.closeAllWindows()
            app.processEvents()
            app.quit()
    except Exception:
        pass
