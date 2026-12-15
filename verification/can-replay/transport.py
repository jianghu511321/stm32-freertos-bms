"""Synchronous transport for a reproducible codec test, isolated from physical CAN."""
import json
import socket
import struct
import subprocess
import sys
from contextlib import contextmanager, ExitStack

from codec import CAN, IDS


def standard_filters():
    # Linux CAN_EFF_FLAG | CAN_RTR_FLAG | CAN_SFF_MASK. Errors stay disabled.
    return b"".join(struct.pack("=II", can_id, 0xC00007FF) for can_id in IDS)


def _vcan_sockets(stack):
    # Refuse a renamed hardware interface. This replay only targets a private vcan0.
    if not hasattr(socket, "AF_CAN"):
        raise RuntimeError("SocketCAN needs Linux with CAN support")
    check = subprocess.run(["ip", "-j", "-d", "link", "show", "dev", "vcan0"],
                           capture_output=True, text=True, check=False)
    if check.returncode:
        raise RuntimeError("Cannot inspect vcan0. Check iproute2 and the README setup steps.")
    info = json.loads(check.stdout)
    if (len(info) != 1 or info[0].get("linkinfo", {}).get("info_kind") != "vcan"
            or "UP" not in info[0].get("flags", [])):
        raise RuntimeError("vcan0 must be an active virtual CAN device")
    rx, tx = [stack.enter_context(socket.socket(socket.AF_CAN, socket.SOCK_RAW,
                                                socket.CAN_RAW)) for _ in range(2)]
    rx.setsockopt(socket.SOL_CAN_RAW, socket.CAN_RAW_FILTER, standard_filters())
    tx.setsockopt(socket.SOL_CAN_RAW, socket.CAN_RAW_FILTER, b"")
    rx.bind(("vcan0",))
    tx.bind(("vcan0",))
    return tx, rx


@contextmanager
def endpoints(backend):
    with ExitStack() as stack:
        if backend == "vcan0":
            tx, rx = _vcan_sockets(stack)
            name = "linux-socketcan-vcan0"
        elif backend == "local":
            if sys.platform != "win32" and hasattr(socket, "AF_UNIX"):
                tx, rx = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)
                name = "unix-datagram"
            else:
                # Python on Windows generally exposes a stream socket pair.
                tx, rx = socket.socketpair()
                name = "stream-socketpair"
            stack.enter_context(tx)
            stack.enter_context(rx)
        else:
            raise ValueError("unknown backend")
        tx.settimeout(2)
        rx.settimeout(2)
        yield tx, rx, name


def receive(rx, transport):
    if transport != "stream-socketpair":
        return rx.recv(CAN.size + 1)
    raw = bytearray()
    while len(raw) < CAN.size:
        chunk = rx.recv(CAN.size - len(raw))
        if not chunk:
            raise EOFError("stream ended inside a CAN frame")
        raw.extend(chunk)
    return bytes(raw)
