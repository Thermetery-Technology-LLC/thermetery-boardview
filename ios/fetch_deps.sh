#!/bin/bash
# Download the third-party binary dependencies the iOS app embeds:
#
#   vendor/Python.xcframework            CPython 3.13 for iOS (BeeWare
#                                        Python-Apple-support, incl. stdlib
#                                        and the install_python build helper)
#   vendor/app_packages.iphoneos/        numpy 1.26.2 (device wheel — same
#                                        version Chaquopy pins on Android)
#   vendor/app_packages.iphonesimulator*/ numpy 1.26.2 (host simulator wheel)
#
# Everything lands under ios/vendor/, which is gitignored. Idempotent: each
# component is skipped when already present. Run once per fresh checkout.
set -euo pipefail
cd "$(dirname "$0")"

PY_SUPPORT_TAG="3.13-b14"
PY_SUPPORT_URL="https://github.com/beeware/Python-Apple-support/releases/download/${PY_SUPPORT_TAG}/Python-3.13-iOS-support.b14.tar.gz"
NUMPY_VERSION="1.26.2"
NUMPY_BASE="https://pypi.anaconda.org/beeware/simple/numpy/${NUMPY_VERSION}"

mkdir -p vendor

# Verify the pinned release bytes before extracting or running build helpers.
fetch_verified() {
    local url=$1 dest=$2 digest=$3
    curl -fsSL --retry 3 -o "$dest" "$url"
    printf '%s  %s\n' "$digest" "$dest" | shasum -a 256 -c -
}

if [ ! -d vendor/Python.xcframework ]; then
    echo "Downloading Python-Apple-support ${PY_SUPPORT_TAG}..."
    fetch_verified "$PY_SUPPORT_URL" vendor/python-ios-support.tar.gz \
        8b5cb76ef8d8a2946052479358eeec9d54b4496cb60920e175ec1489b5cf7963
    tar xzf vendor/python-ios-support.tar.gz -C vendor
    rm vendor/python-ios-support.tar.gz
else
    echo "vendor/Python.xcframework already present"
fi

fetch_numpy() {
    local platform=$1 wheel=$2 dest="vendor/app_packages.$1"
    if [ -d "$dest/numpy" ]; then
        echo "$dest already present"
        return
    fi
    echo "Downloading numpy ${NUMPY_VERSION} for ${platform}..."
    fetch_verified "$NUMPY_BASE/$wheel" "vendor/$wheel" "$3"
    mkdir -p "$dest"
    unzip -qo "vendor/$wheel" -d "$dest"
    rm "vendor/$wheel"
}

fetch_numpy iphoneos "numpy-${NUMPY_VERSION}-cp313-cp313-ios_13_0_arm64_iphoneos.whl" \
    070f7f1133d18e716c837733b60c7dc8a540e19caa22cb6b33ba5d629e087230
if [ "$(uname -m)" = x86_64 ]; then
    fetch_numpy iphonesimulator-x86_64 "numpy-${NUMPY_VERSION}-cp313-cp313-ios_13_0_x86_64_iphonesimulator.whl" \
        dc2220b3d34020edcc1405b940881621174deb2404c1b760f9041093d3f77abe
else
    fetch_numpy iphonesimulator "numpy-${NUMPY_VERSION}-cp313-cp313-ios_13_0_arm64_iphonesimulator.whl" \
        d7c561e4c4942567ae3727b4ed9c79c79965549e103368b1074a145fc9094934
fi

echo "All iOS dependencies ready under ios/vendor/"
