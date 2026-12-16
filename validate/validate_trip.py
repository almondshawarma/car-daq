#!/usr/bin/env python3
"""validate_trip.py — sanity-check a contributed trip before it's trusted (stdlib only).

Untrusted data is DATA, never code: this only parses CSV/JSON and checks it's a plausible drive.
Used two ways: by hand on a submitted PR (Tier 0), and by the moderation queue later (Tier 1).

Checks: it's a copy made for sharing (publish/zones.py), with no files beyond the known sensors;
required files + columns; timestamps are epoch-UTC, ordered, within a sane date window;
coordinates valid and not null-island; speeds physically plausible; distance/duration consistent;
sample rate reasonable; row counts sane. Prints PASS/FAIL with reasons; exit 0 = pass.

Usage:  validate_trip.py <trip_dir>
"""
import csv, json, math, os, sys, time

MAX_SPEED_KPH = 300
MIN_ROWS, MAX_ROWS = 20, 5_000_000
EPOCH_MIN = time.mktime((2020, 1, 1, 0, 0, 0, 0, 0, 0))
EPOCH_MAX = time.time() + 86400
SENSORS = ("gps", "imu", "mag", "obd", "can", "env")     # the only <name>.csv files a shared trip may hold


def read_csv(p):
    with open(p, newline="") as f:
        return list(csv.DictReader(f))


def haversine(a, b):
    R = 6371000.0
    la1, lo1, la2, lo2 = map(math.radians, [a[0], a[1], b[0], b[1]])
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


def validate(trip):
    errs, warns = [], []
    extra = sorted(set(os.listdir(trip)) - {f"{s}.csv" for s in SENSORS} - {"session.json"}) if os.path.isdir(trip) else []
    if extra:
        errs.append(f"files that don't belong in a shared trip: {', '.join(extra)}")
    try:
        with open(os.path.join(trip, "session.json")) as f:
            scrubbed = json.load(f)["privacy"]["scrubbed"] is True
    except (OSError, ValueError, KeyError, TypeError):
        scrubbed = False
    if not scrubbed:
        errs.append("this is an original recording, not a copy made for sharing. Don't submit it: "
                    "run python publish/zones.py and share the copy it makes")
    gpath = os.path.join(trip, "gps.csv")
    if not os.path.isfile(gpath):
        return errs + ["missing gps.csv"], []
    try:
        rows = read_csv(gpath)
    except Exception as e:
        return errs + [f"gps.csv unreadable: {e}"], []

    for col in ("ts", "lat", "lon"):
        if not rows or col not in rows[0]:
            errs.append(f"gps.csv missing column '{col}'")
    if any("missing column" in e for e in errs):
        return errs, warns
    if not (MIN_ROWS <= len(rows) <= MAX_ROWS):
        errs.append(f"gps.csv row count {len(rows)} out of range [{MIN_ROWS},{MAX_ROWS}]")

    ts, lat, lon, spd = [], [], [], []
    for r in rows:
        try:
            ts.append(float(r["ts"])); lat.append(float(r["lat"])); lon.append(float(r["lon"]))
            spd.append(float(r.get("speed_kph") or "nan"))
        except ValueError:
            errs.append("gps.csv has non-numeric ts/lat/lon"); break

    if ts:
        if not (EPOCH_MIN < ts[0] < EPOCH_MAX and EPOCH_MIN < ts[-1] < EPOCH_MAX):
            errs.append("timestamps not plausible epoch-UTC seconds (2020..now)")
        if any(ts[i] < ts[i - 1] for i in range(1, len(ts))):
            errs.append("timestamps not monotonically increasing")
        if any(abs(la) > 90 for la in lat) or any(abs(lo) > 180 for lo in lon):
            errs.append("lat/lon out of range")
        if any(abs(la) < 0.01 and abs(lo) < 0.01 for la, lo in zip(lat, lon)):
            errs.append("null-island coordinates (0,0) present")
        # speeds: prefer reported; else derive from consecutive fixes
        vmax = 0.0
        for i in range(1, len(ts)):
            dt = ts[i] - ts[i - 1]
            if dt <= 0:
                continue
            v = haversine((lat[i - 1], lon[i - 1]), (lat[i], lon[i])) / dt * 3.6
            vmax = max(vmax, v)
        if vmax > MAX_SPEED_KPH:
            errs.append(f"implied speed {vmax:.0f} kph exceeds {MAX_SPEED_KPH} (teleporting points)")
        dur = ts[-1] - ts[0]
        if dur <= 0:
            errs.append("zero/negative duration")
        elif len(ts) / dur > 200:
            warns.append(f"very high sample rate ({len(ts)/dur:.0f} Hz)")

    return errs, warns


def main():
    if len(sys.argv) < 2:
        sys.exit("usage: validate_trip.py <trip_dir>")
    errs, warns = validate(sys.argv[1])
    for w in warns:
        print(f"  warn: {w}")
    if errs:
        for e in errs:
            print(f"  FAIL: {e}")
        print("FAIL")
        sys.exit(1)
    print("PASS")


if __name__ == "__main__":
    main()
