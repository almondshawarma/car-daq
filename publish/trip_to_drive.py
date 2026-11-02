#!/usr/bin/env python3
"""trip_to_drive.py — bridge private Trip Viewer trips -> the public scrub-gate schema (stdlib only).

The Trip Viewer (private, for me) stores each drive as gps.csv / imu.csv / session.json. The public
scrub gate (publish.py) reads per-drive folders of track.jsonl (+ optional decodes/adsb/sweep) plus
summary.json. This converts the former into the latter, emitting ONLY what the gate needs — position
fixes + distance. Nothing sensitive is copied verbatim, and publish.py STILL fuzzes to a grid,
geofences home, enforces k-anonymity, and delays before anything is ever published.

The in-car SDR logger's decodes.jsonl / adsb.jsonl / sweep.jsonl are passed straight through so the
TPMS/ADS-B/RF census fills in too. They live in the RAW drive folder (civic_to_trip.py doesn't copy
them into the trip), which autosync uploads next to the trips: <raw_dir>/<drive_id>/. A copy next to
the trip's gps.csv still wins if present.

Usage:  trip_to_drive.py <trips_dir> <drives_dir> [raw_dir]
    trips_dir  = e.g. /mnt/data/helios/car/trips        (gps.csv/imu.csv/session.json per drive)
    drives_dir = where to write <drive_id>/{track.jsonl,summary.json} for publish.py
    raw_dir    = raw civic drives (default: "drives" beside trips_dir, i.e. /mnt/data/helios/car/drives)
"""
import bisect, csv, json, math, os, shutil, sys

PASSTHROUGH = ("decodes.jsonl", "adsb.jsonl", "sweep.jsonl")   # SDR logger outputs, if present


def convert(trip_dir, out_dir, raw_dir=None):
    gps = os.path.join(trip_dir, "gps.csv")
    if not os.path.isfile(gps):
        return None                                   # not a trip folder — skip
    os.makedirs(out_dir, exist_ok=True)
    fixes = []                                        # (ts, lat, lon) — for the IMU time-join
    n = 0
    with open(gps, newline="") as f, open(os.path.join(out_dir, "track.jsonl"), "w") as w:
        for row in csv.DictReader(f):
            try:
                lat, lon = float(row["lat"]), float(row["lon"])
            except (KeyError, TypeError, ValueError):
                continue
            if lat == 0.0 and lon == 0.0:
                continue                              # no-fix sentinel
            rec = {"mode": 3, "lat": lat, "lon": lon}  # mode >= 2 => a real fix (publish.py's gate)
            ts = None
            if row.get("ts"):
                try:
                    ts = float(row["ts"]); rec["ts"] = row["ts"]
                except ValueError:
                    ts = None
            w.write(json.dumps(rec) + "\n")
            n += 1
            if ts is not None:
                fixes.append((ts, lat, lon))

    # accel.jsonl — crude road-roughness input: tag each IMU sample with the nearest-in-time GPS
    # position and its accel MAGNITUDE |a|. publish.py bins these per grid cell; the spread (std) is
    # a "vibration index". Using magnitude makes it rotation-agnostic — no phone-mount calibration
    # needed. MVP: this is a proxy, not a calibrated IRI.
    imu = os.path.join(trip_dir, "imu.csv")
    if fixes and os.path.isfile(imu):
        fixes.sort()
        fts = [t for t, _, _ in fixes]
        with open(imu, newline="") as f, open(os.path.join(out_dir, "accel.jsonl"), "w") as w:
            for row in csv.DictReader(f):
                try:
                    ts, ax, ay, az = (float(row["ts"]), float(row["ax"]), float(row["ay"]), float(row["az"]))
                except (KeyError, TypeError, ValueError):
                    continue
                if ax == 0.0 and ay == 0.0 and az == 0.0:
                    continue                          # IMU absent on this trip
                i = bisect.bisect_left(fts, ts)       # nearest GPS fix in time
                if i == 0:
                    j = 0
                elif i >= len(fts):
                    j = len(fts) - 1
                else:
                    j = i if (fts[i] - ts) < (ts - fts[i - 1]) else i - 1
                _, lat, lon = fixes[j]
                w.write(json.dumps({"lat": lat, "lon": lon, "a": math.sqrt(ax * ax + ay * ay + az * az)}) + "\n")

    # summary.json — only what publish.py reads (distance_km)
    dist = 0.0
    sj = os.path.join(trip_dir, "session.json")
    if os.path.isfile(sj):
        try:
            dist = json.load(open(sj)).get("distance_km", 0.0) or 0.0
        except (OSError, ValueError):
            pass
    json.dump({"distance_km": dist}, open(os.path.join(out_dir, "summary.json"), "w"))
    # pass through any SDR logger outputs verbatim (publish.py aggregates + geofences them too)
    for name in PASSTHROUGH:
        for src in (os.path.join(trip_dir, name), raw_dir and os.path.join(raw_dir, name)):
            if src and os.path.isfile(src):
                shutil.copyfile(src, os.path.join(out_dir, name))
                break
    return n


def main():
    if len(sys.argv) not in (3, 4):
        sys.exit("usage: trip_to_drive.py <trips_dir> <drives_dir> [raw_dir]")
    trips_dir, drives_dir = sys.argv[1], sys.argv[2]
    raw_root = sys.argv[3] if len(sys.argv) == 4 else \
        os.path.join(os.path.dirname(os.path.abspath(trips_dir)), "drives")
    if not os.path.isdir(trips_dir):
        sys.exit(f"no trips dir: {trips_dir}")
    os.makedirs(drives_dir, exist_ok=True)
    n_drives = n_fixes = 0
    for did in sorted(os.listdir(trips_dir)):
        td = os.path.join(trips_dir, did)
        if not os.path.isdir(td):
            continue
        got = convert(td, os.path.join(drives_dir, did), os.path.join(raw_root, did))
        if got is None:
            continue
        n_drives += 1
        n_fixes += got
        print(f"  {did}: {got} fixes")
    print(f"-> {drives_dir}  ({n_drives} drives, {n_fixes} GPS fixes)")


if __name__ == "__main__":
    main()
