#!/bin/bash
# One-command phone-era workflow: a phyphox export (+ optional dashcam footage) becomes a
# calibrated, magnetometer-carrying, ingested, viewable trip on the Obelisk.
#
#   ./process_drive.sh "My Drive.zip" [dashcam_dir]
#
# Steps: import+calibrate -> (dashcam GPS + 480p proxy transcode) -> rsync to Obelisk ->
# ingest (InfluxDB + Ledger) -> print the viewer URL.
#
# Run in WSL/Linux with: python3 (+ numpy for calibration — else it degrades to phone-frame
# g's), docker (for the ffmpeg transcode), rsync, ssh. Config via env: HELIOS_HOST, HELIOS_TRIPS.
set -e
ZIP="$1"; DCAM="$2"
[ -z "$ZIP" ] && { echo "usage: $0 <phyphox.zip> [dashcam_dir]"; exit 1; }
HOST="${HELIOS_HOST:?set HELIOS_HOST=user@host — your Obelisk/Tailscale address}"
TRIPS="${HELIOS_TRIPS:-/mnt/data/helios/car/trips}"
FFIMG="${HELIOS_FFMPEG_IMG:-jrottenberg/ffmpeg:latest}"
HERE="$(cd "$(dirname "$0")" && pwd)"; cd "$HERE"
RAW="$HERE/analysis/data/raw"
# 4K originals are cold storage (the proxy workflow): after transcoding + a safe rsync, the
# raw MP4s are archived out of the repo into the video-production workspace.
FOOTAGE="${HELIOS_FOOTAGE:-$HERE/../capture_files/footage}"

echo "[1/5] import phyphox (calibrate + magnetometer)"
python3 -m analysis.ingest.car_import "$ZIP" --app phyphox --out "$RAW"
TRIP=$(ls -dt "$RAW"/*/ | head -1); TRIP="${TRIP%/}"; SID="$(basename "$TRIP")"
echo "      trip $SID"

if [ -n "$DCAM" ]; then
  echo "[2/5] dashcam GPS track + 480p proxy transcode (from 4K originals)"
  mkdir -p "$TRIP/video"
  python3 -m analysis.ingest.viofo_gps "$DCAM/*F.MP4" -o "$TRIP/dashcam" >/dev/null 2>&1 || true
  HELIOS_FFIMG="$FFIMG" python3 - "$DCAM" "$TRIP" <<'PY'
import sys, os, glob, json, subprocess
sys.path.insert(0, os.getcwd())
from analysis.ingest.viofo_gps import extract_file
dcam, trip = sys.argv[1], sys.argv[2]; ff = os.environ["HELIOS_FFIMG"]
segs = []
for i, f in enumerate(sorted(glob.glob(os.path.join(dcam, "*F.MP4")))):
    pts = extract_file(f)
    if not pts:
        continue
    seg = "seg_%02d.mp4" % i
    subprocess.run(["docker", "run", "--rm", "-v", os.path.dirname(f) + ":/in:ro",
                    "-v", trip + "/video:/out", ff, "-y", "-i", "/in/" + os.path.basename(f),
                    "-vf", "scale=-2:480", "-c:v", "libx264", "-crf", "26", "-preset", "veryfast",
                    "-movflags", "+faststart", "-an", "/out/" + seg],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    segs.append({"file": seg, "start": round(pts[0][0], 1), "end": round(pts[-1][0], 1)})
json.dump({"channel": "F", "segments": segs}, open(os.path.join(trip, "video_manifest.json"), "w"), indent=1)
print("      %d proxy segments" % len(segs))
PY
else
  echo "[2/5] (no dashcam dir given — skipping video)"
fi

echo "[3/5] rsync trip -> Obelisk"
rsync -az "$TRIP" "$HOST:$TRIPS/"

echo "[4/5] ingest (InfluxDB + Ledger)"
ssh "$HOST" 'cd ~/helios/stack && python3 ingesters/car_ingest.py' | tail -2

if [ -n "$DCAM" ]; then
  echo "[5/5] archive 4K originals -> $FOOTAGE/$SID"
  mkdir -p "$FOOTAGE/$SID"
  mv "$DCAM"/*.MP4 "$FOOTAGE/$SID/" 2>/dev/null && echo "      moved originals to cold storage" \
    || echo "      (no .MP4 originals to move)"
else
  echo "[5/5] (no originals to archive)"
fi

echo "done -> the Trip Viewer on $HOST :8096   (trip $SID)"
