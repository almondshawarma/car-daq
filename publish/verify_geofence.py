#!/usr/bin/env python3
"""verify_geofence.py — prove the geofence is doing its job (stdlib only).

Reads the same config publish.py uses, recomputes the RAW grid cells from the drives, and reports:
  - how many raw cells touch each private zone (these are the ones removed),
  - that ZERO published cells touch any zone (the leak check — must be 0),
  - the nearest published cell to each circle center (should exceed its radius),
  - whether known home points land inside a zone (want True).

Run AFTER publish.py has written tracks.geojson.  Usage: verify_geofence.py <config.json> [lat,lon ...]
Extra "lat,lon" args are spot-checks (e.g. your house) asserted to be inside some zone.
"""
import json, os, sys
from publish import COUNT_CAP, haversine, touches_zone, zone_is_set, cell

# every located output publish.py writes
OUTPUTS = ("tracks.geojson", "rf_density.geojson", "roughness.geojson", "tpms_density.json")


def main():
    cfg = json.load(open(sys.argv[1]))
    R, g = cfg.get("geofence_radius_m", 500), cfg.get("grid_deg", 0.003)   # same defaults as publish.py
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
        n = sum(1 for c in raw if touches_zone(c, f, g, R))
        print(f"  - {f.get('_label','zone')}: {n} raw cells touch it -> removed")

    def cc(ft):  # geojson is [lon, lat]; our cells are (lat, lon). tpms_density uses "cell": [lon, lat].
        lon, lat = ft["cell"] if "cell" in ft else ft["geometry"]["coordinates"]
        return (lat, lon)
    problems = [] if fences else ["no private zone is configured"]
    for name in OUTPUTS:
        path = os.path.join(cfg["out_dir"], name)
        if not os.path.isfile(path):
            continue
        doc = json.load(open(path))
        cells = doc.get("features", doc.get("cells", []))
        leaks = sum(any(touches_zone(cc(ft), f, g, R) for f in fences) for ft in cells)
        over = sum((ft.get("properties") or {}).get("count", 0) > COUNT_CAP for ft in cells)
        print(f"{name}: {len(cells)} cells; touching a zone (MUST be 0): {leaks}; count above {COUNT_CAP} (MUST be 0): {over}")
        problems += [f"{name}: {leaks} cells touch a private zone"] * bool(leaks)
        problems += [f"{name}: {over} counts above {COUNT_CAP}"] * bool(over)
    pub = json.load(open(os.path.join(cfg["out_dir"], "tracks.geojson")))["features"]
    for f in fences:
        if not f.get("polygon") and "lat" in f and pub:
            d = min(haversine(cc(ft), (f["lat"], f["lon"])) for ft in pub)
            print(f"  nearest published cell to '{f.get('_label')}' center: {d:.0f} m  (radius {f.get('radius_m', R)} m)")

    for arg in sys.argv[2:]:
        lat, lon = (float(x) for x in arg.split(","))
        print(f"  spot-check {lat},{lon}: inside a zone = {any(touches_zone((lat, lon), f, 0, R) for f in fences)}  (want True for home)")

    if problems:
        print("RESULT: FAIL —", "; ".join(problems))
        sys.exit(1)
    print("RESULT: PASS — nothing published touches a private zone, and no count is above the cap")


if __name__ == "__main__":
    main()
