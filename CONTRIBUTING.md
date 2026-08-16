# Contributing a drive

You don't need the hardware — **a phone is enough**. The whole point of this project is that anyone can
produce real data. Here's how, and how submissions are kept honest.

## Capture a drive (phone, ~5 min)

1. Install **[phyphox](https://phyphox.org)** (free, open-source, iOS + Android).
2. Record **Accelerometer + Gyroscope + Location together**, phone mounted in the car, for a drive.
3. Export as **CSV (comma, decimal point)** — a `.zip` of one CSV per sensor + `meta/time.csv`.
4. Convert it to a trip:
   ```bash
   python -m analysis.ingest.car_import "My Drive.zip" --app phyphox --out contrib/<your-handle>/
   ```
   (Sensor Logger works too: `--app sensorlogger`.)

## Submit it (Tier 0 — GitHub pull request)

1. Fork this repo, drop your trip folder under `contrib/<your-handle>/<trip-id>/`.
2. Run the validator and make sure it passes:
   ```bash
   python validate/validate_trip.py contrib/<your-handle>/<trip-id>
   ```
3. Open a PR. Fill in the checklist in the template.

We review and merge. Merged drives feed the aggregate that appears on
[daq.amansharmanuclear.com](https://daq.amansharmanuclear.com) — always as **aggregate, de-identified
density**, never a precise track (see [`docs/PUBLISH.md`](docs/PUBLISH.md)).

## What we check (and why)

Contributed data is treated as **data, never code** — it's only ever parsed, never executed. Every
submission is validated (`validate/validate_trip.py`): correct schema, plausible epoch-UTC timestamps in
order, valid non-null coordinates, physically possible speeds (no teleporting points), sane duration and
sample rate. Then a human reviews before anything is merged. Aggregates use outlier-robust statistics, so
one bad drive can't skew the public dataset, and every contribution keeps its provenance so a source can
be retracted.

## Please, before you submit

- **Scrub your own privacy.** Don't submit drives that start/end at your home if you'd rather not; we
  aggregate and geofence on our side, but you know your data best.
- **You have the right to share it**, and you agree to release it under the project's data license
  (see [`DATA-LICENSE.md`](DATA-LICENSE.md)).

## Coming later (Tier 1)

A simple web upload form with bot protection (Cloudflare Turnstile), rate limits, and a moderation queue —
same validator, less friction, no GitHub account needed. The PR path stays open regardless.
