#!/usr/bin/env bash
# teardown.sh — roll back the guest AP, firewall, and guest nginx. Safe to run anytime.
set -uo pipefail
here="$(cd "$(dirname "$0")" && pwd)"

echo "Removing firewall table …"; sudo nft delete table inet civic_guest 2>/dev/null || true
echo "Tearing down the AP …";     nmcli connection down Hotspot 2>/dev/null || true
                                  nmcli connection delete Hotspot 2>/dev/null || true
echo "Stopping guest nginx …";    (cd "$here" && sudo docker compose -f docker-compose.guest.yml down) 2>/dev/null || true
echo "Done — Wi-Fi and firewall restored to normal."
