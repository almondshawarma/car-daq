# analysis/ — capture, logging, import, derive

The software side of the DAQ. Modular by design (one driver per sensor, declared in a
manifest — the same IoC pattern as the Helios connectors), and it emits the **exact trip
schema the Helios ingester (`car_ingest.py`) reads**, so the whole pipeline is coherent:

```
sensors ─▶ drivers/ ─▶ logger/ ─▶ trips/<ISO>/{imu,gps,obd,can,env}.csv + session.json
                                        │
phone export ─▶ ingest/car_import.py ───┘   (same trip schema)
                                        │
                                  logger/upload.py  ── rsync ▶ Obelisk ▶ car_ingest.py ▶ InfluxDB `car`
```

## Layout
- `drivers/` — one `SensorDriver` per sensor (`base.py` = the contract). Add a sensor by
  dropping a module here + a line in `sensor_manifest.yaml` + registering it in `drivers/__init__.py`.
- `logger/` — `logger.py` (manifest-driven, thread-per-sensor, common timebase), `trip.py`
  (writes the `car_ingest.py` schema + computes `session.json`), `upload.py` (rsync to Obelisk).
- `ingest/` — `car_import.py`: phone capture (Sensor Logger / phyphox) → a trip folder. The
  interim path until the Pi rig exists.
- `derive/` — higher-order determinations from fused streams (`attitude.py`, `iri.py`, …).
- `data/raw/` — local captures (git-ignored).

## Try it now (no hardware)
```bash
pip install -r ../requirements.txt          # needs pyyaml (+ numpy/scipy/pandas)
python -m analysis.logger.logger --sim --duration 20
# -> writes analysis/data/raw/<ISO>/ with imu/gps/can/env csv + session.json
```
Run it from the repo root (`car-daq/`) so `analysis` imports as a package.

## On the car Pi
```bash
pip install -r analysis/requirements-pi.txt   # Pi-only deps (Blinka, python-can, …)
# wire each driver's real read (search TODO(hardware)), then:
python -m analysis.logger.logger --out /home/pi/trips
python -m analysis.logger.upload --dir /home/pi/trips --delete-after
```

## Schema contract (must match car_ingest.py)
`imu.csv` `ts,ax,ay,az,gx,gy,gz` · `gps.csv` `ts,lat,lon,alt_m,speed_kph,heading,sats,hdop`
· `obd.csv` `ts,speed_kph,rpm,…` · `session.json` summary. `ts` = Unix epoch seconds (UTC).
IMU axes are vehicle-frame (ax=longitudinal, ay=lateral, az=vertical) — calibrate the mount
rotation in `derive/attitude.py`.
