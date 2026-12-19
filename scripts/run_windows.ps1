$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Push-Location $RepoRoot
try {
    uv run --python 3.12 photo-recycle @args
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
