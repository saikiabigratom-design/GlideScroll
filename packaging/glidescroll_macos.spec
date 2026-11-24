# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller specification file for GlideScroll on macOS (Apple Silicon & Intel).

Builds a menu bar companion app bundle (.app) with:
- LSUIElement=True (Runs without Dock icon)
- NSCameraUsageDescription for privacy disclosure
- Native Quartz and MediaPipe runtime bundles
"""

import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

block_cipher = None

project_root = Path(SPECPATH).parent.resolve()
src_dir = project_root / "src"

# 1. Collect Datas
datas = [
    (str(src_dir / "glidescroll" / "assets"), "assets"),
]
datas += collect_data_files("mediapipe")
datas += collect_data_files("matplotlib")

# 2. Collect Hidden Imports
hiddenimports = [
    "glidescroll",
    "glidescroll.main",
    "glidescroll.cli",
    "glidescroll.core",
    "glidescroll.platform",
    "glidescroll.scroll",
    "glidescroll.ui",
    "glidescroll.vision",
    "mediapipe",
    "mediapipe.tasks.python.vision",
    "matplotlib",
    "matplotlib.backends.backend_qtagg",
    "pynput",
    "pynput.keyboard._darwin",
    "pynput.mouse._darwin",
    "pyautogui",
    "cv2",
    "numpy",
    "psutil",
    "Quartz",
    "AppKit",
    "objc",
]
hiddenimports += collect_submodules("mediapipe.tasks.python.vision")

# 3. Excludes
excludes = [
    "PySide6.QtWebEngine",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQml",
    "PySide6.QtSql",
    "PySide6.QtTest",
    "tkinter",
]

a = Analysis(
    [str(src_dir / "glidescroll" / "main.py")],
    pathex=[str(src_dir)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="GlideScroll",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="GlideScroll",
)

app = BUNDLE(
    coll,
    name="GlideScroll.app",
    icon=str(src_dir / "glidescroll" / "assets" / "app_icon.png"),
    bundle_identifier="com.glidescroll.app",
    info_plist={
        "LSUIElement": True,
        "CFBundleName": "GlideScroll",
        "CFBundleDisplayName": "GlideScroll",
        "CFBundleIdentifier": "com.glidescroll.app",
        "CFBundleVersion": "1.0.0",
        "CFBundleShortVersionString": "1.0.0",
        "NSHighResolutionCapable": True,
        "NSCameraUsageDescription": "GlideScroll uses your webcam locally for touchless hand and blink scroll gestures. Video frames are never stored or transmitted.",
    },
)
