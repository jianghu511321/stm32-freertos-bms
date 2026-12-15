#!/usr/bin/env python3
"""Re-read both JSONL files and compare each slot to the known synthetic source."""
import argparse
import binascii
import json
import struct
from pathlib import Path

from codec import sample


def require(ok, message):
    if not ok:
        raise ValueError(message)


def verify(out):
    report = json.loads((out / "summary.json").read_bytes())
    seconds = report["simulated_seconds"]
    require(type(seconds) is int and seconds > 0, "invalid duration")
    require(report["scenario"] in ("clean", "faults"), "unknown scenario")
    faults = report["scenario"] == "faults"
    frames_path, cycles_path = out / "frames.jsonl", out / "cycles.jsonl"
    fields = [f"cell{i:02}_mv" for i in range(1, 13)]
    fields += [f"ntc{i}_dC" for i in range(1, 5)] + ["current_dA", "seq", "crc16"]
    frames = records = decoded = logged = omitted = flipped = 0
    with frames_path.open("rb") as raw, cycles_path.open("rb") as merged:
        for seq in range(seconds * 100):
            values = sample(seq)
            # Rebuild the expected CRC straight from the source, bypassing the decoder.
            original = struct.pack("<12H5hI", *values, seq)
            crc = binascii.crc_hqx(original, 65535)
            source = dict(zip(fields, (*values, seq, crc)))
            ms = seq * 10
            missing = faults and ms % 1000 == 990
            damaged = faults and ms % 1000 == 490
            for i in range(5):
                if missing and i == 1:
                    omitted += 1
                    continue
                group = {k: source[k] for k in fields[4*i:4*i+4]}
                if damaged and i == 3:
                    group["ntc1_dC"] ^= 1
                    flipped += 1
                row = json.loads(raw.readline())
                require(row == {"sim_ms": ms, "id": 1281 + i, **group},
                        f"frame mismatch at slot {seq}, frame {i+1}")
                frames += 1
                decoded += len(row) - 2 - (2 if i == 4 else 0)
            if missing or damaged:
                continue
            row = json.loads(merged.readline())
            require(row == {"sim_ms": ms, **source}, f"record mismatch at slot {seq}")
            records += 1
            logged += len(row) - 3
        require(not raw.read(1) and not merged.read(1), "unexpected trailing log entries")

    expected = dict(period_ms=10, signals=17, generated_frames=frames+omitted,
                    omitted_before_send=omitted, bit_flips_before_send=flipped,
                    tx_frames=frames, rx_frames=frames, decoded_frames=frames,
                    decoded_values=decoded, incomplete_or_unordered=omitted,
                    crc_error=flipped, sequence_error=0, accepted_records=records,
                    logged_values=logged, frame_log_bytes=frames_path.stat().st_size,
                    cycle_log_bytes=cycles_path.stat().st_size)
    if not faults:
        expected["uncompressed_bytes_saved_pct"] = round(
            100 * (1 - expected["cycle_log_bytes"] / expected["frame_log_bytes"]), 4)
    else:
        require("uncompressed_bytes_saved_pct" not in report, "unequal signal coverage")
    for key, value in expected.items():
        require(report.get(key) == value, f"incorrect {key}, expected {value}")
    return f"PASS  {frames:,} frame rows | {records:,} accepted records | {logged:,} measurements"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="?", default=Path("runs/clean"))
    args = parser.parse_args()
    try:
        print(verify(args.directory))
    except (OSError, KeyError, ValueError) as error:
        parser.error(str(error))
