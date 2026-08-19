"""GNSS — u-blox NEO-M9N, over I2C (u-blox DDC) or UART NMEA. Emits the `gps` stream.
The PPS pin should be wired to a GPIO and fed to chrony/gpsd to discipline the clock
(that's what makes every sensor's `ts` trustworthy to the microsecond)."""
from __future__ import annotations
import random
import time
from .base import SensorDriver


class NeoM9N(SensorDriver):
    name = "gps_neo_m9n"
    stream = "gps"
    rate_hz = 5.0

    def open(self):
        if self.sim:
            self._lat, self._lon = 30.6, -96.3   # College Station, TX area (city-level sim seed)
            return
        # TODO(hardware): pyubx2/pynmea2 over serial.Serial(self.cfg["port"], baud) OR
        #   ublox I2C. Parse NAV-PVT / RMC+GGA -> lat/lon/alt/speed/heading/sats/hdop.
        raise NotImplementedError("real NEO-M9N read not wired yet — run with sim=True")

    def sample(self) -> dict:
        if self.sim:
            self._lat += random.gauss(0, 2e-5)
            self._lon += random.gauss(0, 2e-5)
            return {
                "lat": round(self._lat, 7), "lon": round(self._lon, 7),
                "alt_m": round(95 + random.gauss(0, 1), 2),
                "speed_kph": round(abs(45 + random.gauss(0, 8)), 2),
                "heading": round(random.uniform(0, 360), 1),
                "sats": random.randint(8, 14), "hdop": round(random.uniform(0.6, 1.4), 2),
            }
        return {}
