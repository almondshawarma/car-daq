#!/usr/bin/env python3
"""civic-control — tiny control plane for the in-car hub (stdlib only).

Runs on the Pi as a systemd service (root, so it can drive docker + read gpsd).
Lets the static hub page — from a phone, no SSH — switch the single RTL-SDR
between modes and read live GPS + recent 433 MHz decodes.

Endpoints (all CORS-open):
  POST /mode/<sdr|adsb|ism>   switch the dongle; returns {ok, mode, output}
  GET  /status                {mode, containers:[...]}
  GET  /gps                   latest gpsd fix {mode, lat, lon, speed_kph, ...}
  GET  /ism                   {decodes:[...]}  recent rtl_433 JSON lines
"""
import json, subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT      = 8099
CIVIC_DIR = "/home/amans/civic"
COMPOSE   = ["docker", "compose", "-f", f"{CIVIC_DIR}/docker-compose.yml",
             "--project-directory", CIVIC_DIR]
RTL       = "civic-rtl433"          # background rtl_433 container name


def sh(cmd, timeout=180):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as e:
        return 1, str(e)


def running():
    _, out = sh(["docker", "ps", "--format", "{{.Names}}"], 15)
    return set(out.split())


def current_mode():
    r = running()
    if RTL in r:        return "ism"
    if "dump1090" in r: return "adsb"
    if "openwebrx" in r: return "sdr"
    return "idle"


def set_mode(mode):
    if mode == "sdr":
        sh(["docker", "rm", "-f", RTL], 30)
        sh(COMPOSE + ["stop", "dump1090"], 60)
        return sh(COMPOSE + ["up", "-d", "hub", "openwebrx"], 120)
    if mode == "adsb":
        sh(["docker", "rm", "-f", RTL], 30)
        sh(COMPOSE + ["stop", "openwebrx"], 60)
        return sh(COMPOSE + ["--profile", "adsb", "up", "-d", "hub", "dump1090"], 300)
    if mode == "ism":
        sh(COMPOSE + ["stop", "openwebrx", "dump1090"], 60)
        sh(["docker", "rm", "-f", RTL], 30)
        # hop 315 MHz (US TPMS) + 433.92 MHz (weather / EU), log JSON to stdout
        return sh(["docker", "run", "-d", "--name", RTL,
                   "--device", "/dev/bus/usb:/dev/bus/usb", "hertzg/rtl_433:latest",
                   "-f", "315M", "-f", "433.92M", "-H", "20", "-F", "json"], 120)
    return 1, f"unknown mode {mode}"


def gps():
    """Read a few gpsd reports and fold the latest TPV + SKY into one dict."""
    out = {"mode": 0, "lat": None, "lon": None, "speed_kph": None,
           "alt_m": None, "track_deg": None, "sats_used": None,
           "sats_seen": None, "hdop": None, "ts": None}
    _, raw = sh(["timeout", "2.5", "gpspipe", "-w", "-n", "15"], 6)
    for line in raw.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            m = json.loads(line)
        except ValueError:
            continue
        c = m.get("class")
        if c == "TPV":
            out["mode"] = m.get("mode", out["mode"])
            for k, mk in (("lat", "lat"), ("lon", "lon"), ("alt_m", "altHAE"),
                          ("track_deg", "track"), ("ts", "time")):
                if mk in m:
                    out[k] = m[mk]
            if "speed" in m:                       # m/s -> km/h
                out["speed_kph"] = round(m["speed"] * 3.6, 1)
        elif c == "SKY":
            if "nSat" in m: out["sats_seen"] = m["nSat"]
            if "uSat" in m: out["sats_used"] = m["uSat"]
            if "hdop" in m: out["hdop"] = m["hdop"]
    return out


def ism_decodes(n=60):
    if RTL not in running():
        return {"running": False, "decodes": []}
    _, raw = sh(["docker", "logs", "--tail", str(n), RTL], 15)
    decs = []
    for line in raw.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                decs.append(json.loads(line))
            except ValueError:
                pass
    return {"running": True, "decodes": decs[-n:]}


class H(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self._send(204, {})

    def do_GET(self):
        if self.path == "/status":
            self._send(200, {"mode": current_mode(),
                             "containers": sorted(running())})
        elif self.path == "/gps":
            self._send(200, gps())
        elif self.path == "/ism":
            self._send(200, ism_decodes())
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.path.startswith("/mode/"):
            mode = self.path.rsplit("/", 1)[-1]
            if mode not in ("sdr", "adsb", "ism"):
                return self._send(400, {"error": "bad mode"})
            rc, out = set_mode(mode)
            self._send(200 if rc == 0 else 500,
                       {"ok": rc == 0, "mode": current_mode(), "output": out[-800:]})
        else:
            self._send(404, {"error": "not found"})

    def log_message(self, *a):   # quiet
        pass


if __name__ == "__main__":
    print(f"civic-control on :{PORT}")
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
