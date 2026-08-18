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
  ap)
    AP_DIR="$CIVIC_DIR/guest-ap"
    case "${2:-status}" in
      up)
        [ -f "$AP_DIR/ap.pass" ] || { echo "no AP password set. run:  echo 'yourpass' > $AP_DIR/ap.pass"; exit 1; }
        ( cd "$AP_DIR" \
          && sudo docker compose -f docker-compose.guest.yml up -d \
          && sudo nft -f firewall.nft \
          && AP_PASS="$(cat ap.pass)" SAFE_REVERT_MIN="${REVERT:-5}" bash setup-ap.sh )
        echo; echo "guests: join Wi-Fi 'civic' → http://10.42.0.1:8098/ .  confirm access, then:  civic ap keep" ;;
      keep)  sudo systemctl stop civic-ap-revert.timer 2>/dev/null || true; echo "auto-revert cancelled — guest AP stays up." ;;
      down)  ( cd "$AP_DIR" && bash teardown.sh ) ;;
      status|*)
        printf 'AP         : %s\n' "$(nmcli -t -f NAME connection show --active 2>/dev/null | grep -qi hotspot && echo 'up (civic)' || echo down)"
        printf 'guest nginx: %s\n' "$(docker ps --format '{{.Names}}' 2>/dev/null | grep -q civic-guest && echo up || echo down)"
        printf 'firewall   : %s\n' "$(sudo nft list table inet civic_guest >/dev/null 2>&1 && echo applied || echo none)"
        printf 'revert armed: %s\n' "$(systemctl is-active civic-ap-revert.timer 2>/dev/null || echo no)" ;;
    esac ;;
  reboot)  sudo reboot ;;
  help|-h|--help)
    echo "civic {status|up|restart|hub|control|logs|net|gps|sensors|can|ap|reboot}"
    echo "  ap up    — bring up the passenger Wi-Fi 'civic' (arms a ${REVERT:-5}-min auto-revert safety)"
    echo "  ap keep  — confirm it's working, cancel the auto-revert"
    echo "  ap down  — take the AP down (rejoins home Wi-Fi)"
    echo "  ap       — AP status" ;;
  *) echo "usage: civic {status|up|restart|hub|control|logs|net|gps|sensors|can|ap|reboot}  ·  civic help" ;;
esac
