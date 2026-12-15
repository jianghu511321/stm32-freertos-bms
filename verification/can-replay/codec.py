"""Synthetic 17-channel signal source and a small, explicit Classical CAN codec."""
import binascii
import struct
from pathlib import Path

IDS = tuple(range(0x501, 0x506))
PERIOD_MS = 10
CELLS = tuple(f"cell{i:02}_mv" for i in range(1, 13))
TEMPS = tuple(f"ntc{i}_dC" for i in range(1, 5))
SIGNALS = CELLS + TEMPS + ("current_dA",)
FIELDS = (CELLS[:4], CELLS[4:8], CELLS[8:], TEMPS, ("current_dA", "seq", "crc16"))
LAYOUTS = tuple(map(struct.Struct, ("<4H", "<4H", "<4H", "<4h", "<hIH")))
# Only the Linux CAN header is native endian. Payload byte order is defined by bms.dbc.
CAN = struct.Struct("=IB3x8s")


def sample(seq):
    """Deterministic integer test waveforms. No measured or modelled battery data."""
    ramp = abs(seq % 4000 - 2000) - 1000
    cells = tuple(3710 + ramp // 24 + ((seq * 7 + i * 13) % 17 - 8)
                  for i in range(12))
    temps = tuple(180 + (seq // 70 + i * 3) % 80 for i in range(4))
    return cells + temps + (ramp,)


def crc16(data):
    return binascii.crc_hqx(data, 0xFFFF)


def python_pack(values, seq):
    body = struct.pack("<12H5hI", *values, seq)
    return body + struct.pack("<H", crc16(body))


def load_c_packer():
    """Load the C99 packer after 'make -C firmware shared' on Linux."""
    import ctypes as ct
    library = ct.CDLL(str(Path(__file__).resolve().parent / "firmware" / "libbms.so"))
    voltages, temperatures = ct.c_uint16 * 12, ct.c_int16 * 4
    row = ct.c_uint8 * 8
    pack = library.bms_pack
    pack.argtypes = (voltages, temperatures, ct.c_int16, ct.c_uint32, ct.POINTER(row))
    pack.restype = None

    def encode(values, seq):
        out = (row * 5)()
        pack(voltages(*values[:12]), temperatures(*values[12:16]), values[16], seq, out)
        return bytes(out)
    return encode


def frames(payload):
    if len(payload) != 40:
        raise ValueError("expected five 8-byte payloads")
    for i, can_id in enumerate(IDS):
        yield CAN.pack(can_id, 8, payload[8*i:8*i+8])


def decode(raw):
    if len(raw) != CAN.size:
        raise ValueError("unexpected CAN frame length")
    can_id, dlc, data = CAN.unpack(raw)
    if can_id not in IDS or dlc != 8:
        raise ValueError("unexpected CAN ID, flags or DLC")
    i = can_id - IDS[0]
    return can_id, data, dict(zip(FIELDS[i], LAYOUTS[i].unpack(data)))


def assemble(parts, expected_seq):
    """Validate one replay time slot. No data carries over into the next slot."""
    if tuple(item[0] for item in parts) != IDS:
        return None, "incomplete_or_unordered"
    data = b"".join(item[1] for item in parts)
    if crc16(data[:38]) != parts[-1][2]["crc16"]:
        return None, "crc_error"
    if parts[-1][2]["seq"] != expected_seq:
        return None, "sequence_error"
    merged = {}
    for _, _, fields in parts:
        merged.update(fields)
    return merged, None
