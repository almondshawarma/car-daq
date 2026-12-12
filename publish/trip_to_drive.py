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
from datetime import datetime

PASSTHROUGH = ("decodes.jsonl", "adsb.jsonl", "sweep.jsonl")   # SDR logger outputs, if present
MAX_GAP_S = 2.0     # an IMU sample further than this from every fix has no position: dropped
FROZEN_RUN = 50     # this many identical readings in a row (1 s at 50 Hz) is a stuck sensor, not a road


def epoch(s):
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def pi_clock_fixes(raw_dir):
    """(t_log, lat, lon) for every fix in the raw track, sorted. t_log is the Pi's clock, the same
    clock that stamps IMU samples, so IMU joins to it directly. GPS time (ts) can't be used: the Pi
    often boots minutes to days wrong and corrects itself mid-drive, and the two clocks then disagree
    by that much, sometimes by different amounts within one drive. None if there's no raw track."""
    path = raw_dir and os.path.join(raw_dir, "track.jsonl")
    if not path or not os.path.isfile(path):
        return None
    out = []
    with open(path) as f:
        for line in f:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            t = epoch(r.get("t_log"))
            if t and r.get("mode", 0) >= 2 and r.get("lat") is not None and (r["lat"] or r["lon"]):
                out.append((t, r["lat"], r["lon"]))
    return sorted(out) or None


def imu_rows(f):
    """(ts, |a|, (ax, ay, az)) for each real sample in a trip's imu.csv. All-zero rows mean no IMU."""
    for row in csv.DictReader(f):
        try:
            ts, ax, ay, az = (float(row["ts"]), float(row["ax"]), float(row["ay"]), float(row["az"]))
        except (KeyError, TypeError, ValueError):
            continue
        if ax or ay or az:
            yield ts, math.sqrt(ax * ax + ay * ay + az * az), (ax, ay, az)


def unfrozen(rows):
    """Drop every run of FROZEN_RUN or more identical readings. A stuck sensor raises no error; the
    recorder just repeats its last value (300,655 times on one drive), which reads as glass-smooth road.
    Streams: a run already known to be frozen is counted, not buffered."""
    run, key = [], None
    for r in rows:
        if r[2] != key:
            if len(run) < FROZEN_RUN:
                yield from run
            run, key = [], r[2]
        if len(run) < FROZEN_RUN:
            run.append(r)
    if len(run) < FROZEN_RUN:
        yield from run


def join_to_fixes(rows, fixes):
    """(ts, lat, lon, |a|) for each sample within MAX_GAP_S of a fix, at that fix's position. Samples
    outside the fixes' span used to be pinned to the first or last fix however far away in time."""
    fts = [t for t, _, _ in fixes]
    for ts, a, _ in rows:
        i = bisect.bisect_left(fts, ts)
        j = min((k for k in (i - 1, i) if 0 <= k < len(fts)), key=lambda k: abs(fts[k] - ts))
        if abs(fts[j] - ts) <= MAX_GAP_S:
            yield ts, fixes[j][1], fixes[j][2], a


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

    # accel.jsonl — crude road-roughness input: tag each IMU sample with the GPS position logged at
    # the same moment and its accel MAGNITUDE |a|. publish.py bins these per grid cell; the spread
    # (std) is a "vibration index". Using magnitude makes it rotation-agnostic — no phone-mount
    # calibration needed. MVP: this is a proxy, not a calibrated IRI.
    imu = os.path.join(trip_dir, "imu.csv")
    pi_fixes = pi_clock_fixes(raw_dir) or sorted(fixes)   # gps.csv is GPS time: only right when the clocks agree
    if pi_fixes and os.path.isfile(imu):
        with open(imu, newline="") as f, open(os.path.join(out_dir, "accel.jsonl"), "w") as w:
            for ts, lat, lon, a in join_to_fixes(unfrozen(imu_rows(f)), pi_fixes):
                w.write(json.dumps({"lat": lat, "lon": lon, "a": a}) + "\n")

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
