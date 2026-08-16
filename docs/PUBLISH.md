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
| **geofence** | drop any cell within `geofence_radius_m` of home |
| **k-anonymity** | publish a cell only if seen in **≥ `k_min` distinct drives** (TPMS: ≥ `k_min` distinct sensor IDs) — one drive can never reveal a place |
| **delay** | include a drive only if older than `delay_days` |
| **allowlist** | `"all"`, or an explicit list of drive_ids |

Outputs (to the site's `car-daq/data/`): `tracks.geojson` (cell centers + distinct-drive counts),
`tpms_density.json` (cell centers + distinct-*vehicle* counts — **never IDs**), `stats.json` (totals).
Your choices are baked in: **aggregate + fuzzed only** (no personal precise track ever), **RF as
aggregate heatmap only** (counts, never IDs). With just home-area drives so far, k-anonymity correctly
publishes *nothing* — the map fills in as real, repeated, non-home routes accumulate.

## Contribution model (phased)

- **Tier 0 — now (GitHub PR):** capture via phyphox → `car_import.py` → drop under `contrib/<handle>/` →
  `validate/validate_trip.py` → PR. Human review + merge. Zero server surface. See
  [`../CONTRIBUTING.md`](../CONTRIBUTING.md).
- **Validator (`validate/validate_trip.py`) — built now:** treats uploads as *data, never code*; checks
  schema, epoch-UTC ordering, valid non-null coordinates, physically possible speeds, sane duration/rate.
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

## The publish job (after deploy)

On the Obelisk, once a drive has synced + been aggregated:
```bash
python3 publish/publish.py publish/config.json     # scrub → writes into a daq-site checkout
cd ~/daq-site && git add -A && git commit -m "data: refresh" && git push   # Vercel redeploys
```
Wrap it in a cron/dispatcher later. Set the **data license** in `DATA-LICENSE.md` before going live.

## Open follow-ups

- Unify the trip schema: `civic_to_trip.py` emits a viewer-minimal `gps.csv`/`imu.csv`; the canonical
  `car_ingest.py` schema (`gps` with `alt_m,heading,sats,hdop`; `imu` with `gx,gy,gz`) is richer — align
  them so the open dataset is complete.
- Decide the data license (CC-BY-4.0 vs CC0).
