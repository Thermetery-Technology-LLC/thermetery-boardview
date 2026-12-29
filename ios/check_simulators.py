"""Install the unsigned-for-distribution simulator build and exercise the synthetic demo."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time


def sim(*args, timeout=60):
    return subprocess.check_output(["xcrun", "simctl", *args], text=True, timeout=timeout).strip()


def device(family):
    devices = json.loads(sim("list", "devices", "available", "-j"))["devices"]
    for runtime in sorted(devices, reverse=True):
        if ".iOS-" not in runtime:
            continue
        matches = [d for d in devices[runtime] if d["name"].startswith(family)]
        if matches:
            large = "Pro Max" if family == "iPhone" else "Pro 13"
            return next((d for d in matches if large in d["name"]), matches[0])
    raise RuntimeError(f"No available {family} Simulator")


def run(family, app, output):
    selected = device(family)
    uid = selected["udid"]
    print("Testing", selected["name"], uid, flush=True)
    bundle = "com.thermetery.boardview"
    sim("bootstatus", uid, "-b", timeout=300)
    try:
        sim("install", uid, app)
        docs = Path(sim("get_app_container", uid, bundle, "data")) / "Documents"
        docs.mkdir(exist_ok=True)
        passed = docs / "review-passed"
        if passed.exists():
            raise RuntimeError("A clean CI simulator is required")
        shutil.copyfile("ios/review/Boardview-Demo.brd", docs / "Boardview-Demo.brd")
        print(sim("launch", uid, bundle), flush=True)
        for _ in range(90):
            time.sleep(1)
            if passed.is_file() and passed.read_text() == "OK":
                print(f"{family} imported demo, found U1 and SDA and exposed privacy link", flush=True)
                time.sleep(2)
                sim("io", uid, "screenshot", str(output / (family + ".png")))
                return
        raise RuntimeError(f"{family} did not complete the import and search checks")
    finally:
        sim("shutdown", uid)


if __name__ == "__main__":
    output = Path(sys.argv[2])
    output.mkdir(parents=True, exist_ok=True)
    for family in ("iPhone", "iPad"):
        run(family, sys.argv[1], output)
