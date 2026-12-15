import json
import random
import re
import struct
import shutil
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from codec import (CAN, IDS, SIGNALS, assemble, crc16, decode, frames,
                   load_c_packer, python_pack, sample)
from replay import replay
from transport import endpoints, standard_filters
from verify import verify


ROOT = Path(__file__).resolve().parent


def parts(seq):
    return [decode(r) for r in frames(python_pack(sample(seq), seq))]


class CodecTests(unittest.TestCase):
    def test_standard_crc_check(self):
        self.assertEqual(crc16(b"123456789"), 0x29B1)

    def test_signed_channels_and_wrap(self):
        vals = tuple(range(3600, 3612)) + (-400, -1, 253, 600, -1234)
        for seq in (0x12345678, 0xFFFFFFFF, 0):
            packet = python_pack(vals, seq)
            decoded = [decode(x) for x in frames(packet)]
            row, reason = assemble(decoded, seq)
            self.assertIsNone(reason)
            self.assertEqual(tuple(row[k] for k in SIGNALS), vals)
            if seq == 0x12345678:
                self.assertEqual(packet[-8:].hex(), "2efb785634121210")

    def test_bad_dlc_flags_and_size(self):
        for data in (b"", CAN.pack(0x501, 7, bytes(8)), CAN.pack(0x401, 8, bytes(8)),
                     CAN.pack(0x80000501, 8, bytes(8)), CAN.pack(0x40000501, 8, bytes(8))):
            with self.assertRaises(ValueError):
                decode(data)

    def test_all_omissions_duplicates_and_reordering(self):
        valid = parts(3)
        for i in range(5):
            for broken in (valid[:i] + valid[i+1:], valid[:i] + valid[i:] + [valid[i]],
                           list(reversed(valid))):
                self.assertEqual(assemble(broken, 3), (None, "incomplete_or_unordered"))
        self.assertIsNone(assemble(parts(4), 4)[1])

    def test_payload_bit_errors(self):
        source = python_pack(sample(10), 10)
        for bit in range(320):
            changed = bytearray(source)
            changed[bit // 8] ^= 1 << (bit % 8)
            decoded = [decode(f) for f in frames(changed)]
            self.assertEqual(assemble(decoded, 10), (None, "crc_error"))

    def test_wrong_sequence(self):
        self.assertEqual(assemble(parts(4), 5), (None, "sequence_error"))

    def test_dbc_layout(self):
        # Check the specific subset used here, without requiring a third-party DBC parser.
        text = (ROOT / "bms.dbc").read_text(encoding="utf-8")
        ids = re.findall(r"^BO_ (\d+) \w+: 8 BMS$", text, re.M)
        self.assertEqual(tuple(map(int, ids)), IDS)
        periods = re.findall(r'^BA_ "GenMsgCycleTime" BO_ (\d+) 10;', text, re.M)
        self.assertEqual(periods, ids)
        entries = re.findall(r"^ SG_ (\w+) : (\d+)\|(\d+)@1([+-]) \(([\d.]+),0\)", text, re.M)
        expected = [(f"Cell{i+1:02}_V", 16*(i%4), 16, "+", .001) for i in range(12)]
        expected += [(f"NTC{i+1}_C", i*16, 16, "-", .1) for i in range(4)]
        expected += [("PackCurrent_A", 0, 16, "-", .1), ("Sequence", 16, 32, "+", 1),
                     ("CRC16", 48, 16, "+", 1)]
        self.assertEqual([(n, int(b), int(w), s, float(f)) for n,b,w,s,f in entries], expected)


class ReplayTests(unittest.TestCase):
    def setUp(self):
        # Use the same directory permissions as ordinary replay runs on Windows.
        workspace = ROOT / "runs" / f"test-{uuid4().hex}"
        workspace.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, workspace)
        self.out = workspace / "test"

    def test_clean(self):
        m = replay(self.out, seconds=1)
        self.assertEqual((m["tx_frames"], m["rx_frames"], m["logged_values"]), (500, 500, 1700))
        self.assertIn("PASS", verify(self.out))

    def test_faults(self):
        m = replay(self.out, seconds=2, faults=True)
        self.assertEqual((m["tx_frames"], m["crc_error"], m["accepted_records"]), (998, 2, 196))
        self.assertNotIn("uncompressed_bytes_saved_pct", m)
        self.assertIn("PASS", verify(self.out))

    def test_readback_detects_edit(self):
        replay(self.out, seconds=1)
        path = self.out / "cycles.jsonl"
        lines = path.read_bytes().splitlines(keepends=True)
        row = json.loads(lines[10])
        row["current_dA"] += 1
        lines[10] = json.dumps(row).encode() + b"\n"
        path.write_bytes(b"".join(lines))
        with self.assertRaisesRegex(ValueError, "record mismatch"):
            verify(self.out)

    def test_no_overwrite(self):
        self.out.mkdir()
        with self.assertRaises(FileExistsError):
            replay(self.out, seconds=1)

    def test_socketcan_filters(self):
        observed = list(struct.iter_unpack("=II", standard_filters()))
        self.assertEqual(observed, [(i, 0x80000000 | 0x40000000 | 0x7ff) for i in IDS])

    def test_no_physical_interface(self):
        with patch("transport.socket.AF_CAN", 29, create=True), patch("transport.subprocess.run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = '[{"flags":["UP"],"linkinfo":{"info_kind":"can"}}]'
            with self.assertRaisesRegex(RuntimeError, "virtual CAN"):
                with endpoints("vcan0"):
                    self.fail("a physical device was accepted")


@unittest.skipUnless((ROOT / "firmware/libbms.so").exists(), "optional make -C firmware shared")
class CrossLanguageTests(unittest.TestCase):
    def test_c_matches_python(self):
        c_pack = load_c_packer()
        rng = random.Random(237028)
        for _ in range(2000):
            vals = tuple(rng.randrange(65536) for _ in range(12))
            vals += tuple(rng.randrange(-32768, 32768) for _ in range(5))
            seq = rng.getrandbits(32)
            self.assertEqual(c_pack(vals, seq), python_pack(vals, seq))


if __name__ == "__main__":
    unittest.main()
