"""Environment — Bosch BME280 (temp/humidity/pressure), I2C/Qwiic. Emits the `env`
stream. Pressure gives a barometric altitude to cross-check GPS altitude."""
from __future__ import annotations
import random
from .base import SensorDriver


class BME280(SensorDriver):
    name = "baro_bme280"
    stream = "env"
    rate_hz = 1.0

    def open(self):
        if self.sim:
            return
        # TODO(hardware): adafruit_bme280 over I2C at self.cfg.get("address", 0x76)
        raise NotImplementedError("real BME280 read not wired yet — run with sim=True")

    def sample(self) -> dict:
        if self.sim:
            return {
                "temp_c": round(24 + random.gauss(0, 0.2), 2),
                "humidity_pct": round(45 + random.gauss(0, 1), 1),
                "pressure_hpa": round(1013 + random.gauss(0, 0.3), 2),
            }
        return {}
