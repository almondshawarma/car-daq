#!/usr/bin/env bash
# sync.sh — push civic trips + raw drives to the Obelisk. Run ON the Pi.
#
# Config comes from civic.env (gitignored) — set OBELISK there, not here.
# One-time setup (Pi -> Obelisk auth): on the Pi,
#   ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519 -N ""      # if not present
#   ssh-copy-id "$OBELISK"                                 # authorises the Pi (do once)
# Runs by hand (as amans) or unattended from civic-autosync (as root — the rsyncs then drop to
# CIVIC_PUSH_USER, whose SSH key + known_hosts authorise the push). Small data first, then raw.
set -euo pipefail

CIVIC="${CIVIC:-$HOME/civic}"
[ -f "$CIVIC/civic.env" ] && . "$CIVIC/civic.env"
OBELISK="${OBELISK:?set OBELISK in $CIVIC/civic.env (user@host of the homelab)}"
CARWEB_TRIPS="${OBELISK_TRIPS:-/mnt/data/helios/car/trips}"
RAW_DRIVES="${OBELISK_DRIVES:-/mnt/data/helios/car/drives}"
AS_PUSH=()
[ "$(id -u)" = 0 ] && AS_PUSH=(/usr/sbin/runuser -u "${CIVIC_PUSH_USER:-amans}" --)
# --partial + --timeout: a hotspot can drop mid-transfer; resume next time instead of hanging
RSYNC=(rsync -az --partial --timeout=60 --mkpath)

# 1) build a trip for every drive that lacks one (or whose trip went stale), skipping the live drive
CIVIC_DRIVES="$CIVIC/data/drives" CIVIC_TRIPS="$CIVIC/data/trips" \
  python3 "$CIVIC/offload/civic_to_trip.py" pending || true

# 2) push trips (telemetry — small) to the viewer's trips dir
"${AS_PUSH[@]}" "${RSYNC[@]}" "$CIVIC/data/trips/"  "$OBELISK:$CARWEB_TRIPS/"

# 3) push the raw drives as an archive (bigger; optional)
"${AS_PUSH[@]}" "${RSYNC[@]}" "$CIVIC/data/drives/" "$OBELISK:$RAW_DRIVES/"

echo "synced trips + drives to $OBELISK"
# Video is handled separately: drop dashcam files on the Obelisk and run
#   match_video.py <drop_dir>   (matches by wall-clock, writes the 480p proxy + manifest)
