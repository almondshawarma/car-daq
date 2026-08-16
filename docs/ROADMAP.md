---
tags: [car-daq, roadmap, architecture, networking, data-model]
type: reference
ai: open
aliases: ["Car DAQ Roadmap", "in-car ops", "civic roadmap"]
---

# Helios Car DAQ — roadmap, in-car ops & data model

> The strategy layer: how the Pi operates *in the car* (networking, offload, power), what data it should
> record and where, how it analyses it, the project catalog, and the path to publishing at
> `daq.amansharmanuclear.com`. The physics/math behind all of it lives in [`THEORY.md`](THEORY.md).

## 1. In-car connectivity

The Pi has **one WiFi radio** → it is a client **or** an AP, not both. Set NetworkManager
`connection.autoconnect-priority` so the right network wins automatically:

| Priority | Network | Purpose |
|---|---|---|
| **highest** | **home WiFi** | on arrival home → Tailscale sync to the Obelisk over the fat pipe |
| second (optional) | **phone hotspot** | in-car internet: live trickle-sync + remote viewing |
| fallback | **`civic` AP** | passenger access when no known network exists |

> ⚠️ **Do not** make the hotspot highest priority — it would cling to your phone in the garage and never
> switch to home WiFi. Home WiFi must win whenever it's in range.

**One-radio choice in the car:**
- **Simplest:** Pi + passengers all join the **phone hotspot** → Pi gets internet (live sync), passengers reach the hub through the hotspot LAN. No AP mode needed.
- **Best:** add a **~$12 USB WiFi dongle** → onboard radio hosts the `civic` AP for passengers **and** the dongle uplinks to the hotspot **simultaneously**.

## 2. Data offload & the power gate

- **Split by size.** Telemetry / decodes / GPS are tiny → **trickle live over the hotspot** so they're home before you park. Video is huge → **waits for home WiFi**.
- **At home:** a NetworkManager dispatcher script fires on joining the home SSID → `rsync` the drive's data + video to the Obelisk over Tailscale.
- **The real gate — power.** Ignition-off cuts the Pi mid-transfer. Fix with a **UPS / super-capacitor HAT**: on power loss, stay up ~1–2 min → finish sync → clean shutdown (also protects the SD from corruption). This is the piece that makes unattended offload trustworthy.
- **Camera:** prefer a **Pi-owned camera** (CSI/USB) — no SD to shuffle, footage is already local for sync + CV. Keep the VIOFO as an independent backup; if you want its clips auto-pulled, wire it to the Pi over USB (mass-storage) + a udev-triggered rsync. Swapping the dashcam's SD into a reader every drive is *not* the move.

## 3. Data model — what to record, and where ("right data, right store")

| Stream | Rate | Store | Why |
|---|---|---|---|
| **Geotagged decodes** (SDR: `{ts, band, model, id, fields, rssi, snr}` + `{lat, lon, speed, heading, hdop}` + `drive_id`) | event | per-drive JSONL/Parquet on disk **+ SQLite table** | high-cardinality IDs → **not** InfluxDB tags; this is the fuel for geolocation, RF maps, TPMS census |
| **Continuous telemetry** (IMU 100+ Hz, GPS, CAN, BME280) | high | raw → per-drive Parquet on disk; **downsampled → InfluxDB `car` bucket** | two rates, two stores; Grafana reads the downsample |
| **Derived events** (harsh brake, hard corner, IRI segment, "TPMS following", RF anomaly) | event | **Ledger (SQLite)** rows + Hyperion seeds | discrete, queryable, feeds the curiosity engine |
| **Per-drive summary** (distance, max-g, unique TPMS, new RF sources, anomalies) | 1/drive | Ledger row + vault note | the human-readable record (like media stubs / daily notes) |

**Tiering:** disk (raw per-drive, rsync home) → InfluxDB (downsampled series) → Ledger (events/catalogs/summaries) → vault + Hyperion (knowledge/investigations).

## 4. Analysis phasing (what runs where)

- **Live on the Pi (cheap):** decode logging, RSSI-peak tracking, "is this TPMS following me?", threshold flags.
- **Per-drive batch on the Pi:** RF-source geolocation (RSSI vs. GPS), road-roughness/IRI, event scoring, catalog dedup.
- **Offload to the Obelisk (RTX 2080):** CV on video, ML training, learned per-route anomaly models, heavy fusion. *Pi captures + light features; Obelisk does the heavy batch* — classic edge/server split.
- **Longer-term intelligence:** per-route baselines → anomaly detection → Hyperion investigations; per-drive digital twin; predictive maintenance.

## 5. Project catalog (feasibility 🟢 now / 🟡 with jumpers or 1 sensor / 🔴 longer-term)

- 🟢 **TPMS traffic census / "ghost cars"** — unique sensor IDs, traffic density, re-spotting the same cars.
- 🟢 **RF pollution map** — `rtl_power` sweeps geotagged → city RF heatmap.
- 🟢 **ADS-B flight log** — every plane overhead layered on your routes.
- 🟢 **Find-the-transmitter hunt** — RSSI + GPS geolocation of a mystery signal.
- 🟢 **NOAA/Meteor satellite images** — decode a live weather-sat photo (needs ~137 MHz QFH/V-dipole).
- 🟡 **Radiation map (SIGNATURE)** — Geiger (SBM-20) + GPS → background-radiation / cosmic-ray-vs-altitude map.
- 🟡 **g-g / friction circle**, **road-roughness (IRI) map**, **driving-score leaderboard**, **CAN reverse-engineering**, **vibration spectroscopy → predictive maintenance**, **GPS+IMU dead-reckoning**.
- 🔴 **Urban heat-island transect**, **cross-lens correlations** (roughness↔heart-rate, radiation↔altitude), **per-route RF anomaly detection**.

## 6. Path to `daq.amansharmanuclear.com`

1. **Recording layer** ✅ — `civic-recorder` (systemd) writes per-drive `track.jsonl` (GPS ~1 Hz) +
   `decodes.jsonl` (RF decodes joined to position) under `~/civic/data/drives/<id>/`; one drive per
   power-on. Live status via `civic-control` `/rec` + a REC badge on the GPS dashboard. *Everything below
   draws from it.* Next: the per-drive processor (step 2).
2. **Per-drive processor** — raw drive → artifacts (GeoJSON, map PNGs, source estimates, summaries).
3. **Aggregate store** — the career dataset: RF-source catalog, road-quality map, TPMS census, radiation map.
4. **Publish app** — render aggregates (reuse the Leaflet/uPlot viewer) + **downloadable open data**.
5. **Go public safely** — **Cloudflare Tunnel** on the Obelisk → the subdomain (no port-forwarding; rest of Helios stays private). **Privacy-scrub first:** geofence out home, fuzz coordinates, publish on delay, keep it aggregate.

## 7. Parts to order (with the jumpers)

- **F-M jumper wires** (Pi header → breadboard) — unblocks the I²C sensors + CAN tap.
- **Broadband scanner antenna** 20–1300 MHz, mag-mount, SMA/BNC + **BNC-female→SMA-male adapter** (chosen over dual-band ham antennas, which miss 315 MHz US TPMS and 1090 MHz ADS-B).
- **UPS / supercap HAT** — graceful shutdown at ignition-off (the offload gate).
- **USB WiFi dongle** — simultaneous AP + hotspot uplink (optional).
- **Geiger counter (SBM-20 tube)** — the signature radiation-mapping sensor.
- **~137 MHz antenna** (QFH or V-dipole) — for NOAA/Meteor satellite images.
- Later: high-endurance µSD or NVMe HAT (continuous-write durability), Pi Camera 3.
