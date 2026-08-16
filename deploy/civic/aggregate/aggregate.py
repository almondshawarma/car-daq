#!/usr/bin/env python3
"""aggregate.py — cross-drive career dataset + public-site aggregate (stdlib only).

Scans every drive and builds, under data/aggregate/:
  index.json         totals + per-drive summaries
  all_tracks.geojson every drive's track (distance-thinned) as LineStrings
  tpms.json          the TPMS census — unique tyre-sensor IDs across all drives
  aggregate.html     a map of every track + running totals (served at /aggregate/)

This is what the public site at daq.amansharmanuclear.com renders (step 3).

Usage:  aggregate.py
Env:    CIVIC_DRIVES (~/civic/data/drives), CIVIC_AGG (~/civic/data/aggregate)
"""
import json, math, os
from datetime import datetime, timezone

DRIVES = os.environ.get("CIVIC_DRIVES", "/home/amans/civic/data/drives")
OUT = os.environ.get("CIVIC_AGG", "/home/amans/civic/data/aggregate")
MIN_STEP_M = 5.0     # thin near-duplicate points (kills stationary GPS jitter clutter)


def haversine(a, b):
    R = 6371000.0
    la1, lo1, la2, lo2 = map(math.radians, [a[0], a[1], b[0], b[1]])
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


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


def thin(fixes):
    out, last = [], None
    for r in fixes:
        p = (r["lat"], r["lon"])
        if last is None or haversine(last, p) >= MIN_STEP_M:
            out.append([r["lon"], r["lat"]]); last = p
    return out


def main():
    os.makedirs(OUT, exist_ok=True)
    drives = sorted(d for d in os.listdir(DRIVES) if os.path.isdir(os.path.join(DRIVES, d)))
    index, features, tpms = [], [], {}
    tot = {"drives": 0, "distance_km": 0.0, "duration_s": 0, "decodes": 0, "tpms": 0}

    for did in drives:
        dd = os.path.join(DRIVES, did)
        s = None
        try:
            with open(os.path.join(dd, "summary.json")) as f:
                s = json.load(f)
        except (OSError, ValueError):
            pass
        track = load_jsonl(os.path.join(dd, "track.jsonl"))
        fixes = [t for t in track if t.get("mode", 0) >= 2 and t.get("lat") is not None]
        coords = thin(fixes)
        if len(coords) >= 2:
            features.append({"type": "Feature", "properties": {"drive": did},
                             "geometry": {"type": "LineString", "coordinates": coords}})
        for x in load_jsonl(os.path.join(dd, "decodes.jsonl")):
            if x.get("type") == "TPMS":
                key = f"{x.get('model', '?')}/{x.get('id')}"
                e = tpms.setdefault(key, {"model": x.get("model"), "id": x.get("id"),
                                          "count": 0, "drives": set(), "last": None})
                e["count"] += 1; e["drives"].add(did)
                g = x.get("_gps") or {}
                if g.get("lat") is not None:
                    e["last"] = [g["lon"], g["lat"]]
        index.append({"drive_id": did, "summary": s, "points": len(coords)})
        tot["drives"] += 1
        if s:
            tot["distance_km"] += s.get("distance_km", 0) or 0
            tot["duration_s"] += s.get("duration_s", 0) or 0
            tot["decodes"] += s.get("decodes", 0) or 0

    tpms_list = [{"model": v["model"], "id": v["id"], "count": v["count"],
                  "drives": len(v["drives"]), "last": v["last"]} for v in tpms.values()]
    tot["tpms"] = len(tpms_list)
    tot["distance_km"] = round(tot["distance_km"], 2)

    with open(os.path.join(OUT, "index.json"), "w") as f:
        json.dump({"generated": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                   "totals": tot, "drives": index}, f, indent=2)
    with open(os.path.join(OUT, "all_tracks.geojson"), "w") as f:
        json.dump({"type": "FeatureCollection", "features": features}, f)
    with open(os.path.join(OUT, "tpms.json"), "w") as f:
        json.dump({"tpms": tpms_list}, f, indent=2)
    with open(os.path.join(OUT, "aggregate.html"), "w") as f:
        f.write(HTML)
    print(json.dumps(tot, indent=2))


HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>civic · Aggregate</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<style>:root{--bg:#0A0A0F;--bg2:#111118;--amber:#E88C2A;--white:#F2EDE4;--dim:rgba(242,237,228,.55);
--muted:rgba(242,237,228,.3);--border:rgba(242,237,228,.08);--mono:'IBM Plex Mono',monospace}
*{margin:0;box-sizing:border-box}body{background:var(--bg);color:var(--white);font-family:Georgia,serif;padding:1rem;max-width:960px;margin:0 auto}
a{color:var(--amber);text-decoration:none}h1{font-size:1.4rem}.sub{font-family:var(--mono);font-size:11px;color:var(--muted);margin:.2rem 0 1rem}
#map{height:60vh;border:1px solid var(--border);border-radius:3px;background:#0d0d14;margin-bottom:1rem}
.leaflet-tile{filter:brightness(.7) contrast(1.05) hue-rotate(180deg) invert(1)}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:.6rem}
.s{background:var(--bg2);border:1px solid var(--border);border-radius:3px;padding:.7rem .9rem}
.s .k{font-family:var(--mono);font-size:9px;letter-spacing:.14em;text-transform:uppercase;color:var(--muted)}
.s .v{font-family:var(--mono);font-size:1.3rem;color:var(--amber);margin-top:.2rem}</style></head><body>
<h1>civic · Aggregate</h1><div class="sub"><a href="/">&larr; hub</a> &middot; the career dataset &middot; <a href="all_tracks.geojson">all_tracks.geojson</a> &middot; <a href="tpms.json">tpms.json</a></div>
<div id="map"></div><div class="stats" id="stats"></div>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script><script>
const map=L.map('map',{attributionControl:false}).setView([30.6,-96.3],11);
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19}).addTo(map);
Promise.all([fetch('index.json').then(r=>r.json()),fetch('all_tracks.geojson').then(r=>r.json())])
.then(([idx,geo])=>{
  const layer=L.geoJSON(geo,{style:{color:'#E88C2A',weight:2,opacity:.7}}).addTo(map);
  try{ if(geo.features.length) map.fitBounds(layer.getBounds().pad(0.1)); }catch(e){}
  const t=idx.totals, h=Math.floor((t.duration_s||0)/3600), m=Math.floor(((t.duration_s||0)%3600)/60);
  const cards=[['Drives',t.drives],['Distance',t.distance_km+' km'],['Time',h+'h '+m+'m'],
    ['RF decodes',t.decodes],['Unique TPMS',t.tpms]];
  document.getElementById('stats').innerHTML=cards.map(([k,v])=>`<div class="s"><div class="k">${k}</div><div class="v">${v}</div></div>`).join('');
});
</script></body></html>"""


if __name__ == "__main__":
    main()
