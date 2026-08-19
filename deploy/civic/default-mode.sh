#!/usr/bin/env bash
# civic boot default RF mode — ALTERNATE between TPMS-hop (ism) and ADS-B (adsb) each power-on,
# so over many drives both censuses accumulate. (Equal dwell within ism keeps the 315/433 split
# fair; alternating whole drives keeps TPMS-vs-ADS-B balanced too.) A guest can still switch the
# dongle from the hub afterward — the loggers record whatever mode is actually active.
set -uo pipefail
STATE="/home/amans/civic/.last-default-mode"
last="$(cat "$STATE" 2>/dev/null || echo adsb)"
next="ism"; [ "$last" = "ism" ] && next="adsb"
for i in 1 2 3 4 5 6; do
  if curl -sf -X POST "http://localhost:8099/mode/$next" >/dev/null; then
    echo "$next" > "$STATE"; echo "default RF mode set to $next"; exit 0
  fi
  sleep 5
done
echo "control plane not reachable — left the mode unchanged"; exit 0
