#!/usr/bin/env python3
"""Trip Viewer server — serves the map+telemetry viewer + a trip's data (and, later, its
video with HTTP range support so the browser can seek). Pure stdlib, Tailscale-only.

Layout it serves from:
    TRIPS_DIR/<trip-id>/{gps.csv, imu.csv, session.json, dashcam.csv, video_manifest.json,
                         video/drive.mp4}

Run:  CARWEB_TRIPS=/car/trips python3 car_web.py     (env: CARWEB_PORT, CARWEB_BIND)
"""
import os, re, json, mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, unquote

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, "assets")
TRIPS = os.environ.get("CARWEB_TRIPS", "/car/trips")
PORT = int(os.environ.get("CARWEB_PORT", "8096"))
BIND = os.environ.get("CARWEB_BIND", "0.0.0.0")
DATA_FILES = {"gps.csv", "imu.csv", "mag.csv", "obd.csv", "can.csv", "env.csv",
              "session.json", "dashcam.csv", "video_manifest.json"}
_ID = re.compile(r"^[A-Za-z0-9T:_-]{1,64}$")


def _safe(base, name):
    p = os.path.normpath(os.path.join(base, name))
    return p if p.startswith(os.path.abspath(base) + os.sep) else None


def list_trips():
    if not os.path.isdir(TRIPS):
        return []
    out = []
    for d in sorted(os.listdir(TRIPS), reverse=True):
        if os.path.isfile(os.path.join(TRIPS, d, "gps.csv")):
            out.append(d)
    return out


class H(BaseHTTPRequestHandler):
    def _headers(self, code, ctype, length, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()

    def _send_bytes(self, body, ctype="application/octet-stream", code=200):
        if isinstance(body, str):
            body = body.encode()
        self._headers(code, ctype, len(body))
        self.wfile.write(body)

    def _send_file(self, path, ctype=None):
        ctype = ctype or mimetypes.guess_type(path)[0] or "application/octet-stream"
        size = os.path.getsize(path)
        rng = self.headers.get("Range")
        if rng and rng.startswith("bytes="):                       # partial content for video seeking
            s, _, e = rng[6:].partition("-")
            start = int(s) if s else 0
            end = int(e) if e else size - 1
            end = min(end, size - 1)
            length = end - start + 1
            self._headers(206, ctype, length, {"Content-Range": f"bytes {start}-{end}/{size}"})
            with open(path, "rb") as f:
                f.seek(start)
                self.wfile.write(f.read(length))
            return
        self._headers(200, ctype, size)
        with open(path, "rb") as f:
            self.wfile.write(f.read())

    def do_GET(self):
        p = unquote(urlparse(self.path).path)
        try:
            if p in ("/", "/index.html"):
                return self._send_file(os.path.join(HERE, "index.html"), "text/html; charset=utf-8")
            if p == "/healthz":
                return self._send_bytes(json.dumps({"ok": True, "trips": len(list_trips())}),
                                        "application/json")
            if p == "/api/trips":
                return self._send_bytes(json.dumps({"trips": list_trips()}), "application/json")
            if p.startswith("/assets/"):
                f = _safe(ASSETS, p[len("/assets/"):])
                if f and os.path.isfile(f):
                    return self._send_file(f)
                return self._send_bytes("not found", "text/plain", 404)
            m = re.match(r"^/api/trip/([^/]+)/([^/]+)$", p)
            if m and _ID.match(m.group(1)) and m.group(2) in DATA_FILES:
                f = _safe(os.path.join(TRIPS, m.group(1)), m.group(2))
                if f and os.path.isfile(f):
                    return self._send_file(f)
                return self._send_bytes(json.dumps({"error": "no such file"}), "application/json", 404)
            m = re.match(r"^/video/([^/]+)/([A-Za-z0-9_.-]+)$", p)
            if m and _ID.match(m.group(1)):
                f = _safe(os.path.join(TRIPS, m.group(1), "video"), m.group(2))
                if f and os.path.isfile(f):
                    return self._send_file(f)
                return self._send_bytes("no video", "text/plain", 404)
            self._send_bytes("not found", "text/plain", 404)
        except BrokenPipeError:
            pass
        except Exception as e:
            try:
                self._send_bytes(json.dumps({"error": str(e)}), "application/json", 500)
            except Exception:
                pass

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    print(f"car-web on {BIND}:{PORT}  (trips={TRIPS}, {len(list_trips())} found)", flush=True)
    ThreadingHTTPServer((BIND, PORT), H).serve_forever()
