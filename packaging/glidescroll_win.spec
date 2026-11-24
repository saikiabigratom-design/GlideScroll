# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller specification file for GlideScroll on Windows x64.

Enforces:
- REG-02: Explicit collection of matplotlib and MediaPipe Tasks data/hidden imports
- REG-05: Bundling assets into assets/ for get_bundle_dir() / sys._MEIPASS resolution
- REG-06: High-DPI app icon (app_icon.ico)
- Lean standalone onedir distribution excluding unused Qt modules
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
    "pynput.keyboard._win32",
    "pynput.mouse._win32",
    "pyautogui",
    "cv2",
    "numpy",
    "psutil",
]
hiddenimports += collect_submodules("mediapipe.tasks.python.vision")

# 3. Excluded unused bloated modules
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
    "PySide6.QtBluetooth",
    "PySide6.QtPositioning",
    "PySide6.QtSensors",
    "PySide6.QtNfc",
    "PySide6.QtScxml",
    "PySide6.QtXml",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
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
    icon=str(src_dir / "glidescroll" / "assets" / "app_icon.ico"),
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
