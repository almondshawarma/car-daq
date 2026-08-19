#!/usr/bin/env bash
# upload-footage.sh — copy FRONT dashcam clips off the SD card and match them to trips on the
# Obelisk, in one command. Run from WSL (the Obelisk SSH key lives there).
#
#   export OBELISK=user@host                 # e.g. amans@SERVER_TAILSCALE_IP  (add to ~/.bashrc)
#   ./scripts/upload-footage.sh <sd-letter> [name-prefix]
#
#     <sd-letter>   WSL/Windows drive letter of the SD card, e.g. d   (mounted if needed)
#     [name-prefix] only clips whose filename starts with this (front channel *F.MP4 always).
#                   Omit = ALL front clips (can be tens of GB). Examples:
#                     ./scripts/upload-footage.sh d 2026_0818_2     # that evening's clips
#                     ./scripts/upload-footage.sh d 2026_0818       # all of Aug 18
#
# Footage only attaches where a trip's gps.csv time window overlaps the clip — so push the
# telemetry first (Drives page "-> Homelab", or offload/sync.sh). Non-matching clips are skipped.
set -euo pipefail

: "${OBELISK:?set OBELISK=user@host (your Obelisk), e.g. export OBELISK=amans@SERVER_TAILSCALE_IP}"
LETTER="${1:?usage: upload-footage.sh <sd-letter> [name-prefix]   (e.g. d 2026_0818_2)}"
PREFIX="${2:-}"
TZ_DASH="${TZ_DASH:-America/Chicago}"     # the dashcam's local clock (its filenames -> UTC)
INBOX="/mnt/data/helios/car/video-inbox"
MATCHER="/mnt/data/helios/car/match_video.py"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
MNT="/mnt/${LETTER,,}"                     # WSL mountpoint (lowercase letter)
MOVIE="$MNT/DCIM/Movie"

# 1) mount the SD if WSL hasn't (removable drives don't auto-mount)
if [ ! -d "$MOVIE" ]; then
  echo "mounting ${LETTER^^}: -> $MNT (sudo)…"
  sudo mkdir -p "$MNT"
  sudo mount -t drvfs "${LETTER^^}:" "$MNT"
fi
[ -d "$MOVIE" ] || { echo "no $MOVIE — is the card in, and is '${LETTER}' the right drive letter?"; exit 1; }

# 2) resolve the front-clip list
shopt -s nullglob
clips=( "$MOVIE/${PREFIX}"*F.MP4 )
shopt -u nullglob
[ "${#clips[@]}" -gt 0 ] || { echo "no front clips match '${PREFIX}*F.MP4' in $MOVIE"; exit 1; }
echo "found ${#clips[@]} front clip(s), total $(du -ch "${clips[@]}" | tail -1 | cut -f1) — uploading to $OBELISK"

# 3) make sure the Obelisk has ffmpeg + the (current) matcher, then copy, match, clean up
ssh "$OBELISK" "command -v ffmpeg >/dev/null && command -v ffprobe >/dev/null" \
  || { echo "ffmpeg/ffprobe missing on the Obelisk — run:  ssh -t $OBELISK 'sudo apt install -y ffmpeg'"; exit 1; }
ssh "$OBELISK" "mkdir -p $INBOX"
scp "$REPO/deploy/civic/offload/match_video.py" "$OBELISK:$MATCHER"
scp "${clips[@]}" "$OBELISK:$INBOX/"
ssh "$OBELISK" "TZ='$TZ_DASH' python3 $MATCHER $INBOX"
ssh "$OBELISK" "rm -f $INBOX/*.MP4"
echo "done — reload the Trip Viewer; matched clips now play time-synced."
