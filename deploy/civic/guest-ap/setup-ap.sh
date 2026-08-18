#!/usr/bin/env bash
# setup-ap.sh — bring up the "civic" guest Wi-Fi AP (NetworkManager shared mode).
#
# ⚠ This reconfigures Wi-Fi. Manage the Pi over the USB/iPhone tether (Tailscale rides over it),
#   NOT over the Wi-Fi you're changing. In AP mode wlan0 has no uplink, so the tether becomes the
#   Pi's sole internet path automatically — that's your "tether is #1" behaviour, for free.
#
# SAFETY NET: set SAFE_REVERT_MIN to arm a systemd dead-man's switch that tears the AP back down
#   after N minutes unless you cancel it — so even if every path drops, Wi-Fi comes back on its own.
#     SAFE_REVERT_MIN=5 AP_PASS='8+chars' bash setup-ap.sh
#     # once you've confirmed you still have access:  sudo systemctl stop civic-ap-revert.timer
#
# One radio = AP OR client. Onboard wlan0 as the AP means it can't also be a home-Wi-Fi client
# (sync at home wants that) — so treat this as a "driving with passengers" toggle: teardown.sh at home.
set -euo pipefail

IFACE="${AP_IFACE:-wlan0}"
SSID="${AP_SSID:-civic}"
: "${AP_PASS:?set AP_PASS=<8+ character password>}"

# Arm the dead-man's switch FIRST, so a bad flip auto-reverts.
if [ -n "${SAFE_REVERT_MIN:-}" ]; then
  sudo systemctl stop civic-ap-revert.timer 2>/dev/null || true
  sudo systemd-run --on-active="${SAFE_REVERT_MIN}min" --unit=civic-ap-revert \
    bash -c "nmcli connection down Hotspot 2>/dev/null; nmcli connection delete Hotspot 2>/dev/null; nft delete table inet civic_guest 2>/dev/null; docker rm -f civic-guest 2>/dev/null; nmcli device connect $IFACE" >/dev/null
  echo "Dead-man's switch armed: auto-revert in ${SAFE_REVERT_MIN} min."
  echo "  CANCEL once you've confirmed access:  sudo systemctl stop civic-ap-revert.timer"
fi

echo "Bringing up AP '$SSID' on $IFACE …"
sudo nmcli device wifi hotspot ifname "$IFACE" ssid "$SSID" password "$AP_PASS"   # sudo: controlling networking needs root
# NM 'hotspot' = ipv4.method shared → dnsmasq (DHCP + DNS + NAT) on 10.42.0.0/24, Pi at 10.42.0.1.
# autoconnect OFF so the Pi doesn't become an AP on every boot until you trust it.
sudo nmcli connection modify Hotspot connection.autoconnect no 2>/dev/null || true

echo
echo "AP '$SSID' up. Pi = 10.42.0.1."
echo "Guests: join Wi-Fi '$SSID' → open  http://10.42.0.1:8098/   (fixed IP — QR-friendly)"
echo "Verify guests CANNOT open http://10.42.0.1/ (private hub) — that's firewall.nft's job."
