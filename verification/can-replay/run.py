"""Run both local BMS scenarios and verify their logs using only Python 3.9+."""
from datetime import datetime
from pathlib import Path

from replay import replay
from verify import verify


def main():
    root = Path(__file__).resolve().parent
    output = root / "runs" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    print("BMS CAN replay | synthetic signals | 600 simulated seconds per case")
    print("Results:", output, flush=True)
    for i, name in enumerate(("clean", "faults"), start=1):
        folder = output / name
        print(f"[{i}/2] Running {name} and checking saved logs ...", flush=True)
        stats = replay(folder, faults=(name == "faults"))
        print(verify(folder), flush=True)
        if name == "clean":
            print(f"Uncompressed JSONL size reduction: {stats['uncompressed_bytes_saved_pct']:.1f}%")
        else:
            print(f"Rejected slots: {stats['incomplete_or_unordered']} incomplete, "
                  f"{stats['crc_error']} CRC failures")
    print("PASS | Both scenarios verified. See clean/summary.json and faults/summary.json.")


if __name__ == "__main__":
    main()
