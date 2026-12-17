#!/usr/bin/env python3
"""publish.py — the SCRUB GATE (stdlib only).

The one-way valve between private drive data and the public site. Reads raw drives and emits
ONLY aggregate, de-identified, privacy-safe artifacts into the site's data dir. Nothing precise,
nothing near home, nothing that isn't seen enough times to be anonymous, nothing too recent.

Privacy rules (all configurable):
  - fuzz     : snap every point to a coarse grid (grid_deg) — no precise track is ever emitted
  - geofence : drop any cell that overlaps a private zone, even by a corner
  - k-anon   : publish a cell only if it was seen in >= k_min DISTINCT drives
               (for TPMS: >= k_min distinct sensor IDs) — a single drive can't reveal a place
  - cap      : never publish a drive count above COUNT_CAP — the busiest squares all look alike,
               so the map can't rank them and point at where the car parks
  - order    : list cells by position, never in the order they were driven
  - delay    : include a drive only if it's older than delay_days
  - allowlist: "all", or an explicit list of drive_ids
  - apart    : drives other people contributed need k_min of their own. Their tracks are public, so anyone can
               subtract them; counted together, what's left over would show a square you drove only once

Contributed drives come from contrib/<handle>/ in this repo and only add to the road map. Copies under your own
"handle" (in the config) are skipped, because the originals are already counted.

Outputs (to out_dir): tracks.geojson (cell centers + distinct-drive count, capped),
  tpms_density.json (cell centers + distinct-vehicle count, NEVER ids), stats.json (totals).

Usage:  publish.py [config.json]     (defaults to ./config.json; copy config.example.json)
"""
import csv, glob, json, math, os, statistics, sys, time
from datetime import datetime, timezone

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COUNT_CAP = 8   # the site's top color tier (and its slider) stop here, so nothing visible is lost


def load_jsonl(p):
    out = []
    try:
        with open(p) as f:
            for line in f:
                line = line.strip()
                if line.startswith("{"):
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        pass
    except OSError:
        pass
    return out


def haversine(a, b):
    R = 6371000.0
    la1, lo1, la2, lo2 = map(math.radians, [a[0], a[1], b[0], b[1]])
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


def cell(lat, lon, g):
    return (round(lat / g) * g, round(lon / g) * g)


def in_poly(lat, lon, poly):
    """Point-in-polygon by ray casting. poly = [[lat, lon], ...] (any orientation, e.g. a tilted
    block). Handles blocks that aren't north-aligned, which an axis-aligned rectangle can't."""
    inside, n, j = False, len(poly), len(poly) - 1
    for i in range(n):
        yi, xi = poly[i][0], poly[i][1]
        yj, xj = poly[j][0], poly[j][1]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi:
            inside = not inside
        j = i
    return inside


def segment_hits_box(p, q, south, north, west, east):
    """Does the line from p to q pass through (or sit inside) the box? Clips the line to the box one
    axis at a time; if any of it is left over, they touch."""
    start, end = 0.0, 1.0
    for a, b, lo, hi in ((p[0], q[0], south, north), (p[1], q[1], west, east)):
        if a == b:
            if not lo <= a <= hi:
                return False
        else:
            t0, t1 = sorted(((lo - a) / (b - a), (hi - a) / (b - a)))
            start, end = max(start, t0), min(end, t1)
    return start <= end


def touches_zone(c, f, g, R=500):
    """Is any part of the g-degree square centered on c inside private zone f? Testing only the center
    would publish a square that reaches up to 165 m into the zone. With g=0 the square is one point."""
    h = g / 2
    south, north, west, east = c[0] - h, c[0] + h, c[1] - h, c[1] + h
    if f.get("polygon"):                      # traced outline; handles tilted blocks
        poly = f["polygon"]
        return (in_poly(south, west, poly) or            # the square is inside the zone...
                any(segment_hits_box(p, q, south, north, west, east)   # ...or an edge runs through it
                    for p, q in zip(poly, poly[1:] + poly[:1])))
    if "min_lat" in f or "max_lat" in f:      # rectangle (bounding box), corners in any order
        return (min(f["min_lat"], f["max_lat"]) <= north and max(f["min_lat"], f["max_lat"]) >= south and
                min(f["min_lon"], f["max_lon"]) <= east and max(f["min_lon"], f["max_lon"]) >= west)
    nearest = (min(max(f["lat"], south), north), min(max(f["lon"], west), east))   # circle
    return haversine(nearest, (f["lat"], f["lon"])) < f.get("radius_m", R)


def zone_is_set(f):
    """A geofence zone counts as configured only if it has real (non-zero) coordinates. An all-(0,0)
    polygon is a non-empty list (truthy) yet geofences NOTHING — so validate the values, not just the
    key's presence, or the all-zeros template silently passes the failsafe and publishes ungeofenced."""
    if f.get("polygon"):
        return any((pt[0] or pt[1]) for pt in f["polygon"] if len(pt) >= 2)
    if "min_lat" in f or "max_lat" in f:
        return any((f.get("min_lat"), f.get("min_lon"), f.get("max_lat"), f.get("max_lon")))
    return bool(f.get("lat") or f.get("lon"))


def band_of(freq):
    try:
        f = float(freq)
    except (TypeError, ValueError):
        return "other"
    if 310 <= f <= 320:
        return "315"
    if 430 <= f <= 435:
        return "433"
    return "other"


def carrier_mhz(x):
    """rtl_433's frequency for a decode. Two-tone (FSK) sensors report the tones as freq1/freq2 and no
    freq; their carrier sits between the two."""
    if x.get("freq") is not None:
        return x["freq"]
    tones = [x[k] for k in ("freq1", "freq2") if isinstance(x.get(k), (int, float))]
    return sum(tones) / len(tones) if tones else None


def to_psi(x):
    for k, mul in (("pressure_PSI", 1.0), ("pressure_psi", 1.0),
                   ("pressure_kPa", 0.1450377), ("pressure_bar", 14.50377)):
        v = x.get(k)
        if isinstance(v, (int, float)):
            return round(v * mul, 1)
    return None


def drive_epoch(drive_id):
    # drive_id is an ISO-ish stamp like 20260816T064356Z
    try:
        return datetime.strptime(drive_id, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return 0


def fences_of(cfg):
    """The private zones that are really set: a "geofences" list, or one "home". Each is a CIRCLE
    ({lat,lon,radius_m}), a RECTANGLE ({min_lat,min_lon,max_lat,max_lon}) or a POLYGON. An area over a
    whole apartment block hides your unit inside it without a circular hole whose centre points at you."""
    fences = cfg.get("geofences") or ([cfg["home"]] if "home" in cfg else [])
    return [f for f in fences if zone_is_set(f)]


def hidden(c, fences, g, R=500):
    """Does the square centered on c touch ANY private zone? The one question every tool here asks."""
    return any(touches_zone(c, f, g, R) for f in fences)


def due(did, cfg, now):
    """May this drive be published yet? (allowlist + delay)"""
    allow = cfg.get("allowlist", "all")
    return (allow == "all" or did in allow) and now - drive_epoch(did) >= cfg.get("delay_days", 3) * 86400


def real_fixes(dd):
    """The drive's GPS fixes that have a position."""
    return [t for t in load_jsonl(os.path.join(dd, "track.jsonl"))
            if t.get("mode", 0) >= 2 and t.get("lat") is not None]


def contributed(cfg, g):
    """({square: {drives}}, number of drives) from the copies people contributed and we merged."""
    sys.path.insert(0, os.path.join(REPO, "validate"))
    from validate_trip import validate
    squares, n = {}, 0
    for path in sorted(glob.glob(os.path.join(cfg.get("contrib_dir") or os.path.join(REPO, "contrib"), "*", "*", "gps.csv"))):
        trip = os.path.dirname(path)
        who = os.path.basename(os.path.dirname(trip))
        if who.lower() == str(cfg.get("handle", "")).lower():
            continue
        errs, _ = validate(trip)
        if errs:                                    # reviewed by a person, and still never trusted
            print(f"skipped contributed drive {who}/{os.path.basename(trip)}: {'; '.join(errs)}", file=sys.stderr)
            continue
        n += 1
        with open(path, newline="") as f:
            for r in csv.DictReader(f):
                squares.setdefault(cell(float(r["lat"]), float(r["lon"]), g), set()).add(trip)
    return squares, n


def counted(own, given, kmin):
    """The drives a square may show: yours if there are enough of yours, plus contributed ones if there are enough
    of those. Never a mix that only reaches kmin together."""
    return set().union(*(drives for drives in (own, given) if len(drives) >= kmin))


def main():
    cfg_path = sys.argv[1] if len(sys.argv) > 1 else "config.json"
    if not os.path.exists(cfg_path):
        sys.exit(f"no {cfg_path} — copy config.example.json and fill in home + out_dir")
    cfg = json.load(open(cfg_path))
    R = cfg.get("geofence_radius_m", 500)
    fences = fences_of(cfg)
    if not fences:
        sys.exit("no private zones set (all 0,0) — add your real home/geofences to the config first; "
                 "the privacy geofence needs them")
    g = cfg.get("grid_deg", 0.003)
    kmin = cfg.get("k_min", 3)
    drives_dir = cfg["drives_dir"]
    out_dir = cfg["out_dir"]
    now = time.time()

    road, tpms, total_km, n_drives = {}, {}, 0.0, 0
    rough = {}   # per-cell |a| samples -> road-roughness (vibration) overlay
    # TPMS census accumulators (global aggregate — NOT located, counts only, ids never emitted)
    cen = {"ids": set(), "by_model": {}, "by_band": {"315": set(), "433": set(), "other": set()}, "psi": []}
    # ADS-B census accumulators (aircraft transponders are public; aggregate counts)
    adsb = {"hex": set(), "alt": [], "flights": set(), "ops": {}}
    # RF sweep accumulators — spectral (dB per band) + spatial (mean power per road cell)
    rf = {"edges": None, "bands": {}, "cell": {}}
    for did in sorted(os.listdir(drives_dir)):
        dd = os.path.join(drives_dir, did)
        if not os.path.isdir(dd):
            continue
        if not due(did, cfg, now):                  # too recent, or not on the allowlist
            continue
        fixes = real_fixes(dd)
        if len(fixes) < 2:
            continue
        n_drives += 1
        try:
            with open(os.path.join(dd, "summary.json")) as f:
                total_km += json.load(f).get("distance_km", 0) or 0
        except (OSError, ValueError):
            pass
        # road density — record which DRIVES touched each cell (k-anon by distinct drives)
        for t in fixes:
            road.setdefault(cell(t["lat"], t["lon"], g), set()).add(did)
        # road roughness — |a| samples per cell (k-anon by distinct drives); std = vibration index
        for x in load_jsonl(os.path.join(dd, "accel.jsonl")):
            a = x.get("a")
            if isinstance(a, (int, float)) and x.get("lat") is not None:
                info = rough.setdefault(cell(x["lat"], x["lon"], g), {"v": [], "d": set()})
                info["v"].append(a); info["d"].add(did)
        # tpms — census (global counts) + density (distinct sensor IDs per cell). IDs never leave.
        for x in load_jsonl(os.path.join(dd, "decodes.jsonl")):
            if x.get("type") != "TPMS":
                continue
            mid = (str(x.get("model")), str(x.get("id")))       # a unique sensor
            cen["ids"].add(mid)
            cen["by_model"].setdefault(str(x.get("model") or "unknown"), set()).add(mid)
            cen["by_band"][band_of(carrier_mhz(x))].add(mid)
            psi = to_psi(x)
            if psi is not None:
                cen["psi"].append(psi)
            gps = x.get("_gps") or {}
            if gps.get("lat") is not None:
                tpms.setdefault(cell(gps["lat"], gps["lon"], g), set()).add(str(x.get("id")))

        # ADS-B census — distinct aircraft, altitude bands, airline callsign prefixes (all public)
        for a in load_jsonl(os.path.join(dd, "adsb.jsonl")):
            h = a.get("hex")
            if not h:
                continue
            adsb["hex"].add(h)
            alt = a.get("alt_ft")
            if isinstance(alt, (int, float)) and alt > 0:
                adsb["alt"].append(alt)
            fl = (a.get("flight") or "").strip()
            if fl:
                adsb["flights"].add(fl)
                op = fl[:3].upper()
                if op.isalpha():                       # 3-letter ICAO airline code (skips N-number GA)
                    adsb["ops"].setdefault(op, set()).add(h)

        # RF sweep — spectral (dB per band) + spatial (mean band power per road cell, GPS-tagged)
        for s in load_jsonl(os.path.join(dd, "sweep.jsonl")):
            db = s.get("db") or []
            if rf["edges"] is None and s.get("edges_mhz"):
                rf["edges"] = s["edges_mhz"]
            # rtl_power writes -inf for empty bins; one of those turns a whole cell's mean into
            # -Infinity, which json.dump happily emits and every JSON parser rejects.
            finite = lambda x: isinstance(x, (int, float)) and math.isfinite(x)
            vals = [x for x in db if finite(x)]
            for i, x in enumerate(db):
                if finite(x):
                    rf["bands"].setdefault(i, []).append(x)
            gps = s.get("_gps") or {}
            if gps.get("lat") is not None and vals:
                info = rf["cell"].setdefault(cell(gps["lat"], gps["lon"], g), {"p": [], "d": set()})
                info["p"].append(sum(vals) / len(vals)); info["d"].add(did)

    def keep(c):                                 # keep a cell only if it's clear of EVERY private zone
        return not hidden(c, fences, g, R)

    # Every list of cells below is sorted by position. Left alone they come out in the order the car
    # first drove them, which is the route.
    pub_cells = {c for c, v in road.items() if len(v) >= kmin and keep(c)}   # k-anon'd + geofenced
    given, n_given = contributed(cfg, g)
    shown = {c: counted(road.get(c, set()), given.get(c, set()), kmin) for c in road.keys() | given.keys() if keep(c)}
    road_feats = [{"type": "Feature", "properties": {"count": min(len(v), COUNT_CAP)},
                   "geometry": {"type": "Point", "coordinates": [c[1], c[0]]}}
                  for c, v in sorted(shown.items()) if v]
    tpms_feats = [{"cell": [round(c[1], 6), round(c[0], 6)], "unique": len(v)}
                  for c, v in sorted(tpms.items()) if len(v) >= kmin and keep(c)]
    # roughness rides on the SAME cells your own drives already published (inherits their k-anonymity + geofence),
    # so coloring them by vibration reveals no new location. Needs >=2 accel samples for a std. The
    # number of samples is never published: at a fixed rate it is time spent in the square.
    rough_feats = [{"type": "Feature",
                    "properties": {"rms": round(statistics.pstdev(x["v"]), 3)},
                    "geometry": {"type": "Point", "coordinates": [c[1], c[0]]}}
                   for c, x in sorted(rough.items()) if c in pub_cells and len(x["v"]) >= 2]

    generated = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    # --- TPMS census: aggregate, counts only. Rare models bucket to "Other" for anonymity. ---
    MODEL_MIN = 2
    ranked = sorted(((m, len(v)) for m, v in cen["by_model"].items()), key=lambda kv: -kv[1])
    by_manuf, other = [], 0
    for m, c in ranked:
        if c >= MODEL_MIN and m not in ("unknown", "None"):
            by_manuf.append({"model": m, "count": c})
        else:
            other += c
    if other:
        by_manuf.append({"model": "Other", "count": other})
    edges = list(range(15, 55, 5))                       # 5-PSI bins, 15..50
    hist = [0] * (len(edges) - 1)
    for p in cen["psi"]:
        for i in range(len(edges) - 1):
            if edges[i] <= p < edges[i + 1]:
                hist[i] += 1
                break
    under = sum(1 for p in cen["psi"] if p < 30)
    census = {
        "generated": generated,
        "unique_sensors": len(cen["ids"]),
        "by_band": {"315": len(cen["by_band"]["315"]), "433": len(cen["by_band"]["433"]),
                    "other": len(cen["by_band"]["other"])},
        "by_manufacturer": by_manuf,
        "pressure_psi": {"edges": edges, "counts": hist, "n": len(cen["psi"]),
                         "underinflated_pct": round(100 * under / len(cen["psi"]), 1) if cen["psi"] else None},
        "method": ("hop 315+433 MHz at equal dwell — per-band numbers are DETECTIONS, not a population "
                   "census (detection efficiency differs by band); sensors heard opportunistically while "
                   "driving; counts only, never sensor IDs"),
    }

    # --- ADS-B census: distinct aircraft, altitude histogram, top airline callsign codes ---
    alt_edges = [0, 5000, 10000, 20000, 30000, 40000, 50000]
    alt_hist = [0] * (len(alt_edges) - 1)
    for a in adsb["alt"]:
        for i in range(len(alt_edges) - 1):
            if alt_edges[i] <= a < alt_edges[i + 1]:
                alt_hist[i] += 1
                break
    ops = sorted(((o, len(v)) for o, v in adsb["ops"].items()), key=lambda kv: -kv[1])[:8]
    adsb_census = {
        "generated": generated,
        "unique_aircraft": len(adsb["hex"]),
        "flights_seen": len(adsb["flights"]),
        "altitude_ft": {"edges": alt_edges, "counts": alt_hist, "n": len(adsb["alt"])},
        "top_operators": [{"code": o, "count": c} for o, c in ops],
        "method": ("1090 MHz ADS-B, heard opportunistically while driving; aircraft transponders are "
                   "public (FlightAware/ADSBExchange aggregate the same signal); counts of distinct "
                   "aircraft and callsigns"),
    }

    # --- RF census: spectral occupancy (median dB per band) + spatial density (per-cell power) ---
    edges = rf["edges"] or []
    rf_bands = []
    for i in sorted(rf["bands"]):
        if i + 1 < len(edges):
            v = rf["bands"][i]
            rf_bands.append({"f0": edges[i], "f1": edges[i + 1], "db": round(statistics.median(v), 1), "n": len(v)})
    rf_density = [{"type": "Feature",
                   "properties": {"power_db": round(statistics.mean(x["p"]), 1), "count": min(len(x["d"]), COUNT_CAP)},
                   "geometry": {"type": "Point", "coordinates": [c[1], c[0]]}}
                  for c, x in sorted(rf["cell"].items()) if len(x["d"]) >= kmin and keep(c)]
    rf_census = {
        "generated": generated,
        "snapshots": len(rf["bands"].get(0, [])),
        "bands": rf_bands,
        "method": ("broadband rtl_power sweep 24-470 MHz (FM, airband, VHF, 315/433 ISM); median dB "
                   "per band across all sweeps. Power is RELATIVE (uncalibrated dB), not absolute. The "
                   "spatial map is mean band-power per road cell, k-anonymised and geofenced like the roads."),
    }

    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "rf_census.json"), "w") as f:
        json.dump(rf_census, f, indent=2)
    with open(os.path.join(out_dir, "rf_density.geojson"), "w") as f:
        json.dump({"type": "FeatureCollection", "features": rf_density}, f)
    with open(os.path.join(out_dir, "adsb_census.json"), "w") as f:
        json.dump(adsb_census, f, indent=2)
    with open(os.path.join(out_dir, "tracks.geojson"), "w") as f:
        json.dump({"type": "FeatureCollection", "features": road_feats}, f)
    with open(os.path.join(out_dir, "roughness.geojson"), "w") as f:
        json.dump({"type": "FeatureCollection", "features": rough_feats}, f)
    with open(os.path.join(out_dir, "tpms_density.json"), "w") as f:
        json.dump({"cells": tpms_feats}, f)
    with open(os.path.join(out_dir, "tpms_census.json"), "w") as f:
        json.dump(census, f, indent=2)
    stats = {"generated": generated,
             "totals": {"drives": n_drives, "contributed_drives": n_given, "distance_km": round(total_km, 1),
                        "cells": len(road_feats), "roughness_cells": len(rough_feats),
                        "tpms": len(tpms_feats),
                        "tpms_sensors": census["unique_sensors"],
                        "aircraft": adsb_census["unique_aircraft"]},
             "privacy": {"grid_deg": g, "geofence_radius_m": R, "k_min": kmin, "delay_days": cfg.get("delay_days", 3)}}
    with open(os.path.join(out_dir, "stats.json"), "w") as f:
        json.dump(stats, f, indent=2)
    print(json.dumps(stats["totals"], indent=2))
    print(f"-> {out_dir}  ({n_drives} drives + {n_given} contributed in; {len(road_feats)} road + {len(tpms_feats)} tpms cells; "
          f"{census['unique_sensors']} unique TPMS sensors)")


if __name__ == "__main__":
    main()
