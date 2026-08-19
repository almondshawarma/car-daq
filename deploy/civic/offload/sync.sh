#!/usr/bin/env bash
# sync.sh — push civic trips + raw drives to the Obelisk. Run ON the Pi.
#
# Config comes from civic.env (gitignored) — set OBELISK there, not here.
# One-time setup (Pi -> Obelisk auth): on the Pi,
#   ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519 -N ""      # if not present
#   ssh-copy-id "$OBELISK"                                 # authorises the Pi (do once)
# Then this is safe to run from a NetworkManager dispatcher on joining home Wi-Fi,
# or from cron, or by hand. Small data first (telemetry), then the raw archive.
set -euo pipefail

CIVIC="${CIVIC:-$HOME/civic}"
[ -f "$CIVIC/civic.env" ] && . "$CIVIC/civic.env"
OBELISK="${OBELISK:?set OBELISK in $CIVIC/civic.env (user@host of the homelab)}"
CARWEB_TRIPS="${OBELISK_TRIPS:-/mnt/data/helios/car/trips}"

# 1) build a trip from the latest drive (idempotent), then any not-yet-converted drives
python3 "$CIVIC/offload/civic_to_trip.py" latest || true

# 2) push trips (telemetry — small) to the viewer's trips dir
rsync -az --mkpath "$CIVIC/data/trips/"  "$OBELISK:$CARWEB_TRIPS/"

# 3) push the raw drives as an archive (bigger; optional)
rsync -az --mkpath "$CIVIC/data/drives/" "$OBELISK:/mnt/data/helios/car/drives/"

echo "synced trips + drives to $OBELISK"
# Video is handled separately: drop dashcam files on the Obelisk and run
#   match_video.py <drop_dir>   (matches by wall-clock, writes the 480p proxy + manifest)
