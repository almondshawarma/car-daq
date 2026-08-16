#!/usr/bin/env python3
"""match_video.py — attach dashcam videos to trips by wall-clock time (stdlib + ffmpeg).

Runs on the Obelisk (needs ffmpeg + ffprobe). Point it at a folder of dropped dashcam
files; for each it works out the clip's absolute start time (from the VIOFO filename, e.g.
`2026_0816_143210_*.MP4`, else the file mtime) and duration (ffprobe), finds the trip whose
gps.csv time window overlaps, transcodes a 480p proxy into TRIPS/<trip>/video/, and
appends a segment {file, start, end} (epoch seconds) to that trip's video_manifest.json.
The viewer then time-syncs it — no per-trip config, just drop files in whenever.

Usage:  match_video.py <drop_dir>
Env:    CARWEB_TRIPS (default /mnt/data/helios/car/trips)
Note:   VIOFO filenames carry the dashcam's WALL-CLOCK time. The Obelisk runs UTC, so run
        this with TZ set to the dashcam's timezone and the local->UTC conversion (incl. DST)
        is handled for you:
            TZ='America/Chicago' python3 match_video.py /mnt/data/helios/car/video-inbox
        (VIOFO_TZ_OFFSET_H is a fallback additive hours-correction if you can't set TZ.)
        Requires ffmpeg + ffprobe on the host.
"""
import json, os, re, subprocess, sys, time

TRIPS = os.environ.get("CARWEB_TRIPS", "/mnt/data/helios/car/trips")
TZ_OFF = float(os.environ.get("VIOFO_TZ_OFFSET_H", "0")) * 3600
VIOFO = re.compile(r"(\d{4})_(\d{4})_(\d{6})")     # YYYY_MMDD_HHMMSS
VID_EXT = (".mp4", ".mov", ".ts", ".avi")


def clip_start(path):
    m = VIOFO.search(os.path.basename(path))
    if m:
        y, md, hms = m.groups()
        st = time.strptime(f"{y}{md}{hms}", "%Y%m%d%H%M%S")
        return time.mktime(st) + TZ_OFF        # local -> epoch (+ optional dashcam offset)
    return os.path.getmtime(path)              # fallback: file mtime


def duration(path):
    try:
        out = subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nk=1:nw=1", path], text=True)
        return float(out.strip())
    except Exception:
        return 0.0


def trip_window(trip):
    p = os.path.join(TRIPS, trip, "gps.csv")
    try:
        with open(p) as f:
            ts = [float(line.split(",", 1)[0]) for line in f.read().splitlines()[1:] if line]
        return (min(ts), max(ts)) if ts else None
    except (OSError, ValueError):
        return None


def find_trip(start, end):
    best, overlap = None, 0
    for t in os.listdir(TRIPS):
        w = trip_window(t)
        if not w:
            continue
        ov = min(end, w[1]) - max(start, w[0])
        if ov > overlap:
            overlap, best = ov, t
    return best


def add_segment(trip, fname, start, end):
    mp = os.path.join(TRIPS, trip, "video_manifest.json")
    man = {"segments": []}
    if os.path.exists(mp):
        try:
            man = json.load(open(mp))
        except ValueError:
            pass
    man.setdefault("segments", [])
    man["segments"] = [s for s in man["segments"] if s.get("file") != fname]
    man["segments"].append({"file": fname, "start": round(start, 3), "end": round(end, 3)})
    man["segments"].sort(key=lambda s: s["start"])
    json.dump(man, open(mp, "w"), indent=2)


def main():
    if len(sys.argv) < 2:
        print(__doc__); sys.exit(1)
    drop = sys.argv[1]
    for name in sorted(os.listdir(drop)):
        if not name.lower().endswith(VID_EXT):
            continue
        src = os.path.join(drop, name)
        start = clip_start(src); dur = duration(src); end = start + dur
        trip = find_trip(start, end)
        if not trip:
            print(f"{name}: no matching trip (start {int(start)}, {dur:.0f}s) — skipped"); continue
        vdir = os.path.join(TRIPS, trip, "video"); os.makedirs(vdir, exist_ok=True)
        out = os.path.splitext(name)[0] + ".mp4"
        dst = os.path.join(vdir, out)
        print(f"{name} -> trip {trip}: transcoding 480p proxy…")
        subprocess.run(["ffmpeg", "-y", "-i", src, "-vf", "scale=-2:480",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
                        "-an", dst], check=False)
        add_segment(trip, out, start, end)
        print(f"  segment {int(start)}–{int(end)} written to {trip}/video_manifest.json")


if __name__ == "__main__":
    main()
