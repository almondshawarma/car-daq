---
tags: [car-daq, pcb, hardware, bom, kicad, sensors]
type: reference
ai: open
aliases: ["Car DAQ PCB BOM", "v1 carrier BOM", "carrier board parts"]
---

# Helios Car DAQ — v1 carrier PCB, parts & rationale

> The parts list for the **Rung-4 v1 carrier board**: a Raspberry Pi 5 HAT that **sockets breakout
> modules** (no fine-pitch chip soldering yet). Design philosophy below is deliberately biased toward
> **maximum raw, time-synchronized data** — because the analysis that makes this project *high-signal for
> estimation / robotics / autonomy / aerospace roles* is **doing the sensor fusion yourself** (Kalman /
> EKF / factor graphs), and you can't fuse data you threw away at the sensor.

## The thesis (why this BOM looks the way it does)

The job-relevant skills this project can demonstrate are: **raw sensor handling, time synchronization,
coordinate frames, calibration (bias/scale/misalignment), and tightly-coupled fusion.** So three rules
drive every choice:

1. **Log raw, not just fused.** Keep the BNO08x's on-chip fusion as a *reference to validate against*, but
   also carry a **high-quality raw IMU** you run your own filter on. "My EKF vs the $10 chip's fusion" is
   the story.
2. **One clock to rule them all.** Every stream timestamped against **GPS PPS**. Fusion is only valid if
   the sensors share a timebase; a disciplined PPS clock is what separates a real estimation project from a
   toy. This is non-negotiable.
3. **Get raw GNSS observables.** Position fixes are cooked; **raw pseudorange / carrier-phase** (RXM-RAWX)
   let you do *tightly-coupled* GNSS-INS — the single most impressive estimation flex here.

## Board concept

The carrier is a **Pi 5 HAT**: a PCB that mounts on the 40-pin header and presents **sockets/connectors**
for the sensor breakouts. You solder **through-hole headers and Qwiic connectors** (beginner-friendly) —
not the sensor ICs themselves. v2 (later) integrates the mastered digital sensors as bare chips.

---

## v1 — design these in now

### Compute + carrier
| Part | Bus | Why |
|---|---|---|
| **Raspberry Pi 5 (4–8 GB)** | — | the brain; the carrier is a HAT on top |
| **Carrier PCB** (HAT form factor, 40-pin) | — | sockets the breakouts; ground plane, decoupling, test points |
| **Stacking 40-pin header** | — | pass-through so the header stays accessible |

### Motion — rich + raw (the core)
| Part | Bus | Role |
|---|---|---|
| **BNO08x** *(have it)* | I²C `0x4B` | on-chip 9-axis **fused reference** — quaternion + linear accel; your ground-truth-ish comparison |
| **ICM-42688-P** | SPI (or I²C) | **the raw IMU star** — very low noise/bias 6-axis, runs 200 Hz–8 kHz. This is what your *own* Kalman filter eats |
| *(alt/higher-end)* ISM330DHCX or ADIS16505 | SPI | industrial-grade raw IMU if budget allows; ADIS is the "serious" tier |

> **Why two IMUs?** Redundancy + diversity is itself a fusion topic, and the raw ICM stream is the substrate
> for the analysis that matters. Run both; compare.

### Magnetometer — dedicated, better than the BNO's
| Part | Bus | Role |
|---|---|---|
| **RM3100** (PNI) | SPI/I²C | geomagnetic-grade, extremely low noise — the "I used a *real* magnetometer" part; ideal for a serious hard/soft-iron calibration writeup |
| *(cheaper alt)* **MMC5983MA** | I²C | still excellent, ~⅓ the price |

> The BNO's internal mag is mediocre and a steel car distorts it badly. A dedicated mag + **your own
> hard/soft-iron calibration** (and cross-checking heading against GPS course) is rich, defensible analysis.

### Environment
| Part | Bus | Role |
|---|---|---|
| **BME280** *(have it)* | I²C `0x76` | temp / **pressure→altimetry & road grade** / humidity |
| **DPS310** *(add, cheap)* | I²C | high-resolution barometer — a cleaner **vertical channel** for fusion than the BME's baro |

### Position + time (the big estimation lever)
| Part | Bus | Role |
|---|---|---|
| **u-blox ZED-F9P** | USB/UART/SPI | dual-band RTK; outputs **raw observables (RXM-RAWX)** → tightly-coupled GNSS-INS + cm-accuracy truth |
| **Multi-band active GNSS antenna** | — | the F9P needs L1/L2; a good antenna is half the performance |
| **PPS wired to a Pi GPIO** | GPIO | the **shared timebase** — discipline every sensor timestamp to it |

> If the F9P's ~$180 stings for v1, the **NEO-M9N + PPS** still gives you PPS timing and clean fixes — but
> plan the F9P upgrade; raw observables are the differentiator.

### Vehicle bus
| Part | Bus | Role |
|---|---|---|
| **MCP2518FD, isolated** (Waveshare 2-CH HAT or the chip) | SPI | CAN-FD + classic 500 kbit; **isolated** protects the Pi. Wheel speeds, steering, pedals, RPM via the Civic DBC. **Listen-only, always.** |

### Power — supercap graceful shutdown (see the dedicated section below)
| Part | Role |
|---|---|
| **Wide-input automotive buck 9–36 V → 5 V/5 A** | survives crank dips + load dumps; feeds the Pi |
| **Supercapacitor bank** (e.g., 3× 10 F 2.7 V in series + balancing) | holds the 5 V rail 30–60 s after ignition-off |
| **Supercap charge/backup controller** (LTC3350 / TPS61088-class, or an ideal-diode + current-limit) | inrush-limited charge, seamless backup handoff |
| **ACC / ignition-sense** → Pi GPIO (divider + TVS/clamp) | tells the Pi "power is leaving" → trigger clean shutdown |
| **Shutdown supervisor daemon** | watches ACC + power-good, `poweroff` on ignition-off before the caps drain |

### Interconnect / board hygiene
- **Qwiic / STEMMA-QT (JST-SH) connectors** for the I²C breakouts (BNO, mag, BME, DPS) — plug-in, no chip soldering, keeps it modular.
- **I²C pull-ups** (sized for the slowed 50 kHz bus + cable length), **decoupling caps** at every module's supply, **series resistors / TVS** on the OBD and ACC lines.
- **Test points** on power rails + each bus, **status LEDs** (power-good, PPS heartbeat), **mounting holes** to HAT spec, **keep-outs** for the Pi's connectors + Active Cooler.

---

## Later — leave headers/footprints/space for these

| Part | Why it's worth it |
|---|---|
| **Geiger counter (SBM-20 tube)** | the **SIGNATURE** stream — background-radiation & **cosmic-ray-vs-altitude** map. Direct nuclear-engineering tie-in; genuinely novel citizen science |
| **BME688** (gas/VOC/air-quality) | makes the environment stream matter *outside* the cabin — urban air-quality transects |
| **PM2.5 particulate sensor** | pairs with BME688 for a real air-quality map |
| **I²S MEMS mic (SPH0645)** | cabin/engine **acoustic** → knock, road-noise, vibration spectroscopy → predictive maintenance |
| **Pi CSI camera (Camera 3)** | road/CV, lane/sign detection; footage local for sync (ROADMAP prefers a Pi-owned cam over the VIOFO's SD) |
| **Battery-backed RTC (DS3231)** | wall-clock when GPS is cold (PPS is primary, RTC is the fallback) |
| **Hall current sensor on the 5 V rail** | power/health telemetry — self-instrumentation |
| **Thermocouples (MAX31855)** | engine-bay / brake temps — motorsport-grade thermal data |

---

## How the supercap graceful-shutdown works (the "power gate")

Ignition-off yanks power mid-write → corrupts the card and kills any in-progress offload. The fix:

```
 car 12 V (ACC-switched) ──► automotive buck ──► 5 V rail ──► Pi 5
        │                         ▲                 │
        └─ ACC-sense ──► GPIO     │            supercap bank ──► holds 5 V ~30–60 s on loss
           (divider+clamp)    charge/backup
                              controller
```

1. Normal running: the buck powers the Pi and **trickle-charges the supercaps** (current-limited so inrush
   doesn't trip the car's fuse).
2. **Ignition-off:** the ACC-sense GPIO goes low → the **shutdown daemon** sees it and runs `poweroff`.
3. The **supercaps hold the 5 V rail** through the ~15–30 s the Pi needs to finish its last sync + unmount
   cleanly. Then it's down safely before the caps drain.

**First-PCB advice on power:** the automotive input is the *harshest, most safety-relevant* part of this
board (load dumps can hit 40 V+; reverse polarity; crank dips). For **v1, seriously consider an off-the-shelf
supercap UPS module** (Juice4Halt-style, or a proven Pi supercap HAT) and just design the **ACC-sense +
shutdown daemon** yourself. Integrate a custom charge/backup circuit in v2 once the rest is proven. Don't
let power design block your first board.

---

## First-PCB guidelines (KiCad)

- **Schematic first, layout second.** Get every net right on paper before you place a single footprint.
- **Reuse known-good footprints.** Pull the breakouts' footprints from the vendor (SparkFun/Adafruit publish
  KiCad libs). A wrong footprint is the #1 first-board killer — *verify every pad against the datasheet*.
- **Socket, don't integrate (v1).** Through-hole headers + Qwiic = beginner-solderable and lets you swap a
  bad module. Save bare-chip SMD for v2.
- **Power & ground discipline:** a solid ground plane, a **decoupling cap next to every chip's supply**, star
  the sensitive analog grounds (mag, IMU) away from switching noise (the buck, the SDR).
- **Run DRC and ERC** until clean. Add **test points** and **silkscreen labels** on everything — future-you
  debugging in a car footwell will thank you.
- **Order from JLCPCB / PCBWay** (cheap, fast). Get the **HAT mechanical outline + mounting holes** exact,
  and respect **keep-outs** for the Pi's ports and the Active Cooler.
- **Design for the environment:** Texas heat + vibration. Rigid mounting (clean IMU data), thermal airflow,
  strain-relief on every off-board cable (OBD, GNSS antenna, power).
- **Iterate cheap.** Your first board *will* have a mistake. Order 5, expect a v1.1. That's normal.

## v1 pin map (net plan)

**Design split:** the I²C bus is throttled to **50 kHz** for the BNO's clock-stretching, so it carries only
the **low-rate** sensors; the **high-rate raw IMU** and **CAN** go on **SPI0** (two chip-selects). GNSS is
on its own **UART** with a hardware **PPS** line to a GPIO — the shared timebase.

| Bus / signal | Pi pin (GPIO) | Connects to |
|---|---|---|
| **I²C1 SDA** | 3 (GPIO2) | BNO08x `0x4B`, BME280 `0x76`, DPS310 `0x77`, RM3100 `0x20` (Qwiic chain) |
| **I²C1 SCL** | 5 (GPIO3) | ” |
| BNO08x INT | 7 (GPIO4) | BNO08x H_INTN |
| BNO08x RST | 11 (GPIO17) | BNO08x NRST (HW reset — done in hardware here) |
| **SPI0 MOSI** | 19 (GPIO10) | MCP2518FD SI + ICM-42688-P SDI |
| **SPI0 MISO** | 21 (GPIO9) | MCP2518FD SO + ICM-42688-P SDO |
| **SPI0 SCLK** | 23 (GPIO11) | ” |
| SPI0 **CE0** | 24 (GPIO8) | MCP2518FD CS (CAN) |
| CAN INT | 22 (GPIO25) | MCP2518FD INT |
| SPI0 **CE1** | 26 (GPIO7) | ICM-42688-P CS (raw IMU) |
| IMU INT | 36 (GPIO16) | ICM-42688-P INT1 |
| **UART TXD** | 8 (GPIO14) | GNSS RX |
| **UART RXD** | 10 (GPIO15) | GNSS TX |
| **PPS** | 12 (GPIO18) | GNSS TIMEPULSE (`pps-gpio` overlay default) |
| **ACC-sense** | 16 (GPIO23) | ignition/ACC line via divider + TVS clamp → shutdown daemon |
| UPS power-good | 18 (GPIO24) | supercap module PG output |
| ID_SD / ID_SC | 27 (GPIO0) / 28 (GPIO1) | HAT+ ID EEPROM (24C32) — optional |
| **+5 V (fed by carrier)** | 2, 4 | supercap buck output powers the Pi through the header |
| **+3.3 V** | 1, 17 | sensor supply |
| GND | 6, 9, 14, 20, 25, 30, 34, 39 | common ground |

**Free for later:** GPIO5/6/12/13/19/20/21/22/26 — e.g. a Geiger pulse on a GPIO interrupt; the camera is
CSI (not GPIO). **Config implications:** enable UART + drop the serial console (for GNSS on GPIO14/15);
`dtoverlay=pps-gpio,gpiopin=18`; `dtoverlay=mcp251xfd` on CE0; ICM via the `inv-icm42600` IIO driver (or
userspace SPI) on CE1; keep `dtparam=i2c_arm_baudrate=50000`.

> **Power caveat:** feeding 5 V into the header (pins 2/4) bypasses the Pi's USB-C input protection — fine
> and common for supercap HATs, but put proper protection (fuse, TVS, ideal-diode, reverse-polarity) on the
> carrier's input, because the car's 12 V is a hostile supply.

## KiCad symbols & footprints — what you actually place

Because v1 **sockets breakouts**, your schematic is mostly **connectors + power + protection + EEPROM** —
you rarely place a sensor IC. Sources:

| Need | Where |
|---|---|
| **Pi 40-pin header** | KiCad built-in `Connector_Generic:Conn_02x20_Odd_Even` (the template has it placed) |
| **Qwiic / STEMMA-QT** (I²C breakouts) | `Connector_JST:JST_SH_BM04B-SRSS-TB_1x04` footprint + `Conn_01x04` symbol, or the **SparkFun KiCad lib** Qwiic part |
| **0.1″ headers** (ICM, CAN, GNSS breakouts) | `Connector_PinHeader_2.54mm` footprints, `Conn_01xNN` symbols — match each breakout's pin order |
| **HAT+ ID EEPROM** | `Memory_EEPROM:24LC32` + SOIC-8 |
| **Passives / protection** | `Device:R`, `Device:C`, `Device:D_TVS`, polyfuse, P-MOSFET (reverse-polarity) |
| **Any bare chip later** (ICM, MCP2518FD, buck) | vendor libs, or **SnapEDA / Component Search Engine / Ultra Librarian** |

**Libraries to add:** [SparkFun-KiCad-Libraries](https://github.com/sparkfun/SparkFun-KiCad-Libraries) (Qwiic +
their breakout footprints) and the [Adafruit-KiCad-Library](https://github.com/adafruit/Adafruit-KiCad-Library)
(STEMMA-QT). The rest is KiCad built-ins.

## Schematic, sheet by sheet

**Sheet 1 — Power & protection** *(the part to get right)*
- 12 V (ACC-switched) input → **polyfuse → reverse-polarity P-FET → TVS clamp** → **automotive buck
  (9–36 V → 5 V/5 A)** → 5 V rail → **supercap UPS** (module, or LTC3350 + cap bank) → Pi header **pins 2/4**.
- **3.3 V**: use the Pi's (pins 1/17) for v1 — simpler than a local LDO.
- **ACC-sense**: 12 V ACC → divider (~10 k / 3.3 k) + 3.3 V clamp → GPIO23. **UPS power-good** → GPIO24.

**Sheet 2 — Pi header + ID**
- Place the 2×20 header; label every net per the pin map above.
- **ID EEPROM** (24C32) on ID_SD/ID_SC (27/28) with pull-ups + WP — optional but tidy.
- **I²C pull-ups** (~2.2–4.7 k) once on the bus; break out SPI, UART, PPS, the control GPIOs.

**Sheet 3 — Sensors & connectors**
- **I²C**: Qwiic connectors (chain, or a Qwiic hub) for BNO / BME / DPS / RM3100.
- **SPI**: a 0.1″ header for the **ICM-42688-P** breakout (MOSI/MISO/SCLK/CE1/INT/3V3/GND).
- **CAN**: MCP2518FD (module on a header, or the chip + an **isolated** transceiver like ISO1042 + isolated
  DC-DC) → OBD connector (CAN-H/L/GND). **Listen-only; 120 Ω termination left un-populated.**
- **GNSS**: a generic **5-pin header — TX / RX / PPS / 3V3 / GND** — that fits *any* u-blox breakout
  (VK-162 leads, NEO-M9N, or ZED-F9P). Reserve it now (see note below).

## What stays off the PCB
- **SDR (RTL-SDR)** and the **GNSS antenna** stay as USB/coax modules — RF wants distance from the digital
  noise and its own placement. The carrier just needs to not fight them.
