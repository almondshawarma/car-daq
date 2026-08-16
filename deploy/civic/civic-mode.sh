#!/usr/bin/env bash
# civic-mode — switch the single RTL-SDR between apps (they are MUTUALLY EXCLUSIVE:
# one dongle tunes one frequency at a time). The hub (:80) stays up in every mode.
#
#   civic-mode sdr      # OpenWebRX  -> http://<host>:8073   (interactive explore)
#   civic-mode adsb     # dump1090   -> http://<host>:8080   (aircraft map)
#   civic-mode ism      # rtl_433 433.92 MHz sniff (foreground; Ctrl-C to stop)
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
    echo "433 MHz sniff (Ctrl-C to stop)…"
    $DC --profile ism run --rm rtl_433 -f 433.92M -F json ;;
  status)
    $DC ps ;;
  *)
    echo "usage: civic-mode [sdr|adsb|ism|status]" >&2; exit 1 ;;
esac
