#!/usr/bin/env bash
# Helios Car DAQ — one-shot sensor health check for the Pi ("civic")
#
# Run ON the Pi at any time to see what the DAQ can currently detect:
#   scp scripts/sensor-check.sh amans@civic:~   &&   ssh amans@civic 'bash sensor-check.sh'
# or, once it lives on the Pi, just:  bash ~/sensor-check.sh
#
# Read-only: it detects and reports, it never configures anything.

# i2cdetect / ip live in /usr/sbin, which isn't in a non-login PATH.
export PATH="/usr/sbin:/sbin:$PATH"

GREEN=$'\033[32m'; RED=$'\033[31m'; YEL=$'\033[33m'; DIM=$'\033[2m'; RST=$'\033[0m'
ok(){   printf '  %sOK%s   %s\n'   "$GREEN" "$RST" "$1"; }
bad(){  printf '  %sMISS%s %s\n'   "$RED"   "$RST" "$1"; }
warn(){ printf '  %s--%s   %s\n'   "$YEL"   "$RST" "$1"; }

echo "=== Helios Car DAQ sensor check @ $(date -u '+%Y-%m-%dT%H:%M:%SZ') on $(hostname) ==="

# --- USB devices (RTL-SDR + u-blox GPS) ------------------------------------
echo; echo "USB:"
usb=$(lsusb)
echo "$usb" | grep -qi 'RTL2838\|RTL2832'      && ok "RTL-SDR (RTL283x)"        || bad "RTL-SDR not found"
echo "$usb" | grep -qi 'u-blox\|1546:'         && ok "GPS (u-blox)"             || bad "u-blox GPS not found"

# --- I2C bus 1 (IMU 0x68 + BME280 0x76) ------------------------------------
echo; echo "I2C (bus 1):"
if command -v i2cdetect >/dev/null; then
  scan=$(i2cdetect -y 1 2>/dev/null)
  echo "$scan" | grep -qE '(^|[[:space:]])68([[:space:]]|$)' && ok "IMU / MPU-6050 @ 0x68"  || bad "IMU 0x68 absent"
  echo "$scan" | grep -qE '(^|[[:space:]])76([[:space:]]|$)' && ok "BME280 @ 0x76"           || bad "BME280 0x76 absent (check VCC=3.3V + GND)"
  echo "$scan" | grep -qE '(^|[[:space:]])77([[:space:]]|$)' && warn "something @ 0x77 (BME with SDO high?)"
  echo "$DIM"; echo "$scan" | sed 's/^/    /'; echo "$RST"
else
  bad "i2cdetect missing (apt-get install i2c-tools)"
fi

# --- GPS fix via gpsd ------------------------------------------------------
echo; echo "GPS fix:"
if systemctl is-active --quiet gpsd; then
  tpv=$(timeout 6 gpspipe -w -n 25 2>/dev/null | grep -o '"class":"TPV".*' | tail -1)
  if [ -n "$tpv" ]; then
    mode=$(echo "$tpv" | grep -o '"mode":[0-9]' | grep -o '[0-9]')
    lat=$(echo  "$tpv" | grep -o '"lat":[-0-9.]*'  | cut -d: -f2)
    lon=$(echo  "$tpv" | grep -o '"lon":[-0-9.]*'  | cut -d: -f2)
    case "$mode" in
      3) ok  "3D fix  lat=$lat lon=$lon" ;;
      2) ok  "2D fix  lat=$lat lon=$lon" ;;
      *) warn "gpsd up, no fix yet (mode=${mode:-?})" ;;
    esac
  else
    warn "gpsd active but no TPV in 6s (cold start / indoors?)"
  fi
else
  bad "gpsd not active"
fi

# --- CAN (MCP2515 -> can0) -------------------------------------------------
echo; echo "CAN:"
if ip -br link show can0 >/dev/null 2>&1; then
  state=$(ip -br link show can0 | awk '{print $2}')
  ok "can0 present (state=$state)"
  [ "$state" = "UP" ] || warn "bring up: sudo ip link set can0 up type can bitrate 500000 listen-only on"
else
  warn "can0 absent — enable overlay: bash pi-bootstrap.sh can 8000000 && reboot"
fi

# --- Bus device nodes ------------------------------------------------------
echo; echo "Buses:"
ls /dev/i2c-1   >/dev/null 2>&1 && ok "I2C enabled (/dev/i2c-1)"     || bad "I2C not enabled"
ls /dev/spidev0.0 >/dev/null 2>&1 && ok "SPI enabled (/dev/spidev0.*)" || bad "SPI not enabled"

echo; echo "=== done ==="
