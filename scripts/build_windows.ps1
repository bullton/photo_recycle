param(
    [ValidateSet("cpu", "dml")]
    [string]$OrtBackend = "cpu",
    [switch]$SkipZip,
    [switch]$SkipSmokeTest
)

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$SpecPath = Join-Path $RepoRoot "packaging\windows\photo_recycle.spec"
$DistDir = Join-Path $RepoRoot "dist\PhotoRecycle"
$ExePath = Join-Path $DistDir "PhotoRecycle.exe"

Push-Location $RepoRoot
try {
    # 1. Verify prerequisites and read version
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        Write-Error "Required command 'uv' not found in PATH."
        exit 1
    }

    $InitPy = Join-Path $RepoRoot "src\photo_recycle\__init__.py"
    if (-not (Test-Path $InitPy)) {
        Write-Error "Missing version source file: $InitPy"
        exit 1
    }
    $InitText = Get-Content -Path $InitPy -Raw -Encoding UTF8
    $VersionMatch = [regex]::Match($InitText, '__version__\s*=\s*["'']([^"'']+)["'']')
    if (-not $VersionMatch.Success) {
        Write-Error "Could not parse __version__ from $InitPy"
        exit 1
    }
    $Version = $VersionMatch.Groups[1].Value

    $RequiredSources = @(
        "assets\icon.ico",
        "assets\icon.png",
        "src\photo_recycle\core\ai\aircraft_prompts_clip_vitb32.npz",
        "packaging\windows\photo_recycle.spec"
    )
    foreach ($RelPath in $RequiredSources) {
        $FullPath = Join-Path $RepoRoot $RelPath
        if (-not (Test-Path -Path $FullPath -PathType Leaf)) {
            Write-Error "Required build asset missing: $RelPath"
            exit 1
        }
    }

    Write-Host "Building PhotoRecycle v$Version (backend: $OrtBackend)..."

    # 2. Run PyInstaller build
    if ($OrtBackend -eq "cpu") {
        $VenvPy = Join-Path $RepoRoot ".venv\Scripts\python.exe"
        if (Test-Path -Path $VenvPy -PathType Leaf) {
            & uv run --no-sync --python 3.12 --with pyinstaller pyinstaller --noconfirm --clean $SpecPath
        }
        else {
            & uv run --frozen --python 3.12 --with pyinstaller pyinstaller --noconfirm --clean $SpecPath
        }
        if ($LASTEXITCODE -ne 0) {
            Write-Error "PyInstaller CPU build failed with exit code $LASTEXITCODE"
            exit 1
        }
    }
    else {
        $DmlVenv = Join-Path $RepoRoot "build\venv-dml"
        $DmlPython = Join-Path $DmlVenv "Scripts\python.exe"
        $DmlPyInstaller = Join-Path $DmlVenv "Scripts\pyinstaller.exe"

        Write-Host "Creating isolated DirectML build venv at build\venv-dml..."
        & uv venv --python 3.12 --clear $DmlVenv
        if ($LASTEXITCODE -ne 0) {
            Write-Error "Failed to create build\venv-dml (exit code $LASTEXITCODE)"
            exit 1
        }

        & uv pip install --python $DmlPython $RepoRoot
        if ($LASTEXITCODE -ne 0) {
            Write-Error "Failed to install project dependencies into build\venv-dml (exit code $LASTEXITCODE)"
            exit 1
        }

        & uv pip uninstall --python $DmlPython onnxruntime
        if ($LASTEXITCODE -ne 0) {
            Write-Error "Failed to uninstall CPU onnxruntime in build\venv-dml (exit code $LASTEXITCODE)"
            exit 1
        }

        & uv pip install --python $DmlPython "onnxruntime-directml>=1.19.0" "pyinstaller"
        if ($LASTEXITCODE -ne 0) {
            Write-Error "Failed to install onnxruntime-directml and pyinstaller into build\venv-dml (exit code $LASTEXITCODE)"
            exit 1
        }

        & $DmlPyInstaller --noconfirm --clean $SpecPath
        if ($LASTEXITCODE -ne 0) {
            Write-Error "PyInstaller DML build failed with exit code $LASTEXITCODE"
            exit 1
        }
    }

    # 3. Artifact integrity self-checks
    Write-Host "Running artifact integrity self-checks..."

    if (-not (Test-Path -Path $ExePath -PathType Leaf)) {
        Write-Error "Self-check failed: missing executable $ExePath"
        exit 1
    }

    $InternalDir = Join-Path $DistDir "_internal"
    $AssetRoots = @($InternalDir, $DistDir)

    $ExpectedResources = @(
        "assets\icon.ico",
        "assets\icon.png",
        "photo_recycle\core\ai\aircraft_prompts_clip_vitb32.npz"
    )
    foreach ($RelRes in $ExpectedResources) {
        $Found = $false
        foreach ($Root in $AssetRoots) {
            if (Test-Path -Path (Join-Path $Root $RelRes) -PathType Leaf) {
                $Found = $true
                break
            }
        }
        if (-not $Found) {
            Write-Error "Self-check failed: bundled resource missing from dist: $RelRes"
            exit 1
        }
    }

    $AllBinaries = Get-ChildItem -Path $DistDir -Recurse -File | Where-Object {
        $_.Extension -in @(".dll", ".pyd")
    }
    $BinaryChecks = @(
        @{ Label = "onnxruntime"; Pattern = "onnxruntime" },
        @{ Label = "rawpy/libraw"; Pattern = "raw" },
        @{ Label = "pillow_heif/heif"; Pattern = "heif" },
        @{ Label = "cv2"; Pattern = "cv2|opencv" }
    )
    foreach ($Check in $BinaryChecks) {
        $Hit = $AllBinaries | Where-Object {
            $_.Name -match $Check.Pattern -or $_.DirectoryName -match $Check.Pattern
        } | Select-Object -First 1
        if (-not $Hit) {
            Write-Error "Self-check failed: missing native binary for $($Check.Label)"
            exit 1
        }
        Write-Host "  [OK] $($Check.Label): $($Hit.FullName)"
    }

    $OnnxFiles = @(Get-ChildItem -Path $DistDir -Recurse -File -Filter "*.onnx")
    if ($OnnxFiles.Count -gt 0) {
        $List = ($OnnxFiles | ForEach-Object { $_.FullName }) -join "; "
        Write-Error "Self-check failed: unexpected .onnx file(s) found under dist\PhotoRecycle\: $List"
        exit 1
    }
    Write-Host "  [OK] Zero .onnx files bundled."

    $PortableDataDir = Join-Path $DistDir "data"
    New-Item -ItemType Directory -Force -Path $PortableDataDir | Out-Null
    Write-Host "  [OK] Portable data directory ready: $PortableDataDir"

    # 4. Smoke test (--version on GUI subsystem executable)
    if (-not $SkipSmokeTest) {
        Write-Host "Running smoke test: PhotoRecycle.exe --version ..."
        $TmpOut = [System.IO.Path]::GetTempFileName()
        $TmpErr = [System.IO.Path]::GetTempFileName()
        try {
            $Proc = Start-Process -FilePath $ExePath `
                -ArgumentList "--version" `
                -RedirectStandardOutput $TmpOut `
                -RedirectStandardError $TmpErr `
                -NoNewWindow -Wait -PassThru
            $StdOut = Get-Content -Path $TmpOut -Raw -ErrorAction SilentlyContinue
            $StdErr = Get-Content -Path $TmpErr -Raw -ErrorAction SilentlyContinue
            if ($Proc.ExitCode -ne 0) {
                Write-Error "Smoke test failed with exit code $($Proc.ExitCode). StdErr: $StdErr"
                exit 1
            }
            $ExpectedVersionText = "PhotoRecycle $Version"
            if (-not $StdOut -or ($StdOut -notmatch [regex]::Escape($ExpectedVersionText))) {
                Write-Error "Smoke test output mismatch. Expected '$ExpectedVersionText', got '$StdOut'. StdErr: $StdErr"
                exit 1
            }
            Write-Host "  [OK] Smoke test passed: $($StdOut.Trim())"
        }
        finally {
            Remove-Item -Path $TmpOut -Force -ErrorAction SilentlyContinue
            Remove-Item -Path $TmpErr -Force -ErrorAction SilentlyContinue
        }
    }
    else {
        Write-Host "Skipping smoke test (-SkipSmokeTest)."
    }

    # 5. Create portable ZIP archive
    if (-not $SkipZip) {
        $ZipName = if ($OrtBackend -eq "dml") {
            "PhotoRecycle-v$Version-win64-dml-portable.zip"
        }
        else {
            "PhotoRecycle-v$Version-win64-portable.zip"
        }
        $ZipPath = Join-Path $RepoRoot ("dist\" + $ZipName)
        if (Test-Path -Path $ZipPath) {
            Remove-Item -Path $ZipPath -Force
        }
        Write-Host "Creating portable ZIP: $ZipPath ..."
        Compress-Archive -Path $DistDir -DestinationPath $ZipPath -Force
        if (-not (Test-Path -Path $ZipPath -PathType Leaf)) {
            Write-Error "Failed to create portable ZIP: $ZipPath"
            exit 1
        }
        $ZipSizeMB = [math]::Round((Get-Item -Path $ZipPath).Length / 1MB, 2)
        Write-Host "  [OK] ZIP created: $ZipPath ($ZipSizeMB MB)"
    }
    else {
        Write-Host "Skipping ZIP packaging (-SkipZip)."
    }

    $ExeSizeMB = [math]::Round((Get-Item -Path $ExePath).Length / 1MB, 2)
    Write-Host "Build complete: $ExePath ($ExeSizeMB MB)"
}
finally {
    Pop-Location
}
