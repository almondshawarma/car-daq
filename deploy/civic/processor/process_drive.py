#!/usr/bin/env python3
"""process_drive.py — turn a recorded drive into artifacts (stdlib only).

Reads  data/drives/<id>/{track.jsonl, decodes.jsonl}  and writes into the same dir:
  summary.json   drive stats (distance, duration, speed, fix quality, RF/TPMS counts)
  track.geojson  a LineString of fixed positions (open-data friendly)
  drive.html     a self-contained Leaflet map + summary you can open on a phone

Usage:  process_drive.py [<drive_id>|latest]     (run as root — drive dirs are root-owned)
"""
import json, math, os, sys
from datetime import datetime

DRIVES = "/home/amans/civic/data/drives"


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


def parse_ts(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None
    except (ValueError, AttributeError):
        return None


def process(drive_id):
    d = os.path.join(DRIVES, drive_id)
    track = load_jsonl(os.path.join(d, "track.jsonl"))
    decodes = load_jsonl(os.path.join(d, "decodes.jsonl"))
    fixes = [t for t in track if t.get("mode", 0) >= 2 and t.get("lat") is not None]
    latlon = [[t["lat"], t["lon"]] for t in fixes]

    dist = sum(haversine(latlon[i - 1], latlon[i]) for i in range(1, len(latlon)))
    spds = [t["speed_kph"] for t in fixes if t.get("speed_kph") is not None]
    hdops = [t["hdop"] for t in track if t.get("hdop") is not None]
    lats = [p[0] for p in latlon]; lons = [p[1] for p in latlon]
    times = [x for x in (parse_ts(t.get("t_log")) for t in track) if x]
    dur = (max(times) - min(times)).total_seconds() if len(times) >= 2 else 0

    devs = {}
    for x in decodes:
        k = f"{x.get('model', '?')}/{x.get('id')}"
        v = devs.setdefault(k, {"model": x.get("model"), "id": x.get("id"),
                                "type": x.get("type"), "count": 0, "rssi": x.get("rssi")})
        v["count"] += 1
        if x.get("rssi") is not None:
            v["rssi"] = x.get("rssi")
    tpms = sum(1 for v in devs.values() if v.get("type") == "TPMS")

    summary = {
        "drive_id": drive_id,
        "track_points": len(track),
        "fixes": len(fixes),
        "pct_3d": round(100 * sum(1 for t in track if t.get("mode", 0) >= 3) / len(track), 1) if track else 0,
        "distance_km": round(dist / 1000, 3),
        "duration_s": round(dur),
        "max_speed_kph": round(max(spds), 1) if spds else None,
        "avg_speed_kph": round(sum(spds) / len(spds), 1) if spds else None,
        "avg_hdop": round(sum(hdops) / len(hdops), 2) if hdops else None,
        "bbox": [min(lons), min(lats), max(lons), max(lats)] if fixes else None,
        "decodes": len(decodes),
        "unique_devices": len(devs),
        "tpms_seen": tpms,
    }
    with open(os.path.join(d, "summary.json"), "w") as f:
        json.dump(summary, f, indent=2)

    geo = {"type": "FeatureCollection", "features": []}
    if len(latlon) >= 2:
        geo["features"].append({"type": "Feature", "properties": {"drive": drive_id},
                                "geometry": {"type": "LineString",
                                             "coordinates": [[p[1], p[0]] for p in latlon]}})
    with open(os.path.join(d, "track.geojson"), "w") as f:
        json.dump(geo, f)

    html = (HTML.replace("__DRIVE__", drive_id)
                .replace("__SUMMARY__", json.dumps(summary))
                .replace("__COORDS__", json.dumps(latlon)))
    with open(os.path.join(d, "drive.html"), "w") as f:
        f.write(html)
    return summary


HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>drive __DRIVE__</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<style>:root{--bg:#0A0A0F;--bg2:#111118;--amber:#E88C2A;--white:#F2EDE4;--dim:rgba(242,237,228,.55);
--muted:rgba(242,237,228,.3);--border:rgba(242,237,228,.08);--mono:'IBM Plex Mono',monospace}
*{margin:0;box-sizing:border-box}body{background:var(--bg);color:var(--white);font-family:Georgia,serif;padding:1rem;max-width:900px;margin:0 auto}
h1{font-size:1.3rem;margin-bottom:.2rem}.sub{font-family:var(--mono);font-size:11px;color:var(--muted);margin-bottom:1rem}
a{color:var(--amber);text-decoration:none}#map{height:60vh;border:1px solid var(--border);border-radius:3px;background:#0d0d14;margin-bottom:1rem}
.leaflet-tile{filter:brightness(.7) contrast(1.05) hue-rotate(180deg) invert(1)}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:.6rem}
.s{background:var(--bg2);border:1px solid var(--border);border-radius:3px;padding:.6rem .8rem}
.s .k{font-family:var(--mono);font-size:9px;letter-spacing:.14em;text-transform:uppercase;color:var(--muted)}
.s .v{font-family:var(--mono);font-size:1.15rem;color:var(--amber);margin-top:.2rem}</style></head><body>
<h1>Drive __DRIVE__</h1><div class="sub"><a href="/drives.html">&larr; all drives</a> &middot; <a href="track.geojson">track.geojson</a></div>
<div id="map"></div><div class="stats" id="stats"></div>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script><script>
const S=__SUMMARY__, C=__COORDS__;
const map=L.map('map',{attributionControl:false}).setView(C.length?C[0]:[30.6,-96.3],13);
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19}).addTo(map);
if(C.length>1){const pl=L.polyline(C,{color:'#E88C2A',weight:4}).addTo(map);map.fitBounds(pl.getBounds().pad(0.15));
 L.circleMarker(C[0],{radius:6,color:'#5C8A87',fillOpacity:1}).addTo(map).bindTooltip('start');
 L.circleMarker(C[C.length-1],{radius:6,color:'#a24b57',fillOpacity:1}).addTo(map).bindTooltip('end');}
const mins=Math.floor((S.duration_s||0)/60), secs=(S.duration_s||0)%60;
const cards=[['Distance',(S.distance_km??0)+' km'],['Duration',mins+'m '+secs+'s'],
 ['Max speed',(S.max_speed_kph??'—')+' km/h'],['Avg speed',(S.avg_speed_kph??'—')+' km/h'],
 ['Fixes',S.fixes+' / '+S.track_points],['3D %',S.pct_3d+'%'],['Avg HDOP',S.avg_hdop??'—'],
 ['RF decodes',S.decodes],['Unique devices',S.unique_devices],['TPMS seen',S.tpms_seen]];
document.getElementById('stats').innerHTML=cards.map(([k,v])=>`<div class="s"><div class="k">${k}</div><div class="v">${v}</div></div>`).join('');
</script></body></html>"""


def main():
    arg = sys.argv[1] if len(sys.argv) > 1 else "latest"
    try:
        ds = sorted(d for d in os.listdir(DRIVES) if os.path.isdir(os.path.join(DRIVES, d)))
    except OSError:
        print("no drives dir"); sys.exit(1)
    if not ds:
        print("no drives"); sys.exit(1)
    drive = ds[-1] if arg == "latest" else arg
    if drive not in ds:
        print(f"unknown drive {drive}"); sys.exit(1)
    s = process(drive)
    print(json.dumps(s, indent=2))


if __name__ == "__main__":
    main()
