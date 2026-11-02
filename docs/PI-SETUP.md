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
| Boot media | **SanDisk High Endurance 128 GB** µSD | µSD | NVMe HAT (optional, faster) |
| GPS | **VK-162** (u-blox 7) | USB | u-blox NEO-M9N + PPS (I²C) |
| IMU | **GY-BNO08X** (BNO08x, on-chip fusion) | I²C `0x4B` | same class (BNO085/086) |
| Baro/env | **GY-BME280** | I²C `0x76` | BME280/BME680 |
| CAN | **MCP2515** + transceiver | SPI | MCP2518FD (CAN-FD HAT) |

> **Boot media for the car:** a normal µSD **will wear out** under continuous logging (and can fail hot —
> see Troubleshooting). Use a **high-endurance / dashcam-rated** card or **NVMe** for any real install.
> The Pi 5 boots from µSD, USB, or NVMe interchangeably — its bootloader lives in on-board EEPROM, so no
> card is needed to *find* the OS, but the OS itself must always be present on the chosen media.
>
> **Migration done (2026-08-17):** civic was moved off a cheap USB stick onto the SanDisk High Endurance
> µSD. Verified genuine first (`f3probe --destructive` → usable == announced size), then cloned live with
> **`rpi-clone mmcblk0`** (copies OS + services + Tailscale + data, resizes root, rewrites the clone's
> `cmdline`/`fstab` PARTUUID). `BOOT_ORDER=0xf461` already prefers the µSD, so a reboot switched over; the
> USB stays inserted as a cold fallback (pull it and the Pi boots the USB again). Use the Lexar USB for
> data offload, not boot.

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

**I²C sensors (GY-BNO08X + GY-BME280 share one bus):** VCC→3.3 V, GND→GND, SDA→GPIO2 (3), SCL→GPIO3 (5).
The BNO08x needs the bus slowed for its clock stretching — `dtparam=i2c_arm_baudrate=50000` in `config.txt`
— plus the `adafruit-circuitpython-bno08x` + `adafruit-blinka` libs. For a moving car, also wire
**INT→GPIO4 (pin 7)** and **RST→GPIO17 (pin 11)** (optional — the driver polls fine without them).

**GPS (VK-162):** USB — no wiring.

After the CAN board is wired, enable the driver (this module's crystal is **8 MHz**):

```bash
ssh amans@civic 'bash pi-bootstrap.sh can 8000000'
# reboot, then:  sudo ip link set can0 up type can bitrate 500000 listen-only on && candump can0
```

> **Three MCP2515 gotchas we actually hit:**
> 1. **Crystal** — silver can marked `8.000` vs `16.000`; sets `oscillator=`. Ours is 8 MHz.
> 2. **120 Ω termination off** for sniffing — the car bus is already terminated at the ECUs (~60 Ω); a
>    third terminator drops it to ~40 Ω and disturbs *every* node. Verify: unpowered, the CAN-H/L screw
>    terminals read **open** with the jumper off, ~120 Ω with it on.
> 3. **Transceiver voltage** — the one that actually bit us; see the HW-184 catch below.

### CAN bring-up — prove it at the desk first, then the car

**Enable + verify at the desk (no car needed):**

```bash
bash pi-bootstrap.sh can 8000000        # writes dtoverlay=mcp2515-can0,oscillator=8000000,interrupt=25
sudo reboot
sudo dmesg | grep mcp251x               # want: "MCP2515 successfully initialized"
ip -br link show can0                    # interface exists (DOWN until brought up)
sudo ip link set can0 up type can bitrate 500000 listen-only on   # goes UP even with no bus
```

The driver **probes the controller over SPI at boot**, so a clean init proves your SPI wiring + crystal
*without* the car. If it logs `didn't enter conf mode after reset` / `Probe failed, err=110`, it's almost
always a **loose SPI wire** (MISO/MOSI/SCK/CS) or the wrong crystal `oscillator=` — reseat and reboot.
(A reseat is exactly what fixed ours.)

**In the car:** plug the OBD pigtail, **engine running** (a sleeping bus is silent), then `candump can0` —
expect a flood of frames. Silent *with errors* → CAN-H/L wiring/bitrate. Silent with **0 errors** → read on.

### ⚠️ The HW-184 catch — a 5 V transceiver starved at 3.3 V

The cheap blue **HW-184** MCP2515 module pairs the controller with a **TJA1050 transceiver, which needs
5 V** (spec 4.75–5.25 V). Powered at 3.3 V — which we *must* do, to keep MISO/INT safe for the Pi's
GPIO — the **controller inits fine but the transceiver can't read the bus**. Symptom: `can0` UP, engine
running, **0 RX and 0 errors at every bitrate**. That silent-*and*-errorless signature points at the
transceiver, not wiring or bitrate. (The desk test passes because it only exercises the controller over
SPI, which is happy at 3.3 V.)

Fixes, best first:
- **MCP2518FD isolated HAT** (the v1 pick) — 3.3 V native **and** galvanically isolated (also shields the
  Pi from the ground/undervoltage gremlins). No mod. **This is the path we took.**
- **HW-184 supply-split mod** — cut the TJA1050 `VCC` trace, feed **pin 3 with 5 V**, keep the MCP2515 at
  3.3 V. Needs fine SMD tools; optional series resistor (~1–2.2 kΩ) on RXD keeps the MCP2515 in-spec.
- **Swap the TJA1050 → SN65HVD230** (pin-compatible, 3.3 V native) — then run the whole board at 3.3 V.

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

### Everyday tooling (on the Pi)

- **`civic` CLI** (`/usr/local/bin/civic`, from `deploy/civic/civic-cli.sh`) — the common chores in one
  place: `civic` (status: services/can0/uplink/GPS), `civic up` / `civic restart` (**fixes the post-boot
  lag before the hub page loads** — Docker takes a bit to start the container after SSH is already up),
  `hub`, `control`, `logs`, `net`, `gps`, `sensors`, `can`, `reboot`.
- **`sensor-check.sh`** (`~/sensor-check.sh`, or `civic sensors`) — one-shot health read: USB (SDR/GPS),
  I²C (IMU/BME with an interpreted `i2cdetect`), GPS fix, `can0`, buses.
- **Hub vitals panel** (`/stats` on `:8099`, shown on the homepage) — live temp, load, mem, disk, uptime,
  the **real uplink** (USB / Wi-Fi / wired) + IP, internet ping, and **undervoltage/throttle flags** for
  at-a-glance troubleshooting.
- **PATH gotcha:** `i2cdetect`, `candump`, `ip` live in `/usr/sbin`, which is **not** on a non-interactive
  SSH PATH — `ssh civic 'i2cdetect …'` fails with "command not found". Use the full path, an interactive
  shell, or the `civic` / `sensor-check.sh` wrappers (which set PATH).

### Deploying code updates (git-pull loop)

The Pi keeps **two** copies of the code: **`~/civic/`** is the *running* copy (systemd + docker read it
by absolute path), and **`~/car-daq/`** is a git checkout of this repo. `deploy-pi.sh` bridges them, so
the loop is: **edit on the laptop → `git push` → on the Pi:**

```bash
cd ~/car-daq && git pull && ./scripts/deploy-pi.sh
```

[`deploy-pi.sh`](../scripts/deploy-pi.sh) rsyncs `deploy/civic/` → `~/civic/` (excluding `data/` and
`*.pass` so recordings + the guest-AP secret survive), normalizes line endings, restarts
`civic-control`, and refreshes only the static hub — it deliberately does **not** blanket-`up -d` (that
would start the radios and break single-SDR exclusivity) or restart the recorder (that would cut an
active recording). Restart those by hand if you changed them: `sudo systemctl restart civic-recorder`.

- **Site config — `~/civic/civic.env`** (gitignored; seeded from `civic.env.example`): the Obelisk
  address, trip-viewer URL, and push user. Loaded into `civic-control` via `EnvironmentFile` and served
  to the hub at `GET :8099/config`, so no personal addresses live in the repo. Edit it, then re-run
  `deploy-pi.sh` (or `sudo systemctl restart civic-control`).
- **Autosync — none of this is manual once the Pi is online.** `deploy-pi.sh` installs
  `civic-autosync.service` + a 10-min timer + a NetworkManager hook (`/etc/NetworkManager/dispatcher.d/90-civic-autosync`),
  so on any connection (home Wi-Fi or phone hotspot) the Pi runs [`offload/autosync.sh`](../deploy/civic/offload/autosync.sh):
  if the Obelisk answers over Tailscale it **(1)** builds a trip for every drive that lacks one and rsyncs
  trips + raw drives (`sync.sh`), then **(2)** fast-forwards `~/car-daq` and runs `deploy-pi.sh` if there
  are new commits (skipped if the checkout has local edits). Offline is a quiet no-op. Turn it off or make
  it offload-only with `CIVIC_AUTOSYNC=0` / `CIVIC_AUTOSYNC_UPDATE=0` in `civic.env`. Watch it:
  `journalctl -u civic-autosync -f`; kick it: `sudo systemctl start civic-autosync`. **Bootstrap:** the
  first time, the git-pull + deploy above must be run by hand once to install it.
- **Private repo → the Pi authenticates with a read-only deploy key.** The Pi's `~/.ssh/id_ed25519.pub`
  is added under the repo's **Settings → Deploy keys**; clone URL is `git@github.com:<you>/car-daq.git`.

### Onboard sensor logging (civic-recorder)

`civic-recorder` (systemd, root) banks one folder per drive under `data/drives/<id>/` — a
"drive" is one service start (≈ one power-on with the car):

| File | Rate | Contents |
|---|---|---|
| `track.jsonl` | 1 Hz | gpsd fix — lat/lon/speed/alt/heading/sats/hdop |
| `imu.jsonl` | 50 Hz | BNO08x fused **quaternion** + **linear accel** (g, gravity removed) + raw accel (g) + gyro (°/s) + `amag` — board frame |
| `env.jsonl` | 1 Hz | BME280 temperature °C / pressure hPa / humidity % |
| `decodes.jsonl` | — | rtl_433 RF decodes, geotagged |

Latest values (`data/live.json`, written atomically) feed the hub via `GET :8099/imu`. Each
sensor starts **only if it inits cleanly**, so GPS keeps banking even if the IMU/BME are absent.
Axes are logged **raw** — the mount-rotation-to-vehicle-frame is solved in post from real drive
data. I²C drivers live in `deploy/civic/recorder/sensors_i2c.py` (stdlib + `python3-smbus`).

## Connectivity — internet in the car

`civic` stays reachable over Tailscale (stable `100.x`) on whatever uplink is present; NetworkManager
auto-picks by priority, and because Tailscale rides on top, the address **and an open SSH session survive
an uplink switch**.

- **iPhone USB tether — preferred, most reliable.** A **data** USB-C→USB-A cable makes the iPhone appear as
  `eth1` (Apple `172.20.10.x`); as a wired link it wins the default route (metric 100 < Wi-Fi 600).
  One-time setup: `sudo apt install -y usbmuxd libimobiledevice-utils libimobiledevice-1.0-6`, plug in with
  the **phone unlocked**, tap **Trust**. The pairing persists in `/var/lib/lockdown/`, so it auto-connects
  after that — no sleep, no range issues, and it charges the phone. (Needs the `ipheth` kernel driver,
  which is in-tree.)
- **iPhone Wi-Fi hotspot — no-cable fallback.** Saved as NM connection `phone-hotspot`, priority 1. Two
  gotchas we hit: the iOS SSID uses a **curly apostrophe** (`’` U+2019) — copy the exact bytes from a scan
  (`nmcli -t -f SSID dev wifi | grep -F iPhone`), don't type it; and the PSK must actually be stored
  (`sudo nmcli con mod phone-hotspot wifi-sec.psk "…"`). The iPhone hotspot **auto-sleeps** when nothing is
  connected, so it has to be broadcasting when the Pi reaches for it.
- **Home Wi-Fi** — priority 10, preferred at the desk.

> Verify a failover safely without locking yourself out: switch to the target, test, and **always revert**
> — run it detached with a watchdog that forces the known-good connection back after N seconds.

## Troubleshooting (issues actually hit during this bring-up)

| Symptom | Cause → Fix |
|---|---|
| µSD **gets hot**, not recognized by any reader | Card is **shorted/dead** (often counterfeit). Replace with a genuine A2 / high-endurance card; don't keep reinserting it. |
| Boots (green LED) but **never joins Wi-Fi**; drops offline and won't return | **Wi-Fi country not set** in Imager → radio disabled. Reflash with country = `US`. |
| Wi-Fi connects then dies under load; steady green LED | **Under-power** (e.g. laptop USB-C). Use a real 5 V/5 A supply. Confirm with `vcgencmd get_throttled`. |
| SSH: *"HOST IDENTIFICATION HAS CHANGED"* | Host key regenerated by a reflash → `ssh-keygen -R <host>` (name and IP). |
| `civic.local` won't resolve | git-bash has no mDNS → use the IP, or PowerShell/cmd, or (best) the Tailscale name. |
| `apt` *"Could not get lock … held by process"* | A previous `apt`/unattended-upgrade is still running (a timed-out remote command keeps going). Wait for it to finish, then retry. |
| CAN board present, `candump` **silent, 0 RX / 0 errors**, engine running | **5 V transceiver (TJA1050) starved at 3.3 V** can't read the bus (HW-184). Move to the MCP2518FD HAT, or do the supply-split mod. See the HW-184 catch above. |
| `mcp251x … didn't enter conf mode … Probe failed err=110` at boot | **Loose SPI wire** (MISO/MOSI/SCK/CS) or wrong crystal `oscillator=`. Reseat + reboot. |
| I²C sensor absent from `i2cdetect`, its power LED dark | **No VCC/GND** to that module (the bus is fine if another device shows). Reseat power; measure 3.3 V *across the module's own VCC↔GND* pins. (Our BME280 was a loose seat, not a dead part — reseating brought it back at `0x76`.) |
| MPU6050 present at `0x68` but logs only zeros (`imu_temp_c` stuck at 36.5) | **Counterfeit MPU6050** — ACKs *reads* (WHO_AM_I=0x68) but **ignores register writes**, so it stays asleep and never samples. Confirm: write a register, read it back — if it doesn't change, the chip's fake. Replace the GY-521. (`sensors_i2c.py` now verifies the wake write and skips the IMU with a clear log line rather than banking zeros.) |
| BNO08x init hangs / "Unprocessable Batch bytes" / read timeouts | Pi hardware I²C **clock-stretching** vs the BNO08x. Slow the bus (`dtparam=i2c_arm_baudrate=50000`, lower if still flaky) and wire `INT`/`RST`. It detects at `0x4B`; single-byte reads return `0x14` (an SHTP length header) when it's alive. |
| `i2cdetect` / `candump` "command not found" over SSH | They live in `/usr/sbin`, absent from the non-interactive PATH. Use the full path, or the `civic` / `sensor-check.sh` wrappers. |
| Pi joins a saved Wi-Fi profile but never the intended one | SSID mismatch (iOS **curly apostrophe**) or the **PSK wasn't stored**. Copy the SSID bytes from a scan; set the psk with `nmcli con mod … wifi-sec.psk`. |

## Status (as of CAN bring-up attempt)

- [x] Pi 5 / OS / boot-from-USB — healthy, cool
- [x] Passwordless SSH key access
- [x] **GPS (VK-162)** — 3D fix, gpsd auto-starting
- [x] I²C + SPI enabled
- [x] Tailscale — `civic` on the tailnet (stable address)
- [x] **RTL-SDR + OpenWebRX** — dongle freed from DVB driver, `:8073` live (see [`SDR-HUB.md`](SDR-HUB.md))
- [x] **Connectivity** — iPhone USB tether (preferred) + Wi-Fi hotspot fallback + home Wi-Fi, priority-ordered
- [x] **Ops tooling** — `civic` CLI, `sensor-check.sh`, hub vitals panel
- [x] **BME280 → recorder** — temp/pressure/humidity logging live (`env.jsonl`) + on the hub tiles
- [~] **CAN** — wiring/overlay/crystal all proven; HW-184 blocked by its 5 V transceiver → **waiting on the
  MCP2518FD isolated HAT** (drop-in, ~10 min: swap the overlay, reboot, `civic can`)
- [x] **IMU → recorder** — **BNO08x** (replaced the counterfeit GY-521): on-chip fusion, logging
  quaternion + linear accel + raw accel + gyro at 50 Hz (`imu.jsonl`), live on the hub tiles
