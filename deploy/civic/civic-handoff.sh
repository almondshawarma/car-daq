#!/usr/bin/env bash
# civic-handoff.sh — run from your LAPTOP when you're in the car (the civic Pi is powered on and on
# Tailscale). It (1) health-checks the Pi, (2) pushes the latest in-car code to ~/civic, and (3)
# offloads pending drives to the Obelisk. Idempotent — run it opportunistically, since the Pi is only
# up while the car is on.
#
#   Usage:   deploy/civic/civic-handoff.sh
#   Config:  CIVIC_HOST=user@host   (default amans@civic)
#
# Note: this does NOT start RF logging. The SDR modes (civic-mode sdr/adsb/ism/tpms) are interactive
# and mutually exclusive — no per-drive decodes.jsonl/adsb.jsonl/sweep.jsonl is written yet, which is
# why the TPMS/ADS-B/RF layers are empty. A background GPS-tagged logger is the next piece to build;
# once it drops those files next to a drive, trip_to_drive.py passes them through automatically.
set -euo pipefail

CIVIC_HOST="${CIVIC_HOST:-amans@civic}"
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"      # this repo's deploy/civic

echo "== [1/3] is civic reachable? =="
ssh -o BatchMode=yes -o ConnectTimeout=8 "$CIVIC_HOST" 'echo "  UP: $(whoami)@$(hostname)"' \
  || { echo "  unreachable — is the car on, the Pi booted, and Tailscale up? aborting."; exit 1; }

echo "== health =="
ssh "$CIVIC_HOST" 'bash -s' <<'EOF'
  printf "  SDR dongle : "; (lsusb 2>/dev/null | grep -qiE "RTL283[28]|R820T" && echo present) || echo "NOT FOUND"
  printf "  GPS fix    : "; (command -v gpspipe >/dev/null 2>&1 && timeout 6 gpspipe -w -n 8 2>/dev/null | grep -q '"lat"' && echo yes) || echo "not yet (needs sky view)"
  printf "  recorder   : "; systemctl is-active civic-recorder 2>/dev/null || echo "(not a systemd service)"
  printf "  free space : "; df -h "$HOME" 2>/dev/null | awk 'NR==2{print $4" free ("$5" used)"}'
  printf "  drives waiting to offload : "; ls ~/civic/data/drives 2>/dev/null | wc -l
EOF

echo "== [2/3] push latest in-car code -> $CIVIC_HOST:~/civic =="
# tar-over-ssh: no rsync dependency (works from Git Bash / WSL), honors excludes, never touches
# data/, any *.env, or caches on the Pi.
tar czf - -C "$SRC" --exclude=data --exclude='*.env' --exclude=__pycache__ --exclude='*.pyc' . \
  | ssh "$CIVIC_HOST" 'mkdir -p ~/civic && tar xzf - -C ~/civic && echo "  code updated"'

echo "== [3/3] offload trips + drives -> Obelisk =="
ssh "$CIVIC_HOST" 'bash ~/civic/offload/sync.sh' \
  || echo "  offload issue — check ~/civic/civic.env (OBELISK=user@host) and the Pi->Obelisk ssh key."

echo
echo "done. To publish the newly-offloaded drives to the public map, run on the Obelisk:"
echo "  ~/publish-work/car-daq/publish/publish-refresh.sh"
