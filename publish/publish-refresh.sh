#!/usr/bin/env bash
# publish-refresh.sh — run the scrub gate over the raw drives and push the aggregate,
# de-identified result to the public daq-site repo. The ONLY thing that crosses to the
# internet is already-scrubbed JSON (no precise track, nothing near home). Run on the Pi
# (drives are local) or anywhere the drives + a daq-site checkout both exist.
#
#   Prereqs (one-time):
#     - ~/daq-site         : a clone of the private daq-site repo, pushable (see PUBLISH.md)
#     - ~/civic/publish-config.json : your REAL home lat/lon + out_dir (gitignored, never committed)
#   Then, whenever you want to refresh the public data:
#     ./publish/publish-refresh.sh
set -euo pipefail

REPO="${CAR_DAQ:-$HOME/car-daq}"
SITE="${DAQ_SITE:-$HOME/daq-site}"
CONFIG="${PUBLISH_CONFIG:-$HOME/civic/publish-config.json}"

[ -f "$CONFIG" ] || { echo "no $CONFIG — copy publish/config.example.json, set your home lat/lon + out_dir"; exit 1; }
[ -d "$SITE/.git" ] || { echo "no daq-site checkout at $SITE — clone it first (see PUBLISH.md)"; exit 1; }

git -C "$REPO" pull --ff-only --quiet 2>/dev/null || true   # use the latest scrub gate (tracking branch)

echo "[1/3] sync the daq-site checkout to origin (may have moved: laptop edits, a prior run)"
git -C "$SITE" pull --ff-only --quiet || { echo "daq-site is out of sync — resolve in $SITE first"; exit 1; }

echo "[2/3] scrub gate -> $SITE/car-daq/data/"
python3 "$REPO/publish/publish.py" "$CONFIG"

echo "[3/3] commit + push the scrubbed data"
cd "$SITE"
git add car-daq/data
if git diff --cached --quiet; then
  echo "no change — nothing to publish."; exit 0
fi
git -c commit.gpgsign=false commit -q -m "data: scrub-gate refresh $(date -u +%FT%TZ)"
git push
echo "published — Vercel will redeploy daq.amansharmanuclear.com."
