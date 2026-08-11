"""Driver registry + manifest loader. `load_from_manifest()` reads sensor_manifest.yaml
and instantiates the enabled drivers — so the logger includes exactly what's declared
(and plugged in), nothing hard-coded."""
from __future__ import annotations
import importlib
from .base import SensorDriver

# name -> "module:ClassName"
REGISTRY = {
    "imu_ism330dhcx": "analysis.drivers.imu_ism330dhcx:ISM330DHCX",
    "gps_neo_m9n":    "analysis.drivers.gps_neo_m9n:NeoM9N",
    "baro_bme280":    "analysis.drivers.baro_bme280:BME280",
    "can_mcp2518fd":  "analysis.drivers.can_mcp2518fd:MCP2518FD",
}


def _resolve(spec: str):
    mod, cls = spec.split(":")
    return getattr(importlib.import_module(mod), cls)


def make(name: str, **cfg) -> SensorDriver:
    if name not in REGISTRY:
        raise KeyError(f"unknown driver {name!r}; known: {sorted(REGISTRY)}")
    return _resolve(REGISTRY[name])(**cfg)


def load_from_manifest(manifest: dict, sim: bool = False) -> list[SensorDriver]:
    drivers = []
    for entry in manifest.get("sensors", []):
        if not entry.get("enabled", True):
            continue
        name = entry["driver"]
        cfg = {k: v for k, v in entry.items() if k not in ("driver", "enabled")}
        cfg["sim"] = sim
        drivers.append(make(name, **cfg))
    return drivers
