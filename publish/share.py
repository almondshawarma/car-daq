#!/usr/bin/env python3
"""share.py — make a copy of one trip that's safe to hand to strangers (stdlib only).

Your original recording is only ever read. The copy leaves out:
  - every GPS fix in a ~300 m square that touches a private zone (the same rule publish.py uses)
  - optionally, the area around where the drive starts and ends, whether or not a zone covers it
  - every other sensor's samples from those times. Acceleration and turning alone can retrace a route,
    so a sample stays only if it falls between two GPS fixes that both stayed. Anything recorded with no
    GPS (a garage, the seconds before the first fix) has no proven place, so it goes too.
  - files and columns not on the list below: dashcam video, radio logs, VIN, odometer
  - optionally the real date and time. The month is kept, for the season.

What stays is precise: it shows the road you drove and how fast. The map in zones.py is the way to use this.
"""
import bisect, csv, json, os, re, sys, tempfile
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, os.pardir, "validate")]
from publish import cell, haversine, hidden  # noqa: E402
from validate_trip import SENSORS, validate  # noqa: E402

# What a contributor gets without touching anything. Each one can be changed on the page.
DEFAULTS = {"ends_m": 500, "hide_date": True, "sensors": ["gps", "imu", "mag", "env"]}
MAX_GAP_S = 5.0      # two fixes further apart than this don't vouch for what happened between them
IDENTIFYING = re.compile(r"(^|[^a-z])(vin|odo|odometer|serial|imei|mac)([^a-z]|$)", re.I)


class CannotShare(Exception):
    """The trip can't be made safe as asked. The message says why, for the person at the screen."""


def read_fixes(trip):
    """[(ts, lat, lon)] for every usable row of the trip's gps.csv, in time order."""
    out = []
    with open(os.path.join(trip, "gps.csv"), newline="") as f:
        for r in csv.DictReader(f):
            try:
                ts, lat, lon = float(r["ts"]), float(r["lat"]), float(r["lon"])
            except (KeyError, TypeError, ValueError):
                continue
            if (lat or lon) and abs(lat) <= 90 and abs(lon) <= 180 and abs(ts) < 1e11:
                out.append((ts, lat, lon))
    return sorted(out)


def kept_flags(fixes, fences, g, ends_m=0):
    """True for each fix that may be shared."""
    if ends_m and fixes:
        fences = fences + [{"lat": la, "lon": lo, "radius_m": ends_m} for _, la, lo in (fixes[0], fixes[-1])]
    seen = {}
    def ok(c):
        if c not in seen:
            seen[c] = not hidden(c, fences, g)
        return seen[c]
    return [ok(cell(la, lo, g)) for _, la, lo in fixes]


def safe_spans(fixes, keep):
    """The (start, end) times the car was provably somewhere shareable."""
    spans = []
    for (a, ka), (b, kb) in zip(zip(fixes, keep), zip(fixes[1:], keep[1:])):
        if ka and kb and b[0] - a[0] <= MAX_GAP_S:
            if spans and spans[-1][1] == a[0]:
                spans[-1][1] = b[0]
            else:
                spans.append([a[0], b[0]])
    return spans


def inside(ts, spans, starts):
    i = bisect.bisect_right(starts, ts) - 1
    return i >= 0 and ts <= spans[i][1]


def sensors_in(trip):
    """(sensors this trip can share, why some can't)."""
    have = [s for s in SENSORS if os.path.isfile(os.path.join(trip, f"{s}.csv"))]
    try:
        with open(os.path.join(trip, "session.json")) as f:
            source = json.load(f).get("source")
    except (OSError, ValueError, AttributeError):
        source = None
    if source == "civic-recorder" and have != ["gps"]:
        return ["gps"], ("This trip's other sensors ran on the Pi's clock, which can be minutes off from GPS time, "
                         "so there's no reliable way to cut them at the same moments. Only GPS can be shared.")
    return have, ""


def share(trip, out_root, fences, options, g=0.003):
    """Write the safe copy to out_root/<new id>/ and return {"path", "kept", "total"}. Raises CannotShare."""
    o = DEFAULTS | options
    if not fences and not o["ends_m"]:
        raise CannotShare("Nothing would be hidden. Add a private zone, or hide where the drive starts and ends.")
    fixes = read_fixes(trip)
    keep = kept_flags(fixes, fences, g, o["ends_m"])
    spans = safe_spans(fixes, keep)
    if not spans:
        raise CannotShare("Nothing is left to share: the whole drive is inside what you've hidden.")
    shareable = {(la, lo) for (_, la, lo), k in zip(fixes, keep) if k}
    starts, t0 = [s for s, _ in spans], spans[0][0]
    first = datetime.fromtimestamp(t0, timezone.utc)
    shift = first.replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp() - t0 if o["hide_date"] else 0.0
    allowed, _ = sensors_in(trip)
    sensors = [s for s in allowed if s == "gps" or s in o["sensors"]]

    os.makedirs(out_root, exist_ok=True)
    # Built in a temporary folder and copied into place only once it has been checked, so a failed or
    # half-made copy never sits in contrib/.
    with tempfile.TemporaryDirectory() as tmp:
        for s in sensors:
            with open(os.path.join(trip, f"{s}.csv"), newline="") as f, \
                 open(os.path.join(tmp, f"{s}.csv"), "w", newline="") as w:
                rows = csv.DictReader(f)
                cols = [c for c in rows.fieldnames or [] if c and not IDENTIFYING.search(c)]
                out = csv.DictWriter(w, cols, extrasaction="ignore")
                out.writeheader()
                for ts, row in sorted(timed(rows), key=lambda tr: tr[0]) if s == "gps" else timed(rows):
                    if inside(ts, spans, starts) and (s != "gps" or place(row) in shareable):
                        row["ts"] = f"{ts + shift:.6f}"
                        out.writerow(row)
        left = read_fixes(tmp)
        if not left or not all(kept_flags(left, fences, g)):
            raise CannotShare("Stopped: the finished copy still had a point in a private zone. Nothing was written.")
        # Rebuilt from what's left. The original summary knows the full distance and the real start time.
        hops = [(a, b) for a, b in zip(left, left[1:]) if b[0] - a[0] <= MAX_GAP_S]
        session = {"start": datetime.fromtimestamp(left[0][0], timezone.utc).isoformat(),
                   "end": datetime.fromtimestamp(left[-1][0], timezone.utc).isoformat(),
                   "duration_sec": round(sum(b[0] - a[0] for a, b in hops), 1),
                   "distance_km": round(sum(haversine(a[1:], b[1:]) for a, b in hops) / 1000, 3),
                   "privacy": {"scrubbed": True, "grid_deg": g, "date_hidden": bool(o["hide_date"])}}
        with open(os.path.join(tmp, "session.json"), "w") as f:
            json.dump(session, f, indent=2)
        errs, _ = validate(tmp)
        if errs:
            raise CannotShare("What's left isn't a usable drive: " + "; ".join(errs))
        base = datetime.fromtimestamp(left[0][0], timezone.utc).strftime("%Y-%m-%dT%H-%M-%S")
        name, n = base, 2
        while os.path.exists(os.path.join(out_root, name)):
            name, n = f"{base}-{n}", n + 1
        dest = os.path.join(out_root, name)
        os.mkdir(dest)
        for fn in os.listdir(tmp):
            with open(os.path.join(tmp, fn), "rb") as a, open(os.path.join(dest, fn), "wb") as b:
                b.write(a.read())
    return {"path": dest, "kept": len(left), "total": len(fixes)}


def timed(rows):
    for r in rows:
        try:
            yield float(r["ts"]), r
        except (KeyError, TypeError, ValueError):
            continue                    # no time means no way to know where it was


def place(row):
    try:
        return float(row["lat"]), float(row["lon"])
    except (KeyError, TypeError, ValueError):
        return None                     # a fix with no position can't be checked, so it doesn't go
