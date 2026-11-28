# GlideScroll

<div align="center">

**Touchless, On-Device Webcam Scrolling for Windows & macOS**

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS-lightgrey.svg)](https://github.com/saikiabigratom-design/GlideScroll)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Zero Telemetry](https://img.shields.io/badge/telemetry-zero-success.svg)](README.md)

</div>

<p align="center">
  <img src="docs/demo.gif" alt="GlideScroll Demo — Hand Pinch, Smooth Blink Mode, and Instant Camera Pause" width="760" />
</p>

---

## Overview

**GlideScroll** is a lightweight, background desktop application that turns your standard laptop webcam into a hands-free, touchless vertical scrolling controller.

- **100% On-Device & Private:** All computer vision processing runs locally via MediaPipe Vision Tasks. Zero webcam frames, images, or telemetry ever leave your machine.
- **Instant Hardware LED Off:** Pausing releases the webcam handle immediately (< 500 ms), completely turning off the camera indicator light.
- **Two Expressive Modes:**
  - **Hand Pinch Mode:** Continuous virtual joystick scrolling. Pinch your thumb and index finger together to grab the page, then move up or down to scroll smoothly.
  - **Blink Mode:** Discrete reading scroll. Deliberate slow blinks glide down a few lines gently; quick double-blinks scroll up.
- **Intelligent Suppression & Low-Light Resilience:**
  - Automatic head-pose detection suppresses blinks when you glance down at your keyboard or notes.
  - Adaptive CLAHE enhancer automatically boosts frames in dim lighting conditions.
  - Natural blink lockout and blink cooldown filters eliminate accidental triggers.
- **Click-Through Floating Status Pill:** A minimal, non-intrusive floating indicator shows current engine mode, gesture velocity, and camera status without ever stealing window focus.
- **Camera-Busy Coexistence:** Automatically steps aside when video calls start (Zoom, Google Meet, Microsoft Teams) and resumes when your camera is freed.

---

## Windows Quickstart (Standalone Portable)

No Python installation required.

1. **Download:** Get `GlideScroll-v1.0-win64.zip` from [Releases](https://github.com/saikiabigratom-design/GlideScroll/releases).
2. **Extract:** Extract the ZIP archive anywhere on your machine (e.g. `C:\Users\<You>\AppData\Local\Programs\GlideScroll` or your Desktop).
   > [!IMPORTANT]
   > Keep the `_internal/` directory in the **exact same folder** as `GlideScroll.exe`. Do not move `GlideScroll.exe` out of its folder by itself.
3. **Launch:** Double-click `GlideScroll.exe`.
   - On first launch, the **Quick-Start User Guide** introduces controls and hotkeys.
   - GlideScroll minimizes into the Windows System Tray (notification area next to the clock).
   - Right-click the tray icon to open **Settings**, view the **Quick-Start Guide**, relaunch the **Setup & Calibration Wizard**, or **Quit**.

---

## Controls & Hotkeys

GlideScroll registers system-wide global hotkeys so you can toggle modes from any application:

| Action | Windows Hotkey | macOS Hotkey | Description |
| :--- | :---: | :---: | :--- |
| **Hand Pinch Mode** | `Ctrl + Shift + 1` | `Cmd + Shift + 1` | Pinch thumb & index to grab; move hand up/down to glide. |
| **Blink Mode** | `Ctrl + Shift + 2` | `Cmd + Shift + 2` | Slow blink (~250–800 ms) scrolls down; double-blink scrolls up. |
| **Pause / Resume** | `Ctrl + Shift + P` | `Cmd + Shift + P` | Instantly releases camera (LED turns off) or resumes previous mode. |

> Hotkeys can be customized at any time in **Tray Icon → Settings → Hotkeys**.

### Floating Status Pill Legend

The subtle, semi-transparent pill in your screen corner shows real-time engine feedback:

| Badge | Color | State | What It Means |
| :---: | :---: | :--- | :--- |
| 🔵 | Blue (`#3B82F6`) | **Pinch** | Hand tracking active; waiting for pinch. |
| 🟢 | Cyan (`#06B6D4`) | **Scrolling** | Pinch engaged; pulsating chevron indicates scroll direction and speed. |
| 🟣 | Purple (`#8B5CF6`) | **Blink** | Watching for deliberate reading blinks. |
| 🟢 | Green (`#10B981`) | **Scrolled!** | Deliberate blink recognized; smooth reading glide dispatched. |
| 🟠 | Amber (`#F59E0B`) | **Suppressed** | Downward glance / looking at keyboard detected; blinks ignored. |
| 🔴 | Red (`#EF4444`) | **Cam Busy** | Webcam in use by another application (e.g. Zoom, Meet). |
| ⚫ | Gray (`#6B7280`) | **Paused** | Engine paused; webcam released (hidden by default). |

---

## Development Setup (`uv`)

GlideScroll uses [uv](https://github.com/astral-sh/uv) for fast, deterministic Python virtual environment and dependency management.

### 1. Prerequisites
- **Python:** 3.10 or higher
- **uv:** [Install uv](https://docs.astral.sh/uv/getting-started/installation/)
  - Windows: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
  - macOS/Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`

### 2. Clone & Sync Dependencies
```bash
git clone https://github.com/saikiabigratom-design/GlideScroll.git
cd GlideScroll

# Create venv and install all dependencies (including dev and test)
uv sync
```

### 3. Run GlideScroll from Source
```bash
# Run the complete PySide6 Desktop GUI application:
uv run python -m glidescroll

# Run the lightweight, headless CLI test harness:
uv run python -m glidescroll --cli
```

### 4. Code Quality & Test Suite
```bash
# Lint with Ruff:
uv run ruff check .

# Static type check with Mypy:
uv run mypy src

# Run full test suite with headless offscreen Qt platform:
# Windows (PowerShell):
$env:QT_QPA_PLATFORM="offscreen"; uv run pytest -v

# macOS / Linux (Bash):
QT_QPA_PLATFORM="offscreen" uv run pytest -v

# Run performance benchmarks (validating CPU, RAM, and Latency budgets):
uv run python scripts/benchmark_perf.py
```

### 5. Build Windows Standalone Executable
```powershell
# Run automated packaging script (builds dist/GlideScroll/ and .zip):
powershell -ExecutionPolicy Bypass -File scripts/build_windows.ps1

# Run built executable self-check:
.\dist\GlideScroll\GlideScroll.exe --self-check
```

---

## macOS Build & Testing Handoff

GlideScroll includes full native macOS support via PySide6, `pynput` with Darwin native event taps, and `QuartzScrollBackend` (`CGEvent` / CoreGraphics mouse wheel injection).

### Prerequisites
- macOS 13.0 (Ventura) or newer.
- Apple Silicon (M1/M2/M3/M4) or Intel x64.
- Xcode Command Line Tools: `xcode-select --install`

### Build `GlideScroll.app`
```bash
# 1. Clone repository and install dependencies
git clone https://github.com/saikiabigratom-design/GlideScroll.git
cd GlideScroll
uv sync

# 2. Run macOS build automation script
chmod +x scripts/build_macos.sh
./scripts/build_macos.sh
```

The script compiles the standalone application into:
- `dist/GlideScroll.app`
- `dist/GlideScroll-v1.0-macos.zip` (with SHA-256 checksum)

### macOS Permissions Configuration
On macOS, GlideScroll requires two standard user privacy permissions:

1. **Camera Access (`NSCameraUsageDescription`):**
   - On first launch, macOS will present: *"GlideScroll would like to access the camera"*. Click **Allow**.
   - If prompted or skipped, configure under **System Settings → Privacy & Security → Camera → GlideScroll [ON]**.
2. **Accessibility Access (`AXIsProcessTrusted`):**
   - Required for global hotkey listening (`pynput`) and synthetic mouse wheel scrolling (`CGEventCreateScrollWheelEvent2`).
   - Open **System Settings → Privacy & Security → Accessibility** and toggle **GlideScroll [ON]**.

### Verification Checklist on macOS Hardware
- [ ] Application starts without a Dock icon (`LSUIElement=true` in `Info.plist`), appearing cleanly in the macOS Menu Bar.
- [ ] Global hotkeys (`Cmd+Shift+1`, `Cmd+Shift+2`, `Cmd+Shift+P`) trigger soundless mode transitions.
- [ ] Floating status pill anchors smoothly to the chosen screen corner across Retina and external displays.
- [ ] `QuartzScrollBackend` injects smooth, responsive scrolling into Safari, Chrome, and Terminal without hitching.
- [ ] Pausing (`Cmd+Shift+P`) immediately turns off the green hardware camera indicator on MacBook / Continuity cameras.

---

## Architecture & Configuration

GlideScroll is architected around isolated, single-responsibility components:

```text
src/glidescroll/
├── cli.py                     # Headless interactive terminal test harness
├── main.py                    # Application entry point & Qt bootstrapping
├── assets/                    # Icon assets (.ico, .png) and MediaPipe task models
├── core/
│   ├── calibration.py         # Robust median/IQR gesture calibration math
│   ├── config.py              # Thread-safe %APPDATA%/GlideScroll/config.json store
│   ├── controller.py          # Central orchestrator coordinating vision, scroll, & FSM
│   ├── diagnostics.py         # Health metrics, framerate tracking, & worker lifecycles
│   ├── logging_setup.py       # Rotating file logging setup
│   └── models.py              # Enums, dataclasses, & telemetry contracts
├── platform/
│   ├── hotkeys.py             # Cross-platform global hotkey manager via pynput
│   ├── lifecycle.py           # Sleep/wake, display geometry, & camera contention monitor
│   ├── permissions.py         # OS camera & accessibility permission helpers
│   └── timer.py               # High-resolution system timer utilities for 60 Hz pacing
├── scroll/
│   ├── backends.py            # Win32 (SendInput) & Quartz (CGEvent) scroll implementations
│   └── dispatcher.py          # 60 Hz smoothstep interpolated scroll pacer
├── ui/
│   ├── app.py                 # PySide6 application lifecycle coordinator
│   ├── bridge.py              # Qt Signal/Slot bridge connecting controller to GUI
│   ├── camera_preview.py      # Real-time mirrored webcam preview with gesture overlays
│   ├── preflight_dialog.py    # First-run hardware & permissions check
│   ├── settings_dialog.py     # Live tray settings dialog with config hot-reload
│   ├── setup_wizard.py        # Interactive live-preview setup & coaching wizard
│   ├── status_pill.py         # Click-through floating status pill widget
│   ├── tray.py                # System tray icon and context menu
│   └── user_guide_dialog.py   # Quick-start visual user guide
└── vision/
    ├── blink_detector.py      # Bilateral eye-closure meter & head-pose suppression
    ├── camera.py              # OpenCV VideoCapture wrapper with warm-up & reconnect
    ├── models.py              # ModelAssetManager (MediaPipe Task model fetcher & verifier)
    ├── pinch_detector.py      # Palm-normalized pinch detector with OneEuroFilter
    ├── preprocessing.py       # Adaptive CLAHE low-light boost & Laplacian sharpness
    ├── signals.py             # One-Euro filter, hysteresis gates, & head pose math
    └── worker.py              # Background camera & vision inference thread
```

### Configuration Location
All user preferences and calibration profiles are stored in:
- **Windows:** `%APPDATA%\GlideScroll\config.json`
- **macOS / Linux:** `~/.config/glidescroll/config.json`

---

## License

MIT License. See [LICENSE](LICENSE) for details.
