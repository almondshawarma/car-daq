# Car DAQ

Turning a **2023 Honda Civic Sport Hatchback** into an open-hardware mobile scientific instrument —
logging vehicle dynamics, road quality, RF environment, and air quality on every drive, and publishing
the data. Part of a self-hosted homelab.

## Motivation

The tools to do real science aren't locked inside university labs. A $15 accelerometer produces road-roughness
data that transportation departments collect with $80,000 profilometers; a $25 RTL-SDR captures the same
spectrum as professional analyzers. The instrument is no longer the bottleneck — **building the pipeline and
publishing the data is.** This is the same signal chain (sensor → conditioning → digitization → filtering →
feature extraction → state estimation) that underlies a plasma diagnostic; it just happens to measure a car.
**Open by design** so anyone can build one — federated citizen science.

## What's here

- `hardware/` : KiCad schematics/PCB (the carrier board, then integrated versions), datasheets, wiring.
- `analysis/` : parsers, sensor drivers, the logger, and derived-quantity notebooks (IMU fusion, IRI, CAN decode).
- `docs/` : [`BUILD-GUIDE`](docs/BUILD-GUIDE.md) · [`PI-SETUP`](docs/PI-SETUP.md) (bring-up) · [`SDR-HUB`](docs/SDR-HUB.md) (in-car SDR/hub) · [`ROADMAP`](docs/ROADMAP.md) (ops + data model + projects) · [`THEORY`](docs/THEORY.md) (the physics/math) · BOM.
- `deploy/civic/` : the in-car service stack (Docker) — hub, OpenWebRX, ADS-B, rtl_433, control plane, GPS dashboard.
- `scripts/` : `pi-bootstrap.sh` — idempotent one-shot Pi provisioning (buses, toolchain, gpsd, Tailscale, Docker/SDR).
- `CLAUDE.md` : project + homelab briefing for AI-assisted sessions.

## Background

The vehicle bus is **classic 500 kbit/s CAN** (Honda Bosch B; openpilot-supported, so a `commaai/opendbc` DBC
exists). CAN is read **read-only** and decoded with `python-can` + `cantools`. Sensor fusion (accel + gyro +
mag → attitude via Madgwick/Kalman; GPS + IMU → dead-reckoning) turns raw channels into higher-order
determinations: road roughness (IRI), understeer/oversteer, braking/cornering technique, vibration
spectroscopy, air-quality and RF maps. See `docs/` and the vault `BUILD-GUIDE.md`.

## Status / Next steps

- **Done:** server-side foundation on the Obelisk (InfluxDB `car` bucket, `car_ingest.py`, Grafana dashboard);
  v1 BOM + build ladder speced; CAN bus type verified (classic, not FD).
- **Done:** Pi 5 (`civic`) headless bring-up — GPS (3D fix) + gpsd, I²C/SPI enabled, Tailscale, key-based SSH.
  Fully reproducible via [`docs/PI-SETUP.md`](docs/PI-SETUP.md) + [`scripts/pi-bootstrap.sh`](scripts/pi-bootstrap.sh).
- **Have:** VIOFO A229 Plus dashcam; Pi 5 (4 GB); VK-162 GPS, GY-521 IMU, GY-BME280, MCP2515.
- **Next:** F-M jumpers → breadboard the I²C sensors + MCP2515 CAN tap (Rung 1) → first real drive → the
  integrated logger (Rung 2) → PCB (Rung 4) → enclosure (Rung 5).

## See also

- the homelab (Hyperion curiosity engine's "instrument bridge" consumes DAQ anomalies).
- `commaai/opendbc` (Civic CAN DBC), `commaai/panda` (reference CAN hardware/firmware), sigrok/PulseView.

## License

Software: **MIT** · Hardware: **CERN-OHL-S** · Docs: **CC-BY-SA** (see `LICENSE`).
