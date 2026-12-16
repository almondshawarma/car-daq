#!/usr/bin/env python3
"""zones.py — draw your private zones on a map, see what they hide, and make copies that are safe to share.

    python publish/zones.py                         your zones + the trips in analysis/data/raw
    python publish/zones.py --config my.json        edit the zones inside an existing publish config

Opens a page in your browser. It's served to this computer only; your zones and drives never leave it.
The page itself contacts two outside servers: OpenStreetMap for the map pictures, and its address search
(Nominatim) when you press Enter in the search box.

Running it on another machine (say, the server that holds the drives)? Keep it private and tunnel to it:
    ssh -L 8765:127.0.0.1:8765 you@server "python3 car-daq/publish/zones.py --no-browser --config ..."
then open the link it prints.

The preview calls the same functions that decide what gets published, so the two can't disagree.
"""
import argparse, json, math, os, re, secrets, shutil, sys, time, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import share  # noqa: E402
from publish import COUNT_CAP, cell, due, fences_of, hidden, real_fixes  # noqa: E402

LEAFLET, WEB = os.path.join(REPO, "viewer", "assets"), os.path.join(HERE, "web")
ASSETS = {"/leaflet.js": (LEAFLET, "text/javascript"), "/leaflet.css": (LEAFLET, "text/css"), "/tokens.css": (WEB, "text/css"),
          "/zones-serif-light.woff2": (WEB, "font/woff2"), "/zones-serif-regular.woff2": (WEB, "font/woff2"),
          "/b612-regular.woff2": (WEB, "font/woff2")}
TILES, SEARCH = "https://tile.openstreetmap.org", "https://nominatim.openstreetmap.org"


def clean_zones(raw):
    """Check zones that came from the page and keep only the fields publish.py knows. A zone that can't be
    read is an error, never skipped: dropping one quietly would publish what it was hiding."""
    def num(x, lo, hi):
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or not lo <= x <= hi:
            raise ValueError(f"not a usable number: {x!r}")
        return round(float(x), 6)
    lat, lon = (lambda x: num(x, -90, 90)), (lambda x: num(x, -180, 180))
    out = []
    for z in raw:
        label = str(z.get("_label") or "private zone")[:80]
        if "polygon" in z:
            if len(z["polygon"]) < 3:
                raise ValueError(f"'{label}' needs at least three corners")
            new = {"polygon": [[lat(a), lon(b)] for a, b in z["polygon"]]}
        elif "min_lat" in z:
            new = {k: (lat if "lat" in k else lon)(z[k]) for k in ("min_lat", "min_lon", "max_lat", "max_lon")}
        else:
            new = {"lat": lat(z["lat"]), "lon": lon(z["lon"]), "radius_m": num(z["radius_m"], 50, 100_000)}
        out.append(new | {"_label": label})
    return out


def clean_options(o):
    ends = o.get("ends_m", share.DEFAULTS["ends_m"])
    if isinstance(ends, bool) or not isinstance(ends, (int, float)) or not 0 <= ends <= 20_000:
        raise ValueError("the distance to hide around the start and end must be 0 to 20,000 m")
    return {"ends_m": ends, "hide_date": o.get("hide_date", True) is not False,
            "sensors": [s for s in o.get("sensors", share.DEFAULTS["sensors"]) if s in share.SENSORS]}


class Workspace:
    """One person's zones file and drives."""

    def __init__(self, config, trips, contrib):
        self.path, self.trips_dir, self.contrib = config, trips, contrib
        self.cfg = {}
        if os.path.isfile(config):
            with open(config, encoding="utf-8") as f:
                self.cfg = json.load(f)
        self.g = self.cfg.get("grid_deg", 0.003)
        self.R = self.cfg.get("geofence_radius_m", 500)
        self.squares = self._load_squares()
        self._fixes = {}

    def saved(self):
        return [f if f.get("polygon") or "min_lat" in f else {"radius_m": self.R} | f for f in fences_of(self.cfg)]

    def save(self, zones):
        """Replace only the zones, keeping every other setting and one backup of the file as it was."""
        cfg = self.cfg | {"geofences": zones}
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        if os.path.isfile(self.path):
            shutil.copyfile(self.path, self.path + ".bak")
            os.chmod(self.path + ".bak", 0o600)
        tmp = self.path + ".tmp"
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
        os.replace(tmp, self.path)          # all or nothing: a nightly publish never reads half a file
        self.cfg = cfg

    # --- what the public map would show ---------------------------------------------------------------
    def _load_squares(self):
        """{square: [drives that count today, GPS points]} for every drive publish.py would read, or
        None if this machine doesn't hold any."""
        root = self.cfg.get("drives_dir")
        if not root or not os.path.isdir(root):
            return None
        out, now = {}, time.time()
        for did in sorted(os.listdir(root)):
            fixes = real_fixes(os.path.join(root, did))
            counts = len(fixes) >= 2 and due(did, self.cfg, now)
            for t in fixes:
                sq = out.setdefault(cell(t["lat"], t["lon"], self.g), [set(), 0])
                sq[1] += 1
                if counts:
                    sq[0].add(did)
        return out

    def preview_public(self, zones):
        before, kmin = self.saved(), self.cfg.get("k_min", 3)
        cells, n = [], {"public": 0, "private": 0, "waiting": 0, "exposed": 0, "points": 0, "private_points": 0}
        for c, (drives, points) in self.squares.items():
            state = ("private" if hidden(c, zones, self.g, self.R) else
                     "public" if len(drives) >= kmin else "waiting")
            n[state] += 1
            n["points"] += points
            n["private_points"] += points * (state == "private")
            if state == "public" and hidden(c, before, self.g, self.R):
                state = "exposed"           # the saved zones hide it and these don't
                n["exposed"] += 1
            cells.append([c[0], c[1], state, min(len(drives), COUNT_CAP)])
        return {"cells": cells, "grid": self.g, "k_min": kmin, **n}

    # --- what one shared trip would show --------------------------------------------------------------
    def trips(self):
        if not os.path.isdir(self.trips_dir):
            return []
        return [d for d in sorted(os.listdir(self.trips_dir), reverse=True)
                if os.path.isfile(os.path.join(self.trips_dir, d, "gps.csv"))]

    def trip(self, name):
        if name not in self.trips():        # only names from our own listing, so no path can be smuggled in
            raise ValueError("no such trip")
        return os.path.join(self.trips_dir, name)

    def preview_trip(self, name, zones, options):
        path = self.trip(name)
        if name not in self._fixes:
            self._fixes[name] = share.read_fixes(path)
        fixes = self._fixes[name]
        keep = share.kept_flags(fixes, zones, self.g, clean_options(options)["ends_m"])
        shared = sum(b - a for a, b in share.safe_spans(fixes, keep))
        sensors, why = share.sensors_in(path)
        return {"track": [[la, lo, k] for (_, la, lo), k in zip(fixes, keep)], "kept": sum(keep),
                "minutes": round(shared / 60, 1),
                "total_minutes": round((fixes[-1][0] - fixes[0][0]) / 60, 1) if fixes else 0,
                "sensors": sensors, "why": why}


def handler(ws, key, port):
    class H(BaseHTTPRequestHandler):
        def reply(self, body, ctype="application/json", code=200, headers=()):
            if not isinstance(body, (bytes, str)):
                body = json.dumps(body)
            body = body.encode() if isinstance(body, str) else body
            self.send_response(code)
            for k, v in (("Content-Type", f"{ctype}; charset=utf-8"), ("Content-Length", str(len(body))),
                         ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), *headers):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def local(self):
            """Other websites open in this browser can reach 127.0.0.1 too. Refuse any request that
            arrived under another name, so a hostile page can't pose as this one."""
            ok = self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")
            if not ok:
                self.reply({"error": "this page is only served to the computer it runs on"}, code=403)
            return ok

        def do_GET(self):
            if not self.local():
                return
            path = urlparse(self.path).path
            if path == "/":
                nonce = secrets.token_urlsafe(16)
                with open(os.path.join(HERE, "zones.html"), encoding="utf-8") as f:
                    html = f.read().replace("__NONCE__", nonce)
                # The browser itself enforces the promise above: only these two hosts can be contacted.
                # OpenStreetMap asks to see where its tiles are used; "origin" tells it without the key.
                return self.reply(html, "text/html", headers=[
                    ("Content-Security-Policy", f"default-src 'none'; script-src 'self' 'nonce-{nonce}'; "
                     f"style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data: {TILES}; connect-src 'self' {SEARCH}; "
                     "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"),
                    ("Referrer-Policy", "origin")])
            if path in ASSETS:
                folder, ctype = ASSETS[path]
                with open(os.path.join(folder, path[1:]), "rb") as f:
                    return self.reply(f.read(), ctype)
            self.reply({"error": "not found"}, code=404)

        def do_POST(self):
            if not self.local():
                return
            if not secrets.compare_digest(self.headers.get("X-Key", "").encode(), key.encode()):
                return self.reply({"error": "This link is out of date. Open the one printed in the terminal."}, code=403)
            try:
                size = int(self.headers.get("Content-Length", 0))
                if size > 1_000_000:
                    raise ValueError("too much data")
                self.reply(self.api(urlparse(self.path).path, json.loads(self.rfile.read(size) or b"{}")))
            except (share.CannotShare, ValueError, KeyError, TypeError, AttributeError, OSError) as e:
                self.reply({"error": str(e) or type(e).__name__}, code=400)

        def api(self, path, q):
            if path == "/api/state":
                return {"zones": ws.saved(), "file": ws.path, "trips": ws.trips(), "trips_dir": ws.trips_dir,
                        "public": ws.squares is not None, "defaults": share.DEFAULTS}
            zones = clean_zones(q["zones"])
            if path == "/api/save":
                ws.save(zones)
                return {"saved": len(zones)}
            if path == "/api/preview":
                if q.get("trip"):
                    return ws.preview_trip(q["trip"], zones, q.get("options", {}))
                return ws.preview_public(zones) if ws.squares is not None else {}
            if path == "/api/share":
                name = q.get("handle", "")
                if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}", name):
                    raise ValueError("Use letters, numbers and dashes for your name. Your GitHub username works.")
                return share.share(ws.trip(q["trip"]), os.path.join(ws.contrib, name), zones,
                                   clean_options(q.get("options", {})), ws.g)
            raise ValueError("no such action")

        def log_message(self, *a):
            pass
    return H


def serve(ws, port):
    """(server, link). Listens on this computer only."""
    key = secrets.token_urlsafe(16)
    srv = ThreadingHTTPServer(("127.0.0.1", port), BaseHTTPRequestHandler)
    srv.RequestHandlerClass = handler(ws, key, srv.server_port)
    return srv, f"http://127.0.0.1:{srv.server_port}/?k={key}"


def main():
    mine = os.path.join(HERE, "config.json")
    home = os.path.join(os.path.expanduser("~"), ".car-daq", "zones.json")
    ap = argparse.ArgumentParser(description="Draw private zones, see what they hide, and make safe copies of trips.")
    ap.add_argument("--config", default=mine if os.path.isfile(mine) else home,
                    help="where your zones are kept (default: publish/config.json if you have one, else ~/.car-daq/zones.json)")
    ap.add_argument("--trips", default=os.path.join(REPO, "analysis", "data", "raw"), help="folder of original trips")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true", help="print the link instead of opening it")
    a = ap.parse_args()
    srv, link = serve(Workspace(a.config, a.trips, os.path.join(REPO, "contrib")), a.port)
    print(f"Privacy zones: {link}\nZones file:    {a.config}\nCtrl+C to stop.", flush=True)
    if not a.no_browser:
        webbrowser.open(link)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
