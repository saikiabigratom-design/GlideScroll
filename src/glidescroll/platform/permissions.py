"""Cross-platform hardware permission helpers and deep-link settings launchers."""

from __future__ import annotations

import logging
import os
import subprocess
import sys

logger = logging.getLogger(__name__)


def check_accessibility_permission() -> tuple[bool, str]:
    """Check OS accessibility / input monitoring permissions."""
    if sys.platform == "darwin":
        try:
            from ApplicationServices import AXIsProcessTrusted  # type: ignore[import-not-found]

            if bool(AXIsProcessTrusted()):
                return True, "macOS Accessibility permission granted."
            return (
                False,
                "macOS Accessibility permission required for touchless scrolling. "
                "Please enable in System Settings -> Privacy & Security -> Accessibility.",
            )
        except Exception as exc:
            logger.debug("Failed to check AXIsProcessTrusted: %s", exc)
            return False, f"Could not verify macOS Accessibility: {exc}"

    # On Windows, accessibility isn't gated like macOS
    return True, "Accessibility granted (standard Windows permissions)."


def check_camera_permission(camera_index: int = 0) -> tuple[bool, str]:
    """Check camera device availability and OS privacy permissions."""
    if sys.platform == "darwin":
        try:
            from AVFoundation import (  # type: ignore[import-not-found]
                AVAuthorizationStatusAuthorized,
                AVCaptureDevice,
                AVMediaTypeVideo,
            )

            status = AVCaptureDevice.authorizationStatusForMediaType_(AVMediaTypeVideo)
            if status == AVAuthorizationStatusAuthorized:
                return True, "macOS Camera permission granted."
            return (
                False,
                "macOS Camera permission required. "
                "Please enable in System Settings -> Privacy & Security -> Camera.",
            )
        except Exception as exc:
            logger.debug("Failed checking AVFoundation camera permission: %s", exc)

    # Windows and fallback check: test device access
    try:
        import cv2

        cap = cv2.VideoCapture(camera_index)
        if cap.isOpened():
            ret, _ = cap.read()
            cap.release()
            if ret:
                return True, f"Camera device {camera_index} is accessible."
            return False, f"Camera device {camera_index} opened but returned no frames."
        return False, f"Camera device {camera_index} could not be opened (may be in use)."
    except Exception as exc:
        return False, f"Camera check failed: {exc}"


def open_camera_settings() -> bool:
    """Open the native OS Camera Privacy settings page."""
    try:
        if sys.platform == "win32":
            os.startfile("ms-settings:privacy-webcam")
            return True
        elif sys.platform == "darwin":
            subprocess.run(
                ["open", "x-apple.systempreferences:com.apple.preference.security?Privacy_Camera"],
                check=False,
            )
            return True
    except Exception as exc:
        logger.warning("Could not launch camera settings: %s", exc)
    return False


def open_accessibility_settings() -> bool:
    """Open the native OS Accessibility settings page."""
    try:
        if sys.platform == "win32":
            os.startfile("ms-settings:easeofaccess-mouse")
            return True
        elif sys.platform == "darwin":
            subprocess.run(
                ["open", "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"],
                check=False,
            )
            return True
    except Exception as exc:
        logger.warning("Could not launch accessibility settings: %s", exc)
    return False
