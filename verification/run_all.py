"""Run the host verification suite from a Linux checkout."""
import argparse
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save-all", type=Path, metavar="NEW_DIRECTORY",
                        help="Save all eight-frame and offline five-frame streams")
    options = parser.parse_args()
    destination = options.save_all.resolve() if options.save_all else None
    if destination:
        destination.mkdir(parents=True, exist_ok=False)

    for name in ("firmware", "linux", "replay"):
        command = [sys.executable, "-B", "run.py"]
        if destination and name != "firmware":
            command.extend(["--save-all", str(destination / name)])
        subprocess.run(command, cwd=ROOT / name, check=True)

    can = ROOT / "can-replay"
    subprocess.run(["make", "-C", "firmware", "check", "shared"], cwd=can, check=True)
    subprocess.run([sys.executable, "-B", "-m", "unittest", "-v"], cwd=can, check=True)
    subprocess.run([sys.executable, "-B", "run.py"], cwd=can, check=True)


if __name__ == "__main__":
    main()
