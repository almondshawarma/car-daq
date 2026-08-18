---
tags: [car-daq, sdr, rtl-sdr, openwebrx, hub, networking]
type: reference
ai: open
aliases: ["Car DAQ SDR", "civic hub", "in-car server"]
---

# Helios Car DAQ — SDR + the in-car service hub

> The Pi is an in-car server: it runs the SDR apps + a landing page ("the hub"), reachable **privately**
> over Tailscale and **for passengers** over a captive-portal Wi-Fi AP. Companion to
> [`PI-SETUP.md`](PI-SETUP.md); stack defined in [`../deploy/civic/docker-compose.yml`](../deploy/civic/docker-compose.yml).

## RTL-SDR bring-up (RTL-SDR Blog v3, R820T tuner)

The dongle enumerates as a **DVB-T TV tuner** and the kernel's `dvb_usb_rtl28xxu` driver grabs it — which
**blocks SDR use**. Free it, then install the tools (both automated by `pi-bootstrap.sh sdr`):

```bash
sudo apt-get install -y rtl-sdr
# blacklist the TV driver so librtlsdr can claim the device:
printf 'blacklist dvb_usb_rtl28xxu\nblacklist rtl2832\nblacklist rtl2832_sdr\n' | sudo tee /etc/modprobe.d/blacklist-rtl-dvb.conf
sudo modprobe -r rtl2832_sdr dvb_usb_rtl28xxu
rtl_test -t          # expect: "Found Rafael Micro R820T tuner"
```

> `rtl_test -t` ends with *"No E4000 tuner found, aborting"* — that is **normal** (it probes for an old
> E4000 tuner; yours is an R820T). Device found + tuner identified + "Sampling at 2048000 S/s" = working.

## ⚠️ One-dongle constraint

A single RTL-SDR tunes **one frequency at a time**, so its consumers are **mutually exclusive** —
OpenWebRX and dump1090 cannot both run live on one dongle. Treat the hub as a **mode selector** (Explore /
ADS-B / 433-scan). For simultaneous decoders, add one ~$30 dongle per always-on task.

## The service stack (Docker, on the Pi)

Everything runs as containers (`deploy/civic/docker-compose.yml`) — same "Docker + Linux-native, migrates
unchanged" rule as the rest of Helios.

| Service | Port | What | Status |
|---|---|---|---|
| **hub** (nginx) | 80 | landing page: one tile per service | ✅ live |
| **OpenWebRX** | 8073 | Browser SDR: waterfall + tune/listen, multi-user (the "SDR# served") | ✅ live |
| dump1090 / tar1090 | 8080 | ADS-B aircraft map | wired (profile `adsb`) |
| rtl_433 | — | 315/433 MHz decodes (TPMS, weather, ISM) → MQTT/InfluxDB | ✅ verified (profile `ism`) |
| GPS/telemetry dash | 80 `/gps.html` | live map + speed + sats + 433 feed, from gpsd | ✅ scaffolded |
| **civic-control** | 8099 | phone-friendly control plane: mode-switch buttons + `/gps` + `/ism` JSON APIs behind the hub | ✅ live (systemd) |

**Phone control:** the hub's four **Radio mode** buttons POST to `civic-control` (`/mode/sdr\|adsb\|tpms\|ism`),
so you switch the dongle from a phone with no SSH:
- `tpms` — `rtl_433` **fixed on 315 MHz** (US tyre sensors; never hops away — best for capturing your own tyres)
- `ism`  — `rtl_433` **hopping 315 + 433.92 MHz** (weather/EU devices + opportunistic TPMS)

Both capture **RSSI** (rtl_433 `-M level`); decodes + signal strength stream into the GPS dashboard's
TPMS/433 feed. Exactly one radio mode is ever active (one dongle) — the SDR/ADS-B tiles show *inactive*,
not *offline*, for whichever isn't running.

> **Reading TPMS:** `model` is the sensor's protocol/vendor family (e.g. `Toyota`, `Schrader`) — a **nearby
> car**, not necessarily yours; `id` is that sensor's unique code. `rssi` (dB, less-negative = stronger)
> is a rough proximity hint only — true ranging needs multiple receivers (TDOA) or logging RSSI vs. GPS
> across a drive to estimate a source location (see roadmap).

> `rtl_433` proof: a 25 s indoor listen decoded neighbourhood **Acurite-5n1** and **Oregon THGR122N**
> weather sensors — pipeline confirmed; TPMS will appear while driving.

**Deploy / update:**
```bash
scp -r deploy/civic amans@civic:~/ && ssh amans@civic 'cd ~/civic && docker compose up -d'
# OpenWebRX first run (no default login — you create it): ssh amans@civic 'sudo docker exec -it openwebrx openwebrx admin adduser admin'
```

**Switch the dongle between apps** (mutually exclusive — `civic-mode.sh`, symlinked to `/usr/local/bin/civic-mode`):
```bash
ssh amans@civic 'civic-mode sdr'    # OpenWebRX  -> :8073   (interactive explore)
ssh amans@civic 'civic-mode adsb'   # ADS-B map  -> :8080   (needs sky view for planes)
ssh amans@civic 'civic-mode ism'    # rtl_433 433.92 MHz sniff (foreground; Ctrl-C to stop)
```

## Access model — two planes (private vs. guests)

The key idea (same discipline as the Obelisk's "TS-only" services): **bind sensitive things to Tailscale,
give guests a curated read-only subset on the AP.**

```
                       ┌───────────────────────────── civic (Pi) ─────────────────────────────┐
  You (any network) ──►│  tailscale0 100.x  ──►  FULL hub  (SDR, all data, controls, history)  │
                       │                                                                        │
  Passengers  ────────►│  wlan0 AP "civic"  ──►  captive portal  ──►  GUEST hub (read-only:     │
   (join Wi-Fi)        │                                            live map, waterfall, planes)│
                       └────────────────────────────────────────────────────────────────────────┘
```

- **Private plane (Tailscale):** the full hub. The Helios homepage's **"Car DAQ" tile** links here
  (`http://civic:8073` for now, `http://civic/` once the hub page exists). Only your devices; encrypted.
- **Guest plane (car AP):** the Pi runs its **own Wi-Fi AP** (`wlan0`, WPA2/3). A **captive portal**
  (nodogsplash / dnsmasq redirect) auto-opens a **curated read-only page** on join — no app, no login, no
  Tailscale, no typing. Firewalled to the guest page only.
- **Privacy:** the guest page shows only *current, non-identifying* data (live speed/map, waterfall, ADS-B).
  Location **history**, raw logs, admin, and anything re-identifying (e.g. TPMS IDs) stay **Tailscale-only**.
- **Home vs. drive:** onboard Wi-Fi auto-switches (NetworkManager) — **client** on home Wi-Fi (Tailscale
  sync to the Obelisk), **AP** when driving. Optional: tether a phone hotspot as an uplink for live remote
  viewing.

## Reachability cheat-sheet

- Private: `http://civic:8073` (Tailscale MagicDNS) or `http://100.x.y.z:8073`.
- Passengers: join Wi-Fi **civic** → portal pops the guest hub automatically.

## Roadmap

- [x] RTL-SDR freed from DVB driver + tested (R820T)
- [x] OpenWebRX in Docker (`:8073`)
- [x] nginx hub page (`:80`) + Helios homepage "Car · civic" tile
- [x] dump1090 (ADS-B) + rtl_433 (TPMS/ISM) wired as profile-gated switch-to modes
      (rtl_433 verified live — decoded neighbourhood Acurite/Oregon weather sensors)
- [x] phone-friendly control plane (`civic-control` :8099) + mode-switch buttons on the hub
- [x] GPS/telemetry dashboard (`/gps.html`) — live speed/pos/sats/map + TPMS-433 feed from gpsd
- [x] dedicated **315 MHz TPMS mode** (fixed, never hops) + **RSSI** capture (`-M level`)
- [ ] admin user + enable the RTL-SDR device profile in OpenWebRX (interactive)
- [ ] offline basemap tiles for the GPS map (car AP has no internet uplink)
- [x] **guest page** (`/guest.html`) — the passenger view: live speed + current position (no history),
      **live g-force + cabin env** (BNO08x `/imu`), the live radio feed / OpenWebRX link, **passenger radio
      mode-switch** (shared dongle), and the car's aggregate totals. No admin, no route history, no home.
- [x] **#3 — LIVE + verified.** Guest AP deployed: `civic ap up` raises the "civic" Wi-Fi (`10.42.0.1`), a
      guest-only nginx (`:8098`) serves the passenger page, and an nftables interface-binding blocks AP
      guests from the private hub `:80` (history/admin). Managed with
      **`civic ap {up | test [N] | keep | pass <pw> | down}`**; three safety nets — tether, dead-man's
      switch (`ap test`), and reboot-bail (`civic-ap-boot-safe.service`). The USB/iPhone tether is
      *ethernet* (`eth1`), so **AP + uplink run at once — no dongle needed**. The admin hub has **QR
      buttons** (join-Wi-Fi QR + guest-page QR) fed by the **subnet-guarded `/ap`** endpoint — the AP
      password is never served to a client on the `10.42.0.x` guest subnet.
- [ ] optional: captive-portal auto-open (nodogsplash) so joining "civic" pops the guest page.
- [ ] geotag decodes (RSSI + GPS) → RF maps + **RF-source geolocation from the moving platform**
      (log RSSI vs. position over a drive, estimate transmitter locations); route RF-anomaly baseline
