"""Install the unsigned-for-distribution simulator build and exercise the synthetic demo."""
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import time


def sim(*args, timeout=180):
    print("simctl", args[0], flush=True)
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


def run(family, app, output, binary):
    selected = device(family)
    uid = selected["udid"]
    print("Testing", selected["name"], uid, flush=True)
    bundle = "com.thermetery.boardview"
    sim("bootstatus", uid, "-b", timeout=600)
    try:
        sim("install", uid, app, timeout=360)
        docs = Path(sim("get_app_container", uid, bundle, "data")) / "Documents"
        docs.mkdir(exist_ok=True)
        passed = docs / "review-passed"
        if passed.exists():
            raise RuntimeError("A clean CI simulator is required")
        shutil.copyfile("ios/review/Boardview-Demo.brd", docs / "Boardview-Demo.brd")
        (docs / "Synthetic.brd").write_bytes(binary)
        for mode, args in (("ASCII", []), ("binary", ["--binary-review"])):
            print(sim("launch", uid, bundle, *args), flush=True)
            for _ in range(150):
                time.sleep(1)
                if passed.is_file() and passed.read_text() == mode:
                    print(f"{family} {mode} import, reference search, net search and privacy link passed", flush=True)
                    break
            else:
                subprocess.run(["xcrun", "simctl", "spawn", uid, "log", "show", "--last", "4m",
                                "--style", "compact", "--info", "--predicate",
                                'subsystem == "com.thermetery.boardview"'], timeout=60)
                raise RuntimeError(f"{family} failed the {mode} checks")
            if mode == "ASCII":
                time.sleep(2)
                sim("io", uid, "screenshot", str(output / (family + ".png")))
                sim("terminate", uid, bundle)
    finally:
        sim("shutdown", uid)


if __name__ == "__main__":
    if sys.argv[1] == "--boot":
        selected = device(sys.argv[2])
        print("Preparing", selected["name"], flush=True)
        if selected["state"] == "Shutdown":
            sim("boot", selected["udid"])
        sys.exit(0)
    output = Path(sys.argv[2])
    output.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(Path.cwd()))
    binary, _ = runpy.run_path("tests/test_allegro_parser.py")["_board"]()
    for family in sys.argv[3:] or ("iPhone", "iPad"):
        run(family, sys.argv[1], output, binary)
