"""Road roughness — a phone/IMU proxy for the International Roughness Index (IRI).

True IRI simulates a quarter-car model over the road's vertical profile (m/km). With a
vertical-accel time series + speed + GPS you can compute a robust *proxy*: band-pass the
vertical acceleration to ride-relevant frequencies, take a windowed RMS, and normalize by
speed, then bin along the GPS track -> a per-segment roughness map you can push to OSM.

Rule of thumb (true IRI): <2 new/smooth, 2-4 good, 4-8 noticeable, >8 deteriorated.

Stub: the windowed-RMS proxy interface. Do the real band-pass + quarter-car in a notebook
with scipy; this is the shape the logger/analysis will call.
"""
from __future__ import annotations
import math


def windowed_rms(vert_accel, window):
    """Rolling RMS of vertical acceleration (list) over `window` samples."""
    out = []
    for i in range(len(vert_accel)):
        seg = vert_accel[max(0, i - window + 1): i + 1]
        out.append(math.sqrt(sum(v * v for v in seg) / len(seg)) if seg else 0.0)
    return out


def roughness_proxy(vert_accel, speed_kph, window=64, min_speed_kph=15.0):
    """A speed-normalized roughness index per sample (dimensionless proxy, not true IRI).
    Ignore near-stationary samples where the proxy is meaningless."""
    rms = windowed_rms(vert_accel, window)
    out = []
    for r, v in zip(rms, speed_kph):
        out.append(r / (v / 3.6) if v and v >= min_speed_kph else None)  # RMS accel per (m/s)
    return out

# TODO: scipy band-pass (0.5-30 Hz ride band), bin by GPS segment, export GeoJSON for OSM.
