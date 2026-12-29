#!/bin/bash
# Xcode build phase: stage the Python parser core and site packages into the
# app bundle.
#
#   $APP/app/           board_export.py + the src/ parser core, repo-relative
#                       paths intact (the core uses relative imports and must
#                       not be flattened) — mirrors the Android Gradle task
#                       :app:stagePythonSources and shares its authoritative
#                       module list (android/app/build.gradle.kts).
#   $APP/app_packages/  numpy for the platform being built (device/simulator).
#
# Fails the build if a listed module is missing, exactly like the Gradle task:
# when a module moves or a new import is added to the core, update this list
# together with the code change. NEVER glob the repo root — it contains
# gitignored sample boards and Windows DLLs.
set -euo pipefail

REPO_ROOT="$(cd "$PROJECT_DIR/.." && pwd)"
APP_DIR="$CODESIGNING_FOLDER_PATH/app"
PKG_DIR="$CODESIGNING_FOLDER_PATH/app_packages"
STAMP="$DERIVED_FILE_DIR/boardview-python.stamp"

PYTHON_MODULES=(
    "board_export.py"
    "src/__init__.py"
    "src/ratsnest.py"
    "src/runtime_paths.py"
    "src/units.py"
    "src/key_store.py"
    "src/tvw_compal.py"
    "src/tvw_topology.py"
    "src/parsers/__init__.py"
    "src/parsers/boardview.py"
    "src/parsers/gencad_parser.py"
    "src/parsers/brd_parser.py"
    "src/parsers/allegro_parser.py"
    "src/parsers/asc_parser.py"
    "src/parsers/tvw_parser.py"
    "src/parsers/tvw_master_fp.py"
    "src/parsers/tvw_trace_scanners.py"
    "src/parsers/fz_parser.py"
    "src/parsers/xzzpcb_parser.py"
    "src/parsers/tvw_native.py"
    "src/parsers/xzz_native.py"
)

missing=()
for m in "${PYTHON_MODULES[@]}"; do
    [ -f "$REPO_ROOT/$m" ] || missing+=("$m")
done
if [ ${#missing[@]} -gt 0 ]; then
    echo "error: stage_python.sh: missing module(s) in $REPO_ROOT: ${missing[*]}" \
         "— the parser core lives under src/parsers/. Supply the missing" \
         "file(s); do NOT flatten the list." >&2
    exit 1
fi

# numpy: pick the wheel matching the platform being built. fetch_deps.sh
# populates these; EFFECTIVE_PLATFORM_NAME is "-iphoneos"/"-iphonesimulator".
WHEEL_DIR="$PROJECT_DIR/vendor/app_packages.${EFFECTIVE_PLATFORM_NAME#-}"
if [ "$EFFECTIVE_PLATFORM_NAME" = "-iphonesimulator" ] && [ "$ARCHS" = x86_64 ]; then
    WHEEL_DIR="$WHEEL_DIR-x86_64"
fi
if [ ! -d "$WHEEL_DIR/numpy" ]; then
    echo "error: stage_python.sh: $WHEEL_DIR is missing — run ios/fetch_deps.sh first." >&2
    exit 1
fi

# Change detection: the embed step below re-converts and re-signs every
# Python binary module (~157 sequential codesigns, minutes per build) if it
# runs, so skip the whole stage+embed when nothing it consumes has changed.
fingerprint() {
    {
        for m in "${PYTHON_MODULES[@]}"; do stat -f "%N %z %m" "$REPO_ROOT/$m"; done
        find "$WHEEL_DIR" -type f -exec stat -f "%N %z %m" {} + | sort
        stat -f "%z %m" "$PROJECT_DIR/vendor/Python.xcframework/VERSIONS" 2>/dev/null || true
        echo "$EFFECTIVE_PLATFORM_NAME ${ARCHS:-} ${EXPANDED_CODE_SIGN_IDENTITY:--}"
        # Changes to this script change the staged payload too.
        /sbin/md5 -q "$0"
    } | /sbin/md5 -q
}
FP="$(fingerprint)"
if [ -f "$STAMP" ] && [ "$(cat "$STAMP")" = "$FP" ] \
   && [ -d "$APP_DIR" ] && [ -d "$CODESIGNING_FOLDER_PATH/python/lib" ]; then
    echo "Python payload unchanged — skipping stage + embed"
    exit 0
fi
rm -f "$STAMP"

rm -rf "$APP_DIR"
for m in "${PYTHON_MODULES[@]}"; do
    mkdir -p "$APP_DIR/$(dirname "$m")"
    cp "$REPO_ROOT/$m" "$APP_DIR/$m"
done
echo "Staged ${#PYTHON_MODULES[@]} Python modules into app/"

rm -rf "$PKG_DIR"
mkdir -p "$PKG_DIR"
# The numpy wheel ships static libraries (numpy/core/lib/libnpymath.a,
# numpy/random/lib/libnpyrandom.a) used only to compile C extensions against
# numpy. App Store Connect rejects standalone libraries outside a framework
# (ITMS-90171), and nothing loads them at runtime, so leave them out.
rsync -a --exclude='*.a' "$WHEEL_DIR/" "$PKG_DIR/"
echo "Staged app_packages from $(basename "$WHEEL_DIR")"

# Embed: stdlib into python/lib, every .so (stdlib + numpy) converted into a
# signed framework with a .fwork marker (Python-Apple-support's helper).
# Xcode omits these variables when building without signing. BeeWare's helper
# requires both; use ad-hoc signatures for the intermediate build in that case.
# The sideload IPA packaging step removes those signatures again.
export EXPANDED_CODE_SIGN_IDENTITY="${EXPANDED_CODE_SIGN_IDENTITY:--}"
export EXPANDED_CODE_SIGN_IDENTITY_NAME="${EXPANDED_CODE_SIGN_IDENTITY_NAME:-Ad Hoc}"
source "$PROJECT_DIR/vendor/Python.xcframework/build/utils.sh"
install_python vendor/Python.xcframework app_packages

# Drop CPython's OpenSSL-backed modules. _ssl and _hashlib statically link
# OpenSSL, which App Store Connect flags as a commonly used third-party SDK
# without a privacy manifest (ITMS-91061). The app makes no network
# connections, and hashlib falls back to the built-in _sha2/_md5/_sha1/
# _blake2 modules without _hashlib. Leaving OpenSSL out also keeps the
# bundle's cryptography to the DES/RC6 decryption described in the export
# filings.
for mod in _ssl _hashlib; do
    rm -rf "$CODESIGNING_FOLDER_PATH/Frameworks/$mod.framework"
    rm -f "$CODESIGNING_FOLDER_PATH"/python/lib/python3.*/lib-dynload/$mod.*.fwork
done

echo "$FP" > "$STAMP"
