"""Unit and widget tests for permissions and PreflightDialog."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from glidescroll.platform.permissions import (
    check_accessibility_permission,
    check_camera_permission,
    open_accessibility_settings,
    open_camera_settings,
)
from glidescroll.ui.preflight_dialog import ModelDownloadWorker, PreflightDialog


def test_check_accessibility_permission_win32() -> None:
    with patch("sys.platform", "win32"):
        ok, msg = check_accessibility_permission()
        assert ok is True
        assert "Windows" in msg


def test_check_accessibility_permission_darwin() -> None:
    mock_app_services = MagicMock()
    mock_app_services.AXIsProcessTrusted.return_value = True
    with (
        patch("sys.platform", "darwin"),
        patch.dict("sys.modules", {"ApplicationServices": mock_app_services}),
    ):
        ok, msg = check_accessibility_permission()
        assert ok is True

    mock_app_services.AXIsProcessTrusted.return_value = False
    with (
        patch("sys.platform", "darwin"),
        patch.dict("sys.modules", {"ApplicationServices": mock_app_services}),
    ):
        ok, msg = check_accessibility_permission()
        assert ok is False
        assert "Accessibility" in msg


def test_check_camera_permission() -> None:
    mock_cap = MagicMock()
    mock_cap.isOpened.return_value = True
    mock_cap.read.return_value = (True, "frame")

    with patch("cv2.VideoCapture", return_value=mock_cap):
        ok, msg = check_camera_permission(0)
        assert ok is True
        assert "accessible" in msg


def test_open_settings_launchers() -> None:
    with patch("os.startfile", create=True) as mock_start:
        with patch("sys.platform", "win32"):
            assert open_camera_settings() is True
            mock_start.assert_called_with("ms-settings:privacy-webcam")

            assert open_accessibility_settings() is True
            mock_start.assert_called_with("ms-settings:easeofaccess-mouse")


def test_preflight_dialog_needs_preflight() -> None:
    mock_mgr = MagicMock()
    mock_mgr.is_model_available.return_value = True

    with (
        patch("glidescroll.ui.preflight_dialog.check_camera_permission", return_value=(True, "ok")),
        patch("glidescroll.ui.preflight_dialog.check_accessibility_permission", return_value=(True, "ok")),
    ):
        assert PreflightDialog.needs_preflight(mock_mgr, 0) is False

        mock_mgr.is_model_available.side_effect = lambda m: m == "hand_landmarker"
        assert PreflightDialog.needs_preflight(mock_mgr, 0) is True


def test_preflight_dialog_ui_and_worker(qtbot: object) -> None:
    mock_mgr = MagicMock()
    mock_mgr.is_model_available.return_value = True

    with (
        patch("glidescroll.ui.preflight_dialog.check_camera_permission", return_value=(True, "ok")),
        patch("glidescroll.ui.preflight_dialog.check_accessibility_permission", return_value=(True, "ok")),
    ):
        dlg = PreflightDialog(model_manager=mock_mgr, camera_index=0)
        assert dlg._continue_btn.isEnabled() is True
        assert dlg._cam_badge.text() == "Ready"
        assert dlg._acc_badge.text() == "Ready"
        assert dlg._mod_badge.text() == "Verified"

        dlg.reject()


def test_model_download_worker(qtbot: object) -> None:
    mock_mgr = MagicMock()
    mock_mgr.is_model_available.return_value = False
    mock_mgr.ensure_model.return_value = "path"

    worker = ModelDownloadWorker(mock_mgr)
    progress_calls = []
    complete_calls = []

    worker.progressUpdated.connect(lambda p, m: progress_calls.append((p, m)))
    worker.downloadComplete.connect(lambda s, m: complete_calls.append((s, m)))

    worker.run()

    assert len(progress_calls) > 0
    assert len(complete_calls) == 1
    assert complete_calls[0][0] is True
    assert mock_mgr.ensure_model.call_count == 2
