"""What the scrub gate may say about how often the car goes somewhere.

Runs publish.py on made-up drives in a made-up place. Run with:  python -m pytest tests
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "publish"))
import publish  # noqa: E402

BUSY = (10.200, 20.200)     # 40 drives pass through this square
QUIET = (10.260, 20.260)    # only 2 drives pass through this one
HOME = (10.000, 20.000)     # the private zone, far from both


def jsonl(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))


def run(tmp_path, monkeypatch, routes):
    """Fabricate one drive per route, run the real publish.py over them, and return what it wrote."""
    drives, out = tmp_path / "drives", tmp_path / "out"
    for i, places in enumerate(routes):
        d = drives / f"20260101T00{i:02d}00Z"
        d.mkdir(parents=True)
        jsonl(d / "track.jsonl", [{"mode": 3, "lat": la, "lon": lo} for la, lo in places for _ in range(2)])
        jsonl(d / "accel.jsonl", [{"lat": la, "lon": lo, "a": a} for la, lo in places for a in (9.7, 9.9)])
        jsonl(d / "sweep.jsonl", [{"edges_mhz": [100, 101], "db": [-20.0], "_gps": {"lat": la, "lon": lo}}
                                  for la, lo in places])
        jsonl(d / "decodes.jsonl", [{"type": "TPMS", "model": "Made-up", "id": i, "_gps": {"lat": la, "lon": lo}}
                                    for la, lo in places])
    config = tmp_path / "config.json"
    config.write_text(json.dumps({
        "geofences": [{"lat": HOME[0], "lon": HOME[1], "radius_m": 600}],
        "grid_deg": 0.003, "k_min": 3, "delay_days": 3,
        "drives_dir": str(drives), "out_dir": str(out)}))
    monkeypatch.setattr(sys, "argv", ["publish.py", str(config)])
    publish.main()
    wrote = {name: json.loads((out / f"{name}.geojson").read_text())["features"]
             for name in ("tracks", "roughness", "rf_density")}
    return wrote | {"tpms_density": json.loads((out / "tpms_density.json").read_text())["cells"]}


@pytest.fixture
def published(tmp_path, monkeypatch):
    """40 drives through the busy square; 2 of them went on to the quiet one."""
    return run(tmp_path, monkeypatch, [[BUSY, QUIET]] * 2 + [[BUSY]] * 38)


@pytest.mark.parametrize("name", ["tracks", "rf_density"])
def test_forty_drives_publish_as_eight(published, name):
    assert [f["properties"]["count"] for f in published[name]] == [8]


@pytest.mark.parametrize("name", ["tracks", "roughness", "rf_density"])
def test_two_drives_publish_nothing(published, name):
    lats = [f["geometry"]["coordinates"][1] for f in published[name]]
    assert lats == [pytest.approx(BUSY[0], abs=0.002)]      # the busy square, and only that one


def test_time_spent_in_a_square_is_not_published(published):
    assert [set(f["properties"]) for f in published["roughness"]] == [{"rms"}]


def test_squares_are_not_listed_in_the_order_they_were_driven(tmp_path, monkeypatch):
    heading_south = [(10.3 - i * 0.003, 20.2) for i in range(5)]
    wrote = run(tmp_path, monkeypatch, [heading_south] * 3)
    for name, squares in wrote.items():
        lats = [(s.get("cell") or s["geometry"]["coordinates"])[1] for s in squares]
        assert len(lats) == 5 and lats == sorted(lats), name


G = 0.003
SQUARE = (10.2, 20.2)                                 # spans 0.0015 degrees (about 165 m) each way
ZONES = {                                             # each zone's near edge is `gap` degrees east of the center
    "circle": lambda gap: {"lat": 10.2, "lon": 20.2 + gap + 0.001, "radius_m": 109},
    "rectangle": lambda gap: {"min_lat": 10.19, "max_lat": 10.21, "min_lon": 20.2 + gap, "max_lon": 20.23},
    "tilted block": lambda gap: {"polygon": [[10.2, 20.2 + gap], [10.22, 20.23], [10.2, 20.26], [10.18, 20.23]]},
    "thin strip": lambda gap: {"polygon": [[10.1, 20.2 + gap], [10.3, 20.2 + gap], [10.3, 20.2 + gap + 0.0001],
                                           [10.1, 20.2 + gap + 0.0001]]},
}


@pytest.mark.parametrize("kind", ZONES)
def test_a_square_that_overlaps_a_private_zone_counts_as_private(kind):
    assert publish.touches_zone(SQUARE, ZONES[kind](0.0012), G)        # reaches inside, misses the center
    assert not publish.touches_zone(SQUARE, ZONES[kind](0.0018), G)    # stops short of the square


def test_a_square_wholly_inside_or_around_a_zone_is_private():
    around = {"polygon": [[10.1, 20.1], [10.3, 20.1], [10.3, 20.3], [10.1, 20.3]]}
    tiny = {"polygon": [[10.2005, 20.2005], [10.2007, 20.2005], [10.2006, 20.2007]]}
    assert publish.touches_zone(SQUARE, around, G) and publish.touches_zone(SQUARE, tiny, G)


@pytest.mark.parametrize("decode, band", [
    ({"freq": 315.0}, "315"),
    ({"freq1": 314.95, "freq2": 315.05}, "315"),     # two-tone sensors carry no "freq"
    ({"freq1": 433.9}, "433"),
    ({}, "other"),
])
def test_tire_sensors_are_banded_by_their_carrier(decode, band):
    assert publish.band_of(publish.carrier_mhz(decode)) == band


def verify(config):
    import subprocess
    gate = Path(publish.__file__).with_name("verify_geofence.py")
    return subprocess.run([sys.executable, str(gate), str(config)], capture_output=True, text=True)


def test_the_gate_passes_clean_output_and_blocks_a_leak(tmp_path, monkeypatch):
    run(tmp_path, monkeypatch, [[BUSY]] * 5)
    config, tracks = tmp_path / "config.json", tmp_path / "out" / "tracks.geojson"
    assert verify(config).returncode == 0

    doc = json.loads(tracks.read_text())
    doc["features"].append({"type": "Feature", "properties": {"count": 3},
                            "geometry": {"type": "Point", "coordinates": [HOME[1], HOME[0]]}})
    tracks.write_text(json.dumps(doc))
    assert verify(config).returncode == 1                       # a square at home

    doc["features"] = doc["features"][:1]
    doc["features"][0]["properties"]["count"] = 40
    tracks.write_text(json.dumps(doc))
    assert verify(config).returncode == 1                       # a count above the cap
