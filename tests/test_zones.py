"""What the zone editor promises: the preview is the truth, and a shared copy gives nothing away.

Every drive here is made up, in a made-up place. Run with:  python -m pytest tests
"""
import csv
import json
import random
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "publish"), str(REPO / "validate")]
import publish  # noqa: E402
import publisher  # noqa: E402
import share  # noqa: E402
import zones  # noqa: E402
from validate_trip import validate  # noqa: E402

G = 0.003
HOME = (10.0, 20.0)
ZONE = {"lat": 10.001, "lon": 20.001, "radius_m": 600, "_label": "home"}
T0 = datetime(2026, 3, 17, 14, 5, 9, tzinfo=timezone.utc).timestamp()      # a Tuesday afternoon
OPEN = {"ends_m": 0, "hide_date": False, "sensors": list(share.SENSORS)}   # share as much as the tool ever will


def table(path, header, rows):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def rows(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


@pytest.fixture
def trip(tmp_path):
    """Leaves home, drives 8 km east at about 80 km/h, comes back. Every sensor runs the whole time and starts
    30 s before GPS does. GPS drops out for 20 s on the way. Each sensor row carries the true time in a
    second column, which a real file wouldn't have, so a test can tell where the car really was."""
    d = tmp_path / "trips" / "2026-03-17T14-04-39"
    d.mkdir(parents=True)
    east = [HOME[1] + 0.0002 * i for i in range(365)]
    path = east + east[::-1]
    gps = [(T0 + i, HOME[0], lo, 80) for i, lo in enumerate(path) if not 200 <= i < 220]
    table(d / "gps.csv", ["ts", "lat", "lon", "speed_kph"], [(f"{t:.6f}", la, lo, v) for t, la, lo, v in gps])
    for s in ("imu", "mag", "obd", "can", "env"):
        ticks = [T0 - 30 + i / 5 for i in range(5 * (len(path) + 60))]
        table(d / f"{s}.csv", ["ts", "true_ts", "value", "VIN", "odometer_km"], [(f"{t:.6f}", t, 1, "SECRETVIN", 4242) for t in ticks])
    (d / "dashcam.csv").write_text("secret")
    (d / "decodes.jsonl").write_text("secret")
    (d / "session.json").write_text(json.dumps({"start": "2026-03-17T14:04:39+00:00", "distance_km": 16, "car": "civic"}))
    return d


def where(trip):
    return {round(float(r["ts"])): (float(r["lat"]), float(r["lon"])) for r in rows(trip / "gps.csv")}


# --- the shared copy ---------------------------------------------------------------------------------

def test_nothing_recorded_near_home_is_in_the_copy_from_any_sensor(trip, tmp_path):
    out = Path(share.share(trip, tmp_path / "out", [ZONE], OPEN)["path"])
    kept = rows(out / "gps.csv")
    assert 100 < len(kept) < 710
    for r in kept:
        assert publish.haversine((float(r["lat"]), float(r["lon"])), (ZONE["lat"], ZONE["lon"])) > ZONE["radius_m"]
    truth = where(trip)
    for s in ("imu", "mag", "obd", "can", "env"):
        got = [float(r["true_ts"]) for r in rows(out / f"{s}.csv")]
        assert len(got) > 500, s
        for t in got:                                   # GPS on both sides of every sample, both clear of the zone
            for sec in (int(t), int(t) + (t % 1 > 0)):
                assert sec in truth, f"{s} has a sample from when GPS was out"
                assert publish.haversine(truth[sec], (ZONE["lat"], ZONE["lon"])) > ZONE["radius_m"], s


def test_video_radio_logs_vin_and_odometer_never_go(trip, tmp_path):
    out = Path(share.share(trip, tmp_path / "out", [ZONE], OPEN)["path"])
    assert {p.name for p in out.iterdir()} == {f"{s}.csv" for s in share.SENSORS} | {"session.json"}
    everything = "".join(p.read_text() for p in out.iterdir()).lower()
    assert not any(x in everything for x in ("secret", "vin", "odometer", "4242"))


def test_the_copy_says_nothing_about_the_zones_or_the_original(trip, tmp_path):
    out = Path(share.share(trip, tmp_path / "out", [ZONE], OPEN)["path"])
    session = json.loads((out / "session.json").read_text())
    assert set(session) == {"start", "end", "duration_sec", "distance_km", "privacy"}
    assert set(session["privacy"]) == {"scrubbed", "grid_deg", "date_hidden"}
    assert session["distance_km"] < 15 and out.name != trip.name       # both would give away the hidden part


def test_hiding_the_date_keeps_only_the_month(trip, tmp_path):
    out = Path(share.share(trip, tmp_path / "out", [ZONE], OPEN | {"hide_date": True, "sensors": ["imu"]})["path"])
    gps, imu = rows(out / "gps.csv"), rows(out / "imu.csv")
    assert out.name == "2026-03-01T00-00-00"
    assert datetime.fromtimestamp(float(gps[0]["ts"]), timezone.utc) == datetime(2026, 3, 1, tzinfo=timezone.utc)
    assert len({round(float(r["ts"]) - float(r["true_ts"]), 3) for r in imu}) == 1      # every sensor moved together


def test_the_start_and_end_can_be_hidden_without_drawing_a_zone(trip, tmp_path):
    out = Path(share.share(trip, tmp_path / "out", [], OPEN | {"ends_m": 700})["path"])
    for r in rows(out / "gps.csv"):
        assert publish.haversine((float(r["lat"]), float(r["lon"])), HOME) > 700


def test_only_the_chosen_sensors_go(trip, tmp_path):
    out = Path(share.share(trip, tmp_path / "out", [ZONE], OPEN | {"sensors": ["mag"]})["path"])
    assert {p.name for p in out.iterdir()} == {"gps.csv", "mag.csv", "session.json"}


def test_a_trip_whose_sensors_ran_on_another_clock_shares_gps_only(trip, tmp_path):
    (trip / "session.json").write_text(json.dumps({"source": "civic-recorder"}))
    out = Path(share.share(trip, tmp_path / "out", [ZONE], OPEN)["path"])
    assert {p.name for p in out.iterdir()} == {"gps.csv", "session.json"}


@pytest.mark.parametrize("fences", [[], [ZONE | {"radius_m": 50_000}]], ids=["nothing hidden", "everything hidden"])
def test_it_refuses_rather_than_guess(trip, tmp_path, fences):
    with pytest.raises(share.CannotShare):
        share.share(trip, tmp_path / "out", fences, OPEN)
    assert not list((tmp_path / "out").glob("*/*"))


def test_the_original_is_untouched_and_a_second_copy_does_not_overwrite_the_first(trip, tmp_path):
    before = {p.name: p.read_bytes() for p in trip.iterdir()}
    a = share.share(trip, tmp_path / "out", [ZONE], share.DEFAULTS)["path"]
    b = share.share(trip, tmp_path / "out", [ZONE], share.DEFAULTS)["path"]
    assert a != b and before == {p.name: p.read_bytes() for p in trip.iterdir()}


# --- what stops an original from being submitted -------------------------------------------------------

def test_the_validator_passes_the_copy_and_fails_the_original(trip, tmp_path):
    out = Path(share.share(trip, tmp_path / "out", [ZONE], share.DEFAULTS)["path"])
    assert validate(str(out)) == ([], [])
    assert any("original recording" in e for e in validate(str(trip))[0])
    (out / "drive.mp4").write_text("x")
    assert any("drive.mp4" in e for e in validate(str(out))[0])


def test_a_phone_recording_cannot_be_imported_straight_into_contrib():
    r = subprocess.run([sys.executable, "-m", "analysis.ingest.car_import", "x.zip", "--out", "contrib/me"],
                       cwd=REPO, capture_output=True, text=True)
    assert r.returncode == 2 and "contrib/ is public" in r.stderr


@pytest.mark.parametrize("path", ["publish/config.json", "publish/config.json.bak", "publish/config.json.tmp", "publish/zones.json"])
def test_git_ignores_the_files_that_hold_zones(path):
    assert subprocess.run(["git", "check-ignore", "-q", "--no-index", path], cwd=REPO).returncode == 0


# --- the preview ---------------------------------------------------------------------------------------

def random_zone(rng):
    la, lo = rng.uniform(10, 10.1), rng.uniform(20, 20.1)
    kind = rng.choice(["circle", "rectangle", "fence"])
    if kind == "circle":
        return {"lat": la, "lon": lo, "radius_m": rng.uniform(100, 4000)}
    if kind == "rectangle":
        return {"min_lat": la, "min_lon": lo, "max_lat": la + rng.uniform(-.03, .03), "max_lon": lo + rng.uniform(-.03, .03)}
    return {"polygon": [[la + rng.uniform(-.03, .03), lo + rng.uniform(-.03, .03)] for _ in range(rng.randint(3, 7))]}


def give(folder, lat, scrubbed=True):
    """A contributed copy: 20 squares west to east along one latitude."""
    folder.mkdir(parents=True)
    table(folder / "gps.csv", ["ts", "lat", "lon", "speed_kph"], [(T0 + 12 * k, lat, 20 + k * G, 90) for k in range(21)])
    (folder / "session.json").write_text(json.dumps({"privacy": {"scrubbed": scrubbed}}))


@pytest.fixture
def mapped(tmp_path, monkeypatch):
    """Publish `own` private drives and one contributed drive per name, all along the same road. Returns the squares."""
    def go(own, given, handle="me", scrubbed=True):
        root = tmp_path / f"run{len(list(tmp_path.iterdir()))}"
        (root / "drives").mkdir(parents=True)
        for i in range(own):
            d = root / "drives" / f"20260101T0000{i:02d}Z"
            d.mkdir()
            (d / "track.jsonl").write_text("\n".join(json.dumps({"mode": 3, "lat": 10.02, "lon": 20 + k * G}) for k in range(21)))
            (d / "accel.jsonl").write_text("\n".join(json.dumps({"a": k % 3, "lat": 10.02, "lon": 20 + k // 4 * G}) for k in range(80)))
        for i, who in enumerate(given):
            give(root / "contrib" / who / str(i), 10.02, scrubbed)
        (root / "config.json").write_text(json.dumps({"geofences": [AWAY], "handle": handle, "contrib_dir": str(root / "contrib"),
                                                      "drives_dir": str(root / "drives"), "out_dir": str(root / "out")}))
        monkeypatch.setattr(sys, "argv", ["publish.py", str(root / "config.json")])
        publish.main()
        read = lambda name: json.loads((root / "out" / name).read_text())
        return [f["properties"]["count"] for f in read("tracks.geojson")["features"]], read("roughness.geojson")["features"], read("stats.json")["totals"]
    return go


def test_contributed_drives_reach_the_map(mapped):
    counts, _, totals = mapped(0, ["ann", "bo", "cy"])
    assert len(counts) >= 20 and set(counts) == {3} and totals["contributed_drives"] == 3 and totals["drives"] == 0


def test_contributed_drives_never_reveal_a_place_you_went_once_or_twice(mapped):
    """Contributed tracks are public, so a reader can subtract them from any count we publish."""
    assert mapped(1, ["ann", "bo"])[0] == [] == mapped(2, ["ann", "bo"])[0]
    alone, with_mine = mapped(0, ["ann", "bo", "cy"]), mapped(2, ["ann", "bo", "cy"])
    assert with_mine[0] == alone[0]                     # two drives of yours change nothing
    assert with_mine[1] == []                           # and the roughness layer, which is only yours, stays empty
    assert set(mapped(3, ["ann", "bo"])[0]) == {3}
    assert set(mapped(3, ["ann", "bo", "cy"])[0]) == {6} and mapped(3, [])[1]


def test_your_own_copies_are_not_counted_twice_and_originals_are_skipped(mapped):
    assert mapped(0, ["me"] * 3)[0] == []
    assert mapped(0, ["ann", "bo", "cy"], scrubbed=False)[0] == []


def test_the_preview_shows_exactly_what_gets_published(tmp_path, monkeypatch):
    rng = random.Random(1)
    drives = tmp_path / "drives"
    for i in range(12):                                 # wandering drives; two are too recent to publish
        when = datetime.now(timezone.utc).strftime(f"%Y%m%dT0000{i:02d}Z") if i < 2 else f"20260101T0000{i:02d}Z"
        (drives / when).mkdir(parents=True)
        la, lo, track = 10.05, 20.05, []
        for _ in range(600):
            la, lo = min(10.1, max(10, la + rng.uniform(-.004, .004))), min(20.1, max(20, lo + rng.uniform(-.004, .004)))
            track.append({"mode": 3, "lat": la, "lon": lo})
        (drives / when / "track.jsonl").write_text("\n".join(map(json.dumps, track)))
    config, seen = tmp_path / "config.json", set()
    for i in range(8):                                  # and contributed ones, over some of the same squares
        give(tmp_path / "contrib" / f"person-{i}" / "a", 10.02 + .003 * rng.randint(0, 4))
    base = {"contrib_dir": str(tmp_path / "contrib"), "grid_deg": G, "k_min": 3, "delay_days": 3, "drives_dir": str(drives), "out_dir": str(tmp_path / "out")}
    config.write_text(json.dumps(base))
    ws = zones.Workspace(str(config), str(tmp_path), str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["publish.py", str(config)])
    for _ in range(40):
        drawn = zones.clean_zones([random_zone(rng) for _ in range(rng.randint(1, 3))])
        says = ws.preview_public(drawn)
        ws.save(drawn)                                  # then publish for real, from the file the editor wrote
        publish.main()
        features = json.loads((tmp_path / "out" / "tracks.geojson").read_text())["features"]
        published = {tuple(reversed(f["geometry"]["coordinates"])) for f in features}
        assert {(a, b) for a, b, s, _ in says["cells"] if s in ("public", "exposed")} == published
        assert says["public"] == len(published)
        counts = {tuple(reversed(f["geometry"]["coordinates"])): f["properties"]["count"] for f in features}
        assert {(a, b): n for a, b, s, n in says["cells"] if s in ("public", "exposed")} == counts      # as bright as the site
        seen.add(len(published))
    assert len(seen) > 20                               # the zones really did change what came out


def test_shrinking_a_zone_says_what_it_would_expose(tmp_path):
    for i in range(3):
        d = tmp_path / "drives" / f"20260101T00000{i}Z"
        d.mkdir(parents=True)
        (d / "track.jsonl").write_text("\n".join(json.dumps({"mode": 3, "lat": 10.0, "lon": 20 + k * G}) for k in range(20)))
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"geofences": [ZONE | {"radius_m": 3000}], "drives_dir": str(tmp_path / "drives")}))
    ws = zones.Workspace(str(config), "", "")
    assert ws.preview_public(ws.saved())["exposed"] == 0
    smaller = ws.preview_public([ZONE])
    assert smaller["exposed"] == ws.preview_public(ws.saved())["private"] - smaller["private"] > 0


# --- saving --------------------------------------------------------------------------------------------

def test_saving_changes_only_the_zones_and_keeps_a_backup(tmp_path):
    config = tmp_path / "config.json"
    config.write_text((REPO / "publish" / "config.example.json").read_text(encoding="utf-8"), encoding="utf-8")
    before = json.loads(config.read_text(encoding="utf-8"))
    ws = zones.Workspace(str(config), "", "")
    assert ws.saved() == []                             # the template's all-zero zones aren't zones
    ws.save(zones.clean_zones([ZONE]))
    after = json.loads(config.read_text(encoding="utf-8"))
    assert after == before | {"geofences": [ZONE]}
    assert json.loads((tmp_path / "config.json.bak").read_text(encoding="utf-8")) == before
    assert zones.Workspace(str(config), "", "").saved() == [ZONE]


@pytest.mark.parametrize("bad", [
    {"lat": float("nan"), "lon": 0, "radius_m": 500}, {"lat": 10, "lon": 20, "radius_m": 0}, {"lat": 99, "lon": 20, "radius_m": 500},
    {"polygon": [[10, 20], [10, 21]]}, {"polygon": []}, {"min_lat": 1, "min_lon": 2, "max_lat": 3}, {"lat": "10", "lon": 20, "radius_m": 500}])
def test_a_zone_it_cannot_read_is_an_error_not_a_gap(bad):
    with pytest.raises((ValueError, KeyError)):
        zones.clean_zones([ZONE, bad])


# --- another computer publishes the map -------------------------------------------------------------------

AWAY = {"lat": 11.0, "lon": 21.0, "radius_m": 3500.0, "_label": "away"}
NEW = {"lat": 12.0, "lon": 22.0, "radius_m": 550.0, "_label": "new"}


@pytest.fixture
def pair(tmp_path, monkeypatch):
    """This computer knows about NEW. The publishing one knows about ZONE and AWAY, and holds three drives past AWAY.
    ssh is replaced by running the same program here, so what would run on the server really runs."""
    there = tmp_path / "server" / "config.json"
    there.parent.mkdir()
    for i in range(3):
        d = tmp_path / "server" / "drives" / f"20260101T00000{i}Z"
        d.mkdir(parents=True)
        (d / "track.jsonl").write_text("\n".join(json.dumps({"mode": 3, "lat": 11.0, "lon": 21 + k * G}) for k in range(20)))
    there.write_text(json.dumps({"k_min": 3, "grid_deg": G, "drives_dir": str(tmp_path / "server" / "drives"), "geofences": [ZONE, AWAY]}))
    here = tmp_path / "laptop" / "zones.json"
    here.parent.mkdir()
    here.write_text(json.dumps({"geofences": [NEW]}))
    monkeypatch.setattr(publisher, "run", lambda link, program: subprocess.run([sys.executable, "-"], input=program, capture_output=True, text=True))
    ws = zones.Workspace(str(here), "", str(tmp_path / "contrib"), {"name": "server", "host": "x", "config": str(there), "code": str(REPO)})
    return ws, there, lambda: json.loads(there.read_text())


def names(zs):
    return {z["_label"] for z in zs}


def test_opening_shows_every_zone_from_both_and_changes_neither(pair):
    ws, there, _ = pair
    before = there.read_bytes(), Path(ws.path).read_bytes()
    differs = ws.meet(ws.saved())
    assert names(differs["add"]) == {"home", "away"} and differs["lacks"] == 1
    assert before == (there.read_bytes(), Path(ws.path).read_bytes())


def test_saving_puts_the_same_zones_on_both_and_keeps_the_other_settings(pair):
    ws, there, config = pair
    before = config()
    every = ws.saved() + ws.meet(ws.saved())["add"]
    ws.save(every)
    assert ws.send(every) == {"name": "server", "add": [], "lacks": 0, "sent": True}
    assert config()["geofences"] == every == ws.saved()
    assert config() | {"geofences": 0} == before | {"geofences": 0}
    assert json.loads(Path(str(there) + ".bak").read_text()) == before


def test_it_never_drops_a_zone_the_page_has_not_shown(pair):
    ws, there, config = pair
    before = there.read_bytes()
    answer = ws.send([NEW])                             # the server couldn't be reached until now
    assert not answer["sent"] and names(answer["add"]) == {"home", "away"} and there.read_bytes() == before
    other = NEW | {"lat": 13.0, "_label": "added over there"}
    there.write_text(json.dumps(config() | {"geofences": [ZONE, AWAY, other]}))
    answer = ws.send([NEW, ZONE, AWAY])                 # it changed after we looked
    assert not answer["sent"] and names(answer["add"]) == {"added over there"} and len(config()["geofences"]) == 3
    assert ws.send([NEW, ZONE, AWAY, other])["sent"] and len(config()["geofences"]) == 4


def test_a_change_to_another_setting_does_not_block_a_save(pair):
    ws, there, config = pair
    ws.meet(ws.saved())
    there.write_text(json.dumps(config() | {"k_min": 5}))
    assert ws.send([NEW, ZONE, AWAY])["sent"] and config()["k_min"] == 5


def test_removing_a_zone_shows_what_it_puts_on_the_public_map(pair):
    ws, _, config = pair
    assert ws.public() is None
    every = ws.saved() + ws.meet(ws.saved())["add"]
    assert ws.preview_public(every)["exposed"] == 0 and ws.preview_public(every)["private"] > 0
    assert ws.preview_public([NEW, ZONE])["exposed"] > 0
    assert ws.send([NEW, ZONE])["sent"] and names(config()["geofences"]) == {"new", "home"}


def test_an_empty_list_is_never_sent(pair):
    ws, there, _ = pair
    ws.meet(ws.saved())
    before = there.read_bytes()
    with pytest.raises(ValueError):
        ws.send([])
    assert there.read_bytes() == before


def test_a_server_that_does_not_answer_is_said_out_loud(pair, monkeypatch):
    ws, *_ = pair
    monkeypatch.setattr(publisher, "run", lambda link, program: subprocess.run([sys.executable, "-c", "import sys; sys.exit('no route')"], capture_output=True, text=True))
    with pytest.raises(publisher.Unreachable, match="no route"):
        ws.meet(ws.saved())


def test_a_copy_made_before_a_zone_existed_is_flagged(trip, tmp_path):
    share.share(trip, tmp_path / "contrib" / "me", [AWAY], OPEN)
    share.share(trip, tmp_path / "contrib" / "a-neighbor", [AWAY], OPEN)       # not yours, so not yours to delete
    mine = tmp_path / "zones.json"
    mine.write_text(json.dumps({"handle": "me"}))
    ws = zones.Workspace(str(mine), "", str(tmp_path / "contrib"))
    assert ws.unsafe_copies([AWAY]) == []
    safe = share.share(trip, tmp_path / "contrib" / "me", [AWAY, ZONE], OPEN)["path"]
    flagged = ws.unsafe_copies([AWAY, ZONE])
    assert len(flagged) == 1 and flagged[0].startswith("me/") and Path(safe).name not in flagged[0]


# --- who can reach it ------------------------------------------------------------------------------------

@pytest.fixture
def site(trip, tmp_path):
    srv, link = zones.serve(zones.Workspace(str(tmp_path / "mine" / "zones.json"), str(trip.parent), str(tmp_path / "contrib")), 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    root, key = link.split("/?k=")

    def ask(path, body=None, key=key, host=None):
        headers = ({"X-Key": key} if key else {}) | ({"Host": host} if host else {})
        req = urllib.request.Request(root + path, None if body is None else json.dumps(body).encode(), headers)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, r.read().decode(), r.headers
        except UnicodeDecodeError:
            return 200, "", {}                          # a font
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(), e.headers
    ask.server = srv
    yield ask
    srv.shutdown()


def test_only_this_computer_with_the_right_link_gets_anything(site):
    assert site.server.server_address[0] == "127.0.0.1"
    assert site("/api/state", {})[0] == 200
    assert site("/api/state", {}, key="")[0] == 403
    assert site("/api/state", {}, host="evil.example")[0] == 403
    assert site("/", host="evil.example")[0] == 403
    for asset in zones.ASSETS:
        assert site(asset)[0] == 200, asset
    policy = site("/")[2]["Content-Security-Policy"]
    assert {w.strip(";") for w in policy.split() if w.startswith("http")} == {zones.TILES, zones.SEARCH}


def test_sharing_from_the_page_cannot_reach_outside_its_folders(site, tmp_path):
    ask = {"trip": "2026-03-17T14-04-39", "zones": [ZONE], "handle": "someone", "options": {}}
    assert site("/api/share", ask | {"trip": "../../secret"})[0] == 400
    assert site("/api/share", ask | {"handle": "../outside"})[0] == 400
    code, body, _ = site("/api/share", ask)
    assert code == 200 and Path(json.loads(body)["path"]).parent == tmp_path / "contrib" / "someone"
