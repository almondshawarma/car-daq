# viewer/ — Trip Viewer

A phone-friendly web viewer that plays a drive back: an **OpenStreetMap track**, a **live
telemetry chart** (longitudinal + lateral g), and a **linked cursor** — hover the chart or
click the map and the marker, readout, chart cursor (and, once transcoded, the dashcam video)
all lock to the same moment. Pure-stdlib server, Tailscale-only. The seed for
`daq.amansharmanuclear.com`.

## Run
- **On the Obelisk** it's the `car-web` compose service (port **8096**, Tailscale IP only),
  mounting `/mnt/data/helios/car:/car:ro` and serving trips from `/car/trips/<id>/`.
  Open `http://SERVER_TAILSCALE_IP:8096`.
- **Locally:** `CARWEB_TRIPS=../analysis/data/raw python car_web.py` then open `http://localhost:8096`.

## How it works
- `car_web.py` serves the page, the vendored libs (`/assets`), a trip's data
  (`/api/trip/<id>/{gps,imu}.csv`, `session.json`), and video (`/video/<id>/…`) **with HTTP
  range support** so the browser can seek. Everything is path-jailed.
- `index.html` fetches `gps.csv` + `imu.csv`, draws the Leaflet track + uPlot chart, and links
  them by time (all timestamps are epoch-UTC, so the video aligns on the same clock).

## Video (fast-follow)
The video panel is wired to seek by `ts - video_start`, but the VIOFO records **4K H.265**,
which browsers won't reliably play. Transcode once (dockerized ffmpeg on the Obelisk →
`-c:v libx264` ~720p) into `trips/<id>/video/drive.mp4`, and it lights up. See the CLAUDE.md backlog.

## Vendored libraries (third-party, permissive licenses)
- **Leaflet** 1.9.4 (BSD-2-Clause) — map. Tiles from OpenStreetMap (browser fetches them; the
  only external request the page makes).
- **uPlot** 1.6.30 (MIT) — the telemetry chart.
