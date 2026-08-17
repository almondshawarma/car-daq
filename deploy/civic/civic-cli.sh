#!/usr/bin/env bash
# civic — quick ops for the in-car Pi hub. Install at /usr/local/bin/civic.
#   civic                 # status (default)
#   civic up              # start hub containers + control plane (use after a slow boot)
#   civic restart         # restart the hub page + control plane
#   civic hub | control   # restart just one of them
#   civic logs            # follow the hub (nginx) logs
#   civic net | gps       # current uplink/IP, or a GPS fix line
#   civic sensors         # full hardware check (sensor-check.sh)
#   civic can             # bring up can0 listen-only + candump (once CAN hardware works)
#   civic reboot
CIVIC_DIR=/home/amans/civic
dc(){ docker compose -f "$CIVIC_DIR/docker-compose.yml" --project-directory "$CIVIC_DIR" "$@"; }

case "${1:-status}" in
  status)
    echo "── services ─────────────────────────"
    printf 'civic-control : %s\n' "$(systemctl is-active civic-control 2>/dev/null)"
    docker ps --format '  {{.Names}}  {{.Status}}' 2>/dev/null || echo "  (docker not reachable)"
    echo "── can0 ─────────────────────────────"
    ip -br link show can0 2>/dev/null || echo "  no can0 (CAN not up)"
    echo "── uplink ───────────────────────────"
    ip route get 1.1.1.1 2>/dev/null | head -1 | grep -o 'dev [^ ]* src [^ ]*' || echo "  offline"
    echo "── gps ──────────────────────────────"
    m=$(timeout 3 gpspipe -w -n 8 2>/dev/null | grep -o '"mode":[0-9]' | tail -1 | grep -o '[0-9]')
    case "$m" in 3) echo "  3D fix";; 2) echo "  2D fix";; *) echo "  no fix yet";; esac
    ;;
  up)      dc up -d; sudo systemctl start civic-control; echo "everything up." ;;
  restart) dc restart hub; sudo systemctl restart civic-control; echo "hub + control restarted." ;;
  hub)     dc restart hub; echo "hub restarted." ;;
  control) sudo systemctl restart civic-control; echo "control restarted." ;;
  logs)    dc logs --tail 50 -f hub ;;
  net|ip)  ip -br addr show | grep -vE 'veth|docker|br-|^lo'; echo "uplink: $(ip route get 1.1.1.1 2>/dev/null | grep -o 'dev [^ ]*')" ;;
  gps)     timeout 5 gpspipe -w -n 15 2>/dev/null | grep -o '"class":"TPV".*' | tail -1 || echo "no TPV yet" ;;
  sensors) bash /home/amans/sensor-check.sh ;;
  can)     sudo ip link set can0 up type can bitrate 500000 listen-only on 2>/dev/null; echo "candump can0 (Ctrl-C to stop):"; candump can0 ;;
  reboot)  sudo reboot ;;
  *) echo "usage: civic {status|up|restart|hub|control|logs|net|gps|sensors|can|reboot}" ;;
esac
