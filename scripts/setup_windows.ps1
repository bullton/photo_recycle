param(
    [switch]$WithYolo,
    [switch]$SkipTests,
    [ValidateSet("cpu", "dml", "cuda")]
    [string]$Gpu = "cpu"
)

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Push-Location $RepoRoot
try {
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        Write-Host "Error: 'uv' command not found in PATH."
        Write-Host "Install uv on Windows with:"
        Write-Host "  powershell -ExecutionPolicy ByPass -c `"irm https://astral.sh/uv/install.ps1 | iex`""
        Write-Host "Or via winget:"
        Write-Host "  winget install --id=astral-sh.uv -e"
        Write-Host "Then restart your terminal and re-run this script."
        exit 1
    }

    Write-Host "Syncing environment with uv (Python 3.12)..."
    uv sync --python 3.12
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    if ($Gpu -ne "cpu") {
        Write-Host "Note: GPU optional dependencies ('$Gpu') will be enabled in M3 (W3-1). Base CPU sync was performed."
    }

    if ($WithYolo) {
        Write-Host "Initializing YOLO detector model..."
        uv run --python 3.12 python -m photo_recycle.core.yolo_detector
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }

    if (-not $SkipTests) {
        Write-Host "Running test suite (pytest -q)..."
        uv run --python 3.12 pytest -q
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }

    Write-Host "Setup complete."
}
finally {
    Pop-Location
}
