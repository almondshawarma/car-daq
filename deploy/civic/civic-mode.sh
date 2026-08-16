#!/usr/bin/env bash
# civic-mode — switch the single RTL-SDR between apps (they are MUTUALLY EXCLUSIVE:
# one dongle tunes one frequency at a time). The hub (:80) stays up in every mode.
#
#   civic-mode sdr      # OpenWebRX  -> http://<host>:8073   (interactive explore)
#   civic-mode adsb     # dump1090   -> http://<host>:8080   (aircraft map)
#   civic-mode ism      # rtl_433 hop 315 + 433.92 MHz (weather/ISM + opportunistic TPMS)
#   civic-mode tpms     # rtl_433 fixed 315 MHz (US tyre sensors — never hops away)
#   civic-mode status   # what's running
#
# Install: ln -s ~/civic/civic-mode.sh /usr/local/bin/civic-mode
set -euo pipefail
cd "$HOME/civic" 2>/dev/null || cd "$(dirname "$0")"
DC="sudo docker compose"
host="$(hostname)"

case "${1:-status}" in
  sdr)
    $DC stop dump1090 rtl_433 >/dev/null 2>&1 || true
    $DC up -d hub openwebrx
    echo "SDR mode  ->  http://$host:8073  (OpenWebRX)" ;;
  adsb)
    $DC stop openwebrx >/dev/null 2>&1 || true
    $DC --profile adsb up -d hub dump1090
    echo "ADS-B mode  ->  http://$host:8080  (needs sky view / roof antenna for planes)" ;;
  ism)
    $DC stop openwebrx dump1090 >/dev/null 2>&1 || true
    echo "hopping 315 + 433.92 MHz (Ctrl-C to stop)..."
    $DC --profile ism run --rm rtl_433 -f 315M -f 433.92M -H 20 -M level -F json ;;
  tpms)
    $DC stop openwebrx dump1090 >/dev/null 2>&1 || true
    echo "fixed 315 MHz - US TPMS (Ctrl-C to stop)..."
    $DC --profile ism run --rm rtl_433 -f 315M -M level -F json ;;
  status)
    $DC ps ;;
  *)
    echo "usage: civic-mode [sdr|adsb|ism|tpms|status]" >&2; exit 1 ;;
esac
