"""The adapter that tags motion samples with a position. Run with:  python -m pytest tests"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "publish"))
import trip_to_drive as t2d  # noqa: E402

T0 = 1_780_000_000.0                       # the Pi's clock at the first fix
WRONG_BY = 3 * 86400.0                     # GPS time is 3 days ahead: the Pi booted with a stale clock


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


def make_trip(tmp_path, imu):
    """A 10 s drive heading north, one fix a second. gps.csv carries GPS time (as civic_to_trip writes
    it); the raw track carries both clocks; imu.csv carries the Pi's clock."""
    trip, raw = tmp_path / "trip", tmp_path / "raw"
    trip.mkdir(); raw.mkdir()
    fixes = [(T0 + i, 10.0 + i * 0.001, 20.0) for i in range(10)]
    (trip / "gps.csv").write_text("ts,lat,lon,speed_kph\n" +
                                  "".join(f"{t + WRONG_BY},{la},{lo},50\n" for t, la, lo in fixes))
    (raw / "track.jsonl").write_text("".join(json.dumps({"mode": 3, "lat": la, "lon": lo, "ts": iso(t + WRONG_BY),
                                                         "t_log": iso(t)}) + "\n" for t, la, lo in fixes))
    (trip / "imu.csv").write_text("ts,ax,ay,az,gx,gy,gz\n" + "".join(f"{t},{a},0,9.8,0,0,0\n" for t, a in imu))
    out = tmp_path / "out"
    t2d.convert(str(trip), str(out), str(raw))
    return [json.loads(line) for line in (out / "accel.jsonl").read_text().splitlines()]


def test_samples_join_on_the_pis_clock_not_gps_time(tmp_path):
    rows = make_trip(tmp_path, [(T0 + 5.1, 0.3)])
    assert [r["lat"] for r in rows] == [10.005]          # the fix logged 0.1 s away on the same clock


def test_samples_far_from_every_fix_are_dropped(tmp_path):
    rows = make_trip(tmp_path, [(T0 - 60, 0.1), (T0 + 4, 0.2), (T0 + 600, 0.3)])
    assert len(rows) == 1                                # before: all three, pinned to the end fixes


def test_a_frozen_sensor_is_dropped_but_a_live_one_is_kept(tmp_path):
    live = [(T0 + i / 50, 0.1 * (i % 7)) for i in range(100)]
    stuck = [(T0 + 2 + i / 50, 0.42) for i in range(t2d.FROZEN_RUN)]
    rows = make_trip(tmp_path, live + stuck)
    assert len(rows) == len(live)


def test_without_a_raw_track_it_falls_back_to_gps_time(tmp_path):
    fixes = [(T0 + i, 10.0, 20.0) for i in range(3)]
    rows = list(t2d.join_to_fixes([(T0 + 1, 0.5, (1, 0, 0))], fixes))
    assert rows == [(T0 + 1, 10.0, 20.0, 0.5)]
