#!/usr/bin/env bash
set -euo pipefail

# Build PhotoRecycle macOS .app bundle and compressed .dmg installer.
# Usage:
#   bash scripts/build_macos.sh [--skip-dmg] [--skip-smoke-test] [--sign-identity <id>]

SKIP_DMG=0
SKIP_SMOKE_TEST=0
SIGN_IDENTITY="-"
ARCH="$(uname -m)"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --skip-dmg)
      SKIP_DMG=1
      shift
      ;;
    --skip-smoke-test)
      SKIP_SMOKE_TEST=1
      shift
      ;;
    --sign-identity)
      if [[ $# -lt 2 ]]; then
        echo "Error: --sign-identity requires a value." >&2
        exit 1
      fi
      SIGN_IDENTITY="$2"
      shift 2
      ;;
    --arch)
      if [[ $# -lt 2 ]]; then
        echo "Error: --arch requires a value." >&2
        exit 1
      fi
      ARCH="$2"
      shift 2
      ;;
    -h|--help)
      echo "Usage: $0 [--skip-dmg] [--skip-smoke-test] [--sign-identity <identity>] [--arch <arm64|x86_64>]"
      exit 0
      ;;
    *)
      echo "Error: Unknown option: $1" >&2
      exit 1
      ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
SPEC_PATH="$REPO_ROOT/packaging/macos/photo_recycle.spec"
APP_BUNDLE="$REPO_ROOT/dist/PhotoRecycle.app"
APP_BIN="$APP_BUNDLE/Contents/MacOS/PhotoRecycle"
INIT_PY="$REPO_ROOT/src/photo_recycle/__init__.py"

cd "$REPO_ROOT"

# 1. Verify prerequisites and parse version
for cmd in uv hdiutil codesign ditto; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "Error: Required command '$cmd' not found in PATH." >&2
    exit 1
  fi
done

if [[ ! -f "$INIT_PY" ]]; then
  echo "Error: Missing version source file: $INIT_PY" >&2
  exit 1
fi

VERSION="$(sed -nE 's/^__version__[[:space:]]*=[[:space:]]*["'\'']([^"'\'']+)["'\''].*/\1/p' "$INIT_PY" | head -n 1)"
if [[ -z "$VERSION" ]]; then
  echo "Error: Could not parse __version__ from $INIT_PY" >&2
  exit 1
fi

# Auto-generate assets/icon.icns from assets/icon.png if missing
if [[ ! -f "$REPO_ROOT/assets/icon.icns" && -f "$REPO_ROOT/assets/icon.png" ]]; then
  echo "Generating assets/icon.icns from assets/icon.png..."
  uv run --no-sync --python 3.12 python -c "from PIL import Image; img = Image.open('assets/icon.png').convert('RGBA'); img.save('assets/icon.icns', format='ICNS', sizes=[(16,16),(32,32),(64,64),(128,128),(256,256),(512,512),(1024,1024)])"
fi

REQUIRED_SOURCES=(
  "assets/icon.icns"
  "assets/icon.png"
  "src/photo_recycle/core/ai/aircraft_prompts_clip_vitb32.npz"
  "packaging/macos/photo_recycle.spec"
)
for rel_path in "${REQUIRED_SOURCES[@]}"; do
  if [[ ! -f "$REPO_ROOT/$rel_path" ]]; then
    echo "Error: Required build asset missing: $rel_path" >&2
    exit 1
  fi
done

echo "Building PhotoRecycle v${VERSION} for macOS (${ARCH})..."

# 2. Run PyInstaller build
if [[ -x "$REPO_ROOT/.venv/bin/python" ]]; then
  uv run --no-sync --python 3.12 --with pyinstaller pyinstaller --noconfirm --clean "$SPEC_PATH"
else
  uv run --frozen --python 3.12 --with pyinstaller pyinstaller --noconfirm --clean "$SPEC_PATH"
fi

# 3. Artifact integrity self-checks
echo "Running artifact integrity self-checks..."

if [[ ! -d "$APP_BUNDLE" || ! -x "$APP_BIN" ]]; then
  echo "Error: Self-check failed: missing app bundle executable $APP_BIN" >&2
  exit 1
fi

if [[ ! -f "$APP_BUNDLE/Contents/Info.plist" ]]; then
  echo "Error: Self-check failed: missing Info.plist" >&2
  exit 1
fi

EXPECTED_RESOURCES=(
  "Contents/Frameworks/assets/icon.png"
  "Contents/Frameworks/photo_recycle/core/ai/aircraft_prompts_clip_vitb32.npz"
  "Contents/Resources/icon.icns"
)
for rel_res in "${EXPECTED_RESOURCES[@]}"; do
  if [[ ! -e "$APP_BUNDLE/$rel_res" ]]; then
    echo "Error: Self-check failed: bundled resource missing from .app: $rel_res" >&2
    exit 1
  fi
  echo "  [OK] Resource: $rel_res"
done

check_native_binary() {
  local label="$1"
  local pattern="$2"
  local hit
  hit="$(find "$APP_BUNDLE/Contents" \( -name "*.so" -o -name "*.dylib" \) 2>/dev/null | grep -E "$pattern" | head -n 1 || true)"
  if [[ -z "$hit" ]]; then
    echo "Error: Self-check failed: missing native binary for $label" >&2
    exit 1
  fi
  echo "  [OK] $label: ${hit#$REPO_ROOT/}"
}

check_native_binary "onnxruntime" "onnxruntime"
check_native_binary "rawpy/libraw" "raw"
check_native_binary "pillow_heif/heif" "heif"
check_native_binary "cv2" "cv2|opencv"
check_native_binary "PyObjC/Vision" "_objc|_Vision"

ONNX_FILES="$(find "$APP_BUNDLE" -type f -name "*.onnx" 2>/dev/null || true)"
if [[ -n "$ONNX_FILES" ]]; then
  echo "Error: Self-check failed: unexpected .onnx file(s) found inside $APP_BUNDLE:" >&2
  echo "$ONNX_FILES" >&2
  exit 1
fi
echo "  [OK] Zero .onnx files bundled."

# 4. Codesign .app bundle
echo "Signing PhotoRecycle.app (identity: $SIGN_IDENTITY)..."
codesign --force --deep --sign "$SIGN_IDENTITY" "$APP_BUNDLE"
codesign --verify --deep --strict "$APP_BUNDLE"
echo "  [OK] Code signature verified."

# 5. Smoke test (--version)
if [[ "$SKIP_SMOKE_TEST" -eq 0 ]]; then
  echo "Running smoke test: PhotoRecycle --version ..."
  VERSION_OUT="$("$APP_BIN" --version)"
  EXPECTED_VERSION_TEXT="PhotoRecycle ${VERSION}"
  if [[ "$VERSION_OUT" != *"$EXPECTED_VERSION_TEXT"* ]]; then
    echo "Error: Smoke test output mismatch. Expected '$EXPECTED_VERSION_TEXT', got '$VERSION_OUT'" >&2
    exit 1
  fi
  echo "  [OK] Smoke test passed: $VERSION_OUT"
else
  echo "Skipping smoke test (--skip-smoke-test)."
fi

# 6. Create compressed DMG with Applications drag-install symlink
if [[ "$SKIP_DMG" -eq 0 ]]; then
  DMG_NAME="PhotoRecycle-v${VERSION}-macos-${ARCH}.dmg"
  DMG_PATH="$REPO_ROOT/dist/$DMG_NAME"
  DMG_STAGE="$REPO_ROOT/build/dmg_stage"

  rm -rf "$DMG_STAGE" "$DMG_PATH"
  mkdir -p "$DMG_STAGE"

  # Use ditto to preserve symlinks, permissions, and code signature integrity
  ditto "$APP_BUNDLE" "$DMG_STAGE/PhotoRecycle.app"
  ln -s /Applications "$DMG_STAGE/Applications"

  echo "Creating compressed DMG: $DMG_PATH ..."
  hdiutil create \
    -volname "PhotoRecycle v${VERSION}" \
    -srcfolder "$DMG_STAGE" \
    -ov \
    -format UDZO \
    -imagekey zlib-level=9 \
    "$DMG_PATH"

  rm -rf "$DMG_STAGE"

  if [[ ! -f "$DMG_PATH" ]]; then
    echo "Error: Failed to create DMG: $DMG_PATH" >&2
    exit 1
  fi

  DMG_SIZE="$(du -sh "$DMG_PATH" | awk '{print $1}')"
  DMG_SHA256="$(shasum -a 256 "$DMG_PATH" | awk '{print $1}')"
  echo "  [OK] DMG created: $DMG_PATH ($DMG_SIZE)"
  echo "  [OK] SHA-256: $DMG_SHA256"
else
  echo "Skipping DMG packaging (--skip-dmg)."
fi

APP_SIZE="$(du -sh "$APP_BUNDLE" | awk '{print $1}')"
echo "Build complete: $APP_BUNDLE ($APP_SIZE)"
