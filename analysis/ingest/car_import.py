"""Import a PHONE capture (Sensor Logger or phyphox) into a trip folder in the
`car_ingest.py` schema — the interim data path until the Pi rig exists.

    python -m analysis.ingest.car_import path/to/export_dir --out analysis/data/raw

Sensor Logger exports one CSV per sensor (epoch-ns `time` column). phyphox exports per
experiment. Column names vary by app/version, so the maps below are the *known* shapes —
confirm against your first real export and tweak (marked TODO). Axis note: phone axes are
NOT vehicle axes; we pass phone x/y/z -> ax/ay/az and leave a mount-rotation calibration
to derive/attitude.py (a stationary + straight-line segment is enough to solve it)."""
from __future__ import annotations
import argparse
import csv
import datetime
import glob
import math
import os

from analysis.logger.trip import Trip

RAD2DEG = 180.0 / math.pi


def _read_csv(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def _num(x, d=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return d


def _nearest(rows, ts, key="_ts"):
    """rows sorted by key; return the row whose key is nearest ts (simple linear scan)."""
    best, bd = None, 1e18
    for r in rows:
        d = abs(r[key] - ts)
        if d < bd:
            best, bd = r, d
        elif d > bd:
            break
    return best


def import_sensor_logger(src: str, out_dir: str) -> str:
    """Sensor Logger: Accelerometer.csv, Gyroscope.csv, Location.csv (time in ns)."""
    def load(name, cols):
        p = os.path.join(src, name)
        if not os.path.exists(p):
            return []
        out = []
        for r in _read_csv(p):
            row = {"_ts": _num(r.get("time")) / 1e9}   # ns -> s
            for dst, srckey in cols.items():
                row[dst] = _num(r.get(srckey))
            out.append(row)
        out.sort(key=lambda x: x["_ts"])
        return out

    # TODO: confirm these column names against your export (Sensor Logger uses x/y/z)
    acc = load("Accelerometer.csv", {"ax": "x", "ay": "y", "az": "z"})     # m/s^2
    gyr = load("Gyroscope.csv", {"gx": "x", "gy": "y", "gz": "z"})         # rad/s
    loc = load("Location.csv", {"lat": "latitude", "lon": "longitude", "alt_m": "altitude",
                                "speed": "speed", "heading": "bearing", "hdop": "horizontalAccuracy"})
    if not acc and not loc:
        raise SystemExit(f"no Sensor Logger CSVs found in {src}")

    session = datetime.datetime.utcfromtimestamp(
        (acc or loc)[0]["_ts"]).strftime("%Y-%m-%dT%H-%M-%S")
    trip = Trip(out_dir, session, car="civic")

    for a in acc:
        g = _nearest(gyr, a["_ts"]) if gyr else None
        trip.write("imu", a["_ts"], {
            "ax": a["ax"], "ay": a["ay"], "az": a["az"],
            "gx": (g["gx"] * RAD2DEG) if g else 0.0,
            "gy": (g["gy"] * RAD2DEG) if g else 0.0,
            "gz": (g["gz"] * RAD2DEG) if g else 0.0,
        })
    for l in loc:
        trip.write("gps", l["_ts"], {
            "lat": l["lat"], "lon": l["lon"], "alt_m": l["alt_m"],
            "speed_kph": l["speed"] * 3.6, "heading": l["heading"],
            "sats": "", "hdop": l["hdop"],
        })
    return trip.close()


def _resolve_dir(src: str) -> tuple[str, "object"]:
    """Accept a phyphox export as either a directory or the exported .zip. Returns
    (dir, cleanup) where cleanup is a TemporaryDirectory (or None)."""
    if os.path.isdir(src):
        return src, None
    if src.lower().endswith(".zip"):
        import tempfile
        import zipfile
        tmp = tempfile.TemporaryDirectory(prefix="phyphox_")
        with zipfile.ZipFile(src) as z:
            z.extractall(tmp.name)
        # phyphox zips sometimes nest one level; find the dir holding meta/
        root = tmp.name
        for dirpath, dirnames, _ in os.walk(tmp.name):
            if "meta" in dirnames:
                root = dirpath
                break
        return root, tmp
    raise SystemExit(f"phyphox src must be a directory or a .zip: {src}")


def _read_cols(path: str) -> list[list[float]]:
    """Read a phyphox CSV (header row of quoted 'Name (unit)') positionally -> list of
    float rows. Non-numeric cells become NaN-ish 0.0."""
    rows = []
    with open(path, newline="") as f:
        r = csv.reader(f)
        next(r, None)  # header
        for line in r:
            rows.append([_num(c) for c in line])
    return rows


def _merge_nearest(primary, secondary):
    """Two-pointer nearest-time join (both sorted by col 0). O(n+m). Yields
    (primary_row, nearest_secondary_row_or_None)."""
    j, m = 0, len(secondary)
    for p in primary:
        while j + 1 < m and abs(secondary[j + 1][0] - p[0]) <= abs(secondary[j][0] - p[0]):
            j += 1
        yield p, (secondary[j] if m else None)


def _phyphox_t0(meta_dir: str) -> float:
    """Absolute epoch seconds of the experiment START, from meta/time.csv (col 2 =
    'system time')."""
    with open(os.path.join(meta_dir, "meta", "time.csv"), newline="") as f:
        for row in csv.reader(f):
            if row and row[0].strip('"').upper() == "START":
                return float(row[2])
    raise SystemExit("no START row in phyphox meta/time.csv")


def import_phyphox(src: str, out_dir: str) -> str:
    """phyphox 'CSV (Comma, decimal point)' export — a .zip (or dir) of one CSV per sensor
    with a relative 'Time (s)' column, plus meta/time.csv for the absolute UTC start.
    Uses the raw Accelerometer (incl. gravity) so vert_g ~ 1 at rest, matching car_ingest.
    Axis note: phone frame != vehicle frame — pass through; solve the mount rotation later
    in derive/attitude.py from a stationary + straight-line segment."""
    d, cleanup = _resolve_dir(src)
    try:
        t0 = _phyphox_t0(d)
        acc = _read_cols(os.path.join(d, "Accelerometer.csv"))          # t, x, y, z (m/s^2)
        gp = os.path.join(d, "Gyroscope.csv")
        gyr = _read_cols(gp) if os.path.exists(gp) else []              # t, x, y, z (rad/s)
        lp = os.path.join(d, "Location.csv")
        loc = _read_cols(lp) if os.path.exists(lp) else []              # t, lat, lon, h, vel, dir, hacc, vacc
        if not acc:
            raise SystemExit(f"no Accelerometer.csv rows in {d}")

        session = datetime.datetime.fromtimestamp(
            t0 + acc[0][0], datetime.timezone.utc).strftime("%Y-%m-%dT%H-%M-%S")
        trip = Trip(out_dir, session, car="civic")

        for a, g in _merge_nearest(acc, gyr):
            trip.write("imu", t0 + a[0], {
                "ax": a[1], "ay": a[2], "az": a[3],
                "gx": (g[1] * RAD2DEG) if g else 0.0,
                "gy": (g[2] * RAD2DEG) if g else 0.0,
                "gz": (g[3] * RAD2DEG) if g else 0.0,
            })
        for l in loc:
            trip.write("gps", t0 + l[0], {
                "lat": l[1], "lon": l[2], "alt_m": l[3],
                "speed_kph": l[4] * 3.6, "heading": l[5],
                "sats": "", "hdop": l[6] if len(l) > 6 else "",
            })
        return trip.close()
    finally:
        if cleanup:
            cleanup.cleanup()


def main():
    ap = argparse.ArgumentParser(description="Import a phone capture into a trip folder")
    ap.add_argument("src", help="unzipped export directory")
    ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), os.pardir, "data", "raw"))
    ap.add_argument("--app", choices=["sensorlogger", "phyphox"], default="sensorlogger")
    a = ap.parse_args()
    fn = import_sensor_logger if a.app == "sensorlogger" else import_phyphox
    path = fn(a.src, a.out)
    print(f"wrote {path}  (rsync to the Obelisk, then car_ingest.py ingests it)")


if __name__ == "__main__":
    main()
