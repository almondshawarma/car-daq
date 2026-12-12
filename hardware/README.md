# Hardware

KiCad sources for the carrier board (build ladder rung 4) will live here.

## Starting point: a Raspberry Pi 5 HAT+ template

The carrier board starts from MisterHW's
[RPi5-HATplus](https://github.com/MisterHW/RPi5-HATplus) KiCad template (HAT+ outline, PCIe and
camera cutouts, bottom-entry 2x20 header). That repository has no license, so it isn't copied into
this one. Clone it next to this file if you want it:

```bash
git clone https://github.com/MisterHW/RPi5-HATplus hardware/RPi5-HATplus
```

`hardware/RPi5-HATplus/` is git-ignored. The spec it follows is the Raspberry Pi
[HAT+ specification](https://datasheets.raspberrypi.com/hat/hat-plus-specification.pdf).
