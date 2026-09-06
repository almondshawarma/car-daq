#!/usr/bin/env python3
"""can_logger — raw SocketCAN reader for the civic recorder (READ-ONLY / listen-only).

Logs every classic-CAN frame off can0 with a stdlib AF_CAN socket — no python-can
dependency on the Pi. The interface is brought up listen-only @500k by can0-up.service and
the mcp251xfd is in listen-only mode, so this can only ever READ (see CLAUDE.md safety rule:
never transmit on a live car bus).

We log RAW frames (id + bytes). Decoding to named Civic signals (WHEEL_SPEED_*, STEER_ANGLE,
GAS_PEDAL, …) happens in post — offload/can_decode.py + the commaai/opendbc Civic DBC — so
nothing is lost if the DBC turns out to differ from what the bus actually sends.
"""
import socket
import struct

CAN_EFF_FLAG = 0x80000000    # extended (29-bit) frame
CAN_RTR_FLAG = 0x40000000    # remote-transmission request
CAN_ERR_FLAG = 0x20000000    # error frame
CAN_EFF_MASK = 0x1FFFFFFF
CAN_SFF_MASK = 0x000007FF
_FRAME = struct.Struct("=IB3x8s")   # classic can_frame: id(4) dlc(1) pad(3) data(8) = 16 bytes


class CANLogger:
    def __init__(self, iface="can0", timeout=1.0):
        self.iface = iface
        self.sock = socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW)
        self.sock.bind((iface,))          # raises OSError if can0 is absent -> caller skips CAN
        self.sock.settimeout(timeout)     # so read() returns None when the bus is quiet

    def read(self):
        """One frame dict, or None on timeout (quiet/absent bus) so the caller loops cleanly."""
        try:
            raw = self.sock.recv(16)
        except socket.timeout:
            return None
        can_id, dlc, data = _FRAME.unpack(raw)
        ext = bool(can_id & CAN_EFF_FLAG)
        rid = can_id & (CAN_EFF_MASK if ext else CAN_SFF_MASK)
        n = dlc if dlc <= 8 else 8
        return {
            "id": rid,
            "ext": ext,
            "rtr": bool(can_id & CAN_RTR_FLAG),
            "err": bool(can_id & CAN_ERR_FLAG),
            "dlc": dlc,
            "data": data[:n].hex(),
        }

    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass
