"""Vehicle CAN — MCP2518FD via SocketCAN (`can0`). Reads raw frames READ-ONLY and
decodes them with `cantools` + the Civic `opendbc` DBC into named signals. Emits the
`can` stream (extend car_ingest.py to read can.csv, or map key signals into obd.csv).

SAFETY: this driver only READS. Never transmit — see CLAUDE.md. The 2023 Civic is
classic 500 kbit/s CAN (bring up: `sudo ip link set can0 up type can bitrate 500000`).
"""
from __future__ import annotations
import random
import time
from .base import SensorDriver

# signals we care about first (names as they appear in the Civic opendbc DBC — confirm
# against the exact .dbc you load, then extend)
SIGNALS = ["STEER_ANGLE", "BRAKE_PRESSURE", "WHEEL_SPEED_FL", "WHEEL_SPEED_FR",
           "WHEEL_SPEED_RL", "WHEEL_SPEED_RR", "GAS_PEDAL", "CAR_SPEED"]


class MCP2518FD(SensorDriver):
    name = "can_mcp2518fd"
    stream = "can"
    rate_hz = 100.0     # decode as fast as frames arrive; logger down-samples if needed

    def open(self):
        if self.sim:
            return
        # TODO(hardware):
        #   import can, cantools
        #   self.db  = cantools.database.load_file(self.cfg["dbc"])   # from commaai/opendbc
        #   self.bus = can.interface.Bus(self.cfg.get("channel", "can0"), bustype="socketcan")
        #   keep a rolling dict of the latest decoded signal values, updated in sample()
        raise NotImplementedError("real MCP2518FD read not wired yet — run with sim=True")

    def sample(self) -> dict:
        if self.sim:
            t = time.time()
            v = abs(45 + 8 * (t % 7 - 3.5))
            return {
                "STEER_ANGLE": round(15 * (t % 5 - 2.5), 2),
                "BRAKE_PRESSURE": round(max(0, random.gauss(3, 6)), 1),
                "WHEEL_SPEED_FL": round(v + random.gauss(0, 0.2), 2),
                "WHEEL_SPEED_FR": round(v + random.gauss(0, 0.2), 2),
                "WHEEL_SPEED_RL": round(v + random.gauss(0, 0.2), 2),
                "WHEEL_SPEED_RR": round(v + random.gauss(0, 0.2), 2),
                "GAS_PEDAL": round(max(0, random.gauss(20, 8)), 1),
                "CAR_SPEED": round(v, 2),
            }
        # TODO(hardware): drain the bus, decode each frame, return the latest signal snapshot
        return {}
