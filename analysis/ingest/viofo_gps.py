"""Extract the GPS track embedded in VIOFO (and other Novatek-chipset) dashcam MP4s.

Dashcams don't use EXIF for this — they interleave binary telemetry blocks in the video
stream, each tagged `freeGPS `. This is the de-facto **Novatek 'freeGPS'** format, shared
by VIOFO and many budget dashcams built on Novatek SoCs (NOT a universal standard: GoPro
uses GPMF, Garmin/Nextbase/Blackvue differ). For those, `exiftool -ee` is the universal
fallback. This parser is pure-stdlib and needs no external tools.

Block layout (decoded from an A229 Plus, offsets from the 'freeGPS ' magic):
    12: hour  16: minute  20: second  24: year(+2000)  28: month  32: day   (LE int32)
    36: 'A' status, NS char, EW char, 0
    40: latitude  44: longitude   (float32, NMEA ddmm.mmmm)   48: speed (float32, knots)

    python -m analysis.ingest.viofo_gps "Movie/*.MP4" -o drive          # -> drive.gpx + drive.csv
"""
from __future__ import annotations
import argparse
import datetime
import glob
import mmap
import os
import struct

KNOTS_TO_KPH = 1.852


def _nmea_to_deg(v: float) -> float:
    d = int(v / 100)
    return d + (v - d * 100) / 60.0


def extract_file(path: str) -> list[tuple]:
    """Return [(epoch_utc, lat, lon, speed_kph), ...] from one MP4."""
    out = []
    with open(path, "rb") as f:
        mm = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
        pos = 0
        while True:
            i = mm.find(b"freeGPS ", pos)
            if i < 0:
                break
            pos = i + 8
            b = mm[i:i + 56]
            if len(b) < 52:
                continue
            try:
                hh, mi, ss = struct.unpack("<III", b[12:24])
                yy, mo, dd = struct.unpack("<III", b[24:36])
                status, ns, ew = b[36], chr(b[37]), chr(b[38])
                lat_n, lon_n, spd = struct.unpack("<fff", b[40:52])
            except (struct.error, ValueError):
                continue
            if status != ord("A") or lat_n == 0 or not (0 < mo <= 12 and 0 < dd <= 31):
                continue                      # no fix / empty block
            lat = _nmea_to_deg(lat_n) * (-1 if ns == "S" else 1)
            lon = _nmea_to_deg(lon_n) * (-1 if ew == "W" else 1)
            try:
                ts = datetime.datetime(2000 + yy, mo, dd, hh, mi, ss,
                                       tzinfo=datetime.timezone.utc).timestamp()
            except ValueError:
                continue
            out.append((ts, lat, lon, spd * KNOTS_TO_KPH))
        mm.close()
    return out


def extract(paths: list[str]) -> list[tuple]:
    pts = []
    for p in sorted(paths):
        n = len(pts)
        pts += extract_file(p)
        print(f"  {os.path.basename(p)}: {len(pts) - n} fixes")
    pts.sort()
    # de-dup identical timestamps (overlapping segments / F+R channels)
    seen, uniq = set(), []
    for row in pts:
        if row[0] not in seen:
            seen.add(row[0]); uniq.append(row)
    return uniq


def write_csv(pts, path):
    with open(path, "w", newline="") as f:
        f.write("ts,utc,lat,lon,speed_kph\n")
        for ts, lat, lon, spd in pts:
            iso = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).isoformat()
            f.write(f"{ts:.0f},{iso},{lat:.6f},{lon:.6f},{spd:.1f}\n")


def write_gpx(pts, path):
    with open(path, "w") as f:
        f.write('<?xml version="1.0"?>\n<gpx version="1.1" creator="helios-car">\n<trk><trkseg>\n')
        for ts, lat, lon, spd in pts:
            iso = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).isoformat()
            f.write(f'<trkpt lat="{lat:.6f}" lon="{lon:.6f}"><time>{iso}</time>'
                    f'<speed>{spd/3.6:.2f}</speed></trkpt>\n')
        f.write("</trkseg></trk>\n</gpx>\n")


def main():
    ap = argparse.ArgumentParser(description="Extract GPS from VIOFO/Novatek dashcam MP4s")
    ap.add_argument("glob", help='MP4 path or glob, e.g. "Movie/*F.MP4"')
    ap.add_argument("-o", "--out", default="drive", help="output basename (writes .gpx + .csv)")
    a = ap.parse_args()
    paths = glob.glob(a.glob)
    if not paths:
        raise SystemExit(f"no files match {a.glob!r}")
    pts = extract(paths)
    if not pts:
        raise SystemExit("no GPS fixes found (GPS off, or a non-Novatek dashcam — try exiftool -ee)")
    write_csv(pts, a.out + ".csv")
    write_gpx(pts, a.out + ".gpx")
    span = pts[-1][0] - pts[0][0]
    print(f"{len(pts)} fixes over {span:.0f}s -> {a.out}.csv + {a.out}.gpx")


if __name__ == "__main__":
    main()
