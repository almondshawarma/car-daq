#!/usr/bin/env python3
"""civic_to_trip.py — convert a recorded civic drive into a Trip Viewer trip (stdlib only).

Writes TRIPS/<drive_id>/{gps.csv, imu.csv, session.json} in the format car-web serves
(viewer/car_web.py). `ts` is **epoch seconds (UTC)** so dashcam video attached later
matches by wall-clock. Video is intentionally NOT required — with no video_manifest.json
the viewer shows "footage pending" and time-syncs footage matched by match_video.py.

imu.csv carries the recorder's real accel + gyro from imu.jsonl (accel in m/s^2, gravity
included, sensor frame — vehicle-frame mount rotation is a follow-up). Drives with no IMU
log fall back to zeroed traces at the GPS timestamps; the map + speed still work fully.

Usage:  civic_to_trip.py [<drive_id>|latest|pending]
        pending = every drive with no trip yet (or a stale one), except the drive being recorded
Env:    CIVIC_DRIVES (default ~/civic/data/drives), CIVIC_TRIPS (default ~/civic/data/trips)
"""
import csv, json, math, os, sys, time
from datetime import datetime, timezone

utc = lambda e: datetime.fromtimestamp(e, timezone.utc).isoformat().replace("+00:00", "Z")

DRIVES = os.environ.get("CIVIC_DRIVES", "/home/amans/civic/data/drives")
TRIPS = os.environ.get("CIVIC_TRIPS", "/home/amans/civic/data/trips")
G = 9.80665     # m/s^2 per g — the recorder logs accel in g; the viewer (like the phyphox path) wants m/s^2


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


def iter_imu(drive_dir):
    """Stream the per-sample IMU the recorder logged (bno08x_imu.py schema: accel ax/ay/az and
    gyro gx/gy/gz, plus gravity-removed lax/lay/laz) as (t_epoch, row). Streamed, not loaded:
    a drive left recording for hours reaches GBs (a 1.4 GB imu.jsonl took a 4 GB Pi down), and
    the recorder appends in time order so there is nothing to sort. Absent log -> no rows."""
    try:
        f = open(os.path.join(drive_dir, "imu.jsonl"))
    except OSError:
        return
    with f:
        for line in f:
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                r = json.loads(line)
            except ValueError:
                continue
            t = epoch(r.get("t"))
            if t is not None:
                yield t, r


def convert(drive_id):
    dd = os.path.join(DRIVES, drive_id)
    fixes = load_track(dd)
    if len(fixes) < 2:
        print(f"drive {drive_id}: too few fixes ({len(fixes)}) — skipping"); return None
    trip = os.path.join(TRIPS, drive_id)
    os.makedirs(trip, exist_ok=True)

    dist = 0.0; speeds = []
    with open(os.path.join(trip, "gps.csv"), "w", newline="") as g:
        gw = csv.writer(g); gw.writerow(["ts", "lat", "lon", "speed_kph"])
        prev = None
        for t, r in fixes:
            spd = r.get("speed_kph") or 0.0
            speeds.append(spd)
            gw.writerow([f"{t:.3f}", r["lat"], r["lon"], spd])
            if prev:
                dist += haversine((prev["lat"], prev["lon"]), (r["lat"], r["lon"]))
            prev = r

    # IMU: emit the recorder's real accel/gyro (accel in m/s^2, gravity included, to match
    # the phyphox path). Axes are the SENSOR frame — vehicle-frame mount rotation is a
    # follow-up (see CLAUDE.md backlog); until then long/lat may be swapped but the g's are real.
    n_imu = 0
    peak_g = 0.0
    with open(os.path.join(trip, "imu.csv"), "w", newline="") as m:
        mw = csv.writer(m); mw.writerow(["ts", "ax", "ay", "az", "gx", "gy", "gz"])
        for t, r in iter_imu(dd):
            n_imu += 1
            ax = (r.get("ax") or 0.0) * G; ay = (r.get("ay") or 0.0) * G; az = (r.get("az") or 0.0) * G
            gx = r.get("gx") or 0.0; gy = r.get("gy") or 0.0; gz = r.get("gz") or 0.0
            mw.writerow([f"{t:.3f}", f"{ax:.4f}", f"{ay:.4f}", f"{az:.4f}", gx, gy, gz])
            lh = math.hypot(r.get("lax") or 0.0, r.get("lay") or 0.0)   # horizontal g, gravity-removed
            if lh > peak_g:
                peak_g = lh
        if not n_imu:                                        # older drive / no IMU -> flat traces at GPS times
            for t, r in fixes:
                mw.writerow([f"{t:.3f}", 0, 0, 0, 0, 0, 0])

    session = {
        "drive_id": drive_id,
        "start_utc": utc(fixes[0][0]),
        "end_utc": utc(fixes[-1][0]),
        "duration_s": round(fixes[-1][0] - fixes[0][0]),
        "distance_km": round(dist / 1000, 3),
        "max_speed_kph": round(max(speeds), 1) if speeds else 0,
        "imu_samples": n_imu,
        "peak_accel_g": round(peak_g, 3),   # peak horizontal g (gravity-removed, orientation-robust)
        "harsh_brake_events": 0,            # split needs vehicle-frame mount rotation (backlog)
        "harsh_corner_events": 0,
        "source": "civic-recorder",
    }
    with open(os.path.join(trip, "session.json"), "w") as f:
        json.dump(session, f, indent=2)
    print(f"trip {drive_id}: {len(fixes)} fixes, {session['distance_km']} km -> {trip}")
    return trip


def _mtime(p):
    try:
        return os.path.getmtime(p)
    except OSError:
        return 0.0


def stale(drive_id):
    """A drive needs (re)converting if it has no trip yet, or its logs grew after the trip was
    built (e.g. it was converted mid-drive by an earlier sync)."""
    built = _mtime(os.path.join(TRIPS, drive_id, "session.json"))
    dd = os.path.join(DRIVES, drive_id)
    return max(_mtime(os.path.join(dd, "track.jsonl")), _mtime(os.path.join(dd, "imu.jsonl"))) > built


def recording(drive_id):
    """Same rule as civic-control: track.jsonl written in the last 15 s = the recorder's live drive."""
    return time.time() - _mtime(os.path.join(DRIVES, drive_id, "track.jsonl")) < 15


def convert_pending(ds):
    """Convert every drive whose trip is missing or stale, skipping the one being recorded.
    One bad drive (or a root-owned trip dir when run as amans) doesn't stop the rest."""
    todo = [d for d in ds if stale(d) and not recording(d)]
    print(f"{len(todo)} of {len(ds)} drives need a trip")
    for d in todo:
        try:
            convert(d)
        except Exception as e:      # noqa: BLE001 — keep going; the next sync retries it
            print(f"drive {d}: FAILED ({e})")


def main():
    arg = sys.argv[1] if len(sys.argv) > 1 else "latest"
    try:
        ds = sorted(d for d in os.listdir(DRIVES) if os.path.isdir(os.path.join(DRIVES, d)))
    except OSError:
        print("no drives dir"); sys.exit(1)
    if not ds:
        print("no drives"); sys.exit(1)
    if arg == "pending":
        convert_pending(ds)
    else:
        convert(ds[-1] if arg == "latest" else arg)


if __name__ == "__main__":
    main()
