#!/usr/bin/env python3
"""Run a clean or fault-injected BMS replay. Python 3.9+, standard library."""
import argparse
import json
import time
from pathlib import Path

from codec import PERIOD_MS, SIGNALS, assemble, decode, frames, load_c_packer, python_pack, sample
from transport import endpoints, receive


def write_line(stream, record):
    stream.write(json.dumps(record, separators=(",", ":")).encode("ascii") + b"\n")


def replay(out, seconds=600, faults=False, backend="local", encoder="python", realtime=False):
    """Write new files only. Synchronize TX/RX for each frame, one time slot at a time."""
    if not 1 <= seconds <= (2**32 // 100):
        raise ValueError("seconds must be positive and fit the 32-bit cycle counter")
    pack = load_c_packer() if encoder == "c" else python_pack
    total = seconds * (1000 // PERIOD_MS)
    m = dict(encoder=encoder, simulated_seconds=seconds, period_ms=PERIOD_MS,
             pacing="wall-clock target" if realtime else "accelerated",
             scenario="faults" if faults else "clean", signals=len(SIGNALS),
             generated_frames=0, omitted_before_send=0, bit_flips_before_send=0,
             tx_frames=0, rx_frames=0, decoded_frames=0, decoded_values=0,
             incomplete_or_unordered=0, crc_error=0, sequence_error=0,
             accepted_records=0, logged_values=0)
    per_frame, per_cycle = out / "frames.jsonl", out / "cycles.jsonl"
    with endpoints(backend) as (tx, rx, transport):
        m["transport"] = transport
        out.mkdir(parents=True, exist_ok=False)
        with per_frame.open("xb") as raw_log, per_cycle.open("xb") as cycle_log:
            start = time.monotonic()
            for seq in range(total):
                sim_ms = seq * PERIOD_MS
                if realtime:
                    time.sleep(max(0, start + sim_ms / 1000 - time.monotonic()))
                expected = sample(seq)
                parts = []
                for i, wire in enumerate(frames(pack(expected, seq))):
                    m["generated_frames"] += 1
                    # Repeat two disjoint, deliberate faults per simulated second.
                    if faults and seq % 100 == 99 and i == 1:
                        m["omitted_before_send"] += 1
                        continue
                    if faults and seq % 100 == 49 and i == 3:
                        wire = wire[:8] + bytes([wire[8] ^ 1]) + wire[9:]
                        m["bit_flips_before_send"] += 1
                    if tx.send(wire) != len(wire):
                        raise IOError("short send")
                    m["tx_frames"] += 1
                    received = receive(rx, transport)
                    m["rx_frames"] += 1
                    if received != wire:
                        raise RuntimeError("unexpected frame during lockstep replay; isolate vcan0")
                    can_id, payload, fields = decode(received)
                    parts.append((can_id, payload, fields))
                    m["decoded_frames"] += 1
                    m["decoded_values"] += sum(k in SIGNALS for k in fields)
                    write_line(raw_log, {"sim_ms": sim_ms, "id": can_id, **fields})

                merged, error = assemble(parts, seq)
                if error:
                    m[error] += 1
                    continue
                if tuple(merged[k] for k in SIGNALS) != expected:
                    raise RuntimeError(f"source mismatch at cycle {seq}")
                write_line(cycle_log, {"sim_ms": sim_ms, **merged})
                m["accepted_records"] += 1
                m["logged_values"] += len(expected)

    m["frame_log_bytes"] = per_frame.stat().st_size
    m["cycle_log_bytes"] = per_cycle.stat().st_size
    # A size comparison is meaningful only with identical measurement coverage.
    if m["accepted_records"] == total and m["decoded_values"] == m["logged_values"]:
        m["uncompressed_bytes_saved_pct"] = round(
            100 * (1 - m["cycle_log_bytes"] / m["frame_log_bytes"]), 4)
    (out / "summary.json").write_text(json.dumps(m, indent=2) + "\n", encoding="utf-8")
    return m


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=600, help="synthetic duration (default 600)")
    parser.add_argument("--out", type=Path, help="new directory, defaults to runs/clean or runs/faults")
    parser.add_argument("--backend", choices=("local", "vcan0"), default="local")
    parser.add_argument("--encoder", choices=("python", "c"), default="python")
    parser.add_argument("--realtime", action="store_true", help="target a 10 ms wall-clock period")
    parser.add_argument("--faults", action="store_true", help="omit and corrupt one frame each second")
    args = parser.parse_args()
    dest = args.out or Path("runs") / ("faults" if args.faults else "clean")
    try:
        summary = replay(dest, args.seconds, args.faults, args.backend, args.encoder, args.realtime)
    except FileExistsError:
        parser.error(f"{dest} already exists. Set --out to a new directory.")
    except (ValueError, OSError, EOFError, RuntimeError) as err:
        parser.error(str(err))
    print(json.dumps(summary, indent=2))
    print(f"Verify with: python3 verify.py \"{dest}\"")


if __name__ == "__main__":
    main()
