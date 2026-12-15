# BMS CAN replay and diagnostic logging

[中文说明](README.zh-CN.md)

Reconstruct one battery snapshot from five Classical CAN frames. The test harness generates **12 cell voltages, four NTC temperatures and one pack current** every 10 ms of simulated time. It writes two compact JSONL logs from the same received frames, then checks each saved value against the synthetic source.

## Run both scenarios with one command

From the repository root, run `cd verification/can-replay`. Run `python3 run.py` on macOS or Linux, or `py -3 run.py` on Windows. Requires Python 3.9+ only. This command runs the clean and fault tests, reopens the logs and prints the results. Each run creates a new folder under `runs/` and uses about 92 MB. The sample below shows how to run one case manually.

## Quick start

In a terminal, enter this folder. Python 3.9+ with the standard library is enough. On Windows use `py -3` in place of `python3`.

```sh
python3 replay.py
python3 verify.py
```

The default run processes 600 **simulated** seconds as fast as the host allows. It writes roughly 46 MB into `runs/clean`. For a one-second trial or a new run, choose a fresh folder. Existing output directories are never overwritten.

```sh
python3 replay.py --seconds 1 --out runs/trial
python3 verify.py runs/trial
python3 replay.py --faults
python3 verify.py runs/faults
python3 -m unittest -v
```

## Recorded results

These are local Linux runs over an AF_UNIX datagram socket pair. See [Python clean run](examples/clean.json), [C clean run](examples/c_clean.json), [C fault run](examples/c_faults.json) and [file hashes](examples/SHA256SUMS). The C encoder ran on the host. The two clean runs produced byte-identical JSONL files.

| Metric over 60,000 time slots | Clean | Injected faults |
| --- | ---: | ---: |
| Generated frames | 300,000 | 300,000 |
| Withheld before send | 0 | 600 |
| Bit flips before send | 0 | 600 |
| Sent / received / decoded frames | 300,000 each | 299,400 each |
| Decoded measurements before validation | 1,020,000 | 1,017,600 |
| Rejected slots with missing frames | 0 | 600 |
| Rejected slots with CRC mismatch | 0 | 600 |
| Validated snapshots written | 60,000 | 58,800 |
| Measurements in validated log | 1,020,000 | 999,600 |

**Storage comparison.** In the clean run, [one line per frame](examples/frames.jsonl) took 26,526,702 bytes. [One line per complete snapshot](examples/cycles.jsonl) took 19,251,146 bytes. This saves **27.43%** of uncompressed JSONL bytes. Both logs use the same integer fields, compact separators and LF line endings. Aggregation writes the common simulation time once, and the fixed schema makes the five numeric frame IDs implicit. The sequence, CRC and all 17 readings are preserved. The grouped layout cannot preserve per-frame arrival times or order. The percentage depends on the log schema. CAN traffic is unchanged.

**Fault scenario.** Each simulated second the sender flips one low bit of NTC1 at 490 ms *after* computing the application CRC. At 990 ms it omits frame 0x502 before sending. These faults affect separate slots. The receiver rejects both slots and starts fresh on the next one. No byte savings are reported for unequal measurement coverage. The omissions are injected test events and say nothing about transport loss.

## Protocol

The [DBC](bms.dbc) describes a new test format. Each standard 11-bit ID carries eight bytes, little endian. The payload includes 34 measurement bytes and six integrity bytes per time slot.

| ID | Payload | Raw units |
| --- | --- | --- |
| 0x501, 0x502, 0x503 | Four unsigned 16-bit voltages per frame, cells 1–4, 5–8, 9–12 | mV |
| 0x504 | Four signed 16-bit NTC temperatures | 0.1 °C |
| 0x505 | Signed 16-bit pack current, 32-bit unsigned sequence, 16-bit CRC | 0.1 A, count, checksum |

Sequence starts at zero. CRC-16/CCITT-FALSE covers the first 38 concatenated payload bytes in ascending ID order. Polynomial 0x1021, initialization 0xFFFF, no reflection, final XOR 0. The check value for `123456789` is 0x29B1. This application checksum is separate from the CAN link-layer CRC.

The replay clock defines slot boundaries. Each slot must contain exactly the ordered IDs 0x501 through 0x505, a valid CRC and the expected sequence. Only the final frame carries a counter. Arbitrary bus reordering, asynchronous acquisition and recovery from unknown timing require further design. The receiver never fills gaps with preceding values.

## Code and tests

- [codec.py](codec.py) generates deterministic integer waveforms, encodes payloads and checks each group of frames.
- [firmware/bms_pack.c](firmware/bms_pack.c) provides a portable C99 packer with a [header](firmware/bms_pack.h). An MCU application would supply its own sensors, scheduler and CAN driver.
- [transport.py](transport.py) uses a local socket pair by default. A stream socket pair is supported on Windows. The Linux option uses separate SocketCAN TX and RX sockets.
- [replay.py](replay.py) counts send and receive calls, applies optional faults and writes both log layouts and a summary.
- [verify.py](verify.py) reopens the logs, checks every expected row, value, timestamp, counter, CRC and file size, and reconciles the summary. It reuses the source waveform and bypasses the receiver and assembler.
- [test_replay.py](test_replay.py) covers signed values, counter rollover, all 320 single-bit changes in a sample, ordering, missing frames, repeated IDs, filter masks and edited logs. The optional C test compares 2,000 seeded random vectors.

### Optional C encoder on Linux

With a C99 compiler and Make, build and run the three reference vectors before testing the Python bindings.

```sh
make -C firmware check shared
python3 -m unittest -v
python3 replay.py --encoder c --out runs/c_clean
python3 verify.py runs/c_clean
python3 replay.py --encoder c --faults --out runs/c_faults
python3 verify.py runs/c_faults
```

To check all stored hashes, generate the clean Python run, the C clean run, and the fault run in `runs/faults`. The C and Python payload formats are identical.

```sh
sha256sum -c examples/SHA256SUMS
make -C firmware clean
```

### Optional Linux SocketCAN

Use an isolated Linux test host with the vcan driver and iproute2. If vcan0 already exists and is up, skip creation. The script checks the device type and refuses a physical CAN device. It never falls back to another transport. The reference environment blocked AF_CAN, so the live vcan path remains unverified.

```sh
sudo modprobe vcan
sudo ip link add dev vcan0 type vcan
sudo ip link set dev vcan0 up
python3 replay.py --backend vcan0 --seconds 10 --realtime --out runs/vcan_test
python3 verify.py runs/vcan_test
```

Optionally run `candump -L vcan0` in a second terminal before the replay. Use a dedicated interface without competing senders for these IDs. If you created it for this test, remove it when finished with `sudo ip link del dev vcan0`.

### Interpretation and scope

This is a reproducible host-side codec and logging experiment. It uses a synthetic clock, deterministic test signals and a synchronous send/receive pair. A timeout or unexpected frame aborts the run. The 100 Hz sampling rate and 500 frames per simulated second are workload settings. The `--realtime` option only paces the sender. The logs use `sim_ms`, with no kernel or hardware timestamps. This project provides no evidence of throughput limits, real-time deadlines, physical bus reliability or original STM32, FreeRTOS, QEMU or Buildroot performance.

### Design references

- [foxBMS communication](https://docs.foxbms.org/system/communication.html) and [its DBC](https://github.com/foxBMS/foxbms-2/blob/master/tools/dbc/foxbms.dbc) illustrate signal grouping and message definitions. This demo uses its own IDs and schema.
- [Linux SocketCAN documentation](https://docs.kernel.org/networking/can.html) describes the 16-byte host frame structure, standard filters, local loopback and vcan.
- [can-utils cangen](https://github.com/linux-can/can-utils/blob/master/cangen.c) and [candump](https://github.com/linux-can/can-utils/blob/master/candump.c) illustrate traffic generation and logging.
- [cantools](https://github.com/cantools/cantools) demonstrates DBC-driven decoding. This project uses explicit struct layouts so that the default test runs without pip.
