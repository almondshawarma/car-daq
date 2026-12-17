---
tags: [car-daq, publish, privacy, public-site, contribution]
type: reference
ai: open
aliases: ["daq site", "publishing", "public data", "privacy model"]
---

# Publishing — daq.amansharmanuclear.com

How private drive data becomes a public, open dataset without exposing anything it shouldn't, and how
others contribute. Companion to [`ROADMAP.md`](ROADMAP.md) §6. Site scaffold lives in the separate
`website/daq/` (a third Vercel project).

## Architecture — the Obelisk never faces the internet

The homelab is deliberately Tailscale-only. The public site is **static, and the data is pushed, never
pulled** — so nothing inbound ever reaches the Obelisk:

```
Obelisk (private):   drives → aggregate.py → publish.py (SCRUB GATE) → writes car-daq/data/* → git push
Vercel   (public):   auto-deploy on push → daq.amansharmanuclear.com  (static, Leaflet + JSON)
```

This beats a reverse tunnel: there's no public listener on the Obelisk at all. The only thing that crosses
the boundary is a git push of already-scrubbed files.

## The scrub gate (`publish/publish.py`) — the one-way valve

Reads raw drives, emits **only** aggregate, de-identified artifacts. Config in `publish/config.json`
(git-ignored — it holds your home location; template is `config.example.json`). The rules:

| Rule | What it does |
|---|---|
| **fuzz** | snap every point to a coarse grid (`grid_deg`, ~300 m) — *no precise track is ever emitted* |
| **geofence** | drop any cell that overlaps a private zone, even by a corner |
| **k-anonymity** | publish a cell only if seen in **≥ `k_min` distinct drives** (TPMS: ≥ `k_min` distinct sensor IDs) — one drive can never reveal a place |
| **cap** | never publish a drive count above **8** (`COUNT_CAP`), and never publish how many samples a cell holds — the busiest cells all look alike, so the map can't point at where the car parks |
| **order** | list cells by position, never in the order they were driven — that order is the route |
| **delay** | include a drive only if older than `delay_days` |
| **allowlist** | `"all"`, or an explicit list of drive_ids |
| **apart** | contributed drives need `k_min` of their own, and never add to your count to reach it |

**Why contributed drives are counted apart.** Their tracks are public in this repo, so anyone can subtract them. If a square
showed 3 drives and 2 were contributed, the one left over would be yours, and the map would have given away a place you went once.

`publish.py` reads the merged copies straight from `contrib/` in its own checkout and skips any that fail the validator. They add to
`tracks.geojson` and to `contributed_drives` in `stats.json`, and to nothing else. Put your GitHub name in the config as `handle`, so
copies you contribute yourself aren't counted on top of the originals. The delay doesn't apply to them, since they're public already.

Outputs (to the site's `car-daq/data/`): `tracks.geojson` (cell centers + distinct-drive counts, capped at 8),
`tpms_density.json` (cell centers + distinct-*vehicle* counts — **never IDs**), `stats.json` (totals).
Your choices are baked in: **aggregate + fuzzed only** (no personal precise track ever), **RF as
aggregate heatmap only** (counts, never IDs). With just home-area drives so far, k-anonymity correctly
publishes *nothing* — the map fills in as real, repeated, non-home routes accumulate.

## Drawing the private zones (`publish/zones.py`)

You don't have to type coordinates. This opens a map at `127.0.0.1`, for the computer it runs on only:

```bash
python publish/zones.py
```

Anyone can run it: it needs Python and nothing else, and it never contacts the Obelisk unless you set that up as described below. It edits the zones in `publish/config.json` (or `~/.car-daq/zones.json` if there isn't one), keeps the previous version as
`.bak`, and leaves every other setting alone. Where the drives are stored, it also shows every square as public, hidden or held
back, using the same functions as the scrub gate.

**When another computer publishes the map,** describe it once in `~/.car-daq/publisher.json`. `ssh` to it has to work without
typing a password:

```json
{"name": "the Obelisk", "host": "you@server",
 "config": "~/publish-work/publish-config.json", "code": "~/publish-work/car-daq"}
```

From then on, opening the editor adds any zone that's only on the other computer, and Save writes the list in both places. The
preview shows the real public map, so removing a zone says how many squares that would put on it. Opening never writes anything.
If the other computer can't be reached, or its list changed while you were editing, the page says so and nothing over there is
replaced.

The editor can also run on the publishing computer itself, through a tunnel:

```bash
ssh -L 8765:127.0.0.1:8765 <server> "python3 ~/publish-work/car-daq/publish/zones.py --no-browser \
  --config ~/publish-work/publish-config.json --trips /mnt/data/helios/car/trips"
```

then open the link it prints. What you save takes effect at the next nightly refresh. A new zone takes squares off the site
then, but older versions stay in the daq-site repo's git history.

**Zones never delete anything.** They only decide what leaves: the originals in `car/trips` and `car/drives` keep every fix.
The need, the acceptance check and the known limits are in [`design/privacy-zones.md`](design/privacy-zones.md).

## Contribution model (phased)

- **Tier 0 — now (GitHub PR):** capture via phyphox → `car_import.py` → `publish/zones.py` makes a cut copy under
  `contrib/<handle>/` → `validate/validate_trip.py` → PR. Human review + merge. Zero server surface. See
  [`../CONTRIBUTING.md`](../CONTRIBUTING.md).
- **Validator (`validate/validate_trip.py`) — built now:** treats uploads as *data, never code*; checks
  that the trip is a cut copy and not an original, schema, epoch-UTC ordering, valid non-null coordinates, physically possible speeds, sane duration/rate.
  Reused as-is by Tier 1.
- **Tier 1 — later (moderated web form):** upload → Cloudflare Turnstile + rate limit → quarantine queue →
  same validator → human approve. Less friction, no GitHub needed. Not built until there's demand (no
  premature attack surface).

**Anti-poisoning throughout:** untrusted data is only parsed; nothing auto-publishes; aggregates use
outlier-robust stats so one bad drive can't skew them; every contribution keeps provenance for retraction.

## Deploy (one-time, Vercel + GoDaddy)

1. Push `website/daq/` to a new GitHub repo (e.g. `almondshawarma/daq-site`).
2. Vercel → New Project → import it → preset **Other** (static) → deploy.
3. Vercel → Settings → Domains → add `daq.amansharmanuclear.com`.
4. GoDaddy → DNS → **CNAME** `daq` → the target Vercel gives (`cname.vercel-dns.com`).

## Obelisk deploy (the data side) — steps 1–4

The front end (this repo + the daq-site repo) is static; the data is produced on the Obelisk and
pushed. Trips live at `/mnt/data/helios/car/trips` in the private Trip Viewer schema
(`gps.csv`/`imu.csv`/`session.json`); `trip_to_drive.py` bridges them to the scrub gate's schema.

**1–3. One-time setup** on the Obelisk (user `amans`):
```bash
# 1. get this repo (with publish/) onto the box
cd ~/publish-work && git -C car-daq pull --ff-only    # or: git clone git@github.com:almondshawarma/car-daq.git

# 2. clone the daq-site repo (push it to GitHub from the laptop first)
git clone git@github.com:almondshawarma/daq-site.git ~/daq-site

# 3. create the real, gitignored config (holds your home geofences) and fill in the zeros:
cp ~/publish-work/car-daq/publish/config.example.json ~/publish-work/publish-config.json
$EDITOR ~/publish-work/publish-config.json            # your private zones (circle, rectangle or polygon each)
```

Then refresh (adapter → scrub gate → push) any time with:
```bash
~/publish-work/car-daq/publish/publish-refresh.sh
```
It converts private trips (`trip_to_drive.py`), scrubs (`publish.py`: fuzz + geofence + k-anon +
delay), and pushes the aggregate to `~/daq-site` → Vercel redeploys. Paths override via
`CAR_DAQ` / `DAQ_SITE` / `PUBLISH_CONFIG` / `TRIPS`.

**4. Automate (cron)** — nightly, after the day's trips have synced. Pull first, so the run uses the
newest refresh script as well as the newest scrub gate:
```cron
40 9 * * *  cd ~/publish-work/car-daq && git pull --ff-only -q; /bin/bash publish/publish-refresh.sh >> ~/publish-work/publish.log 2>&1
```
Before anything is pushed, the refresh runs `verify_geofence.py` on every located output. If a cell
touches a private zone or a count is above the cap, it pushes nothing, resets the output and exits 1.
A failed `git pull` prints a WARNING in `publish.log` instead of passing silently.
Install with `crontab -e`. After that you **never push by hand** — it's automatic; "how often" = the
cron cadence. With only home-area drives so far, k-anonymity correctly publishes *nothing* until
enough distinct, non-home drives accumulate.

Set the **data license** in `DATA-LICENSE.md` before going live.

## Open follow-ups

- Unify the trip schema: `civic_to_trip.py` emits a viewer-minimal `gps.csv`/`imu.csv`; the canonical
  `car_ingest.py` schema (`gps` with `alt_m,heading,sats,hdop`; `imu` with `gx,gy,gz`) is richer — align
  them so the open dataset is complete.
- Decide the data license (CC-BY-4.0 vs CC0).
