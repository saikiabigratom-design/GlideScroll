#!/usr/bin/env bash
# Build automation script for GlideScroll on macOS (Apple Silicon & Intel)
# Usage: ./scripts/build_macos.sh

set -euo pipefail

echo "======================================================="
echo "       GlideScroll v1.0 macOS Packaging Build          "
echo "======================================================="

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_ROOT"

# 1. Clean previous build directories
echo "[1/5] Cleaning previous builds..."
rm -rf build/ dist/GlideScroll.app dist/GlideScroll-v1.0-macos.zip dist/GlideScroll-v1.0-macos.zip.sha256
mkdir -p dist

# 2. Run PyInstaller
echo "[2/5] Compiling macOS bundle via PyInstaller..."
uv run --all-extras pyinstaller --noconfirm --clean packaging/glidescroll_macos.spec

# 3. Ad-hoc code sign the .app bundle so Apple Silicon runs cleanly and remembers permissions
echo "[3/5] Applying ad-hoc code signature..."
codesign --force --deep --sign - "dist/GlideScroll.app"
codesign --verify --deep --strict "dist/GlideScroll.app"

# 4. Create zip archive
echo "[4/5] Creating distribution archive..."
cd dist
zip -r -y "GlideScroll-v1.0-macos.zip" "GlideScroll.app"
cd ..

# 5. Generate SHA-256 checksum
echo "[5/5] Computing SHA-256..."
(cd dist && shasum -a 256 "GlideScroll-v1.0-macos.zip" > "GlideScroll-v1.0-macos.zip.sha256")

echo "macOS build completed: dist/GlideScroll.app and dist/GlideScroll-v1.0-macos.zip"
