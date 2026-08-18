#!/usr/bin/env bash
# teardown.sh — roll back the guest AP, firewall, and guest nginx. Safe to run anytime.
set -uo pipefail
here="$(cd "$(dirname "$0")" && pwd)"

echo "Removing firewall table …"; sudo nft delete table inet civic_guest 2>/dev/null || true
echo "Tearing down the AP …";     sudo nmcli connection down Hotspot 2>/dev/null || true
                                  sudo nmcli connection delete Hotspot 2>/dev/null || true
                                  sudo nmcli device connect wlan0 2>/dev/null || true   # rejoin home Wi-Fi
echo "Stopping guest nginx …";    (cd "$here" && sudo docker compose -f docker-compose.guest.yml down) 2>/dev/null || true
echo "Removing guest-internet NAT/forward rules …"
for UP in eth1 eth0 usb0 wwan0 wlan1; do
  sudo iptables -D DOCKER-USER -i wlan0 -o "$UP" -j ACCEPT 2>/dev/null || true
  sudo iptables -D DOCKER-USER -i "$UP" -o wlan0 -j ACCEPT 2>/dev/null || true
  sudo iptables -t nat -D POSTROUTING -s 10.42.0.0/24 -o "$UP" -j MASQUERADE 2>/dev/null || true
done
echo "Done — Wi-Fi and firewall restored to normal."
