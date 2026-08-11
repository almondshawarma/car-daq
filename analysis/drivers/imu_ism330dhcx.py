"""IMU — STMicro ISM330DHCX (6-DoF accel+gyro), I2C/Qwiic. Emits the `imu` stream.
Axis mapping is vehicle-frame: ax=longitudinal (forward+), ay=lateral, az=vertical.
Mount the board so this holds, or apply a rotation in derive/attitude.py."""
from __future__ import annotations
import math
import random
import time
from .base import SensorDriver

G = 9.80665


class ISM330DHCX(SensorDriver):
    name = "imu_ism330dhcx"
    stream = "imu"
    rate_hz = 50.0

    def open(self):
        if self.sim:
            return
        # TODO(hardware): via Adafruit Blinka + adafruit_lsm6ds.ism330dhcx
        #   import board, busio; from adafruit_lsm6ds.ism330dhcx import ISM330DHCX as Dev
        #   self._dev = Dev(busio.I2C(board.SCL, board.SDA), address=self.cfg.get("address", 0x6A))
        #   set accel/gyro data-rate + range from cfg
        raise NotImplementedError("real ISM330DHCX read not wired yet — run with sim=True")

    def sample(self) -> dict:
        if self.sim:
            t = time.time()
            return {  # gentle driving-like motion + gravity on vertical
                "ax": round(1.5 * math.sin(t * 0.7) + random.gauss(0, 0.05), 4),
                "ay": round(2.0 * math.sin(t * 0.4) + random.gauss(0, 0.05), 4),
                "az": round(G + random.gauss(0, 0.15), 4),
                "gx": round(random.gauss(0, 0.5), 4),
                "gy": round(random.gauss(0, 0.5), 4),
                "gz": round(8.0 * math.sin(t * 0.4) + random.gauss(0, 0.5), 4),
            }
        # TODO(hardware): a = self._dev.acceleration; g = self._dev.gyro (rad/s -> deg/s)
        return {}
