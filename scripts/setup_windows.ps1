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

    if ($Gpu -eq "dml") {
        Write-Host "Syncing environment with uv (Python 3.12, DirectML GPU backend)..."
        Write-Host "Note: onnxruntime, onnxruntime-directml, and onnxruntime-gpu are mutually exclusive; installing win-dml."
        uv sync --python 3.12 --extra win-dml
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    elseif ($Gpu -eq "cuda") {
        Write-Host "Syncing environment with uv (Python 3.12, CUDA GPU backend)..."
        Write-Host "Note: onnxruntime, onnxruntime-directml, and onnxruntime-gpu are mutually exclusive; installing win-cuda."
        uv sync --python 3.12 --extra win-cuda
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    else {
        Write-Host "Syncing environment with uv (Python 3.12, CPU backend)..."
        uv sync --python 3.12
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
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
