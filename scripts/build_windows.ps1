$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"

Write-Host "=== 1. Building MusicTrail AI Backend (PyInstaller) ==="
Push-Location (Join-Path $RepoRoot "backend")
try {
    & $VenvPython -m PyInstaller --noconfirm --clean musictrail_backend.spec
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed." }
} finally {
    Pop-Location
}

Write-Host "=== 2. Building Frontend & Electron NSIS Installer ==="
Push-Location (Join-Path $RepoRoot "frontend")
try {
    npm run build:installer
    if ($LASTEXITCODE -ne 0) { throw "electron-builder packaging failed." }
} finally {
    Pop-Location
}

Write-Host "=== Packaging complete. Installer output in frontend/release ==="
