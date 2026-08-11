"""Rung-2 unified logger. Reads sensor_manifest.yaml, runs one thread per sensor at its
own rate against a common (GPS-PPS-disciplined) clock, and streams everything into one
trip folder in the `car_ingest.py` schema. Stops on Ctrl-C, a --duration, or (TODO) an
ignition-sense GPIO going low.

Run BEFORE you have hardware:
    python -m analysis.logger.logger --sim --duration 20
    # -> writes trips/<ISO>/ with imu/gps/can/env csv + session.json, ready for car_ingest.py

Real run (per manifest):
    python -m analysis.logger.logger --out /home/pi/trips
"""
from __future__ import annotations
import argparse
import datetime
import os
import queue
import threading
import time

import yaml

from analysis.drivers import load_from_manifest

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_MANIFEST = os.path.join(HERE, os.pardir, "sensor_manifest.yaml")


def _session_id() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H-%M-%S")


def _driver_loop(drv, q: "queue.Queue", stop: threading.Event):
    period = drv.period
    nxt = time.time()
    while not stop.is_set():
        t = time.time()
        try:
            row = drv.sample()
        except Exception as e:  # never let one sensor kill the trip
            row = {}
            print(f"[{drv.name}] sample error: {e}")
        if row:
            q.put((drv.stream, t, row))
        nxt += period
        sleep = nxt - time.time()
        if sleep > 0:
            stop.wait(sleep)
        else:
            nxt = time.time()  # we fell behind; resync


def run(manifest_path: str, out_dir: str, sim: bool, duration: float | None):
    with open(manifest_path) as f:
        manifest = yaml.safe_load(f)
    drivers = load_from_manifest(manifest, sim=sim)
    if not drivers:
        raise SystemExit("no enabled sensors in the manifest")
    for d in drivers:
        d.open()
    print(f"logging {len(drivers)} sensors: {', '.join(d.name for d in drivers)}"
          + (" [SIM]" if sim else ""))

    from analysis.logger.trip import Trip
    session = _session_id()
    trip = Trip(out_dir, session, car=manifest.get("car", "civic"))

    q: "queue.Queue" = queue.Queue(maxsize=10000)
    stop = threading.Event()
    threads = [threading.Thread(target=_driver_loop, args=(d, q, stop), daemon=True) for d in drivers]
    for t in threads:
        t.start()

    t_end = (time.time() + duration) if duration else None
    n = 0
    try:
        while True:
            if t_end and time.time() >= t_end:
                break
            try:
                stream, ts, row = q.get(timeout=0.5)
            except queue.Empty:
                continue
            trip.write(stream, ts, row)
            n += 1
    except KeyboardInterrupt:
        print("\nstopping…")
    finally:
        stop.set()
        for t in threads:
            t.join(timeout=1.0)
        while not q.empty():                # drain the tail
            stream, ts, row = q.get()
            trip.write(stream, ts, row)
            n += 1
        for d in drivers:
            try:
                d.close()
            except Exception:
                pass
        path = trip.close()
    print(f"wrote {n} samples -> {path}")
    print("  rsync it to the Obelisk with analysis/logger/upload.py; car_ingest.py ingests it.")
    return path


def main():
    ap = argparse.ArgumentParser(description="Helios Car DAQ unified logger")
    ap.add_argument("--manifest", default=DEFAULT_MANIFEST)
    ap.add_argument("--out", default=os.path.join(HERE, os.pardir, "data", "raw"))
    ap.add_argument("--sim", action="store_true", help="simulation mode (no hardware)")
    ap.add_argument("--duration", type=float, default=None, help="seconds, then stop")
    a = ap.parse_args()
    run(a.manifest, a.out, a.sim, a.duration)


if __name__ == "__main__":
    main()
