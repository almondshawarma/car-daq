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


def import_phyphox(src: str, out_dir: str) -> str:
    """phyphox: one combined CSV/Excel per experiment. Column names depend on the
    experiment you build (make one logging accel + gyro + location together)."""
    # TODO: implement once you pick a phyphox experiment layout; the Trip-writing shape
    # is identical to import_sensor_logger above (emit imu + gps rows, then trip.close()).
    raise SystemExit("phyphox import not implemented yet — send a sample export and we'll map it")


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
