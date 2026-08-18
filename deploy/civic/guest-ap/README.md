---
tags: [car-daq, guest, networking, ap, security]
type: reference
ai: open
aliases: ["guest AP", "captive portal", "passenger enforcement"]
---

# Guest AP + enforcement kit (deploy #3) — READY, NOT ACTIVATED

Turns `guest.html` from "the page we point passengers to" into **enforced**: passengers on the car's Wi-Fi
can reach the guest view, the SDR, and the live read/mode endpoints — and **physically cannot** reach the
private hub, drive history, or admin. Aman keeps full access over Tailscale, unchanged.

> ⚠️ **This reconfigures Wi-Fi.** Manage the Pi over the USB/iPhone tether (Tailscale rides over it),
> not the Wi-Fi you're changing. **Three independent safety nets** mean a bad flip can't strand you:
> 1. **Tether** — plug the phone in first; Tailscale stays reachable over it when Wi-Fi flips.
> 2. **Dead-man's switch** — `civic ap up` arms a 5-min auto-revert (`SAFE_REVERT_MIN`); cancel with `civic ap keep`.
> 3. **Reboot = bail** — the AP never survives a boot (`civic-ap-boot-safe.service` forces it down + rejoins
>    home Wi-Fi). If all else fails, power-cycle and the Pi comes back on home Wi-Fi.

Preferred interface is the CLI: **`civic ap up` / `civic ap keep` / `civic ap down` / `civic ap`** (status).

## How the enforcement works (the three pieces)

1. **A guest-only nginx (`:8098`)** — serves *only* `guest.html` (as `/`) + the aggregate totals. It has no
   access to the private hub's pages. This is what guests actually load.
2. **The Wi-Fi AP (`setup-ap.sh`)** — NetworkManager hotspot "civic" (NM shared mode = DHCP + DNS + NAT on
   `10.42.0.0/24`).
3. **The firewall (`firewall.nft`)** — traffic arriving on the AP interface may reach *only* `:8098` (guest),
   `:8099` (control — reads + mode-switch), `:8073`/`:8080` (SDR/ADS-B). Everything else — the private hub
   `:80`, Grafana, etc. — is dropped for AP clients. Tailscale traffic is never policed.

The single dongle showing precise history (`drives.html`, `gps.html`, the precise `aggregate.html`) all live
on `:80`, which AP guests can't reach — so history stays private without changing those pages.

## Uplink while the AP is up — the tether just works

Onboard Wi-Fi can be an AP **or** a Wi-Fi client, not both — **but the USB/iPhone tether is *ethernet*
(`eth1`) to the Pi, not Wi-Fi.** So with the tether you get **AP + internet uplink simultaneously**, no
extra hardware: `wlan0` = the "civic" AP, `eth1` = uplink + management (Tailscale). (A ~$12 USB Wi-Fi
dongle is only worth it if you'd rather uplink over a *Wi-Fi hotspot* than the USB cable.) At home,
`civic ap down` frees `wlan0` to rejoin home Wi-Fi for syncing.

**Guests get internet through the Pi too.** `civic ap up` sets up NAT so AP clients route out via whatever
uplink the Pi has — needed for the guest page's map tiles (OpenStreetMap) to load. Docker forces the
`FORWARD` policy to `drop`, so the kit explicitly opens the guest↔uplink hop via `DOCKER-USER` + a
masquerade on the guest subnet; `teardown.sh` removes them.

## Activate (in the car, with a fallback)

```bash
cd ~/civic/guest-ap
docker compose -f docker-compose.guest.yml up -d      # 1) guest nginx on :8098 (safe, reversible)
sudo nft -f firewall.nft                               # 2) interface binding (edit AP_IFACE first!)
AP_PASS='choose-8+chars' bash setup-ap.sh              # 3) bring up the "civic" AP  ⚠ changes Wi-Fi
```
Then from a phone: join Wi-Fi **civic**, open `http://10.42.0.1:8098/`. Confirm you **can** see the guest
page + switch radio modes, and **cannot** open `http://10.42.0.1/` (the private hub) or
`http://10.42.0.1/drives.html`.

## Captive portal (optional polish — auto-open)

NM shared mode already runs dnsmasq. To make joining "civic" auto-pop the guest page, add
**[nodogsplash](https://github.com/nodogsplash/nodogsplash)** bound to the AP interface, redirecting to
`http://10.42.0.1:8098/`. (Left out of the base kit — it's cosmetic; the URL works without it.)

## Roll back

```bash
cd ~/civic/guest-ap && bash teardown.sh
```
Removes the AP, the firewall table, and the guest nginx — Wi-Fi returns to how it was.

## Files

| File | What |
|---|---|
| `docker-compose.guest.yml` | guest-only nginx on `:8098` (mounts just `guest.html` + `data/aggregate`) |
| `setup-ap.sh` | NetworkManager "civic" hotspot (autoconnect off until you trust it) |
| `firewall.nft` | nftables interface binding (AP → guest surfaces only) |
| `teardown.sh` | full rollback |

**Status:** written + reviewed, **not yet run** (needs the in-car session). Verify interface names
(`ip a`) and the AP subnet (`10.42.0.0/24` is NM's default) against your Pi before activating.
