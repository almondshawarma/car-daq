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
import json, os, socket, statistics, subprocess, threading, time
from datetime import datetime, timezone

try:
    from sensors_i2c import BME280, open_bus   # smbus BME280 driver
except Exception:
    BME280 = open_bus = None
try:
    from bno08x_imu import BNO08xIMU            # Adafruit/Blinka BNO08x (on-chip fusion)
except Exception:                              # lib/module missing -> GPS+BME only, never crash
    BNO08xIMU = None
try:
    from can_logger import CANLogger            # raw SocketCAN reader (stdlib, listen-only)
except Exception:
    CANLogger = None

DATA_ROOT = "/home/amans/civic/data/drives"   # absolute: service runs as root (~ would be /root)
LIVE = "/home/amans/civic/data/live.json"     # latest IMU+env snapshot for the hub tiles
RTL_NAMES = ["civic-tpms", "civic-rtl433"]    # whichever decode mode is active
SBS_ADDR = ("127.0.0.1", 30003)               # dump1090/readsb SBS BaseStation stream (ADS-B mode)
ADSB_MIN_S = 10.0                             # at most one record per aircraft per this many seconds
SWEEP_CSV = "/home/amans/civic/data/sweep-live.csv"   # rtl_power writes here in sweep mode
SWEEP_UNIT = "civic-sweep"
SWEEP_F0, SWEEP_F1, SWEEP_NB = 24.0, 470.0, 24        # compress each full sweep into 24 coarse MHz bands
SWEEP_EDGES = [SWEEP_F0 + i * (SWEEP_F1 - SWEEP_F0) / SWEEP_NB for i in range(SWEEP_NB + 1)]
SWEEP_EMIT_MAX = 30.0                                  # emit at least this often, even mid-pass (safety)
GPS_PERIOD = 1.0
IMU_HZ = 50.0                                  # accel/gyro sample rate (braking/cornering g's)
STALE_READS = int(IMU_HZ)                      # 1 s of identical IMU readings = frozen sensor -> reset
ENV_PERIOD = 1.0                              # BME280 temp/pressure/humidity

now_iso = lambda: datetime.now(timezone.utc).isoformat()
drive_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
drive_dir = os.path.join(DATA_ROOT, drive_id)
os.makedirs(drive_dir, exist_ok=True)
TRACK = os.path.join(drive_dir, "track.jsonl")
DECODES = os.path.join(drive_dir, "decodes.jsonl")
IMU = os.path.join(drive_dir, "imu.jsonl")
ENV = os.path.join(drive_dir, "env.jsonl")
ADSB = os.path.join(drive_dir, "adsb.jsonl")
SWEEP = os.path.join(drive_dir, "sweep.jsonl")
CAN = os.path.join(drive_dir, "can.jsonl")

_last = {"lat": None, "lon": None, "speed_kph": None, "mode": 0}
_live = {"imu": None, "env": None}            # newest reads, published to LIVE for the hub
_lock = threading.Lock()
_bus_lock = threading.Lock()                  # serialize the shared I2C bus: BNO (Blinka) vs BME (smbus)


def publish_live():
    tmp = LIVE + ".tmp"
    with _lock:
        snap = {"t": now_iso(), "imu": _live["imu"], "env": _live["env"]}
    try:
        with open(tmp, "w") as f:
            json.dump(snap, f)
        os.replace(tmp, LIVE)                   # atomic: the hub never reads a half-written file
    except OSError:
        pass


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


def dump1090_running():
    _, out = sh(["docker", "ps", "--format", "{{.Names}}"], 10)
    return "dump1090" in out.split()


# SBS "MSG" fields we keep (0-indexed): 4 hex, 10 callsign, 11 alt(ft), 12 gs(kt), 13 track, 14 lat, 15 lon
_SBS_FIELDS = {10: ("flight", str), 11: ("alt_ft", int), 12: ("gs_kt", float),
               13: ("track", float), 14: ("lat", float), 15: ("lon", float)}


def adsb_loop():
    """Log ADS-B aircraft heard on 1090 MHz whenever ADS-B mode is active. Reads readsb's SBS
    BaseStation stream (localhost:30003). Idles when the dongle is on another mode (e.g. a guest
    switched it to TPMS/SDR) and reconnects when it returns — so it just records whatever is active."""
    ac = {}                                   # hex -> {fields..., _log: last-write time}
    while True:
        if not dump1090_running():
            time.sleep(3); continue
        try:
            s = socket.create_connection(SBS_ADDR, timeout=5)
        except OSError:
            time.sleep(3); continue
        s.settimeout(5); buf = ""
        with open(ADSB, "a") as f:
            while dump1090_running():
                try:
                    chunk = s.recv(4096).decode("ascii", "ignore")
                except socket.timeout:
                    continue
                except OSError:
                    break
                if not chunk:
                    break
                buf += chunk
                while "\n" in buf:
                    line, buf = buf.split("\n", 1)
                    p = line.split(",")
                    if len(p) < 16 or p[0] != "MSG" or not p[4].strip():
                        continue
                    d = ac.setdefault(p[4].strip(), {"hex": p[4].strip(), "_log": 0.0})
                    for i, (key, cast) in _SBS_FIELDS.items():
                        v = p[i].strip()
                        if v:
                            try:
                                d[key] = cast(v)
                            except ValueError:
                                pass
                    now = time.time()
                    if now - d["_log"] >= ADSB_MIN_S:      # throttle: one record / aircraft / 10 s
                        d["_log"] = now
                        rec = {k: d.get(k) for k in ("hex", "flight", "alt_ft", "gs_kt", "track", "lat", "lon")}
                        with _lock:
                            rec["_gps"] = {k: _last.get(k) for k in ("lat", "lon", "speed_kph", "mode")}
                        rec["_t_log"] = now_iso()
                        f.write(json.dumps(rec) + "\n"); f.flush()
            if len(ac) > 3000:
                cut = time.time() - 120
                ac = {k: v for k, v in ac.items() if v["_log"] > cut}
        try:
            s.close()
        except OSError:
            pass
        time.sleep(2)


def sweep_active():
    rc, _ = sh(["/usr/bin/systemctl", "is-active", "--quiet", SWEEP_UNIT], 5)
    return rc == 0


def _emit_sweep(out, bands):
    """Write one GPS-tagged spectrum snapshot: median dB per coarse band."""
    db = [round(statistics.median(v), 1) if v else None for v in bands]
    with _lock:
        gps = {k: _last.get(k) for k in ("lat", "lon", "speed_kph", "mode")}
    out.write(json.dumps({"t": now_iso(), "edges_mhz": [round(e, 1) for e in SWEEP_EDGES],
                          "db": db, "_gps": gps}) + "\n")
    out.flush()


def sweep_loop():
    """Broadband RF survey: tail rtl_power's rolling CSV whenever sweep mode is active, group rows
    into full sweeps (one per timestamp), compress each to coarse MHz bands, GPS-tag -> sweep.jsonl.
    Idles/resets when the mode isn't active (guest switched away) — records whatever is running."""
    step0 = SWEEP_EDGES[1] - SWEEP_EDGES[0]
    fresh = lambda: [[] for _ in range(SWEEP_NB)]
    pos, cur_ts, bands, t_emit = 0, None, fresh(), time.time()
    while True:
        if not sweep_active():
            time.sleep(3); pos, cur_ts, bands, t_emit = 0, None, fresh(), time.time(); continue
        try:
            sz = os.path.getsize(SWEEP_CSV)
        except OSError:
            time.sleep(2); continue
        if sz < pos:                                  # rtl_power truncated -> new sweep session
            pos, cur_ts, bands = 0, None, fresh()
        if sz <= pos:
            time.sleep(2); continue
        with open(SWEEP_CSV) as cf:
            cf.seek(pos); lines = cf.readlines(); pos = cf.tell()
        with open(SWEEP, "a") as out:
            for line in lines:
                p = line.split(",")
                if len(p) < 7:
                    continue
                ts = p[0].strip() + " " + p[1].strip()
                if cur_ts is not None and ts != cur_ts and any(bands):   # pass boundary -> emit
                    _emit_sweep(out, bands); bands, t_emit = fresh(), time.time()
                cur_ts = ts
                try:
                    lo, step = float(p[2]), float(p[4])
                except ValueError:
                    continue
                for i, v in enumerate(p[6:]):
                    v = v.strip()
                    if not v:
                        continue
                    try:
                        db = float(v)
                    except ValueError:
                        continue
                    bi = int(((lo + i * step) / 1e6 - SWEEP_F0) / step0)
                    if 0 <= bi < SWEEP_NB:
                        bands[bi].append(db)
            if any(bands) and time.time() - t_emit > SWEEP_EMIT_MAX:      # safety: never go silent
                _emit_sweep(out, bands); bands, t_emit = fresh(), time.time()
        time.sleep(4)


def imu_loop(imu):
    period = 1.0 / IMU_HZ
    every = max(1, int(IMU_HZ // 5))           # publish live + flush at ~5 Hz
    n = 0
    fails = 0                                  # consecutive read failures (SHTP desync / brownout)
    last, same = None, 0                       # run of identical readings
    with open(IMU, "a") as f:
        while True:
            t0 = time.time()
            try:
                with _bus_lock:
                    r = imu.read()
                # A stuck sensor raises nothing: the driver keeps handing back its last report.
                # Thirteen noisy channels never repeat exactly for a second, so a run that long is
                # a freeze (one drive logged the same reading 300,655 times). Treat it as a failed
                # read: it isn't logged, and the reset below brings the sensor back.
                key = tuple(v for k, v in r.items() if k != "amag")
                same = same + 1 if key == last else 0
                last = key
                if same >= STALE_READS:
                    if same == STALE_READS:
                        print(f"IMU frozen: {STALE_READS} identical readings in a row", flush=True)
                    raise RuntimeError("IMU frozen")
                fails = 0
            except Exception:
                fails += 1
                # A sustained run of failures used to zero out the rest of the drive. Instead,
                # hardware-reset the sensor (first at ~5 s of failure, then backing off) so it
                # recovers mid-drive. Bounded corruption just skips samples as before.
                if fails == 15 or (fails > 15 and fails % 150 == 0):
                    try:
                        with _bus_lock:
                            imu.reset()
                        print(f"IMU re-init after {fails} failed reads", flush=True)
                    except Exception as e:
                        print(f"IMU re-init failed ({fails}): {e}", flush=True)
                time.sleep(0.3); continue      # transient SHTP/I²C hiccup — skip a sample, keep going
            r["t"] = now_iso()                 # driver already provides amag (linear-accel magnitude)
            f.write(json.dumps(r) + "\n")
            with _lock:
                _live["imu"] = r
            n += 1
            if n % every == 0:
                f.flush(); publish_live()
            dt = period - (time.time() - t0)
            if dt > 0:
                time.sleep(dt)


def can_loop(canr):
    """Bank raw CAN frames (READ-ONLY). Quiet/absent bus -> read() returns None, we just wait.
    A 500k bus can push a few thousand frames/s, so flush in batches, not per frame."""
    n = 0
    with open(CAN, "a") as f:
        while True:
            fr = canr.read()
            if fr is None:
                continue
            fr["t"] = now_iso()
            f.write(json.dumps(fr) + "\n")
            n += 1
            if n % 200 == 0:
                f.flush()


def env_loop(bme):
    with open(ENV, "a") as f:
        while True:
            try:
                with _bus_lock:
                    r = bme.read()
            except OSError:
                time.sleep(2); continue
            r["t"] = now_iso()
            f.write(json.dumps(r) + "\n"); f.flush()
            with _lock:
                _live["env"] = r
            publish_live()
            time.sleep(ENV_PERIOD)


if __name__ == "__main__":
    with open(os.path.join(drive_dir, "meta.json"), "w") as f:
        json.dump({"drive_id": drive_id, "started": now_iso(), "host": os.uname().nodename}, f)
    print(f"civic-recorder: drive {drive_id} -> {drive_dir}")

    # I²C sensors: start each thread only if it inits cleanly — the recorder must keep
    # banking GPS whether or not the IMU/BME are present.
    _imu = _bme = None
    # IMU: BNO08x via Adafruit/Blinka (own I2C handle; on-chip fusion + raw sensors)
    if BNO08xIMU:
        try:
            _imu = BNO08xIMU()                  # driver pulse-resets + retries internally
        except Exception as e:
            print(f"IMU init skipped: {e}", flush=True)
    # BME280 via smbus (shares the physical bus with the BNO -> guarded by _bus_lock)
    if open_bus and BME280:
        try:
            _bme = BME280(open_bus(1))
        except Exception as e:
            print(f"BME init skipped: {e}", flush=True)
    if _imu:
        threading.Thread(target=imu_loop, args=(_imu,), daemon=True).start()
        print(f"IMU (BNO08x) logging at {IMU_HZ:g} Hz -> imu.jsonl", flush=True)
    if _bme:
        threading.Thread(target=env_loop, args=(_bme,), daemon=True).start()
        print("ENV (BME280) logging -> env.jsonl", flush=True)
    # Vehicle CAN: raw frames off can0 (listen-only). can0-up.service brings the iface up.
    _can = None
    if CANLogger:
        try:
            _can = CANLogger("can0")
        except Exception as e:                     # can0 down/absent -> GPS+IMU+BME still run
            print(f"CAN init skipped: {e}", flush=True)
    if _can:
        threading.Thread(target=can_loop, args=(_can,), daemon=True).start()
        print("CAN (can0) raw frames -> can.jsonl", flush=True)

    threading.Thread(target=gps_loop, daemon=True).start()
    threading.Thread(target=adsb_loop, daemon=True).start()
    threading.Thread(target=sweep_loop, daemon=True).start()
    print("ADS-B -> adsb.jsonl (adsb mode); RF sweep -> sweep.jsonl (sweep mode)", flush=True)
    decode_loop()
