#!/usr/bin/env bash
# deploy-pi.sh — push this repo's deploy/civic/ into the live ~/civic/ and restart services.
#
# The Pi's ~/civic/ is the RUNNING copy (systemd + docker read from it with absolute paths);
# it is NOT a git checkout. This script is the bridge: run it ON the Pi from a checkout of
# this repo so `git pull` actually reaches the running services.
#
#   One-time (on the Pi):
#     git clone https://github.com/<you>/car-daq.git ~/car-daq
#   Every update after that:
#     cd ~/car-daq && git pull && ./scripts/deploy-pi.sh
#
# Data (~/civic/data) and runtime secrets (*.pass) are never touched.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
SRC="$REPO/deploy/civic"
DST="${CIVIC:-$HOME/civic}"
[ -d "$SRC" ] || { echo "no $SRC — run this from a car-daq checkout"; exit 1; }
[ -d "$DST" ] || { echo "no $DST — is this the car Pi?"; exit 1; }

echo "[1/4] sync $SRC -> $DST (data + secrets preserved)"
# No --delete: keeps runtime artifacts the repo doesn't carry. Excludes protect live state.
rsync -a \
  --exclude 'data/' --exclude '*.pass' --exclude '__pycache__/' --exclude '*.pyc' \
  "$SRC"/ "$DST"/

echo "[2/4] normalize line endings (belt & suspenders for *.sh / *.py)"
find "$DST" -type f \( -name '*.sh' -o -name '*.py' \) -exec sed -i 's/\r$//' {} +

echo "[3/4] ensure site config (civic.env) exists"
if [ ! -f "$DST/civic.env" ]; then
  cp "$DST/civic.env.example" "$DST/civic.env"
  echo "  >> created $DST/civic.env from the example — EDIT IT (Obelisk address, viewer URL) then re-run."
fi

echo "[4/4] refresh the civic CLI, restart control plane + the (static) hub"
sudo cp "$DST/civic-cli.sh" /usr/local/bin/civic   # the CLI is a copy, not a symlink — keep it current
sudo systemctl daemon-reload            # picks up any civic-control.service change (EnvironmentFile)
sudo systemctl restart civic-control
# hub is static nginx serving the mount — bring only it up; do NOT blanket `up -d` (that could
# start the radios and break single-SDR exclusivity) and do NOT restart the recorder here
# (that would cut an active recording — drive_id is the service-start time).
sudo docker compose -f "$DST/docker-compose.yml" --project-directory "$DST" up -d hub
# autosync: offload + self-update whenever the Pi gets online (timer + NetworkManager hook).
# Enabling only (no restart) — this script may itself be running from inside civic-autosync.
sudo install -m 644 "$DST/offload/civic-autosync.service" "$DST/offload/civic-autosync.timer" /etc/systemd/system/
sudo install -m 755 -o root -g root "$DST/offload/90-civic-autosync" /etc/NetworkManager/dispatcher.d/
sudo systemctl daemon-reload
sudo systemctl enable --now civic-autosync.timer

echo "deployed: $(git -C "$REPO" rev-parse --short HEAD 2>/dev/null || echo '?') -> $DST"
echo "note: recorder + radio services were NOT restarted — restart them by hand if you changed them."
