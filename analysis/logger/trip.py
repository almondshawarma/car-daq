"""Trip writer — produces the exact folder the homelab ingester (`car_ingest.py`) reads:

    trips/<session-ISO>/
        imu.csv   ts,ax,ay,az,gx,gy,gz
        gps.csv   ts,lat,lon,alt_m,speed_kph,heading,sats,hdop
        obd.csv   ts,speed_kph,rpm,...
        can.csv   ts,<opendbc signals>            (extension)
        env.csv   ts,temp_c,humidity_pct,pressure_hpa
        session.json  {car,start,end,duration_sec,distance_km,max_speed_kph,
                       max_lat_g,max_long_g,rms_jerk,harsh_brake_events,harsh_corner_events}

`ts` = Unix epoch seconds (float, UTC). Streams a CSV per sensor stream and computes the
session.json summary on close (from the imu + gps rows it saw)."""
from __future__ import annotations
import csv
import json
import math
import os

G = 9.80665
HARSH_BRAKE_G = 0.4      # |long_g| decel threshold for a "harsh brake" event
HARSH_CORNER_G = 0.4     # |lat_g| threshold for a "harsh corner" event


def _haversine_km(a, b):
    (lat1, lon1), (lat2, lon2) = a, b
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(h)))


class Trip:
    def __init__(self, out_dir: str, session: str, car: str = "civic"):
        self.dir = os.path.join(out_dir, session)
        os.makedirs(self.dir, exist_ok=True)
        self.session, self.car = session, car
        self._files: dict[str, tuple] = {}   # stream -> (fh, writer, header)
        self._imu: list[tuple] = []          # (ts, long_g, lat_g)
        self._gps: list[tuple] = []          # (ts, lat, lon, speed_kph)
        self._t0 = self._t1 = None

    def write(self, stream: str, ts: float, row: dict):
        if not row:
            return
        if stream not in self._files:
            header = ["ts"] + list(row.keys())
            fh = open(os.path.join(self.dir, f"{stream}.csv"), "w", newline="")
            w = csv.DictWriter(fh, fieldnames=header)
            w.writeheader()
            self._files[stream] = (fh, w, header)
        fh, w, header = self._files[stream]
        w.writerow({"ts": f"{ts:.6f}", **{k: row.get(k) for k in header if k != "ts"}})
        self._t0 = ts if self._t0 is None else min(self._t0, ts)
        self._t1 = ts if self._t1 is None else max(self._t1, ts)
        if stream == "imu":
            self._imu.append((ts, row.get("ax", 0.0) / G, row.get("ay", 0.0) / G))
        elif stream == "gps":
            self._gps.append((ts, row.get("lat"), row.get("lon"), row.get("speed_kph", 0.0)))

    def _summary(self) -> dict:
        dur = (self._t1 - self._t0) if (self._t0 and self._t1) else 0.0
        # distance + max speed from GPS
        dist = 0.0
        prev = None
        max_speed = 0.0
        for ts, lat, lon, spd in self._gps:
            if lat is not None and lon is not None:
                if prev:
                    dist += _haversine_km(prev, (lat, lon))
                prev = (lat, lon)
            max_speed = max(max_speed, spd or 0.0)
        # g's, jerk, harsh events from IMU
        max_lat = max_long = rms_acc = 0.0
        harsh_brake = harsh_corner = 0
        prev_lg = prev_ts = None
        jsq = jn = 0
        for ts, lg, latg in self._imu:
            max_long = max(max_long, abs(lg))
            max_lat = max(max_lat, abs(latg))
            if lg < -HARSH_BRAKE_G:
                harsh_brake += 1
            if abs(latg) > HARSH_CORNER_G:
                harsh_corner += 1
            if prev_lg is not None and ts > prev_ts:
                j = (lg - prev_lg) / (ts - prev_ts)
                jsq += j * j
                jn += 1
            prev_lg, prev_ts = lg, ts
        rms_jerk = math.sqrt(jsq / jn) if jn else 0.0
        import datetime
        iso = lambda t: datetime.datetime.fromtimestamp(t, datetime.timezone.utc).isoformat() if t else None
        return {
            "car": self.car, "start": iso(self._t0), "end": iso(self._t1),
            "duration_sec": round(dur, 1), "distance_km": round(dist, 3),
            "max_speed_kph": round(max_speed, 1), "max_lat_g": round(max_lat, 3),
            "max_long_g": round(max_long, 3), "rms_jerk": round(rms_jerk, 4),
            "harsh_brake_events": harsh_brake, "harsh_corner_events": harsh_corner,
        }

    def close(self):
        for fh, _, _ in self._files.values():
            fh.close()
        with open(os.path.join(self.dir, "session.json"), "w") as f:
            json.dump(self._summary(), f, indent=2)
        return self.dir
