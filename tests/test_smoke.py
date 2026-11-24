"""Smoke test verifying basic environment and package layout."""

from pathlib import Path
from unittest.mock import patch

import glidescroll
from glidescroll.main import get_bundle_dir, main


def test_package_metadata() -> None:
    """Verify package version and importability."""
    assert glidescroll.__version__ == "1.0.0"


def test_bundle_dir() -> None:
    """Verify bundle directory resolution."""
    bundle_dir = get_bundle_dir()
    assert isinstance(bundle_dir, Path)
    assert bundle_dir.exists()


def test_main_entry_placeholder() -> None:
    """Verify main entry point launches app and returns code 0."""
    with (
        patch("glidescroll.ui.preflight_dialog.PreflightDialog.needs_preflight", return_value=False),
        patch("glidescroll.ui.app.GlideScrollApp.run", return_value=0),
    ):
        assert main([]) == 0
