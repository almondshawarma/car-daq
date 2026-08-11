---
tags: [car-daq, hardware, build-guide, open-hardware]
type: reference
ai: open
aliases: ["Car DAQ Build Guide", "DAQ v1 Build"]
---

# Car DAQ — Build Guide (open-hardware, reproducible)

> Companion to the design notes. Vehicle: **2023 Honda Civic Sport Hatchback** — **classic 500k CAN** (Bosch B harness, no red panda; verified via comma docs/opendbc). This guide takes the project from a breadboard to a documented, reproducible open-hardware instrument.

## Design principles (why this is built the way it is)
- **Open everything.** KiCad (PCB), FreeCAD/OpenSCAD (enclosure), sigrok/PulseView (analysis), SocketCAN + `python-can`/`cantools` + `opendbc` (CAN). Licenses: **CERN-OHL-S** (hardware), **MIT/GPL** (software), **CC-BY-SA** (docs).
- **Reproducible = cheap + universal parts + a flashable image + a full BOM.** The reference build must be buildable by a stranger from the repo alone (that's the citizen-science thesis).
- **Modular.** Qwiic/STEMMA-QT (JST-SH I²C) for solder-free sensor swap; one driver plugin per sensor + a `sensor_manifest.yaml` (same IoC/"design-principle-C" pattern as the homelab connectors).
- **Read-only on the car bus.** Sniff, never actuate (see the safety note in the design notes §10).

## The build ladder (each rung ships a working thing)
1. **Breadboard / dev-board** — one sensor at a time, prove each protocol, watch it on a logic analyzer.
2. **Integration + automation** — all sensors, one logger (per-sensor threads, GPS-PPS timebase), systemd + ignition-sense + rsync to the Obelisk. *"Everything to the server at once."*
3. **Protoboard** — solder breakouts onto perfboard so it survives the car; learn soldering; de-risk before a PCB.
4. **Custom PCB (KiCad)** — schematic → layout → fab (JLCPCB/OSHPark). See "Carrier vs. integrated" below.
5. **Enclosure (3D print)** — FreeCAD/OpenSCAD → **PETG/ASA** (never PLA — it sags in a hot car).
6. **Docs/reproducibility** — Git repo: software, KiCad+gerbers, STLs+print settings, `BOM.csv`, wiring diagrams, interactive HTML BOM, flashable SD image + setup script.

### Rung 4 — do you recreate the modules on the PCB, or socket them?
| Approach | What | When |
|---|---|---|
| **Carrier + headers (socket breakouts)** | PCB is a motherboard of Qwiic ports/headers; modules plug in | **v1 PCB** — fastest, lowest-risk, field-swappable, inherits each breakout's solved analog/RF design |
| **Integrate bare ICs** | actual chips + support circuitry on your board | **v2/mastery** — compact, rigid, teaches the whole design |
| **Hybrid** | integrate mastered digital sensors; keep GPS/SDR as modules | **what real products do** |

Recommendation: **v1 = fully socketed carrier; v2 = hybrid** (integrate the simple I²C sensors, keep GPS/SDR as modules — their RF layout isn't worth respinning).

## v1 carrier-board block diagram (schematic-level spec for KiCad)
```mermaid
flowchart TB
  CAR[Car 12V outlet\n(ignition-switched)] -->|USB-C PD| PWR[45W PD car charger]
  PWR -->|5V/5A| PI[Raspberry Pi 5 4GB\n+ Active Cooler]
  OBD[OBD-II port\npin6=CAN-H pin14=CAN-L] -->|OBD-to-DB9| CANH[Waveshare 2-CH\nISO CAN FD HAT\nMCP2518FD]
  PI ---|SPI + INT/CS GPIO| CANH
  PI ---|I2C bus1 SDA/SCL| QW[Qwiic pHAT / bus]
  QW --- IMU[ISM330DHCX\n6-DoF IMU]
  QW --- BARO[BME280\nT/H/P]
  QW --- RTC[DS3231 RTC]
  GPS[u-blox NEO-M9N] ---|I2C data| QW
  GPS -->|PPS pulse| PI
  PI -->|WiFi/Tailscale| OBELISK[(Obelisk\nInfluxDB car bucket)]
```
This block diagram + the `v1-BOM.csv` in this folder are exactly what you capture in KiCad: each block becomes a schematic symbol, each edge a net. (A binary `.kicad_sch` can't be generated here — this is its definition.)

## Rung-1 breadboard wiring (do this the day the Pi lands)
1. Flash **Pi OS Lite 64-bit** (Raspberry Pi Imager → enable SSH, set hostname/user, WiFi); join the Tailnet; `sudo raspi-config` → enable **I²C, SPI, UART**.
2. **I²C sensors** (solder-free): Pi `GPIO2=SDA`, `GPIO3=SCL`, `3V3`, `GND` → Qwiic-to-jumper cable → daisy-chain IMU → BME280 → RTC → GPS. Verify: `i2cdetect -y 1` → expect **ISM330DHCX 0x6A/6B**, **BME280 0x76/77**, **DS3231 0x68**, **NEO-M9N 0x42**.
3. **GPS PPS**: one wire from the module's PPS pin → a spare GPIO (e.g. `GPIO18`); later use it to discipline the clock (chrony/gpsd).
4. **CAN FD HAT**: mounts on the 40-pin (SPI: `GPIO7-11` + CS/INT). **Header conflict note:** the HAT and I²C both want the header — for the breadboard stage run I²C off the Pi pins (step 2) and just seat the HAT; for the tidy build, stack a Qwiic pHAT on a **tall stacking header**. Bring up CAN: `sudo ip link set can0 up type can bitrate 500000` then `candump can0`. Connect HAT CAN-H/CAN-L → OBD-II pins 6/14 via the OBD-to-DB9 cable.
5. **Ground-truth the bus type** on the real car: frames scroll at 500k ⇒ classic CAN (expected). Decode with `cantools` + the Civic `opendbc` DBC.
6. **Power**: run the Pi from the 12V outlet via the PD car charger (most outlets are ignition-switched). Do a clean `sudo shutdown` for now; permanent ACC-sense + graceful-shutdown is Rung 2-3.

## Full sensor suite (v1 core in bold; rest = expansion)
| Domain | Sensor | Bus | Raw output |
|---|---|---|---|
| Motion | **IMU (ISM330DHCX / BNO085)** | I²C | accel, angular rate, [orientation] |
| Position | **u-blox NEO-M9N + PPS** | I²C/UART | lat/lon/alt, speed, heading, sats, HDOP, PPS |
| Altitude/env | **BME280** (or BME680 +VOC) | I²C | pressure, temp, humidity, [gas] |
| Vehicle | **MCP2518FD + transceiver** | SPI/CAN | all CAN signals (wheel speeds, steer, brake, throttle…) |
| Power | INA226 | I²C | bus voltage, current |
| Air quality | SPS30 (PM), SCD41 (CO₂) | I²C | particulates, CO₂ |
| Light | VEML7700 | I²C | lux |
| Acoustic | I²S MEMS mic (SPH0645) | I²S | audio → FFT |
| RF | RTL-SDR Blog V4 | USB | ADS-B, spectral sweeps, ISM/BLE/WiFi |
| Radiation | Geiger (SBM-20) | GPIO pulse | CPM, µSv/h |
| Time | **DS3231 RTC** | I²C | wall-clock pre-fix |
| Vision | Pi Camera 3 / VIOFO | CSI/USB | frames → CV, Mapillary |

## Modularity, clean/pro, video, data taxonomy
- **Modularity**: Qwiic/STEMMA-QT everywhere; TCA9548A I²C mux for address clashes; locking JST-GH/Molex for power+CAN; driver-plugin-per-sensor + `sensor_manifest.yaml`.
- **Clean/pro**: ground/power pours, decoupling cap per IC, 120Ω CAN termination, fuse + reverse-polarity + load-dump protection on 12V, ESD on external pins, silkscreen labels, test points, one edge for connectors, one unpluggable harness, strain relief, an SSD1306 OLED / status LED, thermal venting, keep the switching regulator away from the SDR.
- **Video shot list**: hook → breadboard first-light → logic-analyzer capture → **`candump` + a decoded steering-angle moving as you turn the wheel** → KiCad→fab→assembly time-lapse → 3D-print→enclosure→install → Grafana filling in → a derived artifact (harsh-brake / IRI / ADS-B / radiation map) → "here's the repo."
- **First-principles data**: 3-axis accel/gyro/mag; lat/lon/alt/speed/heading/PPS; pressure/temp/humidity; every CAN signal; voltage/current; PM/CO₂/VOC; lux; audio; RF spectral power; radiation counts; video frames; wall-clock.
- **Higher-order (fused)**: attitude & true vehicle-frame g (Madgwick/Kalman); GPS+IMU dead-reckoning; road roughness/IRI; understeer/oversteer & slip (wheel speeds + yaw + steer); cornering technique & grip estimate; braking smoothness (brake pressure + jerk); driveline efficiency; vibration spectroscopy (accel-FFT → resonances → Hyperion seed); acoustic road-surface classification; air-quality exposure map; RF environment map; background-radiation map; vehicle-health/predictive maintenance; per-drive digital twin / driver score; vision lane-keeping + Mapillary.

*See the design notes §10 for the CAN stack detail, and the `car-daq-driver-plan.md` Part VII for the server-side architecture.*
