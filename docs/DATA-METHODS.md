# Making the data mean something — the math & methods

*A from-first-principles walkthrough of every transform between "a phone in a cupholder" and
"calibrated vehicle telemetry in a database." Written to actually teach the ideas, not just
document the code. Companion to `analysis/` and `BUILD-GUIDE.md`.*

The whole project is one classic chain — the same one behind a plasma diagnostic or a
radio telescope:

```
physical quantity → sensor → digitization → time-stamping → coordinate transform
    → calibration → filtering → feature extraction → state estimation → storage/query
```

Two ideas dominate everything below, so start here:

1. **Coordinate frames.** A sensor measures in *its own* frame, which is almost never the
   frame you care about. Half the work is rotating between frames.
2. **Time.** Independent sensors sample on independent clocks at different rates. A shared,
   trustworthy timebase is what lets you *fuse* them. Get time wrong and nothing else matters.

---

## 1. Coordinate frames

Three frames matter here:

- **Sensor/body frame** — the phone's axes (X out the side, Y out the top, Z out the screen).
  Fixed to the device, whatever way it's lying.
- **Vehicle frame** — forward / left / up, fixed to the car. This is what "longitudinal g,"
  "lateral g," "understeer" are defined in.
- **World/navigation frame** — North/East/Down (or lat/lon/altitude). What GPS reports.

The accelerometer gives you acceleration in the **body** frame; you want it in the **vehicle**
frame. The rotation between them is a fixed 3×3 matrix **R** (fixed because the phone doesn't
move *relative to the car* during a drive). Finding R is "mount calibration" (§5) — the single
most important transform in the pipeline. A rotation matrix is orthonormal (`Rᵀ = R⁻¹`, its
rows are perpendicular unit vectors), which is why it preserves lengths and angles: a 0.5 g
event is 0.5 g in every frame; only its *components* move between axes.

**Why not just integrate acceleration to get position/velocity?** Because integration
compounds error: a tiny constant accelerometer bias `b` becomes a velocity error `b·t` and a
position error `½b·t²`. After 60 s a 0.01 m/s² bias is ~18 m of drift. This is *dead
reckoning* and it always diverges — which is exactly why you fuse it with an absolute
reference (GPS) that doesn't drift but is noisy and slow. That complementary pairing is the
heart of navigation (§8).

---

## 2. Time: the shared clock

- **Epoch seconds (Unix time)** — one number: seconds since 1970-01-01 UTC. No time zones, no
  DST, monotonic-ish, trivially subtractable. Every `ts` in this project is epoch seconds UTC.
  (Storage as UTC, display in local time, is the universal discipline — the car's clock is UTC.)
- **Relative vs absolute time.** phyphox logs `Time (s)` *since the experiment started*, and
  puts the absolute start in `meta/time.csv`. So `epoch = start_system_time + Time`
  (`car_import._phyphox_t0`). Always keep the absolute anchor; relative-only time can't be
  fused with anything else.
- **Sample rates differ.** On this drive: accel ≈ 33 Hz, gyro ≈ 30 Hz, GPS ≈ 1 Hz, magnetometer
  ≈ 30 Hz. You never assume row *i* of one file lines up with row *i* of another — you align by
  **timestamp** (§4).
- **Clock discipline (the pro move).** GPS satellites carry atomic clocks; a GPS receiver's
  **PPS** (pulse-per-second) output is accurate to ~nanoseconds. Feeding PPS to the Pi (via
  `chrony`/`gpsd`) disciplines the system clock to UTC, so *every* sensor's timestamp is
  trustworthy to the microsecond. That's why the BOM insists on a GPS with a PPS pin. The
  phone (NTP-synced, ~1 s) and the dashcam (GPS-disciplined) agreeing to ~a second is why we
  can align them by UTC at all (§9).
- **What the rig's clock actually does.** In practice the Pi's clock often isn't right yet when a
  drive starts, and sometimes it corrects itself partway through:

  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="img/clock-offsets-dark.svg">
    <img src="img/clock-offsets-light.svg" alt="Dot chart on a log scale of the gap between GPS time and the Pi's clock at the start of
    each of 84 drives, August to November 2026. 42 are within a minute and 42 are more than a minute off, some by over ten days.
    Twelve drives have a line showing the clock jumped partway through.">
  </picture>

  GPS time (`ts`) comes from the satellites, so it is always right. The Pi's own clock (`t_log`, and the IMU's `t`) is the one
  that's wrong. That's why `publish/trip_to_drive.py` joins IMU readings to GPS fixes on the Pi's clock, where both are wrong by
  the same amount, and never across the two clocks.

---

## 3. From phyphox export to the trip schema

phyphox exports one CSV per sensor (`Accelerometer.csv`, `Gyroscope.csv`, `Location.csv`, …),
each `Time(s), X, Y, Z` in SI units, plus `meta/time.csv`. We normalize into a canonical
**trip schema** the server ingester reads (`imu.csv`, `gps.csv`, `session.json`; all `ts` in
epoch seconds). One canonical internal format + a thin adapter per source (phyphox, Sensor
Logger, the Pi rig, …) is the same inversion-of-control pattern as the rest of the homelab: sources
never know about storage. Unit conversions applied:

- gyro **rad/s → deg/s** (`× 180/π`) — the ingester's convention.
- GPS speed **m/s → km/h** (`× 3.6`).
- acceleration stays **m/s²**; g-force is `a / g₀` with `g₀ = 9.80665 m/s²`.

We keep the *raw* accelerometer (gravity included), not phyphox's "Linear Accelerometer"
(gravity removed), on purpose: with gravity in, the vertical channel reads ≈ 1 g at rest,
which is the convention the derived-g math and the server expect.

---

## 4. Merging two time series (accel + gyro)

The IMU CSV needs accel and gyro on the *same* rows, but they were sampled on different
clocks. For each accelerometer sample we take the gyro sample **nearest in time**. Naively
that's O(n·m) (for each of 26 k accel rows, scan 24 k gyro rows ≈ 640 M comparisons). Because
both series are sorted, a **two-pointer merge** does it in O(n+m): advance the gyro pointer
while the *next* gyro sample is closer to the current accel time than the current one
(`car_import._merge_nearest`). Nearest-neighbor is the cheap choice; linear interpolation
between the two bracketing gyro samples is the more accurate one (a good upgrade). This is a
tiny instance of **resampling** — putting asynchronous streams on a common time grid — which
you do constantly in multi-sensor work.

---

## 5. Mount calibration — solving R (the centerpiece)

The phone sits at some unknown orientation, so its X/Y/Z aren't forward/left/up. We recover
the fixed rotation **R** (body → vehicle) from the drive itself, using two physical anchors
(`derive/attitude.py:auto_calibrate`):

**(a) "Up" from gravity.** While the car is stationary (we detect this as the initial segment
where GPS speed ≈ 0), the accelerometer reads *only* gravity. Its average, normalized, is the
unit vector pointing **up** in the body frame:

```
u = mean(a_stationary) / |mean(a_stationary)|
```

Averaging is a crude low-pass filter — it beats down zero-mean vibration/noise so the ~1 g DC
component (gravity) dominates. That single vector already fixes two of three rotational
degrees of freedom (roll & pitch): we now know which way is up.

**(b) "Forward" from acceleration.** The remaining freedom is heading (yaw): which horizontal
direction is *forward*? When the car speeds up or slows in a straight line, its horizontal
acceleration lies along the forward axis. So:
  1. Remove the vertical part of every sample: `a_h = a − (a·u)·u` (project onto the horizontal
     plane — subtract the component along `u`).
  2. Keep only **straight** moments where the car is **changing speed**: small yaw rate
     (`|gz| < 12°/s`, so we're not cornering) **and** `|dv/dt| > 0.5 m/s²` (from the GPS speed,
     differentiated). Turns would contaminate "forward" with lateral acceleration.
  3. Braking accelerates *backward*, so we sign-flip by the sign of `dv/dt` — now accel and
     brake events both point "forward" — and average:
     `f = mean( a_h · sign(dv/dt) )`, then re-orthogonalize (`f ← f − (f·u)u`) and normalize.

**(c) "Left" completes the frame.** `l = u × f` (cross product → the third perpendicular axis).
The rows `[f, l, u]` form **R**, and vehicle-frame acceleration is `R·a`. At rest `a ≈ g₀·u`,
so `R·a ≈ (0, 0, g₀)` → gravity lands cleanly in the vertical channel, exactly as intended.

On your real drive R was solved from 486 stationary + 8547 straight-driving samples; the phone
was tilted only 4.8°, but the *heading* correction still mattered — longitudinal g rose 0.32 →
0.43 g (braking that had been leaking into the lateral axis moved to where it belongs), and
gravity-induced false "harsh corners" dropped 52 → 34. **The GPS-derived numbers (distance,
speed) never change with calibration — they don't depend on the phone's orientation.** That
invariance is a good sanity check.

*Limitation / next step:* this recovers a *constant* R (good, because the mount is fixed). It
does **not** track orientation over time; for that you fuse gyro + accel with a **complementary
filter** or a **Kalman/Madgwick** filter (§8, stub in `attitude.complementary`).

---

## 6. Derived quantities

- **g-forces:** `long_g = ax/g₀`, `lat_g = ay/g₀`, `vert_g = az/g₀` (in the *vehicle* frame,
  post-R). Done in the server ingester so raw stays raw.
- **Jerk** = the time-derivative of acceleration, `j = d(long_g)/dt ≈ Δg/Δt` (finite
  difference). Jerk is what passengers actually feel as "harsh" — smoothness is low jerk. We
  report **RMS jerk** `√(mean(j²))` as a single smoothness scalar for the trip.
- **Harsh events:** threshold crossings — `long_g < −0.4 g` (hard brake), `|lat_g| > 0.4 g`
  (hard corner). Thresholds are blunt but interpretable; tune in `logger/trip.py`.
- **Distance:** great-circle **haversine** between consecutive GPS fixes (the Earth is a sphere
  at this scale): `d = 2R·asin√(sin²(Δφ/2) + cosφ₁cosφ₂sin²(Δλ/2))`, summed. Simple Euclidean
  on lat/lon degrees would be wrong (a degree of longitude shrinks with latitude).

---

## 7. The magnetometer, and reading an anomaly like a scientist

A magnetometer reports the local magnetic field vector **B** (µT). Earth's field is ~25–65 µT.
Your drive's median |B| was a healthy 54 µT; the anomaly at t = 476.8 s hit **1741 µT — ~32×**.

The investigation is a template for any anomaly (`scratchpad` analyses, generalizable):
1. **Magnitude, not axis.** Compute `|B| = √(Bx²+By²+Bz²)`. A *turn* rotates the field between
   axes but leaves |B| constant, so a magnitude spike is a real field change, not motion.
2. **Baseline & scale.** Median 54 µT (Earth-like) rules out a magnetic phone mount (which
   would peg the whole trace high). The spike is 32× baseline → something strongly ferrous or
   current-carrying, and *close* (field falls as 1/r for a wire, 1/r³ for a dipole).
3. **Correlate with the other sensors.** At the peak the **gyro read ~1°/s (going straight)**
   and the car was decelerating 63→47 km/h — so it was **not** the turn you remembered (that's
   the arbiter: the gyro says straight). The railroad crossing 38 s earlier barely moved the
   needle (96 µT). Across the drive, spikes don't track turns → not the car's power-steering
   either. Conclusion: a **localized external source** at that spot (a big steel plate / vault
   in the road, a bridge deck, or a large vehicle pulled up close) while approaching the
   intersection. To *prove* it: sync the dashcam (§9) and look at that exact frame.

The lesson: **magnitude first, correlate second, let the independent sensor arbitrate, then go
to ground truth (the video).** That's the instrument-bridge loop.

---

## 8. Standard techniques for data like this (the toolbox)

- **Sensor fusion / complementary filter.** Combine a fast-but-drifting sensor (gyro) with a
  slow-but-stable one (accel/GPS): `θ = α(θ_prev + gyro·dt) + (1−α)·θ_accel`. High α trusts the
  gyro short-term, the `(1−α)` term pulls out long-term drift. The Kalman filter is the
  optimal, uncertainty-weighted generalization (it tracks how much to trust each source);
  Madgwick/Mahony are cheap quaternion fusions popular on microcontrollers.
- **Coordinate transforms** (rotation matrices, quaternions, Euler angles). Quaternions avoid
  *gimbal lock* (Euler angles degenerate when two axes align) and are what real attitude code
  uses.
- **Resampling & interpolation** onto a common time grid before fusing (§4).
- **Filtering.** Low-pass to kill vibration/noise; **band-pass** to isolate a band of interest
  (road roughness / IRI lives in a ride-relevant band ~0.5–30 Hz — `derive/iri.py`); mind
  **aliasing** (sample ≥ 2× the highest frequency you care about — Nyquist).
- **Calibration.** Every sensor has bias + scale error. Accel/gyro: bias from a still period,
  scale from known references. Magnetometer: **hard-iron** (a constant offset from nearby
  permanent magnetization — subtract it) and **soft-iron** (the ellipsoid distortion — a 3×3
  correction); you solve both by rotating the sensor through all orientations and fitting a
  sphere/ellipsoid.
- **Outlier/event detection.** Threshold, z-score, or windowed-RMS (as in IRI and the harsh-
  event counters).
- **Provenance & schema.** Fixed column contracts, epoch-UTC timestamps, raw-kept-separate-
  from-derived, idempotent ingest. Boring, and the reason the data is trustworthy months later.

**Pitfalls that bite everyone:** integrating acceleration for position (drift, §1); clock skew
between devices (align by a shared absolute clock); aliasing from under-sampling; treating
lat/lon as Euclidean; forgetting that phone "Accelerometer" may or may not include gravity;
and losing the absolute time anchor on relative-timestamped exports.

---

## 9. The dashcam video format — not EXIF

A common misconception: the GPS is **not** EXIF. EXIF is a still-image metadata standard; a
video is a time series, so dashcams **interleave binary telemetry packets into the MP4's data
stream**, one per second, alongside the video frames. Formats are vendor-specific:

- **Novatek `freeGPS`** — VIOFO (your A229) and many budget dashcams on Novatek SoCs. Each
  packet is literally tagged `freeGPS ` and, at fixed byte offsets, carries little-endian
  int32 `hour/min/sec/year/month/day`, an `A`/N-S/E-W status triple, then latitude & longitude
  as float32 in **NMEA `ddmm.mmmm`** form (degrees×100 + decimal minutes; convert with
  `deg = ⌊v/100⌋ + (v mod 100)/60`), then speed in **knots**. `viofo_gps.py` mmaps the file,
  finds every `freeGPS`, and unpacks these fields — pure stdlib, no external tools. Verified on
  your drive: 752 fixes at 1 Hz, positions matching phyphox, max speed 74.3 vs 74.6 km/h.
- **Other cams:** GoPro uses **GPMF** (GPS + full IMU, documented); Garmin/Nextbase/Blackvue
  differ; some emit a **subtitle (SRT) track** of GPS you can read directly. The universal
  fallback is **`exiftool -ee`** (extract-embedded), which knows most of these.

**Why it's the key to the video overlay + map:** each `freeGPS` packet is **UTC-timestamped**
(GPS-disciplined). phyphox is UTC-timestamped too (via `meta/time.csv`). So the two align on
one clock — you find the offset (your dashcam started 21 s before phyphox) and now every video
second maps to a sensor timestamp. That mapping is what lets you overlay calibrated g-force /
speed / the magnetometer moment onto the footage, and drives the click-a-spot-see-the-video
map. (On the Pi rig this is free — GPS/IMU/CAN already share the PPS clock — so the dashcam-GPS
trick is the clever *interim* bridge.)

---

## Further reading

- Titterton & Weston, *Strapdown Inertial Navigation Technology* (the bible for body↔nav frames + IMU integration).
- Madgwick (2010), *An efficient orientation filter for IMUs and MARG sensor arrays*.
- ISO 13473 / the quarter-car model, for how IRI is really computed.
- NMEA 0183 (GPS sentence formats); the `commaai/opendbc` DBCs (CAN signal definitions).
