---
tags: [car-daq, theory, engineering, gnss, imu, sdr, dsp]
type: reference
ai: open
aliases: ["Car DAQ Theory", "DAQ engineering notes", "how it works"]
---

# Helios Car DAQ — the engineering (how it actually works)

> The physics and math under the hood, so the build is *understood*, not just assembled. Each section:
> what the hardware does, the principle, and the on-board calculation it feeds. Companion to the
> operational [`ROADMAP.md`](ROADMAP.md).

---

## 1. GNSS / GPS — position from time-of-flight

Your **VK-162** is a complete GPS receiver: a u-blox 7 chip + patch antenna. It listens to satellites
~20,200 km up, each carrying an **atomic clock** and broadcasting, on **L1 = 1575.42 MHz**, (a) its own
orbital position (the *ephemeris*) and (b) a precise timestamp, encoded with a satellite-unique
pseudo-random code.

**The core idea — trilateration by travel time.** Radio travels at *c*. If a signal left a satellite at
time `t_sent` and arrived at `t_recv`, the distance is `d = c · (t_recv − t_sent)`. One distance puts you
on a **sphere** around that satellite. Two spheres → a circle. Three → two points (one is absurd, out in
space). So geometrically **three** satellites locate you… *if your clock were perfect.*

**Why you actually need four.** Your receiver's clock is a cheap crystal, not atomic — it has an unknown
**bias** `b`. That's a *fourth unknown* alongside (x, y, z). Four unknowns need four equations, so you need
**≥4 satellites**. The receiver measures four **pseudoranges** (`ρ = c·Δt`, "pseudo" because they're
corrupted by that clock bias) and solves, by least-squares, for position **and** the exact time. A neat
by-product: GPS gives you a near-atomic clock for free — which is why GPS **PPS** (pulse-per-second) is the
gold standard for time-syncing all your other sensors.

- **3D fix (`mode:3`)** = ≥4 sats solved → lat/lon/**alt**. **2D (`mode:2`)** = only 3 → lat/lon, altitude assumed.
- **Error sources:** ionospheric/tropospheric delay (the signal slows in the atmosphere), **multipath**
  (reflections off buildings — the urban-canyon problem), satellite clock/orbit residuals, and **geometry**
  → the next section.
- **Output:** NMEA sentences at 1 Hz — `GGA` (fix + altitude), `RMC` (position + speed + heading),
  `GSA` (which sats + DOP), `GSV` (sats in view). `gpsd` parses these; the JSON `TPV`/`SKY` you see is that.

---

## 2. HDOP — how geometry dilutes precision

**DOP = Dilution of Precision.** It's a dimensionless multiplier that says how satellite *geometry* turns
ranging error into position error:

```
position error  ≈  UERE  ×  DOP
```

where **UERE** (user-equivalent range error) is the per-satellite ranging error (~few metres).

**The intuition.** Picture fixing your position from landmarks. If your landmarks are spread all around the
horizon, the bearings cross at sharp angles → a crisp, tight fix. If they're all bunched in one direction,
the bearings cross at a shallow, glancing angle → a tiny measurement wobble smears your position badly.
Same with satellites: **spread across the sky (high + low, all azimuths) = low DOP (good); clustered
together = high DOP (bad).** Mathematically DOP falls out of the geometry matrix of the least-squares
solve (the diagonal of `(GᵀG)⁻¹`).

- **HDOP** — horizontal (lat/lon). **VDOP** — vertical; almost always worse, because every satellite is
  *above* you (none below), so the vertical geometry is inherently weak — that's why GPS altitude is
  sloppier than horizontal position. **PDOP** — 3D position. **TDOP** — time. **GDOP** — everything.
- **Reading it:** <1 excellent · 1–2 good · 2–5 usable · >5 poor. HDOP 1 with 3 m UERE ≈ **~3 m**
  accuracy; HDOP 5 ≈ **~15 m**. That's why the dashboard shows **sats used/seen + HDOP** — together they
  tell you how much to trust the dot on the map.

---

## 3. The IMU — measuring motion with tiny vibrating silicon

The **GY-521 (MPU-6050)** is a 6-DoF MEMS IMU: a 3-axis accelerometer + 3-axis gyroscope.

- **Accelerometer** — a microscopic **proof mass on silicon springs**. Acceleration displaces it; the shift
  changes a capacitance that's read out as g's. Key subtlety: it measures **proper acceleration**, which
  *includes gravity* — at rest it reads **1 g upward**, not zero. That's a feature: the gravity vector tells
  you which way is down (→ roll & pitch).
- **Gyroscope** — a **vibrating mass exploiting the Coriolis effect**. When the chip rotates, the
  vibration is deflected sideways by the Coriolis force ∝ angular rate; that deflection is measured → **°/s**.
- **The two failure modes you must fuse around:** the accelerometer is *absolutely referenced* (gravity)
  but **noisy** and fooled by real acceleration (braking looks like tilt). The gyro is *smooth* but only
  measures *rate*, so integrating it **drifts** — small biases accumulate without bound.

---

## 4. Sensor fusion — the heart of the on-board math

**Attitude (orientation).** Combine the two IMU sensors so each covers the other's weakness — a
**complementary filter** in one line:

```
angle = α·(angle + gyro·dt)  +  (1−α)·(accel_angle),     α ≈ 0.98
```

The gyro term gives smooth short-term motion; the accelerometer term (gravity) slowly corrects long-term
drift. The grown-up versions — **Mahony / Madgwick** filters — do this in **quaternions** (4-number
orientations that avoid "gimbal lock") and are what you'll run for clean roll/pitch/yaw.

**Position — GPS + IMU dead reckoning via a Kalman filter.** GPS is *absolute* but slow (1–10 Hz) and
*drops* in tunnels/garages. The IMU is *fast* (100+ Hz) but *drifts* (integrating acceleration to position
grows error like t²). A **Kalman filter** fuses them optimally in a **predict → correct** loop:

- **Predict:** between GPS fixes, propagate position/velocity forward using the IMU (dead reckoning).
- **Correct:** when a GPS fix arrives, nudge the estimate toward it, weighted by each source's uncertainty
  (trust GPS more when HDOP is low; trust the IMU more during a GPS dropout).

The result glides smoothly at IMU rate, survives tunnels on inertia, and stays absolutely anchored by GPS.
**This is the single most important calculation on the box** — everything vehicle-dynamics builds on it.

---

## 5. Vehicle dynamics — turning motion into meaning

- **Vehicle-frame g.** The IMU reads in *its own* mounting frame. Rotate its acceleration by the estimated
  attitude, subtract gravity → true **longitudinal** (accel/brake), **lateral** (cornering), **vertical**
  (road) g in the *car's* frame. (This is why rigid, known-orientation mounting matters — a wobble becomes
  fake g.)
- **The friction circle (g-g diagram).** Tire grip is limited by `√(a_lon² + a_lat²) ≤ μ·g`. Plot lateral
  vs. longitudinal g and you get a scatter bounded by a circle of radius ≈ μg — the literal grip limit of
  your car. Pros use exactly this to see how close to the edge a driver is.
- **Road roughness (IRI).** The **International Roughness Index** models a standardized **quarter-car**
  (a sprung mass + tire spring/damper) driven over the road profile, and accumulates suspension travel per
  distance → **m/km**. From your vertical accelerometer + speed you estimate the road input and integrate
  it. This is real transportation science — the same quantity a $80k profilometer reports.
- **Understeer/oversteer.** Compare the **measured yaw rate** (gyro) to the yaw rate a bicycle-model
  *predicts* from steering angle (CAN) + speed. Measured < predicted → understeer (plowing); > → oversteer.

---

## 6. CAN bus — how the car talks to itself

**CAN (Controller Area Network)** is a **differential, broadcast, message-based** bus. Two twisted wires
(**CAN-H / CAN-L**); a bit is encoded as the *voltage difference* between them.

- **Differential = noise-immune.** Both wires pick up the same interference, so taking their *difference*
  cancels it — that's how a car full of electrical noise runs a reliable 500 kbit/s bus.
- **No addresses, just IDs + priority.** Every frame has an **ID**; all nodes hear every frame and keep the
  ones they care about. When two nodes talk at once, **bitwise arbitration** lets the lower ID win
  *without a collision* (dominant vs. recessive bits) — elegant, deterministic priority.
- **Decoding.** A raw frame is just ID + bytes. A **DBC** database maps bit-ranges to physical values
  (e.g. "bits 0–15 of `0x1D0` = wheel speed × 0.01 km/h"). `python-can` + `cantools` + the Civic
  **opendbc** DBC turn frames into steering angle, wheel speeds, brake pressure, etc.
- **Listen-only.** You configure the interface so it can **never transmit** — you sniff the car, you never
  actuate it. Non-negotiable safety.

---

## 7. SDR & DSP — radio in software

An **SDR** replaces fixed radio hardware with an ADC + software. The **RTL-SDR** tunes (via the R820T
mixer) to a center frequency, then **samples I/Q** at ~2.4 MS/s.

- **I/Q sampling.** The signal is captured as complex numbers (**I** = in-phase, **Q** = quadrature =
  90° shifted). Together they encode amplitude *and* phase, which lets you represent a band both *above and
  below* the tuned center — so one capture sees a whole slice of spectrum.
- **Nyquist.** Your sample rate ≈ the bandwidth you can see: 2.048 MS/s → ~2 MHz wide. To capture a signal
  of bandwidth B you must sample at ≥ 2B. (Same law sets your IMU rate — road vibration to ~100 Hz means
  sample ≥ 200 Hz, or you get **aliasing**: fast wiggles masquerading as slow ones.)
- **Decoding (`rtl_433`).** It detects the on/off (**OOK**) or frequency-shift (**FSK**) keying of a burst,
  slices it into bits, matches against ~200 known device protocols, checks the **CRC**, and emits fields.
  TPMS, weather stations, and doorbells are just different protocols on the same physics.

---

## 8. RSSI, path loss & geolocation — the "how far?" math

- **Why signals fade — the inverse-square law.** Power radiates over a growing sphere, so received power
  ∝ 1/r². In decibels, **free-space path loss** `FSPL(dB) = 20·log₁₀(d) + 20·log₁₀(f) + 32.44`. Double the
  distance → −6 dB. **RSSI** (which `-M level` now logs) is your measured received power.
- **Why one receiver can't reliably range.** RSSI → distance *only if* you know the transmit power and the
  environment. You don't: Tx power varies per device, and multipath/obstructions/antenna angle add many dB
  of scatter. So RSSI gives **proximity ranking**, not trustworthy metres.
- **Localization done right:**
  - **TDOA (multilateration).** Several *synchronized* receivers measure **time-difference-of-arrival**;
    each pair defines a **hyperbola** of possible source locations; intersect them → a fix. It's how ADS-B
    networks locate planes. Needs ≥3 receivers — not a one-dongle trick.
  - **Moving-platform estimation (your setup).** Log `RSSI + GPS` as you drive. A fixed transmitter's RSSI
    **peaks at closest approach** then fades; fit a path-loss curve (or take an RSSI-weighted centroid /
    climb the gradient) across many samples to **estimate the source location**. Multiple passes triangulate
    it. This is why pairing RSSI with your GPS track is the whole game — a mobile receiver *is* a moving
    baseline.
  - Instant classifier: a source that stays strong and **moves with you** is on/near your car; one that
    **peaks and fades** is stationary → pin it on the map.

---

## 9. Radiation & counting statistics — the signature science

A Geiger tube: an ionizing particle triggers an avalanche → a countable **pulse**. Pulses/min = **CPM**,
converted to dose (**µSv/h**) by a tube-specific factor (≈ CPM/153 for an SBM-20).

- **It's Poisson.** Radioactive decay is fundamentally *random* — counts follow a **Poisson distribution**,
  whose standard deviation is **√N**. So the *relative* uncertainty on N counts is `1/√N`: 100 counts →
  ±10%, 10,000 counts → ±1%. **Precision costs counts (i.e. time).**
- **The mapping trade-off.** Driving, you can't dwell — so you trade **spatial resolution vs. statistical
  precision**: fast = fine-grained but noisy, slow = smooth but coarse. Real maps average many passes.
- **The physics you'll actually see:** **cosmic-ray flux rises with altitude** (less atmospheric
  shielding), and **geology matters** (granite/uranium-bearing rock reads higher). A drive up an elevation
  gradient is a measurable, plottable experiment — and unmistakably a nuclear-engineering one.

---

## 10. What the Pi computes, at a glance

| When | Calculation | Section |
|---|---|---|
| live | NMEA → fix + HDOP quality gate | 1–2 |
| live | complementary/Madgwick attitude (roll/pitch/yaw) | 3–4 |
| live | Kalman GPS+IMU dead-reckoning (position/velocity) | 4 |
| live | vehicle-frame g, friction-circle point | 5 |
| live | CAN frame → DBC → physical signals | 6 |
| live | OOK/FSK demod → decoded packets + RSSI | 7 |
| batch | RF-source geolocation (RSSI + GPS) | 8 |
| batch | road-roughness / IRI, event scoring | 5 |
| batch | Poisson-smoothed radiation map | 9 |
| offload | CV on video, ML training, anomaly models | ROADMAP §4 |

Every one of these is a lever from raw sensor → *meaning* — the signal chain
(sense → condition → digitize → filter → feature → estimate) that underlies any real instrument,
including the plasma diagnostics you'll build later. This car just happens to be the training rig.
