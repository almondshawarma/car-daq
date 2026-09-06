#!/usr/bin/env python3
"""civic-control — tiny control plane for the in-car hub (stdlib only).

Runs on the Pi as a systemd service (root, so it can drive docker + read gpsd).
Lets the static hub page — from a phone, no SSH — switch the single RTL-SDR
between modes and read live GPS + recent 433/315 MHz decodes.

Radio modes (mutually exclusive — one dongle):
  sdr   OpenWebRX (:8073)                     interactive explore
  adsb  dump1090 (:8080)                       aircraft map
  ism   rtl_433 hop 315 + 433.92 MHz           weather/ISM + opportunistic TPMS
  tpms  rtl_433 fixed 315 MHz                  US tyre sensors (never hops away)

Endpoints (CORS-open):
  POST /mode/<sdr|adsb|ism|tpms>   switch; returns {ok, mode, output}
  GET  /status                     {mode, containers:[...]}
  GET  /gps                        latest gpsd fix {mode, lat, lon, speed_kph, ...}
  GET  /ism                        {running, decodes:[...]}  recent rtl_433 lines (incl. rssi)
  GET  /stats                      host vitals {temp_c, load, mem, disk, uptime, net, online, ...}
  GET  /imu                        latest IMU+env snapshot {fresh, imu:{ax..gz,amag}, env:{...}}
"""
import json, os, re, shutil, subprocess, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT      = 8099
CIVIC_DIR = "/home/amans/civic"
DRIVES    = "/home/amans/civic/data/drives"
TRIPS     = "/home/amans/civic/data/trips"        # civic_to_trip.py output (Trip Viewer format)
LIVE      = "/home/amans/civic/data/live.json"   # IMU+env snapshot the recorder publishes
PROCESSOR = "/home/amans/civic/processor/process_drive.py"
CONVERTER = "/home/amans/civic/offload/civic_to_trip.py"
AGGREGATOR = "/home/amans/civic/aggregate/aggregate.py"
# Site-specific values come from civic.env (EnvironmentFile on the systemd unit) — NOT hardcoded,
# so the repo carries no personal addresses. See deploy/civic/civic.env.example.
OBELISK         = os.environ.get("OBELISK", "")            # user@host of the homelab (empty -> push skipped)
OBELISK_TRIPS   = os.environ.get("OBELISK_TRIPS", "/mnt/data/helios/car/trips")
TRIP_VIEWER_URL = os.environ.get("CIVIC_TRIP_VIEWER_URL", "")   # Obelisk car-web URL the hub links to
PUSH_USER       = os.environ.get("CIVIC_PUSH_USER", "amans")    # owns the SSH key + known_hosts for the push
RUNUSER         = "/usr/sbin/runuser"    # abs path: this service runs as root, sbin isn't on its PATH
_DRIVE_ID = re.compile(r"^[A-Za-z0-9T:_-]{1,64}$")   # recorder ids look like 20260818T222718Z
AP_PASS_FILE = "/home/amans/civic/guest-ap/ap.pass"
AP_SUBNET = "10.42.0."     # guests live here; never hand them the AP password
COMPOSE   = ["docker", "compose", "-f", f"{CIVIC_DIR}/docker-compose.yml",
             "--project-directory", CIVIC_DIR]
RTL_ISM   = "civic-rtl433"     # hopping 315 + 433.92
RTL_TPMS  = "civic-tpms"       # fixed 315 MHz
RTL_IMG   = "hertzg/rtl_433:latest"
USB       = "/dev/bus/usb:/dev/bus/usb"
SWEEP_UNIT  = "civic-sweep"                    # transient systemd unit running host rtl_power
SWEEP_CSV   = "/home/amans/civic/data/sweep-live.csv"
# 24..470 MHz sweeps in ~15 s (one RTL-SDR only sees ~2.4 MHz at once, so span drives pass time);
# covers FM, airband, VHF, and the 315/433 ISM bands. (ADS-B 1090 has its own mode.)
SWEEP_RANGE = os.environ.get("CIVIC_SWEEP_RANGE", "24M:470M:1M")
SWEEP_INT   = os.environ.get("CIVIC_SWEEP_INT", "5")               # integration seconds per dump
SYSTEMD_RUN = "/usr/bin/systemd-run"
SYSTEMCTL   = "/usr/bin/systemctl"

# --- SDR watchdog ---------------------------------------------------------------------------
# A capturing mode is a plain `docker run` with NO restart policy, so a single dongle brownout
# (USB over-current / power dip) kills rtl_433 and idles RF for the WHOLE drive. The watchdog
# relaunches a died capturing mode, with exponential backoff so a genuine power shortfall backs
# off instead of crash-looping. It never touches interactive `sdr` (OpenWebRX) or `idle`, and the
# intent is persisted so it also survives a control-plane restart (and the boot docker-not-ready race).
INTENDED_FILE   = f"{CIVIC_DIR}/data/.intended-mode"   # what SHOULD be running (survives a restart)
WD_HEAL_MODES   = {"ism", "tpms", "adsb", "sweep"}     # modes meant to stay up unattended
WD_TICK         = 10        # seconds between health checks
WD_VERIFY_DELAY = 6         # after a relaunch, wait before judging it (docker run -d returns 0 even if it dies)
WD_BASE         = 20        # first backoff after a failed relaunch (seconds)
WD_MAX          = 300       # backoff cap (seconds)

_mode_lock     = threading.RLock()   # serialize mode changes (HTTP set_mode vs watchdog)
_intended_mode = None                # set by set_mode(), persisted to INTENDED_FILE


def sh(cmd, timeout=180):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as e:
        return 1, str(e)


def running():
    _, out = sh(["docker", "ps", "--format", "{{.Names}}"], 15)
    return set(out.split())


def rtl_container():
    r = running()
    if RTL_TPMS in r: return RTL_TPMS
    if RTL_ISM in r:  return RTL_ISM
    return None


def current_mode():
    if _sweep_running(): return "sweep"
    r = running()
    if RTL_TPMS in r:   return "tpms"
    if RTL_ISM in r:    return "ism"
    if "dump1090" in r: return "adsb"
    if "openwebrx" in r: return "sdr"
    return "idle"


def _drop_rtl():
    sh(["docker", "rm", "-f", RTL_ISM, RTL_TPMS], 30)


def _drop_sweep():
    sh([SYSTEMCTL, "stop", SWEEP_UNIT], 20)


def _sweep_running():
    rc, _ = sh([SYSTEMCTL, "is-active", "--quiet", SWEEP_UNIT], 8)
    return rc == 0


def _run_rtl(name, freqs, hop=False):
    cmd = ["docker", "run", "-d", "--name", name, "--device", USB, RTL_IMG]
    for f in freqs:
        cmd += ["-f", f]
    if hop:
        cmd += ["-H", "20"]
    cmd += ["-M", "level", "-F", "json"]   # -M level -> rssi/snr in each decode
    return sh(cmd, 120)


def _apply_mode(mode):
    if mode != "sweep":
        _drop_sweep()                                # any container mode must free the dongle from rtl_power
    if mode == "sdr":
        _drop_rtl(); sh(COMPOSE + ["stop", "dump1090"], 60)
        return sh(COMPOSE + ["up", "-d", "hub", "openwebrx"], 120)
    if mode == "adsb":
        _drop_rtl(); sh(COMPOSE + ["stop", "openwebrx"], 60)
        return sh(COMPOSE + ["--profile", "adsb", "up", "-d", "hub", "dump1090"], 300)
    if mode == "ism":
        sh(COMPOSE + ["stop", "openwebrx", "dump1090"], 60); _drop_rtl()
        return _run_rtl(RTL_ISM, ["315M", "433.92M"], hop=True)
    if mode == "tpms":
        sh(COMPOSE + ["stop", "openwebrx", "dump1090"], 60); _drop_rtl()
        return _run_rtl(RTL_TPMS, ["315M"])          # fixed on 315 — never hops off your tyres
    if mode == "sweep":
        _drop_rtl(); sh(COMPOSE + ["stop", "openwebrx", "dump1090"], 60); _drop_sweep()
        return sh([SYSTEMD_RUN, f"--unit={SWEEP_UNIT}", "--collect", "/usr/bin/rtl_power",
                   "-f", SWEEP_RANGE, "-i", SWEEP_INT, "-g", "30", SWEEP_CSV], 30)
    return 1, f"unknown mode {mode}"


def _save_intended(mode):
    try:
        with open(INTENDED_FILE, "w") as f:
            f.write(mode or "")
    except OSError:
        pass


def _load_intended():
    try:
        with open(INTENDED_FILE) as f:
            return f.read().strip() or None
    except OSError:
        return None


def set_mode(mode):
    """Public mode switch: record the INTENT (so the watchdog keeps it alive and it survives a
    control-plane restart), then apply it. Serialized against the watchdog via _mode_lock."""
    global _intended_mode
    with _mode_lock:
        _intended_mode = mode
        _save_intended(mode)
        return _apply_mode(mode)


def _mode_healthy(mode):
    """Is the thing `mode` should be running actually up right now?"""
    if mode == "sweep":
        return _sweep_running()
    r = running()
    if mode == "ism":   return RTL_ISM in r
    if mode == "tpms":  return RTL_TPMS in r
    if mode == "adsb":  return "dump1090" in r
    if mode == "sdr":   return "openwebrx" in r
    return True                              # idle / unknown -> nothing to keep alive


def _watchdog():
    """Keep the intended capturing mode alive. If its container/unit has died (USB brownout, OOM,
    docker hiccup), relaunch it — with exponential backoff so a persistent power fault doesn't
    crash-loop. Leaves interactive `sdr` and `idle` alone."""
    fails, next_try = 0, 0.0
    while True:
        time.sleep(WD_TICK)
        mode = _intended_mode                        # atomic read of the module global
        if mode not in WD_HEAL_MODES:
            fails, next_try = 0, 0.0
            continue
        if _mode_healthy(mode):
            if fails:
                fails, next_try = 0, 0.0
            continue
        if time.time() < next_try:                   # still backing off
            continue
        if not _mode_lock.acquire(blocking=False):   # a user mode switch is in flight — retry next tick
            continue
        try:
            if _intended_mode != mode or _mode_healthy(mode):
                continue                             # changed/recovered under us (finally still releases)
            print(f"watchdog: {mode} down — relaunching", flush=True)
            _apply_mode(mode)
        finally:
            _mode_lock.release()
        time.sleep(WD_VERIFY_DELAY)                  # run -d lies; let it init or die
        if _mode_healthy(mode):
            print(f"watchdog: {mode} recovered", flush=True)
            fails, next_try = 0, 0.0
        else:
            fails += 1
            backoff = min(WD_BASE * (2 ** (fails - 1)), WD_MAX)
            next_try = time.time() + backoff
            print(f"watchdog: {mode} still down (fail #{fails}); retry in {backoff:.0f}s", flush=True)


def gps():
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
            if "speed" in m:
                out["speed_kph"] = round(m["speed"] * 3.6, 1)
        elif c == "SKY":
            if "nSat" in m: out["sats_seen"] = m["nSat"]
            if "uSat" in m: out["sats_used"] = m["uSat"]
            if "hdop" in m: out["hdop"] = m["hdop"]
    return out


def rec_status():
    try:
        drives = sorted(d for d in os.listdir(DRIVES)
                        if os.path.isdir(os.path.join(DRIVES, d)))
    except OSError:
        return {"recording": False, "drives": 0}
    if not drives:
        return {"recording": False, "drives": 0}
    cur = os.path.join(DRIVES, drives[-1])
    track = os.path.join(cur, "track.jsonl")
    def cnt(fn):
        p = os.path.join(cur, fn)
        try:
            with open(p) as f:
                return sum(1 for _ in f)
        except OSError:
            return 0
    fresh = os.path.exists(track) and (time.time() - os.path.getmtime(track) < 15)
    return {"recording": fresh, "drive": drives[-1], "drives": len(drives),
            "track_points": cnt("track.jsonl"), "decodes": cnt("decodes.jsonl")}


def list_drives():
    try:
        ds = sorted((d for d in os.listdir(DRIVES) if os.path.isdir(os.path.join(DRIVES, d))),
                    reverse=True)
    except OSError:
        return {"drives": []}
    out = []
    for did in ds[:50]:
        dd = os.path.join(DRIVES, did)
        item = {"drive_id": did, "processed": os.path.exists(os.path.join(dd, "summary.json"))}
        if item["processed"]:
            try:
                with open(os.path.join(dd, "summary.json")) as f:
                    item["summary"] = json.load(f)
            except (OSError, ValueError):
                pass
        else:
            try:
                with open(os.path.join(dd, "track.jsonl")) as f:
                    item["track_points"] = sum(1 for _ in f)
            except OSError:
                item["track_points"] = 0
        out.append(item)
    return {"drives": out}


def _valid(drive_id):
    return bool(_DRIVE_ID.match(drive_id or ""))


def _jail(base, drive_id):
    """Resolve base/drive_id, returning it only if it stays inside base (no ../ escape)."""
    p = os.path.normpath(os.path.join(base, drive_id))
    return p if p.startswith(os.path.abspath(base) + os.sep) else None


def _is_recording(drive_id):
    track = os.path.join(DRIVES, drive_id, "track.jsonl")
    return os.path.exists(track) and (time.time() - os.path.getmtime(track) < 15)


def process_drive(drive_id):
    if not _valid(drive_id):
        return 1, "invalid drive id"
    return sh(["python3", PROCESSOR, drive_id], 120)


def convert_trip(drive_id):
    """Build the Trip-Viewer trip locally, then push just that trip to the homelab
    viewer on the Obelisk (Pi->Obelisk key auth is already set up)."""
    if not _valid(drive_id):
        return 1, "invalid drive id"
    rc, out = sh(["python3", CONVERTER, drive_id], 120)
    if rc != 0:
        return rc, out
    trip = _jail(TRIPS, drive_id)
    if not trip or not os.path.isdir(trip):
        return rc, out + "\n[push] no trip dir to push (too few GPS fixes?)"
    if not OBELISK:
        return rc, out + "\n[push] OBELISK not set in civic.env — trip built locally, not pushed"
    push = ["rsync", "-az", "--mkpath", trip + "/", f"{OBELISK}:{OBELISK_TRIPS}/{drive_id}/"]
    if os.geteuid() == 0:                          # systemd service is root; the key lives with PUSH_USER
        push = [RUNUSER, "-u", PUSH_USER, "--"] + push
    prc, pout = sh(push, 120)
    out += "\n[push] " + ("ok -> homelab viewer" if prc == 0 else "FAILED (drive kept local):\n" + pout)
    return prc, out


def delete_drive(drive_id):
    """Remove a raw drive and its locally-derived trip from the Pi (path-jailed).
    Refuses an actively-recording drive. Obelisk copies (if already pushed) are untouched."""
    if not _valid(drive_id):
        return 1, "invalid drive id"
    if _is_recording(drive_id):
        return 1, "drive is recording — stop the recorder first"
    removed = []
    for base in (DRIVES, TRIPS):
        p = _jail(base, drive_id)
        if p is None:
            return 1, "path escape refused"
        if os.path.isdir(p):
            try:
                shutil.rmtree(p)
                removed.append(p)
            except OSError as e:
                return 1, f"rmtree {p}: {e}"
    return 0, "removed: " + (", ".join(removed) if removed else "nothing to remove")


def aggregate():
    return sh(["python3", AGGREGATOR], 180)


def system_stats():
    """Host vitals for the hub's System panel — temp, load, mem, disk, uptime,
    Pi power/throttle flags, the active WiFi (SSID + signal + IP), and a live
    internet reachability check with round-trip time."""
    st = {}
    # SoC temperature (millidegrees C)
    try:
        with open("/sys/class/thermal/thermal_zone0/temp") as f:
            st["temp_c"] = round(int(f.read().strip()) / 1000, 1)
    except (OSError, ValueError):
        st["temp_c"] = None
    # load average + core count
    try:
        st["load1"], st["load5"], st["load15"] = (round(x, 2) for x in os.getloadavg())
    except OSError:
        st["load1"] = st["load5"] = st["load15"] = None
    st["cpus"] = os.cpu_count()
    # memory (from /proc/meminfo, kB)
    try:
        mem = {}
        with open("/proc/meminfo") as f:
            for line in f:
                k, _, v = line.partition(":")
                mem[k.strip()] = int(v.split()[0])
        total, avail = mem.get("MemTotal", 0), mem.get("MemAvailable", 0)
        st["mem_total_mb"] = round(total / 1024)
        st["mem_used_mb"] = round((total - avail) / 1024)
        st["mem_pct"] = round((total - avail) / total * 100) if total else None
    except (OSError, ValueError):
        st["mem_total_mb"] = st["mem_used_mb"] = st["mem_pct"] = None
    # disk (root fs)
    try:
        du = shutil.disk_usage("/")
        st["disk_total_gb"] = round(du.total / 1e9, 1)
        st["disk_used_gb"] = round(du.used / 1e9, 1)
        st["disk_pct"] = round(du.used / du.total * 100)
    except OSError:
        st["disk_total_gb"] = st["disk_used_gb"] = st["disk_pct"] = None
    # uptime
    try:
        with open("/proc/uptime") as f:
            st["uptime_s"] = int(float(f.read().split()[0]))
    except (OSError, ValueError):
        st["uptime_s"] = None
    # Pi power/throttle flags (vcgencmd bitmask) — the tell for a flaky car supply
    rc, out = sh(["vcgencmd", "get_throttled"], 5)
    if rc == 0 and "throttled=" in out:
        v = int(out.strip().split("=")[1], 16)
        st["throttled_hex"] = hex(v)
        st["undervolt_now"] = bool(v & 0x1)
        st["undervolt_ever"] = bool(v & 0x10000)
        st["throttle_now"] = bool(v & 0x4)
        st["throttle_ever"] = bool(v & 0x40000)
    else:
        st["throttled_hex"] = None
    # primary uplink: the interface the kernel actually routes the internet over
    # (so USB tether / WiFi / wired are reported truthfully, not just WiFi)
    net = {"link": None, "name": None, "ssid": None, "signal": None, "ip": None, "iface": None}
    _, rt = sh(["ip", "route", "get", "1.1.1.1"], 5)   # "... dev eth1 src 172.20.10.4 ..."
    mdev, msrc = re.search(r"\bdev\s+(\S+)", rt), re.search(r"\bsrc\s+(\S+)", rt)
    iface = mdev.group(1) if mdev else None
    net["iface"], net["ip"] = iface, (msrc.group(1) if msrc else None)
    if iface and iface.startswith("wl"):
        net["link"] = "wifi"
        _, out = sh(["nmcli", "-t", "-f", "ACTIVE,SSID,SIGNAL", "dev", "wifi"], 10)
        for line in out.splitlines():
            p = line.split(":")
            if p and p[0] == "yes":
                net["ssid"] = p[1] or None
                net["signal"] = int(p[2]) if len(p) > 2 and p[2].isdigit() else None
                break
        net["name"] = net["ssid"] or "Wi-Fi"
    elif iface:
        # wired/tethered — flag the iPhone USB tether by its Apple 172.20.10.0/28 subnet
        if (net["ip"] or "").startswith("172.20.10."):
            net["link"], net["name"] = "usb", "iPhone (USB)"
        else:
            net["link"], net["name"] = "eth", f"{iface} (wired)"
    else:
        net["name"] = "offline"
    st["net"] = net
    # live internet reachability + round-trip ("last ping")
    rc, out = sh(["ping", "-c", "1", "-W", "1", "1.1.1.1"], 5)
    st["online"] = rc == 0
    m = re.search(r"time=([\d.]+)", out) if rc == 0 else None
    st["ping_ms"] = round(float(m.group(1)), 1) if m else None
    st["checked_ts"] = time.time()
    return st


def imu_live():
    """Latest IMU + environment snapshot published by civic-recorder (LIVE file).
    Fresh flag lets the hub distinguish live motion data from a stale/absent sensor."""
    try:
        with open(LIVE) as f:
            snap = json.load(f)
    except (OSError, ValueError):
        return {"fresh": False, "imu": None, "env": None}
    snap["fresh"] = os.path.exists(LIVE) and (time.time() - os.path.getmtime(LIVE) < 3)
    return snap


def ap_up_check():
    _, out = sh(["nmcli", "-t", "-f", "NAME", "connection", "show", "--active"], 5)
    return any("hotspot" in ln.lower() for ln in out.splitlines())


def ap_info(client_ip):
    """AP status for the admin hub's QR buttons. The password is returned ONLY to
    non-guest clients — a guest on the AP subnet (10.42.0.x) never gets it."""
    info = {"up": ap_up_check(), "ssid": "civic", "ip": "10.42.0.1",
            "guest_url": "http://10.42.0.1:8098/", "pass": None}
    if not (client_ip or "").startswith(AP_SUBNET):
        try:
            with open(AP_PASS_FILE) as f:
                info["pass"] = f.read().strip()
        except OSError:
            pass
    return info


def ism_decodes(n=80):
    cont = rtl_container()
    if not cont:
        return {"running": False, "mode": current_mode(), "decodes": []}
    _, raw = sh(["docker", "logs", "--tail", str(n), cont], 15)
    decs = []
    for line in raw.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                decs.append(json.loads(line))
            except ValueError:
                pass
    return {"running": True, "mode": current_mode(), "decodes": decs[-n:]}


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
            self._send(200, {"mode": current_mode(), "containers": sorted(running())})
        elif self.path == "/gps":
            self._send(200, gps())
        elif self.path == "/ism":
            self._send(200, ism_decodes())
        elif self.path == "/imu":
            self._send(200, imu_live())
        elif self.path == "/rec":
            self._send(200, rec_status())
        elif self.path == "/stats":
            self._send(200, system_stats())
        elif self.path == "/drives":
            self._send(200, list_drives())
        elif self.path == "/ap":
            self._send(200, ap_info(self.client_address[0]))
        elif self.path == "/config":
            # site config the hub needs (kept out of git; sourced from civic.env)
            self._send(200, {"trip_viewer_url": TRIP_VIEWER_URL})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.path.startswith("/mode/"):
            mode = self.path.rsplit("/", 1)[-1]
            if mode not in ("sdr", "adsb", "ism", "tpms", "sweep"):
                return self._send(400, {"error": "bad mode"})
            rc, out = set_mode(mode)
            self._send(200 if rc == 0 else 500,
                       {"ok": rc == 0, "mode": current_mode(), "output": out[-800:]})
        elif self.path.startswith("/process/"):
            drive = self.path.rsplit("/", 1)[-1]
            rc, out = process_drive(drive)
            self._send(200 if rc == 0 else 500, {"ok": rc == 0, "output": out[-800:]})
        elif self.path.startswith("/convert/"):
            drive = self.path.rsplit("/", 1)[-1]
            rc, out = convert_trip(drive)
            self._send(200 if rc == 0 else 500, {"ok": rc == 0, "output": out[-800:]})
        elif self.path.startswith("/delete/"):
            drive = self.path.rsplit("/", 1)[-1]
            rc, out = delete_drive(drive)
            self._send(200 if rc == 0 else 500, {"ok": rc == 0, "output": out[-800:]})
        elif self.path == "/aggregate":
            rc, out = aggregate()
            self._send(200 if rc == 0 else 500, {"ok": rc == 0, "output": out[-800:]})
        else:
            self._send(404, {"error": "not found"})

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    _intended_mode = _load_intended()            # resume intent across a control-plane restart
    threading.Thread(target=_watchdog, daemon=True).start()
    print(f"civic-control on :{PORT} (mode watchdog on; intended={_intended_mode})", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
