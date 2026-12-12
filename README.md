# Car DAQ

A Raspberry Pi in a 2023 Honda Civic that logs where the car goes, how it moves, and the radio around it on every drive, then publishes
an anonymized map of the results at [daq.amansharmanuclear.com](https://daq.amansharmanuclear.com).

I study nuclear engineering, and I want to work on plasma diagnostics. A diagnostic is a chain: a sensor, then conditioning, digitizing,
filtering, and finally an estimate of something you can't see directly. A car turns out to need the same chain. A $15 accelerometer can
estimate road roughness, and a $25 radio can survey the spectrum along a road. So this is my practice instrument, and it's open hardware
so anyone can build one.

![The public map of College Station switching between three layers: where the car has been, how bumpy the roads were, and
the tire sensors it heard](docs/img/map-layers.webp)

## Try it

No car needed. The tests run the publishing step on made-up drives:

```bash
git clone https://github.com/almondshawarma/car-daq && cd car-daq
pip install pytest
python -m pytest tests
```

## How it works

```mermaid
flowchart LR
  S["Sensors<br/>GPS · IMU · weather<br/>radio · CAN, read-only"] --> P["Raspberry Pi<br/>civic-recorder"]
  P -->|"civic-autosync,<br/>when online"| H[("Home server<br/>every drive, private")]
  H -->|nightly| G{"Scrub gate<br/>publish.py"}
  G -->|"check passes"| M["Public map"]
```

Follow one GPS fix. On the Pi, `civic-recorder` writes it to the drive's `track.jsonl`, next to the motion sensor (IMU), weather sensor
and radio logs. When the Pi gets online, it turns the drive into a trip and `civic-autosync` copies both to a home server
(`deploy/civic/offload/`). Every night, `publish/publish-refresh.sh` runs the scrub gate (`publish.py`): it snaps the fix to a 300 m
square, drops any square that touches a private zone, keeps only squares that at least three separate drives passed through, and caps
every count at 8. A second script checks that output before anything is pushed. Only those squares reach the site. The rules are in
[`docs/PUBLISH.md`](docs/PUBLISH.md).

The Pi also serves a live page on its own Wi-Fi:

![Simulated: the in-car GPS page during a made-up drive across the Golden Gate Bridge, with speed, motion and weather updating
and the trail growing on the map](docs/img/hub-gps-simulated.webp)

*Simulated, sped up 4×. The location and readings are made up.*

## What isn't working yet

- The CAN bus tap (MCP2518FD) starts up fine but receives no frames, even while an OBD dongle on the same port reads the car. The fault
  is somewhere in our receive path.
- The IMU froze or was misdated on every drive from August 22 to November. The recorder now resets a frozen sensor, but that hasn't
  been tested on a real drive yet.
- The radio (RTL-SDR) browns out when it shares a USB bus with the SSD.

## Where to go next

- Build one: [`docs/BUILD-GUIDE.md`](docs/BUILD-GUIDE.md), then [`docs/PI-SETUP.md`](docs/PI-SETUP.md).
- The in-car radio hub: [`docs/SDR-HUB.md`](docs/SDR-HUB.md).
- The physics and math behind the derived quantities: [`docs/THEORY.md`](docs/THEORY.md).
- The car's CAN messages are decoded with [commaai/opendbc](https://github.com/commaai/opendbc), read-only. We never transmit.

## License

Software: MIT. Hardware: CERN-OHL-S. Docs: CC-BY-SA. See [`LICENSE`](LICENSE).
