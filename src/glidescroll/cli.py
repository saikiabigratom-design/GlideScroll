"""Interactive standalone CLI test harness for GlideScroll."""

from __future__ import annotations

import argparse
import shutil
import sys
import time
from typing import Any

from glidescroll.core.config import ConfigStore
from glidescroll.core.controller import GlideScrollController
from glidescroll.core.logging_setup import setup_logging
from glidescroll.core.models import (
    AppMode,
    FrameQualityMetrics,
    PillVisualState,
)
from glidescroll.scroll.backends import ScrollBackend


class MockScrollBackend(ScrollBackend):
    """Dry-run backend capturing scroll events without touching OS input."""

    def __init__(self) -> None:
        self.dispatched_total: float = 0.0

    def scroll_pixels(self, delta_y: float) -> None:
        self.dispatched_total += delta_y

    def reset(self) -> None:
        pass


def get_key_nonblocking() -> str | None:
    """Read a single keypress without blocking the terminal."""
    if sys.platform == "win32":
        import msvcrt

        if msvcrt.kbhit():
            try:
                ch = msvcrt.getch()
                return ch.decode("utf-8", errors="ignore").lower()
            except Exception:
                return None
        return None
    else:
        import select

        dr, _, _ = select.select([sys.stdin], [], [], 0.0)
        if dr:
            return sys.stdin.read(1).lower()
        return None


def run_cli(args: argparse.Namespace) -> int:
    """Run interactive CLI loop."""
    setup_logging(debug=args.debug, log_to_console=args.debug)

    config_store = ConfigStore()
    if args.camera_index is not None:
        cfg = config_store.config
        cfg.general.camera_index = args.camera_index
        config_store.save(cfg)

    backend: ScrollBackend | None = MockScrollBackend() if args.dry_run else None
    controller = GlideScrollController(config_store=config_store, backend=backend)

    # Initial mode
    initial_mode = AppMode.PAUSED
    if args.mode == "pinch":
        initial_mode = AppMode.PINCH
    elif args.mode == "blink":
        initial_mode = AppMode.BLINK

    controller.start()
    controller.set_mode(initial_mode)

    last_metrics = FrameQualityMetrics()
    last_pill_state = PillVisualState.PAUSED
    last_pill_data: dict[str, Any] = {}

    def on_metrics(m: FrameQualityMetrics) -> None:
        nonlocal last_metrics
        last_metrics = m

    def on_pill(state: PillVisualState, data: dict[str, Any]) -> None:
        nonlocal last_pill_state, last_pill_data
        last_pill_state = state
        last_pill_data = data

    controller.register_metrics_listener(on_metrics)
    controller.register_pill_listener(on_pill)

    print("\n" + "=" * 70)
    print("  GLIDESCROLL INTERACTIVE CLI HARNESS (Pure-Python Engine)")
    print("=" * 70)
    print("  Controls:")
    print("    [1] Switch to Hand Pinch Mode (Virtual Joystick)")
    print("    [2] Switch to Blink Mode (Hands-Free Reading Steps)")
    print("    [p] Toggle Pause / Resume (Hardware Camera Release)")
    print("    [q] Quit CLI")
    print("-" * 70)
    if args.dry_run:
        print("  * DRY RUN ACTIVE: Injected scroll events are simulated.")
    print("=" * 70 + "\n")

    try:
        while True:
            # Check keyboard
            key = get_key_nonblocking()
            if key == "q":
                print("\nQuitting GlideScroll CLI...")
                break
            elif key == "1":
                controller.set_mode(AppMode.PINCH)
            elif key == "2":
                controller.set_mode(AppMode.BLINK)
            elif key == "p":
                controller.toggle_pause()

            # Render status line
            mode_str = controller.mode.value.upper()
            fps_val = controller.fps
            luma_str = f"Luma: {last_metrics.mean_luma:.1f}"
            enh_str = f"[{last_metrics.quality_hint}]"

            if controller.mode == AppMode.PINCH:
                grab = "GRABBED" if last_pill_data.get("is_grabbed") else "OPEN"
                vel = last_pill_data.get("velocity", 0.0)
                detail = f"Pinch: {grab} | Ratio: {last_pill_data.get('pinch_ratio', 1.0):.2f} | Speed: {vel:+.0f} px/s"
            elif controller.mode == AppMode.BLINK:
                lbl = last_pill_data.get("label", "Eyes Open")
                detail = f"Blink: {lbl} | Bilateral: {last_pill_data.get('bilateral_score', 0.0):.2f}"
            elif controller.mode == AppMode.CAMERA_BUSY:
                detail = "CAMERA BUSY / UNAVAILABLE"
            else:
                detail = "PAUSED (Webcam LED Off)"

            raw_status = f"[MODE: {mode_str:11s}] [{fps_val:4.1f} FPS] [{luma_str}] {enh_str:18s} | {detail}"
            # Truncate cleanly to terminal width - 1 to prevent newline wrapping
            term_cols = shutil.get_terminal_size((80, 24)).columns
            max_cols = max(30, term_cols - 1)
            formatted_status = raw_status[:max_cols].ljust(max_cols)

            sys.stdout.write(f"\r{formatted_status}")
            sys.stdout.flush()

            time.sleep(0.05)

    except KeyboardInterrupt:
        print("\nInterrupted by user.")
    finally:
        controller.shutdown()
        print("\nGlideScroll engine shutdown cleanly.")

    return 0
