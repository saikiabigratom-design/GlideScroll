# Build automation script for GlideScroll on Windows x64
# Usage: powershell -ExecutionPolicy Bypass -File scripts/build_windows.ps1

$ErrorActionPreference = "Stop"

Write-Host "=======================================================" -ForegroundColor Cyan
Write-Host "       GlideScroll v1.0 Windows Packaging Build        " -ForegroundColor Cyan
Write-Host "=======================================================" -ForegroundColor Cyan

$ProjectRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $ProjectRoot

# 1. Generate icon assets
Write-Host "`n[1/5] Ensuring application icon assets..." -ForegroundColor Yellow
uv run python scripts/generate_assets.py

# 2. Clean previous build artifacts
Write-Host "`n[2/5] Cleaning previous build and dist directories..." -ForegroundColor Yellow
Get-Process -Name "*GlideScroll*" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 500
if (Test-Path "build") { Remove-Item -Recurse -Force "build" }
if (Test-Path "dist\GlideScroll") { Remove-Item -Recurse -Force "dist\GlideScroll" }
if (Test-Path "dist\GlideScroll-v1.0-win64.zip") { Remove-Item -Force "dist\GlideScroll-v1.0-win64.zip" }
New-Item -ItemType Directory -Force -Path "dist" | Out-Null

# 3. Run PyInstaller build
Write-Host "`n[3/5] Compiling standalone Windows distribution via PyInstaller..." -ForegroundColor Yellow
uv run pyinstaller --noconfirm --clean packaging/glidescroll_win.spec

$ExePath = "dist\GlideScroll\GlideScroll.exe"
if (-not (Test-Path $ExePath)) {
    Write-Error "Build failed: $ExePath was not generated."
    exit 1
}
$ExeSize = (Get-Item $ExePath).Length / 1MB
Write-Host "Generated $ExePath ($([math]::Round($ExeSize, 2)) MB)" -ForegroundColor Green

# 4. Create Portable ZIP distribution
Write-Host "`n[4/5] Packaging into portable ZIP archive..." -ForegroundColor Yellow
$ZipPath = "dist\GlideScroll-v1.0-win64.zip"
Compress-Archive -Path "dist\GlideScroll\*" -DestinationPath $ZipPath -Force
$ZipSize = (Get-Item $ZipPath).Length / 1MB
Write-Host "Generated $ZipPath ($([math]::Round($ZipSize, 2)) MB)" -ForegroundColor Green

# 5. Generate SHA-256 checksum
Write-Host "`n[5/5] Generating SHA-256 checksum..." -ForegroundColor Yellow
$Hash = (Get-FileHash -Path $ZipPath -Algorithm SHA256).Hash
$HashFile = "$ZipPath.sha256"
"$Hash  $([System.IO.Path]::GetFileName($ZipPath))" | Set-Content -Path $HashFile
Write-Host "SHA-256: $Hash" -ForegroundColor Green
Write-Host "Checksum saved to: $HashFile" -ForegroundColor Green

Write-Host "`n=======================================================" -ForegroundColor Cyan
Write-Host " Windows standalone package build completed successfully!" -ForegroundColor Green
Write-Host " Executable: dist\GlideScroll\GlideScroll.exe" -ForegroundColor Green
Write-Host " Portable Archive: $ZipPath" -ForegroundColor Green
Write-Host "=======================================================" -ForegroundColor Cyan
