#!/usr/bin/env python3
"""publish.py — the SCRUB GATE (stdlib only).

The one-way valve between private drive data and the public site. Reads raw drives and emits
ONLY aggregate, de-identified, privacy-safe artifacts into the site's data dir. Nothing precise,
nothing near home, nothing that isn't seen enough times to be anonymous, nothing too recent.

Privacy rules (all configurable):
  - fuzz     : snap every point to a coarse grid (grid_deg) — no precise track is ever emitted
  - geofence : drop any cell within geofence_radius_m of home
  - k-anon   : publish a cell only if it was seen in >= k_min DISTINCT drives
               (for TPMS: >= k_min distinct sensor IDs) — a single drive can't reveal a place
  - delay    : include a drive only if it's older than delay_days
  - allowlist: "all", or an explicit list of drive_ids

Outputs (to out_dir): tracks.geojson (cell centers + distinct-drive count),
  tpms_density.json (cell centers + distinct-vehicle count, NEVER ids), stats.json (totals).

Usage:  publish.py [config.json]     (defaults to ./config.json; copy config.example.json)
"""
import json, math, os, sys, time
from datetime import datetime, timezone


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


def drive_epoch(drive_id):
    # drive_id is an ISO-ish stamp like 20260816T064356Z
    try:
        return datetime.strptime(drive_id, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return 0


def main():
    cfg_path = sys.argv[1] if len(sys.argv) > 1 else "config.json"
    if not os.path.exists(cfg_path):
        sys.exit(f"no {cfg_path} — copy config.example.json and fill in home + out_dir")
    cfg = json.load(open(cfg_path))
    home = (cfg["home"]["lat"], cfg["home"]["lon"])
    R = cfg.get("geofence_radius_m", 500)
    g = cfg.get("grid_deg", 0.003)
    kmin = cfg.get("k_min", 3)
    delay = cfg.get("delay_days", 3) * 86400
    allow = cfg.get("allowlist", "all")
    drives_dir = cfg["drives_dir"]
    out_dir = cfg["out_dir"]
    now = time.time()

    road, tpms, total_km, n_drives = {}, {}, 0.0, 0
    for did in sorted(os.listdir(drives_dir)):
        dd = os.path.join(drives_dir, did)
        if not os.path.isdir(dd):
            continue
        if allow != "all" and did not in allow:
            continue
        if now - drive_epoch(did) < delay:          # too recent
            continue
        fixes = [t for t in load_jsonl(os.path.join(dd, "track.jsonl"))
                 if t.get("mode", 0) >= 2 and t.get("lat") is not None]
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
        # tpms density — record distinct sensor IDs per cell (never the ids themselves in output)
        for x in load_jsonl(os.path.join(dd, "decodes.jsonl")):
            if x.get("type") == "TPMS":
                gps = x.get("_gps") or {}
                if gps.get("lat") is not None:
                    tpms.setdefault(cell(gps["lat"], gps["lon"], g), set()).add(str(x.get("id")))

    def keep(c):
        return haversine(c, home) >= R           # outside the home geofence

    road_feats = [{"type": "Feature", "properties": {"count": len(v)},
                   "geometry": {"type": "Point", "coordinates": [c[1], c[0]]}}
                  for c, v in road.items() if len(v) >= kmin and keep(c)]
    tpms_feats = [{"cell": [round(c[1], 6), round(c[0], 6)], "unique": len(v)}
                  for c, v in tpms.items() if len(v) >= kmin and keep(c)]

    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "tracks.geojson"), "w") as f:
        json.dump({"type": "FeatureCollection", "features": road_feats}, f)
    with open(os.path.join(out_dir, "tpms_density.json"), "w") as f:
        json.dump({"cells": tpms_feats}, f)
    stats = {"generated": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
             "totals": {"drives": n_drives, "distance_km": round(total_km, 1),
                        "cells": len(road_feats), "tpms": len(tpms_feats)},
             "privacy": {"grid_deg": g, "geofence_radius_m": R, "k_min": kmin, "delay_days": cfg.get("delay_days", 3)}}
    with open(os.path.join(out_dir, "stats.json"), "w") as f:
        json.dump(stats, f, indent=2)
    print(json.dumps(stats["totals"], indent=2))
    print(f"-> {out_dir}  ({n_drives} drives in; {len(road_feats)} road + {len(tpms_feats)} tpms cells published)")


if __name__ == "__main__":
    main()
