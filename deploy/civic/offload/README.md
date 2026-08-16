---
tags: [car-daq, offload, video, procedure]
type: reference
ai: open
aliases: ["dashcam upload", "video offload", "car-daq offload"]
---

# Offload: drives → Obelisk, and dropping in dashcam video

Two independent flows, joined by **wall-clock time**:
- **Telemetry** (GPS track, decodes) uploads from the Pi via `sync.sh` → becomes a Trip Viewer trip.
- **Video** is uploaded whenever, by hand, from the dashcam SD — matched to the right trip by timestamp.

## Fixed locations on the Obelisk (`amans@SERVER_TAILSCALE_IP`)

| Path | What |
|---|---|
| `/mnt/data/helios/car/trips/<id>/` | trips the Trip Viewer (`car-web` :8096) serves |
| `/mnt/data/helios/car/video-inbox/` | **drop dashcam clips here** |
| `/mnt/data/helios/car/match_video.py` | the matcher (copied here once) |

> Do this from **WSL**, not git-bash/PowerShell — the Obelisk SSH key lives in WSL. The SD card shows up in
> WSL as `/mnt/<drive-letter>` (Windows `E:` → `/mnt/e`). VIOFO A229 clips are under `DCIM/Movie/`.

## One-time setup (from ThinkPad WSL)

```bash
cd "/mnt/c/Users/amans/OneDrive/Documents/Projects/Car DAQ/car-daq"
ssh amans@SERVER_TAILSCALE_IP 'mkdir -p /mnt/data/helios/car/video-inbox && which ffmpeg ffprobe'
scp deploy/civic/offload/match_video.py amans@SERVER_TAILSCALE_IP:/mnt/data/helios/car/match_video.py
```
If `ffmpeg`/`ffprobe` aren't found: `ssh amans@SERVER_TAILSCALE_IP 'sudo apt install -y ffmpeg'`.

## Each time you upload video (from ThinkPad WSL, SD card in the reader = `E:` here)

```bash
# 1. see the clips (adjust the drive letter / folder to your card)
ls /mnt/e/DCIM/Movie/

# 2. copy them to the Obelisk inbox
scp /mnt/e/DCIM/Movie/*.MP4 amans@SERVER_TAILSCALE_IP:/mnt/data/helios/car/video-inbox/

# 3. match + transcode 480p proxies (TZ = the dashcam's clock, so times line up; DST-aware)
ssh amans@SERVER_TAILSCALE_IP "TZ='America/Chicago' python3 /mnt/data/helios/car/match_video.py /mnt/data/helios/car/video-inbox"

# 4. (optional) empty the inbox once matched
ssh amans@SERVER_TAILSCALE_IP 'rm -f /mnt/data/helios/car/video-inbox/*.MP4'
```

Each clip is matched to the trip whose `gps.csv` time window overlaps it, transcoded into
`trips/<id>/video/`, and registered in that trip's `video_manifest.json`. Reload the Trip Viewer — the
"footage pending" panel now plays, time-synced to the map + telemetry.

## Gotchas

- **Dashcam clock must be set** (VIOFO menu). The filename time is how footage aligns to GPS — if the
  dashcam clock is wrong, the match is wrong. `TZ='America/Chicago'` handles the local→UTC conversion.
- **Telemetry first.** Run the Pi's `sync.sh` so the trip exists before you drop its video; otherwise there's
  no trip window to match against (the clip is skipped, safe to re-run later).
- **Dual-channel VIOFO:** front clips are usually `*F.MP4`, rear `*R.MP4`. Upload whichever you want as the
  playback view (front is the usual choice); the matcher takes any `.MP4/.MOV/.TS/.AVI`.
