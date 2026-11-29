"""GlideScroll primary application and CLI launcher."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def get_bundle_dir() -> Path:
    """Return the base directory for assets, respecting PyInstaller bundles."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        meipass = getattr(sys, "_MEIPASS", "")
        return Path(meipass)
    return Path(__file__).resolve().parent


def build_parser() -> argparse.ArgumentParser:
    """Construct CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="glidescroll",
        description="GlideScroll: Touchless Webcam Scroller",
    )
    parser.add_argument(
        "--cli",
        action="store_true",
        help="Run interactive CLI test harness (Stage 1 Core Python Engine)",
    )
    parser.add_argument(
        "--mode",
        choices=["pinch", "blink", "paused"],
        default="paused",
        help="Initial active vision mode",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable detailed debug logging to file and console",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Simulate scroll events without injecting into OS",
    )
    parser.add_argument(
        "--camera-index",
        type=int,
        default=None,
        help="Override camera device index",
    )
    parser.add_argument(
        "--self-check",
        action="store_true",
        help="Run post-build runtime verification check",
    )
    return parser


def attach_console() -> None:
    """Attach to parent console on Windows when running from terminal in windowed build."""
    if sys.platform == "win32":
        try:
            import ctypes

            if ctypes.windll.kernel32.AttachConsole(-1):
                if sys.stdout is None or not hasattr(sys.stdout, "write"):
                    sys.stdout = open("CONOUT$", "w", encoding="utf-8")
                if sys.stderr is None or not hasattr(sys.stderr, "write"):
                    sys.stderr = open("CONOUT$", "w", encoding="utf-8")
        except Exception:
            pass


def run_self_check() -> int:
    """Run post-build runtime sanity checks on frozen or live package."""
    import json
    import os
    import traceback
    from pathlib import Path
    from typing import Any

    report: dict[str, Any] = {
        "frozen": getattr(sys, "frozen", False),
        "bundle_dir": str(get_bundle_dir()),
        "checks": {},
        "error": None,
    }

    app_data = Path(os.environ.get("APPDATA", ".")) / "GlideScroll"
    app_data.mkdir(parents=True, exist_ok=True)
    report_file = app_data / "self_check_report.json"
    txt_report_file = app_data / "self_check_report.txt"

    exe_dir_report: Path | None = None
    if getattr(sys, "frozen", False):
        try:
            exe_dir_report = Path(sys.executable).parent / "self_check_report.json"
        except Exception:
            pass

    passed = False
    try:
        import numpy as np
        from PySide6.QtWidgets import QApplication

        from glidescroll.core.config import ConfigStore
        from glidescroll.scroll.backends import create_scroll_backend
        from glidescroll.ui.tray import create_tray_icon
        from glidescroll.vision.blink_detector import BlinkDetector
        from glidescroll.vision.models import resolve_model_path
        from glidescroll.vision.pinch_detector import HandPinchDetector

        # 1. Models check
        hand_p = resolve_model_path("hand_landmarker")
        face_p = resolve_model_path("face_landmarker")
        report["checks"]["hand_model_found"] = hand_p is not None and hand_p.exists()
        report["checks"]["face_model_found"] = face_p is not None and face_p.exists()

        # 2. Hand landmarker inference test
        if hand_p:
            hp = HandPinchDetector(model_path=hand_p)
            hp.load()
            f = np.full((240, 320, 3), 100, dtype=np.uint8)
            _ = hp.process_frame(f, 1000)
            hp.close()
            report["checks"]["hand_detector_lifecycle"] = True

        # 3. Face landmarker inference test
        if face_p:
            fd = BlinkDetector(model_path=face_p)
            fd.load()
            f = np.full((360, 480, 3), 100, dtype=np.uint8)
            _ = fd.process_frame(f, 1000)
            fd.close()
            report["checks"]["blink_detector_lifecycle"] = True

        # 4. Scroll backend
        backend = create_scroll_backend()
        report["checks"]["scroll_backend_created"] = backend.__class__.__name__

        # 5. Tray icon rendering
        _ = QApplication.instance() or QApplication(["glidescroll"])
        for m in ["paused", "pinch", "blink", "camera_busy"]:
            icon = create_tray_icon(m)
            assert not icon.isNull()
        report["checks"]["tray_icons_rendered"] = True

        # 6. ConfigStore
        store = ConfigStore()
        report["checks"]["config_loaded"] = store.config is not None

        passed = all(bool(v) for v in report["checks"].values())
        report["status"] = "PASS" if passed else "FAIL"

    except Exception as exc:
        report["status"] = "FAIL"
        report["error"] = f"{type(exc).__name__}: {exc}"
        report["traceback"] = traceback.format_exc()
        passed = False

    finally:
        out_json = json.dumps(report, indent=2)
        try:
            report_file.write_text(out_json, encoding="utf-8")
            txt_report_file.write_text(out_json, encoding="utf-8")
            if exe_dir_report:
                exe_dir_report.write_text(out_json, encoding="utf-8")
        except Exception:
            pass

        try:
            print(out_json)
        except Exception:
            pass

    return 0 if passed else 1


def main(argv: list[str] | None = None) -> int:
    """Primary application entry point."""
    attach_console()
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.self_check:
        return run_self_check()

    # In Stage 1 (Core Python Engine), CLI was the primary runnable surface
    if args.cli:
        from glidescroll.cli import run_cli

        return run_cli(args)

    # In Stage 2, launch PySide6 Desktop Application with System Tray Shell
    from PySide6.QtWidgets import QApplication, QDialog

    from glidescroll.core.config import ConfigStore
    from glidescroll.core.controller import GlideScrollController
    from glidescroll.core.logging_setup import setup_logging
    from glidescroll.core.models import AppMode
    from glidescroll.scroll.backends import ScrollBackend
    from glidescroll.ui.app import GlideScrollApp
    from glidescroll.ui.preflight_dialog import PreflightDialog

    setup_logging(debug=args.debug)

    config_store = ConfigStore()
    if args.camera_index is not None:
        config_store.config.general.camera_index = args.camera_index

    # Preflight OS permission & model verification check
    qapp = QApplication.instance() or QApplication(sys.argv)
    if isinstance(qapp, QApplication):
        qapp.setQuitOnLastWindowClosed(False)
    cam_idx = config_store.config.general.camera_index
    if PreflightDialog.needs_preflight(camera_index=cam_idx):
        preflight = PreflightDialog(camera_index=cam_idx)
        if preflight.exec() != QDialog.DialogCode.Accepted:
            return 0

    backend: ScrollBackend | None = None
    if args.dry_run:
        from glidescroll.cli import MockScrollBackend

        backend = MockScrollBackend()

    controller = GlideScrollController(config_store=config_store, backend=backend)
    if args.mode and args.mode in AppMode._value2member_map_:
        config_store.config.general.default_mode = args.mode

    # Direct Ready-to-Use Startup: GlideScrollApp starts tray, controller & hotkeys,
    # and opens the clean Quick-Start User Guide on first run without blocking camera wizard.
    app = GlideScrollApp(config_store=config_store, controller=controller)
    return app.run()


if __name__ == "__main__":
    sys.exit(main())
