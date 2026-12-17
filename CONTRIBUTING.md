# Contributing a drive

You don't need the hardware — **a phone is enough**. The whole point of this project is that anyone can
produce real data. Here's how, and how submissions are kept honest.

## Capture a drive (phone, ~5 min)

1. Install **[phyphox](https://phyphox.org)** (free, open-source, iOS + Android).
2. Record **Accelerometer + Gyroscope + Location together**, phone mounted in the car, for a drive.
3. Export as **CSV (comma, decimal point)** — a `.zip` of one CSV per sensor + `meta/time.csv`.
4. Convert it to a trip:
   ```bash
   python -m analysis.ingest.car_import "My Drive.zip" --app phyphox
   ```
   (Sensor Logger works too: `--app sensorlogger`.) This is your original. It goes in `analysis/data/raw/`, which git
   ignores, so it stays on your computer and you can use all of it for your own projects.

## Make a copy that's safe to share

**A pull request here is public as soon as you open it, and it shows the exact roads you drove.** So you never submit the
original. You submit a copy with the private parts cut out:

```bash
python publish/zones.py
```

This opens a map in your browser, running on your own computer.

1. Find your home by address, or move the map there yourself, and put a zone around it. You can drag it, change its
   radius, or fence off a whole block instead. Do the same for work, school, family, or anywhere else you'd rather
   not show. Press **Save zones**, and they'll be there for your next drive. They're kept in your home folder, outside this repo.
2. Under "What people would see", pick your trip. Solid orange dots are what people will see, and hollow blue ones get left out.
3. Choose what else to leave out, type your GitHub username, and press **Make the copy**. It lands in
   `contrib/<your-handle>/`.

If you add a zone later, the page tells you when a copy you already made shows that place, so you can make it again.

| What | What happens to it |
|---|---|
| Everything recorded in a private zone | Left out, from every sensor and not just GPS. Acceleration and turning can be enough to retrace a route |
| The area around your start and end | Left out to 500 m, even without a zone. You can change this |
| Anything recorded while GPS was out | Left out, since there's no way to check where it was |
| Date and time of day | Hidden unless you choose to share them. The month stays |
| Motion, compass, weather | Included, and you can untick each one |
| Engine and car network data | Left out unless you tick them |
| Dashcam video, radio logs, VIN, odometer | Never included |

It can't hide everything. Your speed can be worked out from the GPS points that stay, and several drives that all stop at the
edge of the same zone show roughly where that zone is. Make zones bigger than you think you need, and don't center
one on your house.

## Submit it (Tier 0 — GitHub pull request)

1. Fork this repo and commit only the new folder under `contrib/<your-handle>/`.
2. Run the validator and make sure it passes. It refuses original recordings, and any file that shouldn't be there:
   ```bash
   python validate/validate_trip.py contrib/<your-handle>/<trip-id>
   ```
3. Open a PR. Fill in the checklist in the template.

We review and merge. The next nightly update then counts your drive toward the road map on
[daq.amansharmanuclear.com](https://daq.amansharmanuclear.com). A square, about 300 m across, only lights up once at least three
contributed drives have crossed it, so one drive in a new town won't show yet (see [`docs/PUBLISH.md`](docs/PUBLISH.md)). The copy you submit is still a precise track, and anyone can
read it in this repo.

## What we check (and why)

Contributed data is treated as **data, never code** — it's only ever parsed, never executed. Every
submission is validated (`validate/validate_trip.py`): correct schema, plausible epoch-UTC timestamps in
order, valid non-null coordinates, physically possible speeds (no teleporting points), sane duration and
sample rate. Then a human reviews before anything is merged. Aggregates use outlier-robust statistics, so
one bad drive can't skew the public dataset, and every contribution keeps its provenance so a source can
be retracted.

## Please, before you submit

- **Look at your copy on the map one more time.** You know which places matter better than any tool does. If something
  private gets through, tell us and we'll take it down, but we can't take back copies other people already made.
- **You have the right to share it**, and you agree to release it under the project's data license
  (see [`DATA-LICENSE.md`](DATA-LICENSE.md)).

## Coming later (Tier 1)

A simple web upload form with bot protection (Cloudflare Turnstile), rate limits, and a moderation queue —
same validator, less friction, no GitHub account needed. The PR path stays open regardless.
