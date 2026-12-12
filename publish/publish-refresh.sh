#!/usr/bin/env bash
# publish-refresh.sh — the full public-data refresh, end to end:
#   private Trip Viewer trips -> adapter -> scrub gate -> push aggregate JSON to the daq-site repo.
# The ONLY thing that crosses to the internet is already-scrubbed JSON (no precise track, nothing
# near home, nothing seen too few times, nothing too recent). Run on the Obelisk (trips are local).
#
#   Prereqs (one-time — see publish/PUBLISH.md "Obelisk deploy (the data side)"):
#     - this repo checked out with publish/            (CAR_DAQ)
#     - a pushable daq-site clone                      (DAQ_SITE)
#     - a real config.json: home geofences + drives_dir/out_dir, gitignored (PUBLISH_CONFIG)
#   Then, to refresh the public data:  ./publish/publish-refresh.sh
set -euo pipefail

CAR_DAQ="${CAR_DAQ:-$HOME/publish-work/car-daq}"
SITE="${DAQ_SITE:-$HOME/daq-site}"
CONFIG="${PUBLISH_CONFIG:-$HOME/publish-work/publish-config.json}"
TRIPS="${TRIPS:-/mnt/data/helios/car/trips}"

[ -f "$CONFIG" ]     || { echo "no $CONFIG — copy publish/config.example.json, set geofences + drives_dir/out_dir"; exit 1; }
[ -d "$SITE/.git" ]  || { echo "no daq-site checkout at $SITE — clone it first (see publish/PUBLISH.md)"; exit 1; }

# drives_dir is the single source of truth (read from the config): the adapter writes there, publish.py reads there.
DRIVES="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["drives_dir"])' "$CONFIG")"

echo "== publish-refresh $(date -u +%FT%TZ)"
exec 9>"${TMPDIR:-/tmp}/publish-refresh.lock"
flock -n 9 || { echo "another refresh is running — skipping"; exit 0; }

# latest scrub gate + adapter. A failed pull doesn't stop the run, but it must not be silent: after a
# history rewrite or rename, the old code would keep publishing.
git -C "$CAR_DAQ" pull --ff-only --quiet || echo "WARNING: could not update $CAR_DAQ — publishing with the code already there"
echo "scrub gate code: $(git -C "$CAR_DAQ" log -1 --format='%h %cs %s')"

echo "[1/4] adapt private trips -> drive schema  ($TRIPS -> $DRIVES)"
python3 "$CAR_DAQ/publish/trip_to_drive.py" "$TRIPS" "$DRIVES"

echo "[2/4] sync the daq-site checkout to origin"
git -C "$SITE" pull --ff-only --quiet || { echo "daq-site out of sync — resolve in $SITE first"; exit 1; }

echo "[3/4] scrub gate -> $SITE/car-daq/data/"
python3 "$CAR_DAQ/publish/publish.py" "$CONFIG"

echo "[4/4] check the output, then commit + push the scrubbed aggregate"
# the last line of defense: nothing touching a private zone, no count above the cap. On a FAIL the
# output stays unpushed (and is reset, so a stale leak can't ride along on the next run).
if ! python3 "$CAR_DAQ/publish/verify_geofence.py" "$CONFIG"; then
  git -C "$SITE" checkout -- car-daq/data && git -C "$SITE" clean -fdq car-daq/data
  echo "NOT published: the privacy check failed."; exit 1
fi
cd "$SITE"
git add car-daq/data
if git diff --cached --quiet; then
  echo "no change — nothing to publish."; exit 0
fi
git -c commit.gpgsign=false commit -q -m "data: scrub-gate refresh $(date -u +%FT%TZ)"
git push
echo "published — Vercel will redeploy daq.amansharmanuclear.com."
