#!/usr/bin/env python3
"""Check the contents of a device build from the repository root, before signing or export."""

import argparse
import plistlib
import re
import shlex
from pathlib import Path


def require(condition, message):
    if not condition:
        raise SystemExit(f"error: {message}")


def payload(path):
    require(path.is_file() and path.stat().st_size, f"Missing or empty: {path}")
    return path


def plist(path):
    return plistlib.loads(payload(path).read_bytes())


def check_app(app):
    info = plist(app / "Info.plist")
    for key, expected in {
        "CFBundleIdentifier": "com.thermetery.boardview",
        "CFBundleExecutable": "Boardview",
        "CFBundlePackageType": "APPL",
        "DTPlatformName": "iphoneos",
        "ITSAppUsesNonExemptEncryption": True,
    }.items():
        require(info.get(key) == expected, f"Unexpected {key} in Info.plist")
    for key in ("CFBundleShortVersionString", "CFBundleVersion", "ITSEncryptionExportComplianceCode"):
        value = info.get(key)
        require(isinstance(value, str) and value.strip() and "$" not in value, f"Missing or unresolved {key}")
    sdk = info.get("DTSDKName", "")
    match = re.fullmatch(r"iphoneos(\d+)(?:\.\d+)*", sdk)
    require(match and int(match[1]) >= 26, f"Expected iOS device SDK 26+, got {sdk!r}")
    require(set(info.get("UIDeviceFamily", [])) == {1, 2}, "Expected iPhone and iPad")
    orientations = {"UIInterfaceOrientation" + suffix for suffix in
                    ("Portrait", "PortraitUpsideDown", "LandscapeLeft", "LandscapeRight")}
    require(orientations <= set(info.get("UISupportedInterfaceOrientations~ipad", [])),
            "Missing iPad orientations")
    handlers = {uti for doc in info.get("CFBundleDocumentTypes", []) if doc.get("CFBundleTypeRole") == "Viewer"
                for uti in doc.get("LSItemContentTypes", [])}
    extensions = {ext for decl in info.get("UTImportedTypeDeclarations", []) if decl.get("UTTypeIdentifier") in handlers
                  for ext in decl.get("UTTypeTagSpecification", {}).get("public.filename-extension", [])}
    board_types = {"tvw", "fz", "pcb", "cad", "brd", "brd2", "bv", "asc"}
    require(board_types <= extensions, f"Missing board associations: {sorted(board_types - extensions)}")

    payload(app / "Boardview")
    payload(app / "Assets.car")
    require(plist(app / "PrivacyInfo.xcprivacy") == plist(Path("ios/Boardview/Resources/PrivacyInfo.xcprivacy")),
            "Bundled privacy manifest differs from source")
    for name in ("viewer.html", "viewer.js", "viewer.css", "third_party_licenses.txt"):
        payload(app / "web" / name)

    script = Path("ios/stage_python.sh").read_text(encoding="utf-8")
    section = re.search(r"(?ms)^PYTHON_MODULES=\((.*?)^\)", script)
    require(section, "Cannot read PYTHON_MODULES in ios/stage_python.sh")
    modules = set(shlex.split(section[1], comments=True))
    require({"board_export.py", "src/parsers/allegro_parser.py"} <= modules, "Missing parser staging entries")
    for name in sorted(modules):
        staged = app / "app" / name  # Package markers may legitimately be empty.
        require(staged.is_file() and staged.read_bytes() == Path(name).read_bytes(), f"Missing or stale parser: {name}")

    frameworks = app / "Frameworks"
    for name in ("Python", "tvw_native", "xzz_native", "rc6_native"):
        folder = frameworks / f"{name}.framework"
        payload(folder / name)
        payload(folder / "Info.plist")
    stdlib = app / "python/lib/python3.13"
    numpy = app / "app_packages/numpy"
    for package in (stdlib / "encodings", numpy):
        require((package / "__init__.py").is_file() or (package / "__init__.pyc").is_file(),
                f"Missing Python package: {package}")
    for folder in (stdlib / "lib-dynload", numpy):
        require(any(folder.rglob("*.fwork")), f"Missing extension framework markers: {folder}")

    # Inspect filenames only. Public CA certificates may ship with the runtime.
    banned = {f".{ext}" for ext in board_types} | {".key", ".jks", ".p8", ".p12", ".pfx", ".keystore", ".a", ".so"}
    for path in app.rglob("*"):
        name = path.name.lower()
        if name.split(".")[0] in {"_ssl", "_hashlib"} and path.suffix in {".framework", ".fwork"}:
            raise SystemExit(f"error: Unexpected OpenSSL module: {path.relative_to(app)}")
        if not path.is_file():
            continue
        swift = path.parent == frameworks and name.startswith("libswift")
        forbidden = (path.suffix.lower() in banned or (name.endswith(".dylib") and not swift)
                     or name in {"fz_key.txt", "xzz_key.txt", ".boardviewer.json"}
                     or name.endswith((".fz.cache", ".tvw.topocache.pkl")))
        require(not forbidden, f"Unexpected bundled file: {path.relative_to(app)}")
    print(f"Checked Boardview {info['CFBundleShortVersionString']} ({info['CFBundleVersion']}), "
          f"{sdk}, iPhone + iPad, {len(modules)} staged Python modules")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path, help="Path to the device Boardview.app")
    check_app(parser.parse_args().app)
