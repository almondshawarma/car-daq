#!/usr/bin/env python3
"""match_video.py — attach dashcam videos to trips by wall-clock time (stdlib + dockerized ffmpeg).

Runs on the Obelisk. ffmpeg/ffprobe run in a container (no host install), so any homelab with
Docker works. Point it at a folder of dropped dashcam files; for each FRONT clip it works out the
absolute start time (from the VIOFO filename, e.g. `2026_0816_143210_*.MP4`, else the file mtime)
and duration (ffprobe), finds the trip whose gps.csv time window overlaps, transcodes a 480p proxy
into TRIPS/<trip>/video/, and appends a segment {file, start, end} (epoch seconds) to that trip's
video_manifest.json. The viewer then time-syncs it — no per-trip config, just drop files in whenever.

Front channel only by default: VIOFO rear (`*R.MP4`) and interior (`*I.MP4`) clips are skipped
(the viewer has one video panel) — pass `--all` to include every channel.

Usage:  match_video.py <drop_dir> [--all]
Env:    CARWEB_TRIPS (default /mnt/data/helios/car/trips)
        HELIOS_FFMPEG_IMG (default jrottenberg/ffmpeg:latest) — the ffmpeg/ffprobe container
Note:   VIOFO filenames carry the dashcam's WALL-CLOCK time. The Obelisk runs UTC, so run
        this with TZ set to the dashcam's timezone and the local->UTC conversion (incl. DST)
        is handled for you:
            TZ='America/Chicago' python3 match_video.py /mnt/data/helios/car/video-inbox
        (VIOFO_TZ_OFFSET_H is a fallback additive hours-correction if you can't set TZ.)
        Requires Docker on the host (it pulls the ffmpeg image on first use).
"""
import json, os, re, subprocess, sys, time

TRIPS = os.environ.get("CARWEB_TRIPS", "/mnt/data/helios/car/trips")
TZ_OFF = float(os.environ.get("VIOFO_TZ_OFFSET_H", "0")) * 3600
FFIMG = os.environ.get("HELIOS_FFMPEG_IMG", "jrottenberg/ffmpeg:latest")
VIOFO = re.compile(r"(\d{4})_(\d{4})_(\d{6})")     # YYYY_MMDD_HHMMSS
VID_EXT = (".mp4", ".mov", ".ts", ".avi")


def is_front(name):
    """VIOFO clips end with a channel letter: F=front, R=rear, I=interior. Front only by
    default; non-VIOFO names (no timestamp) can't be classified, so keep them."""
    if not VIOFO.search(name):
        return True
    return os.path.splitext(name)[0][-1:].upper() not in ("R", "I")


def clip_start(path):
    m = VIOFO.search(os.path.basename(path))
    if m:
        y, md, hms = m.groups()
        st = time.strptime(f"{y}{md}{hms}", "%Y%m%d%H%M%S")
        return time.mktime(st) + TZ_OFF        # local -> epoch (+ optional dashcam offset)
    return os.path.getmtime(path)              # fallback: file mtime


def duration(path):
    d, name = os.path.dirname(os.path.abspath(path)), os.path.basename(path)
    try:
        out = subprocess.check_output(
            ["docker", "run", "--rm", "--entrypoint", "ffprobe", "-v", f"{d}:/in:ro", FFIMG,
             "-v", "error", "-show_entries", "format=duration", "-of", "default=nk=1:nw=1",
             "/in/" + name], text=True)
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
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    include_all = "--all" in sys.argv[1:]
    if not args:
        print(__doc__); sys.exit(1)
    drop = args[0]
    for name in sorted(os.listdir(drop)):
        if not name.lower().endswith(VID_EXT):
            continue
        if not include_all and not is_front(name):
            print(f"{name}: rear/interior channel — skipped (use --all to include)"); continue
        src = os.path.join(drop, name)
        start = clip_start(src); dur = duration(src); end = start + dur
        trip = find_trip(start, end)
        if not trip:
            print(f"{name}: no matching trip (start {int(start)}, {dur:.0f}s) — skipped"); continue
        vdir = os.path.join(TRIPS, trip, "video"); os.makedirs(vdir, exist_ok=True)
        out = os.path.splitext(name)[0] + ".mp4"
        dst = os.path.join(vdir, out)
        if os.path.exists(dst) and os.path.getsize(dst) > 0:      # idempotent: proxy already built
            add_segment(trip, out, start, end)                    # ensure it's registered, don't re-transcode
            print(f"{name} -> trip {trip}: proxy exists — skipped"); continue
        indir = os.path.dirname(os.path.abspath(src))
        print(f"{name} -> trip {trip}: transcoding 480p proxy…")
        subprocess.run(["docker", "run", "--rm", "-v", f"{indir}:/in:ro", "-v", f"{vdir}:/out",
                        FFIMG, "-y", "-i", "/in/" + name, "-vf", "scale=-2:480",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
                        "-an", "/out/" + out], check=False)
        add_segment(trip, out, start, end)
        print(f"  segment {int(start)}–{int(end)} written to {trip}/video_manifest.json")


if __name__ == "__main__":
    main()
