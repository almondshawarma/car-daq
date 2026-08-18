#!/usr/bin/env bash
# setup-ap.sh — bring up the "civic" guest Wi-Fi AP (NetworkManager shared mode).
#
# ⚠ DANGER: this reconfigures Wi-Fi. Run IN THE CAR with a keyboard/monitor on the Pi, or over the
#   USB/iPhone tether — NOT over the Wi-Fi you're changing. Reversible with teardown.sh.
#
# One radio = AP OR client, not both. Use a USB Wi-Fi dongle (AP_IFACE=wlan1) if you want the onboard
# radio to keep an internet uplink at the same time.
set -euo pipefail

IFACE="${AP_IFACE:-wlan0}"
SSID="${AP_SSID:-civic}"
: "${AP_PASS:?set AP_PASS=<8+ character password>}"

echo "Bringing up AP '$SSID' on $IFACE …"
nmcli device wifi hotspot ifname "$IFACE" ssid "$SSID" password "$AP_PASS"
# NM 'hotspot' = ipv4.method shared → dnsmasq (DHCP + DNS + NAT) on 10.42.0.0/24, Pi at 10.42.0.1.
# Keep autoconnect OFF so the Pi doesn't turn itself into an AP on every boot until you trust this.
nmcli connection modify Hotspot connection.autoconnect no 2>/dev/null || true

echo
echo "AP '$SSID' is up. Pi is 10.42.0.1."
echo "Guests: join Wi-Fi '$SSID' → open  http://10.42.0.1:8098/"
echo "Verify they CANNOT open http://10.42.0.1/ (private hub) — that's what firewall.nft enforces."
