$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Push-Location $Root
try {
    if (-not (Test-Path ".venv")) {
        Write-Host "Installing Python dependencies with uv..." -ForegroundColor Cyan
        uv sync
    }
    if (-not (Test-Path "web\dist\index.html")) {
        Write-Host "Building frontend..." -ForegroundColor Cyan
        Push-Location "web"
        try {
            if (-not (Test-Path "node_modules")) {
                npm install
            }
            npm run build
        } finally {
            Pop-Location
        }
    }
    uv run python run.py @args
} finally {
    Pop-Location
}
