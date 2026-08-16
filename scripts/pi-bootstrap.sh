#!/usr/bin/env bash
# Helios Car DAQ — Raspberry Pi bring-up bootstrap (idempotent)
#
# Run ON the Pi after first boot (see docs/PI-SETUP.md for the full flow):
#   scp scripts/pi-bootstrap.sh amans@civic:~   &&   ssh amans@civic 'bash pi-bootstrap.sh'
#
# Brings a fresh Raspberry Pi OS (Trixie/Bookworm, 64-bit) to a working DAQ base:
#   - enables I2C + SPI
#   - installs the toolchain (i2c-tools, can-utils, gpsd, python) + Tailscale
#   - configures gpsd for a USB GPS (VK-162 / u-blox on /dev/ttyACM0)
#
# Deliberately does NOT:
#   - run `tailscale up`  (interactive browser auth — it prints the command)
#   - set the MCP2515 device-tree overlay (do that ONLY once the CAN board is
#     physically wired, else boot logs errors) -> run:  bash pi-bootstrap.sh can 8000000
#
# Usage:
#   bash pi-bootstrap.sh              # full base bring-up
#   bash pi-bootstrap.sh can 8000000  # add MCP2515 overlay (crystal 8MHz); use 16000000 for 16MHz
set -euo pipefail

GPS_DEV="${GPS_DEV:-/dev/ttyACM0}"
log(){ printf '\n\033[1;36m== %s ==\033[0m\n' "$*"; }

require_pi(){
  command -v raspi-config >/dev/null || { echo "raspi-config not found — is this Raspberry Pi OS? Aborting." >&2; exit 1; }
}

enable_buses(){
  log "Enabling I2C + SPI"
  sudo raspi-config nonint do_i2c 0
  sudo raspi-config nonint do_spi 0
}

install_packages(){
  log "apt update + install toolchain"
  sudo apt-get update -y
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y \
    i2c-tools can-utils gpsd gpsd-clients python3-pip python3-venv git
}

install_tailscale(){
  if command -v tailscale >/dev/null; then
    log "Tailscale already installed ($(tailscale version | head -1))"
  else
    log "Installing Tailscale"
    curl -fsSL https://tailscale.com/install.sh | sudo sh
  fi
}

configure_gpsd(){
  log "Configuring gpsd for $GPS_DEV"
  sudo tee /etc/default/gpsd >/dev/null <<CFG
START_DAEMON="true"
USBAUTO="true"
DEVICES="$GPS_DEV"
GPSD_OPTIONS="-n"
CFG
  sudo systemctl enable gpsd.socket
  sudo systemctl restart gpsd.socket gpsd
}

install_sdr(){
  log "Installing rtl-sdr + freeing the dongle from the DVB-T TV driver"
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y rtl-sdr
  sudo tee /etc/modprobe.d/blacklist-rtl-dvb.conf >/dev/null <<'BL'
blacklist dvb_usb_rtl28xxu
blacklist rtl2832
blacklist rtl2830
blacklist rtl2832_sdr
BL
  sudo modprobe -r rtl2832_sdr dvb_usb_rtl28xxu 2>/dev/null || true
  echo "Verify:  rtl_test -t   (expect 'Found Rafael Micro R820T tuner')"
}

install_docker(){
  if command -v docker >/dev/null; then
    log "Docker already installed ($(docker --version))"
  else
    log "Installing Docker"
    curl -fsSL https://get.docker.com | sudo sh
    sudo usermod -aG docker "$USER"
    echo "Log out/in (or 'newgrp docker') for group membership; until then use 'sudo docker'."
  fi
}

# Deploy/refresh the in-car service stack (OpenWebRX etc.) from deploy/civic/.
deploy_civic_stack(){
  log "Bringing up the civic stack (~/civic/docker-compose.yml)"
  [ -f "$HOME/civic/docker-compose.yml" ] || { echo "No ~/civic/docker-compose.yml — scp deploy/civic/ over first." >&2; return 1; }
  ( cd "$HOME/civic" && sudo docker compose up -d )
  echo "OpenWebRX -> http://\$(hostname):8073   (first run: docker exec -it openwebrx openwebrx admin adduser admin)"
}

run_sdr(){ require_pi; install_sdr; install_docker; }

# Run ONLY after the MCP2515 CAN board is physically wired (SPI + INT on GPIO25).
# Crystal must match the module's marking: 8.000 -> 8000000, 16.000 -> 16000000.
enable_mcp2515(){
  local osc="${1:-8000000}"
  local cfg=/boot/firmware/config.txt
  log "Adding MCP2515 overlay (oscillator=$osc) to $cfg"
  grep -q "^dtparam=spi=on"                "$cfg" || echo "dtparam=spi=on"                                      | sudo tee -a "$cfg" >/dev/null
  grep -q "mcp2515-can0"                   "$cfg" || echo "dtoverlay=mcp2515-can0,oscillator=$osc,interrupt=25" | sudo tee -a "$cfg" >/dev/null
  echo "Overlay written. Reboot, then:  sudo ip link set can0 up type can bitrate 500000 listen-only on  &&  candump can0"
}

run_all(){
  require_pi
  enable_buses
  install_packages
  install_tailscale
  configure_gpsd
  log "Base bring-up complete"
  cat <<NEXT
Next steps:
  1) Join the tailnet:   sudo tailscale up --hostname \$(hostname)
     (open the printed URL, approve the machine; remove any stale offline node in the admin console)
  2) Verify GPS:         gpspipe -w -n 10        # look for  "class":"TPV" ... "mode":3  (3D fix)
  3) Verify buses:       ls /dev/i2c-1 /dev/spidev0.*   # appear after a reboot if not already present
  4) After wiring CAN:   bash pi-bootstrap.sh can 8000000
NEXT
}

case "${1:-all}" in
  all)   run_all ;;
  sdr)   run_sdr ;;                                   # rtl-sdr + DVB blacklist + Docker
  stack) require_pi; deploy_civic_stack ;;            # docker compose up the civic services
  can)   require_pi; enable_mcp2515 "${2:-8000000}" ;;# MCP2515 overlay (after wiring)
  *)     echo "usage: $0 [all | sdr | stack | can [8000000|16000000]]" >&2; exit 1 ;;
esac
