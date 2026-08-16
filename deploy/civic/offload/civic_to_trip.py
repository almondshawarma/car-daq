#!/usr/bin/env python3
"""civic_to_trip.py — convert a recorded civic drive into a Trip Viewer trip (stdlib only).

Writes TRIPS/<drive_id>/{gps.csv, imu.csv, session.json} in the format car-web serves
(viewer/car_web.py). `ts` is **epoch seconds (UTC)** so dashcam video attached later
matches by wall-clock. Video is intentionally NOT required — with no video_manifest.json
the viewer shows "footage pending" and time-syncs footage matched by match_video.py.

Until the IMU is wired, imu.csv is emitted at the GPS timestamps with zeroed accel/gyro
(flat g-traces = "no IMU yet"); the map + speed work fully.

Usage:  civic_to_trip.py [<drive_id>|latest]
Env:    CIVIC_DRIVES (default ~/civic/data/drives), CIVIC_TRIPS (default ~/civic/data/trips)
"""
import csv, json, math, os, sys
from datetime import datetime, timezone

utc = lambda e: datetime.fromtimestamp(e, timezone.utc).isoformat().replace("+00:00", "Z")

DRIVES = os.environ.get("CIVIC_DRIVES", "/home/amans/civic/data/drives")
TRIPS = os.environ.get("CIVIC_TRIPS", "/home/amans/civic/data/trips")


def epoch(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except (ValueError, AttributeError):
        return None


def haversine(a, b):
    R = 6371000.0
    la1, lo1, la2, lo2 = map(math.radians, [a[0], a[1], b[0], b[1]])
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


def load_track(drive_dir):
    rows = []
    try:
        with open(os.path.join(drive_dir, "track.jsonl")) as f:
            for line in f:
                line = line.strip()
                if line.startswith("{"):
                    try:
                        rows.append(json.loads(line))
                    except ValueError:
                        pass
    except OSError:
        pass
    # keep fixes with a position and a usable absolute time (GPS ts preferred, else log time)
    out = []
    for r in rows:
        if r.get("mode", 0) >= 2 and r.get("lat") is not None:
            t = epoch(r.get("ts")) or epoch(r.get("t_log"))
            if t:
                out.append((t, r))
    out.sort(key=lambda x: x[0])
    return out


def convert(drive_id):
    dd = os.path.join(DRIVES, drive_id)
    fixes = load_track(dd)
    if len(fixes) < 2:
        print(f"drive {drive_id}: too few fixes ({len(fixes)}) — skipping"); return None
    trip = os.path.join(TRIPS, drive_id)
    os.makedirs(trip, exist_ok=True)

    dist = 0.0; speeds = []
    with open(os.path.join(trip, "gps.csv"), "w", newline="") as g, \
         open(os.path.join(trip, "imu.csv"), "w", newline="") as m:
        gw = csv.writer(g); gw.writerow(["ts", "lat", "lon", "speed_kph"])
        mw = csv.writer(m); mw.writerow(["ts", "ax", "ay", "az", "gz"])
        prev = None
        for t, r in fixes:
            spd = r.get("speed_kph") or 0.0
            speeds.append(spd)
            gw.writerow([f"{t:.3f}", r["lat"], r["lon"], spd])
            mw.writerow([f"{t:.3f}", 0, 0, 0, 0])            # no IMU yet -> zeros
            if prev:
                dist += haversine((prev["lat"], prev["lon"]), (r["lat"], r["lon"]))
            prev = r

    session = {
        "drive_id": drive_id,
        "start_utc": utc(fixes[0][0]),
        "end_utc": utc(fixes[-1][0]),
        "duration_s": round(fixes[-1][0] - fixes[0][0]),
        "distance_km": round(dist / 1000, 3),
        "max_speed_kph": round(max(speeds), 1) if speeds else 0,
        "harsh_brake_events": 0,          # populated once the IMU is wired
        "harsh_corner_events": 0,
        "source": "civic-recorder",
    }
    with open(os.path.join(trip, "session.json"), "w") as f:
        json.dump(session, f, indent=2)
    print(f"trip {drive_id}: {len(fixes)} fixes, {session['distance_km']} km -> {trip}")
    return trip


def main():
    arg = sys.argv[1] if len(sys.argv) > 1 else "latest"
    try:
        ds = sorted(d for d in os.listdir(DRIVES) if os.path.isdir(os.path.join(DRIVES, d)))
    except OSError:
        print("no drives dir"); sys.exit(1)
    if not ds:
        print("no drives"); sys.exit(1)
    convert(ds[-1] if arg == "latest" else arg)


if __name__ == "__main__":
    main()
