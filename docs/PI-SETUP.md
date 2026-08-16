---
tags: [car-daq, raspberry-pi, setup, reproducible]
type: reference
ai: open
aliases: ["Car DAQ Pi Setup", "Pi Bring-up", "civic setup"]
---

# Helios Car DAQ — Raspberry Pi bring-up (reproducible)

> How to take a bare Raspberry Pi 5 to a working, headless, network-reachable DAQ base — the exact
> steps used to build **`civic`**. Follow this to redo it on a new card/SSD, or to reproduce the whole
> thing from scratch. Companion to [`BUILD-GUIDE.md`](BUILD-GUIDE.md) (which covers the wiring + the v1
> build ladder). Automated by [`../scripts/pi-bootstrap.sh`](../scripts/pi-bootstrap.sh).

## Current bring-up hardware (what's actually on the bench)

These are the low-cost **learning** parts used for first-light. The v1 BOM in `BUILD-GUIDE.md` swaps in
higher-grade equivalents later — the software path is the same.

| Role | Part now | Bus | v1 upgrade (BUILD-GUIDE) |
|---|---|---|---|
| Compute | **Raspberry Pi 5 (4 GB)** + Active Cooler | — | same |
| Boot media | USB SSD/stick *(bench)* | USB | high-endurance µSD or NVMe HAT for the car |
| GPS | **VK-162** (u-blox 7) | USB | u-blox NEO-M9N + PPS (I²C) |
| IMU | **GY-521** (MPU-6050) | I²C `0x68` | ISM330DHCX / BNO085 |
| Baro/env | **GY-BME280** | I²C `0x76` | BME280/BME680 |
| CAN | **MCP2515** + transceiver | SPI | MCP2518FD (CAN-FD HAT) |

> **Boot media for the car:** a normal µSD **will wear out** under continuous logging (and can fail hot —
> see Troubleshooting). Use a **high-endurance / dashcam-rated** card or **NVMe** for any real install.
> The Pi 5 boots from µSD, USB, or NVMe interchangeably — its bootloader lives in on-board EEPROM, so no
> card is needed to *find* the OS, but the OS itself must always be present on the chosen media.

---

## 0. On your laptop

- **Raspberry Pi Imager** — <https://www.raspberrypi.com/software/>
- An SSH client (Windows: built-in `ssh` in PowerShell/cmd; git-bash also works).

## 1. Flash the boot media

Imager → **Raspberry Pi OS Lite (64-bit)** → pick the device → **gear / Edit Settings** and set **all** of:

- **Hostname:** `civic`
- **Enable SSH** (password to start; key auth added in step 3)
- **Username / password:** `amans` / *(your password)*
- **Wi-Fi SSID + password**
- **Wi-Fi country: `US`**  ← *do not skip this*
- **Locale / timezone**

> ⚠️ **The #1 gotcha:** on current Pi OS, a **blank Wi-Fi country disables the radio entirely** — the Pi
> boots but never joins Wi-Fi, on any card. If it "connects once then drops forever," this is almost
> always why. Set the country.

## 2. First boot & reach it

1. Insert media, power from a **proper 5 V/5 A supply** (official 27 W). *A laptop USB-C port under-powers a
   Pi 5 — the Wi-Fi radio browns out and drops; see the `throttled` note in Operations.*
2. First boot takes ~2–3 min (it expands the filesystem and reboots once).
3. Find it:
   - **Best:** once Tailscale is installed (step 4) it's reachable by name from anywhere — do everything
     else via that.
   - **Before Tailscale:** get its LAN IP from your router's device list, or resolve `civic.local` from
     **PowerShell/cmd** (`ping civic.local`). Note: **git-bash cannot resolve `.local`** (no mDNS) — use
     the IP there, or PowerShell/cmd.

## 3. Passwordless SSH (key auth)

Generate a keypair on the laptop (once):

```bash
ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519 -N ""
```

Authorize it on the Pi (enter the Pi password once). **Command Prompt** — uses `type`:

```bash
type %USERPROFILE%\.ssh\id_ed25519.pub | ssh amans@<pi-ip> "install -d -m700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
```

**git-bash** — identical but with `cat` instead of `type`:

```bash
cat ~/.ssh/id_ed25519.pub | ssh amans@<pi-ip> "install -d -m700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
```

> If you reflash later you'll get *"REMOTE HOST IDENTIFICATION HAS CHANGED"* — the host key is
> regenerated. Clear the stale one: `ssh-keygen -R <host>` (do it for the name **and** the IP).

## 4. Bootstrap the Pi

Copy the script over and run it — idempotent, safe to re-run:

```bash
scp scripts/pi-bootstrap.sh amans@civic:~
ssh amans@civic 'bash pi-bootstrap.sh'
```

It enables **I²C + SPI**, installs the toolchain (`i2c-tools`, `can-utils`, `gpsd`, `python3`) **+
Tailscale**, and points **gpsd** at the USB GPS (`/dev/ttyACM0`). See the script header for what it
intentionally leaves for you (Tailscale auth, the CAN overlay).

## 5. Join Tailscale

```bash
ssh amans@civic 'sudo tailscale up --hostname civic'
```

Open the printed URL, sign in, approve the machine. It now has a stable `100.x` address and resolves by
name from any network — this ends all the DHCP/mDNS flakiness. **Cleanup:** if you reflashed, remove the
old **offline `civic`** node in the Tailscale admin console so MagicDNS doesn't disambiguate to `civic-1`.

## 6. Verify

```bash
gpspipe -w -n 10          # GPS: look for  "class":"TPV" ... "mode":3   (3D fix; needs sky view)
i2cdetect -y 1            # sensors (once wired): 0x68 = MPU-6050, 0x76 = BME280
ls /dev/i2c-1 /dev/spidev0.*   # buses present (after a reboot if needed)
vcgencmd measure_temp     # SoC temp
vcgencmd get_throttled    # power/thermal flags (see Operations)
```

---

## Wiring (when the F-M jumpers arrive)

Full plan + rationale in [`BUILD-GUIDE.md`](BUILD-GUIDE.md) (Rung-1). Quick pin map for the **current**
parts (physical header pins; pin 1 = corner nearest the USB-C/µSD end):

**MCP2515 → Pi (SPI), powered at 3.3 V:**

| MCP2515 | Pi pin | | MCP2515 | Pi pin |
|---|---|---|---|---|
| VCC | 3.3 V (17) | | SI (MOSI) | GPIO10 / MOSI (19) |
| GND | GND (20) | | SCK | GPIO11 / SCLK (23) |
| CS | GPIO8 / CE0 (24) | | INT | GPIO25 (22) |
| SO (MISO) | GPIO9 / MISO (21) | | | |

**MCP2515 → OBD-II (the CAN tap, via a plug-in OBD pigtail — never splice the car):** CAN-H→pin 6,
CAN-L→pin 14, GND→pin 4.

**I²C sensors (GY-521 + GY-BME280 share one bus):** VCC→3.3 V, GND→GND, SDA→GPIO2 (3), SCL→GPIO3 (5).

**GPS (VK-162):** USB — no wiring.

After the CAN board is wired, enable the driver (this module's crystal is **8 MHz**):

```bash
ssh amans@civic 'bash pi-bootstrap.sh can 8000000'
# reboot, then:  sudo ip link set can0 up type can bitrate 500000 listen-only on && candump can0
```

> Two MCP2515 gotchas: **check the crystal** (silver can marked `8.000` vs `16.000` — sets `oscillator=`),
> and **the on-board 120 Ω termination** should be **off** for sniffing (the car bus is already
> terminated). Power at **3.3 V** to keep MISO/INT safe for the Pi's GPIO; go 5 V + a level-shifter only
> if CAN proves flaky.

## Operations

- **Power down cleanly — never yank the plug.** `sudo poweroff` (or the Pi 5's on-board power button),
  wait for the activity LED to settle, *then* unplug. Pulling power mid-write corrupts the filesystem.
- **Active Cooler:** firmware-managed by SoC temperature — **idle = fan off is correct** (it only spins
  past ~50 °C). Nothing to configure.
- **Power supply:** use 5 V/5 A. `vcgencmd get_throttled` bit meanings — `0x50000` means under-voltage
  **and** throttling *occurred* since boot (a marginal supply); the low nibble being non-zero means it's
  happening *now*. `0x0` is clean.
- **Car power (future):** ignition-off is an unclean shutdown every drive. Plan an ACC-sense +
  UPS/supercap graceful-shutdown (BUILD-GUIDE Rung 2–3) before a permanent install.

## Troubleshooting (issues actually hit during this bring-up)

| Symptom | Cause → Fix |
|---|---|
| µSD **gets hot**, not recognized by any reader | Card is **shorted/dead** (often counterfeit). Replace with a genuine A2 / high-endurance card; don't keep reinserting it. |
| Boots (green LED) but **never joins Wi-Fi**; drops offline and won't return | **Wi-Fi country not set** in Imager → radio disabled. Reflash with country = `US`. |
| Wi-Fi connects then dies under load; steady green LED | **Under-power** (e.g. laptop USB-C). Use a real 5 V/5 A supply. Confirm with `vcgencmd get_throttled`. |
| SSH: *"HOST IDENTIFICATION HAS CHANGED"* | Host key regenerated by a reflash → `ssh-keygen -R <host>` (name and IP). |
| `civic.local` won't resolve | git-bash has no mDNS → use the IP, or PowerShell/cmd, or (best) the Tailscale name. |
| `apt` *"Could not get lock … held by process"* | A previous `apt`/unattended-upgrade is still running (a timed-out remote command keeps going). Wait for it to finish, then retry. |

## Status (as of first bring-up)

- [x] Pi 5 / OS / boot-from-USB — healthy, cool
- [x] Passwordless SSH key access
- [x] **GPS (VK-162)** — 3D fix, gpsd auto-starting
- [x] I²C + SPI enabled
- [x] Tailscale — `civic` on the tailnet (stable address)
- [x] **RTL-SDR + OpenWebRX** — dongle freed from DVB driver, `:8073` live (see [`SDR-HUB.md`](SDR-HUB.md))
- [ ] MCP2515 / GY-521 / GY-BME280 — waiting on F-M jumpers, then wire + verify
