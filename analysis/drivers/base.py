"""Sensor-driver contract (design-principle-C / IoC — the same pattern as the homelab
connectors). One driver per sensor; each is a `SensorDriver` subclass that knows how to
open its bus and `sample()` its signals. Drivers NEVER touch storage or timing — the
logger owns the trip folder, the common timebase, and per-sensor scheduling.

Key rule: a driver's `sample()` keys ARE the CSV columns for its `stream`. For the
streams the homelab ingester (`car_ingest.py`) reads, emit exactly these keys:
    imu : ax, ay, az, gx, gy, gz            (m/s^2, deg/s; ax=longitudinal, ay=lateral, az=vertical)
    gps : lat, lon, alt_m, speed_kph, heading, sats, hdop
    obd : speed_kph, rpm, throttle_pct, engine_load_pct, coolant_c, control_module_v, ...
    can : <decoded opendbc signal names>    (extension stream; extend car_ingest to read it)
    env : temp_c, humidity_pct, pressure_hpa, ...
"""
from __future__ import annotations
from abc import ABC, abstractmethod


class SensorDriver(ABC):
    name: str = "sensor"        # unique key; must match an entry in sensor_manifest.yaml
    stream: str = "imu"         # which trip CSV this feeds: imu|gps|obd|can|env
    rate_hz: float = 25.0       # default target sample rate (overridable via manifest)

    def __init__(self, **cfg):
        self.cfg = dict(cfg)
        self.rate_hz = float(cfg.get("rate_hz", self.rate_hz))
        self.sim = bool(cfg.get("sim", False))   # simulation mode: emit plausible fake data

    def open(self) -> None:
        """Acquire bus handles / configure the device. Override on real hardware."""
        return None

    @abstractmethod
    def sample(self) -> dict:
        """Return {signal: float, ...} for one tick, or {} to skip this tick."""
        raise NotImplementedError

    def close(self) -> None:
        return None

    @property
    def period(self) -> float:
        return 1.0 / self.rate_hz if self.rate_hz > 0 else 0.0

    def __repr__(self):
        return f"<{type(self).__name__} name={self.name!r} stream={self.stream!r} {self.rate_hz}Hz>"
