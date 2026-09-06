#!/usr/bin/env python3
"""verify_geofence.py — prove the geofence is doing its job (stdlib only).

Reads the same config publish.py uses, recomputes the RAW grid cells from the drives, and reports:
  - how many raw cells fall inside each private zone (these are the ones removed),
  - that ZERO published cells lie inside any zone (the leak check — must be 0),
  - the nearest published cell to each circle center (should exceed its radius),
  - whether known home points land inside a zone (want True).

Run AFTER publish.py has written tracks.geojson.  Usage: verify_geofence.py <config.json> [lat,lon ...]
Extra "lat,lon" args are spot-checks (e.g. your house) asserted to be inside some zone.
"""
import json, os, sys
from publish import haversine, in_poly, zone_is_set, cell


def inside(c, f, R):
    if f.get("polygon"):
        return in_poly(c[0], c[1], f["polygon"])
    if "min_lat" in f or "max_lat" in f:
        return (min(f["min_lat"], f["max_lat"]) <= c[0] <= max(f["min_lat"], f["max_lat"]) and
                min(f["min_lon"], f["max_lon"]) <= c[1] <= max(f["min_lon"], f["max_lon"]))
    return haversine(c, (f["lat"], f["lon"])) < f.get("radius_m", R)


def main():
    cfg = json.load(open(sys.argv[1]))
    R, g = cfg.get("geofence_radius_m", 600), cfg.get("grid_deg", 0.003)
    fences = [f for f in (cfg.get("geofences") or ([cfg["home"]] if "home" in cfg else [])) if zone_is_set(f)]
    print(f"configured zones: {len(fences)}")

    raw = {}
    for did in os.listdir(cfg["drives_dir"]):
        tj = os.path.join(cfg["drives_dir"], did, "track.jsonl")
        if not os.path.isfile(tj):
            continue
        for line in open(tj):
            line = line.strip()
            if line.startswith("{"):
                t = json.loads(line)
                if t.get("lat") is not None:
                    raw.setdefault(cell(t["lat"], t["lon"], g), set()).add(did)
    print(f"raw grid cells (pre-scrub): {len(raw)}")
    for f in fences:
        n = sum(1 for c in raw if inside(c, f, R))
        print(f"  - {f.get('_label','zone')}: {n} raw cells inside -> removed")

    pub = json.load(open(os.path.join(cfg["out_dir"], "tracks.geojson")))["features"]
    def cc(ft):  # geojson is [lon, lat]; our cells are (lat, lon)
        return (ft["geometry"]["coordinates"][1], ft["geometry"]["coordinates"][0])
    leaks = [ft for ft in pub if any(inside(cc(ft), f, R) for f in fences)]
    print(f"published cells: {len(pub)};  inside any zone (MUST be 0): {len(leaks)}")
    for f in fences:
        if not f.get("polygon") and "lat" in f and pub:
            d = min(haversine(cc(ft), (f["lat"], f["lon"])) for ft in pub)
            print(f"  nearest published cell to '{f.get('_label')}' center: {d:.0f} m  (radius {f.get('radius_m', R)} m)")

    for arg in sys.argv[2:]:
        lat, lon = (float(x) for x in arg.split(","))
        print(f"  spot-check {lat},{lon}: inside a zone = {any(inside((lat, lon), f, R) for f in fences)}  (want True for home)")

    print("RESULT:", "PASS — nothing published inside a private zone" if not leaks else "FAIL — a cell leaked")


if __name__ == "__main__":
    main()
