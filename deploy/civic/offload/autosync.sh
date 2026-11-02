#!/usr/bin/env bash
# autosync.sh — unattended "the Pi is online" job: offload pending drives to the Obelisk, then
# pull + deploy new code. Run by civic-autosync.service (as root) from its timer and from the
# NetworkManager hook on any network coming up (home Wi-Fi, phone hotspot, ...). Offline is the
# normal case, so an unreachable Obelisk is a quiet no-op. Safe to run by hand: sudo bash autosync.sh
#
# civic.env knobs:  CIVIC_AUTOSYNC=0         disable the whole job
#                   CIVIC_AUTOSYNC_UPDATE=0  offload only, never pull/deploy code
#                   CIVIC_REPO               the git checkout to update (default /home/amans/car-daq)
set -uo pipefail

CIVIC="${CIVIC:-/home/amans/civic}"
[ -f "$CIVIC/civic.env" ] && . "$CIVIC/civic.env"
REPO="${CIVIC_REPO:-/home/amans/car-daq}"
PUSH_USER="${CIVIC_PUSH_USER:-amans}"
AS_PUSH=(/usr/sbin/runuser -u "$PUSH_USER" --)     # SSH key, known_hosts + the repo belong to amans
[ "$(id -u)" = 0 ] || AS_PUSH=()

[ "${CIVIC_AUTOSYNC:-1}" = 0 ] && { echo "autosync disabled (CIVIC_AUTOSYNC=0)"; exit 0; }
[ -n "${OBELISK:-}" ] || { echo "OBELISK not set in civic.env — nothing to sync to"; exit 0; }

# one at a time (timer, network hook and a hand run can all fire together)
exec 9>"$CIVIC/data/.autosync.lock"
flock -n 9 || { echo "another autosync is running"; exit 0; }

# Tailscale lags the Wi-Fi link by a few seconds — give it ~1 min before calling it offline
online=0
for _ in 1 2 3 4 5 6; do
  if "${AS_PUSH[@]}" ssh -o BatchMode=yes -o ConnectTimeout=8 "$OBELISK" true 2>/dev/null; then
    online=1; break
  fi
  sleep 10
done
[ "$online" = 1 ] || { echo "Obelisk unreachable — offline, try next time"; exit 0; }

echo "== offload =="
CIVIC="$CIVIC" bash "$CIVIC/offload/sync.sh" || echo "offload FAILED (rc=$?) — retrying next run"

[ "${CIVIC_AUTOSYNC_UPDATE:-1}" = 0 ] && exit 0
echo "== code update =="
git_() { "${AS_PUSH[@]}" git -C "$REPO" "$@"; }
git_ rev-parse --git-dir >/dev/null 2>&1 || { echo "no git checkout at $REPO — skipping update"; exit 0; }
git_ fetch --quiet || { echo "git fetch failed — skipping update"; exit 0; }
behind=$(git_ rev-list --count HEAD..@{u} 2>/dev/null || echo 0)
[ "$behind" -gt 0 ] || { echo "code up to date ($(git_ rev-parse --short HEAD))"; exit 0; }
# never clobber hand edits on the Pi: a fast-forward of a clean tree or nothing
[ -z "$(git_ status --porcelain --untracked-files=no)" ] \
  || { echo "$REPO has local changes — not auto-updating"; exit 0; }
git_ pull --ff-only --quiet || { echo "git pull failed (diverged?) — not deploying"; exit 0; }
echo "pulled $behind commit(s) -> $(git_ rev-parse --short HEAD); deploying"
# Last step on purpose: the deploy may replace this script (rsync swaps in a new file, so the
# copy bash is running stays intact). deploy-pi.sh never restarts the recorder.
CIVIC="$CIVIC" bash "$REPO/scripts/deploy-pi.sh"
