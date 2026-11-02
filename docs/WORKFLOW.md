# Workflow — from a drive to the viewer

How a drive becomes calibrated, ingested, viewable data. Two eras: the **phone era** (now,
until the Pi rig exists) and the **Pi era** (later, mostly automatic). Both land in the same
trip schema and the same Trip Viewer.

---

## Phone era (current) — one command

You need: **phyphox** on your phone (logging Accelerometer + Gyroscope + Magnetometer +
Location together) and, optionally, the **VIOFO dashcam** footage.

1. **Drive.** Start the phyphox experiment, mount the phone, drive. Stop + export as
   **CSV (comma, decimal point)** → a `.zip`. (Set accel/gyro to **~100 Hz**; see "Capture
   settings" below.)
2. **Pull the dashcam SD** (optional) → a folder of `*F/I/R.MP4` segments.
3. **Run one command** (in WSL, from the repo root):
   ```bash
   ./process_drive.sh "My Drive.zip" /path/to/dashcam_folder
   ```
   …and open **http://<obelisk>:8096**.

### What `process_drive.sh` does
| step | action | tool |
|---|---|---|
| 1 | phyphox `.zip` → a trip folder; solve the phone→vehicle **mount rotation** and rotate the g's; carry the **magnetometer** through | `analysis/ingest/car_import.py` |
| 2 | decode the dashcam's embedded **GPS** track; transcode the 4K originals → small **480p H.264 proxy** segments + a seek manifest | `analysis/ingest/viofo_gps.py` + dockerized ffmpeg |
| 3 | **rsync** the trip (data + proxy + manifest) to the Obelisk | `rsync` |
| 4 | **ingest** → InfluxDB `car` bucket + Ledger `car_trip` | `ingesters/car_ingest.py` (on the Obelisk) |
| 5 | **archive** the 4K originals out of the repo into `../capture_files/footage/<trip>/` | `mv` |

Requirements in WSL: `python3` (+ `numpy` for calibration — without it, g's stay phone-frame),
`docker` (the ffmpeg transcode), `rsync`, `ssh`. Config via env: `HELIOS_HOST`, `HELIOS_TRIPS`,
`HELIOS_FOOTAGE`, `HELIOS_FFMPEG_IMG`.

### Running the pieces by hand
```bash
python -m analysis.ingest.car_import "Drive.zip" --app phyphox --out analysis/data/raw   # + --no-calibrate
python -m analysis.ingest.viofo_gps "footage/*F.MP4" -o drive                             # GPS -> gpx + csv
python -m analysis.logger.logger --sim --duration 20                                      # the Pi logger, no hardware
```

---

## The proxy workflow (why video doesn't bloat anything)

VIOFO records **4K H.264** (~150 MB/min). We never put that on the server or in git:

- **4K originals → cold storage** (`Car DAQ/capture_files/footage/<trip>/`), for editing/evidence.
- **480p H.264 proxy → the server** (`trips/<id>/video/seg_NN.mp4`), just for the viewer — one
  drive shrank **1.94 GB → 25 MB** (~78×).
- **Segment-based, not concatenated**, so each segment keeps its GPS-derived UTC start and the
  map↔video sync stays exact.
- Retention is tiered: raw prunes on a rolling window, event clips are permanent, sensor data
  is forever.

---

## Data model

A **trip folder** (`trips/<ISO-session>/`) — the canonical unit both eras produce:
```
imu.csv   ts,ax,ay,az,gx,gy,gz         (vehicle-frame after calibration; m/s², deg/s)
gps.csv   ts,lat,lon,alt_m,speed_kph,heading,sats,hdop
mag.csv   ts,mx,my,mz                  (µT — magnetometer)
session.json   {distance_km, max_speed_kph, max_lat_g, max_long_g, rms_jerk, harsh_*}
dashcam.csv    ts,utc,lat,lon,speed_kph          (dashcam GPS)
video/seg_NN.mp4  + video_manifest.json          (480p proxies + seek map)
```
`ts` = Unix epoch seconds UTC — the one clock everything (incl. the video) syncs on. The math
behind the calibration / g's / |B| is in `DATA-METHODS.md`.

Where things live:
- **Repo** (`car-daq/`): all code — `analysis/` (import, logger, derive), `viewer/`, `process_drive.sh`, `docs/`.
- **Obelisk** (`/mnt/data/helios/car/`): `trips/` (ingested trips + proxies), landing dirs.
- **Cold storage** (`Car DAQ/capture_files/footage/`): 4K originals, archived per trip.

---

## The Trip Viewer (`:8096`, homepage tile "Car DAQ")

Map (GPS track) + telemetry chart + dashcam video, all locked to one clock:
- **Play** / **speed slider** (0.25–8×) — the dot, chart cursor, and video move together.
- **Click the map** or **click/tap a point on the chart** → everything snaps to that instant.
- **Toggle series** via the legend (long/lat/vert g, yaw, speed, **field µT**); **normalize** rescales
  the *currently shown* series (it no longer re-enables ones you turned off).
- **🎬 dashcam** toggle — hide the video panel (map goes full-width); defaults off on trips with no
  footage, on when footage is present.
- **⬇ download** — pick CSV columns (speed, long/lat/vert g, yaw, field, lat/lon, epoch) → one CSV,
  and grab the dashcam MP4(s) for the trip.
- Served by `viewer/car_web.py` (pure-stdlib, path-jailed, HTTP range for video seeking),
  deployed on the Obelisk as the `car-web` compose service.

---

## Capture settings (phyphox)

- **Accelerometer + Gyroscope: ~100 Hz.** Vehicle dynamics are <5 Hz, but the ride/roughness
  (IRI) band is 0.5–30 Hz, so 100 Hz (→ 50 Hz usable, Nyquist) captures it with margin and leaves
  room for vibration/FFT later. Verify the phone actually holds the rate (check the exported `dt`).
- **Location: max** (~1 Hz is the GPS hardware limit).
- Log accel + gyro + magnetometer + location **in one experiment** so timestamps share a clock.

---

## Pi era (current for the `civic` rig)

The Pi records in the car and you promote a drive to a viewable trip from your phone — no phyphox
export/convert. `civic-recorder` (systemd) banks one folder per power-on under
`data/drives/<id>/` (`track.jsonl` GPS + `imu.jsonl` BNO08x + `env.jsonl` BME280). Then, from the
in-car hub's **Drives** page (`:80` → Drives, served by the Pi):

1. **Process** — derives `summary.json` (distance, max speed, fix quality, RF/TPMS counts) for the card.
2. **→ Homelab** — builds the Trip-Viewer trip (`civic_to_trip.py`: `gps.csv` + real `imu.csv` from
   `imu.jsonl`, m/s² gravity-included) **and rsyncs it to the Obelisk** so it shows in the viewer.
3. **Delete** — removes a junk drive (raw + local trip) from the Pi (confirm dialog; won't delete a
   drive that's actively recording). Obelisk copies are left in place.

You rarely need **→ Homelab** by hand: **civic-autosync** does it for every pending drive (and pulls +
deploys new code) whenever the Pi gets online and can reach the Obelisk — see
[`PI-SETUP.md`](PI-SETUP.md) → *Deploying code updates*.

Then attach dashcam **front** video (matched by wall-clock — telemetry must exist first):

```bash
export OBELISK=user@100.x.y.z                   # your Obelisk (Tailscale user@host)
./scripts/upload-footage.sh d 2026_0818_2      # SD drive letter + optional filename prefix
```

See [`../deploy/civic/offload/README.md`](../deploy/civic/offload/README.md) for the footage flow and
[`PI-SETUP.md`](PI-SETUP.md) for the recorder + the code-deploy loop.

> **IMU note:** Pi trips carry the recorder's real accel/gyro, but in the **sensor (board) frame** —
> the phone→vehicle mount-rotation the phyphox path solves isn't applied yet, so long/lat may be
> swapped/tilted until that lands (backlog). There's no magnetometer on the Pi (BNO085 fuses mag-free),
> so `field` is 0 on Pi trips.
