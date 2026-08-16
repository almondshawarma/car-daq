#!/usr/bin/env python3
"""civic-recorder — geotagged per-drive capture (stdlib only).

Runs as a systemd service on the Pi. Two threads:
  - GPS track  : ~1 Hz gpsd fix -> drives/<id>/track.jsonl   (works with NO SDR)
  - RF decodes : follow the active rtl_433 container, join each decode to the
                 latest fix + timestamp -> drives/<id>/decodes.jsonl

A "drive" = one service start (≈ one power-on with the car). Files are append-only
JSONL so a hard power-cut at ignition-off can lose at most the last line.
This is the raw fuel for geolocation, RF maps, and the TPMS census.
"""
import json, os, subprocess, threading, time
from datetime import datetime, timezone

DATA_ROOT = "/home/amans/civic/data/drives"   # absolute: service runs as root (~ would be /root)
RTL_NAMES = ["civic-tpms", "civic-rtl433"]    # whichever decode mode is active
GPS_PERIOD = 1.0

now_iso = lambda: datetime.now(timezone.utc).isoformat()
drive_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
drive_dir = os.path.join(DATA_ROOT, drive_id)
os.makedirs(drive_dir, exist_ok=True)
TRACK = os.path.join(drive_dir, "track.jsonl")
DECODES = os.path.join(drive_dir, "decodes.jsonl")

_last = {"lat": None, "lon": None, "speed_kph": None, "mode": 0}
_lock = threading.Lock()


def sh(cmd, timeout=10):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout
    except Exception:
        return 1, ""


def read_fix():
    fix = {"t_log": now_iso(), "ts": None, "lat": None, "lon": None, "speed_kph": None,
           "alt_m": None, "track_deg": None, "mode": 0, "sats_used": None,
           "sats_seen": None, "hdop": None}
    _, raw = sh(["timeout", "2.5", "gpspipe", "-w", "-n", "15"], 6)
    for line in raw.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if m.get("class") == "TPV":
            fix["mode"] = m.get("mode", fix["mode"])
            for k, mk in (("lat", "lat"), ("lon", "lon"), ("alt_m", "altHAE"),
                          ("track_deg", "track"), ("ts", "time")):
                if mk in m:
                    fix[k] = m[mk]
            if "speed" in m:
                fix["speed_kph"] = round(m["speed"] * 3.6, 1)
        elif m.get("class") == "SKY":
            if "nSat" in m: fix["sats_seen"] = m["nSat"]
            if "uSat" in m: fix["sats_used"] = m["uSat"]
            if "hdop" in m: fix["hdop"] = m["hdop"]
    return fix


def gps_loop():
    with open(TRACK, "a") as f:
        while True:
            fix = read_fix()
            with _lock:
                _last.update({k: fix.get(k) for k in ("lat", "lon", "speed_kph", "mode")})
            f.write(json.dumps(fix) + "\n"); f.flush()
            time.sleep(GPS_PERIOD)


def active_rtl():
    _, out = sh(["docker", "ps", "--format", "{{.Names}}"], 10)
    names = set(out.split())
    for n in RTL_NAMES:
        if n in names:
            return n
    return None


def decode_loop():
    seen = set()
    while True:
        n = active_rtl()
        if not n:
            time.sleep(3); continue
        _, raw = sh(["docker", "logs", "--tail", "150", n], 15)
        with open(DECODES, "a") as f:
            for line in raw.splitlines():
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                sig = (d.get("model"), str(d.get("id")), d.get("time"))
                if sig in seen:
                    continue
                seen.add(sig)
                with _lock:
                    d["_gps"] = {k: _last.get(k) for k in ("lat", "lon", "speed_kph", "mode")}
                d["_t_log"] = now_iso()
                f.write(json.dumps(d) + "\n")
            f.flush()
        if len(seen) > 8000:
            seen = set(list(seen)[-3000:])
        time.sleep(2)


if __name__ == "__main__":
    with open(os.path.join(drive_dir, "meta.json"), "w") as f:
        json.dump({"drive_id": drive_id, "started": now_iso(), "host": os.uname().nodename}, f)
    print(f"civic-recorder: drive {drive_id} -> {drive_dir}")
    threading.Thread(target=gps_loop, daemon=True).start()
    decode_loop()
