#!/usr/bin/env python3
"""bno08x_imu — BNO08x driver for the civic recorder (Adafruit Blinka + adafruit_bno08x).

The BNO08x does 9-axis fusion ON-CHIP and speaks SHTP (a packet protocol), so it needs
the CEVA/Adafruit stack, not raw register reads. We log both the chip's fused output AND
the raw sensors, so from-scratch Kalman/fusion analysis stays fully possible:

  quaternion  : game rotation vector (accel+gyro, NO magnetometer — the mag is unreliable
                inside a steel car; GPS course is the better heading source when moving)
  linear accel: acceleration with gravity removed, in g  (the real vehicle g-forces)
  accel (raw) : calibrated acceleration incl. gravity, in g
  gyro        : calibrated angular rate, in deg/s

I²C on a Pi needs the bus slowed (dtparam=i2c_arm_baudrate) for the BNO08x's clock
stretching. Robustness lessons from real drives:
  * The init NAK (`Remote I/O error`) that used to zero out a whole drive's IMU is
    intermittent — the chip ACKs again a moment later — so _connect() RETRIES a few times.
  * read() rejects physically-impossible samples (a misaligned SHTP frame once decoded as
    a 1560 deg/s "yaw" spike) by raising — the recorder skips that sample.
  * reset() lets the recorder re-initialise mid-drive after a run of read failures, instead
    of silently zeroing the rest of the drive.
  * We do NOT drive the RST line (GPIO17): pulsing it on this wiring wedged the shared I²C
    bus and took the BME280 down too. The remaining fix for intermittency is mechanical.
"""
import time
import board
from adafruit_bno08x.i2c import BNO08X_I2C
from adafruit_bno08x import (
    BNO_REPORT_ACCELEROMETER,
    BNO_REPORT_LINEAR_ACCELERATION,
    BNO_REPORT_GYROSCOPE,
    BNO_REPORT_GAME_ROTATION_VECTOR,
)

_G = 9.80665        # m/s^2 per g
_DEG = 57.295780    # deg per rad

_FEATURES = (BNO_REPORT_ACCELEROMETER, BNO_REPORT_LINEAR_ACCELERATION,
             BNO_REPORT_GYROSCOPE, BNO_REPORT_GAME_ROTATION_VECTOR)

# Guards against SHTP-corrupted frames — a car never sees these, so a sample past them is
# bus corruption, not motion. Generous headroom (a spin is < ~90 deg/s; crashes < ~16 g).
_MAX_DPS = 600.0
_MAX_G = 16.0


class BNO08xIMU:
    def __init__(self, address=0x4B):
        self._addr = address
        self._connect()

    def _connect(self, tries=6):
        """Bring up the sensor, retrying a few times — the init NAK (`Remote I/O error`) is
        intermittent (the chip ACKs on i2cdetect a moment later), so a short retry window
        catches a good moment instead of losing the whole drive's IMU.

        NOTE: we deliberately do NOT drive the RST line (GPIO17). Pulsing it on this wiring
        wedged the shared I²C bus and took the BME280 down with it. The robust cure for the
        remaining intermittency is mechanical (reseat/secure/shorten the I²C leads) — see the
        recorder notes; hardware reset is best handled by the future carrier board.
        """
        last = None
        for _ in range(tries):
            try:
                self._i2c = board.I2C()            # bus 1, kernel baudrate (slowed for clock-stretch)
                self.dev = BNO08X_I2C(self._i2c, reset=None, address=self._addr)
                for feat in _FEATURES:
                    self.dev.enable_feature(feat)
                time.sleep(0.3)                    # let the first reports stream in
                return
            except Exception as e:
                last = e
                time.sleep(0.4)
        raise last if last else RuntimeError("BNO08x connect failed")

    def reset(self):
        """Re-initialise after a sustained run of read failures (mid-drive SHTP desync or a
        brownout). Raises on failure so the caller can back off and try again later."""
        self.dev = None
        self._connect()

    def read(self):
        ax, ay, az = self.dev.acceleration             # m/s^2, incl. gravity
        lax, lay, laz = self.dev.linear_acceleration   # m/s^2, gravity removed
        gx, gy, gz = self.dev.gyro                     # rad/s
        qi, qj, qk, qr = self.dev.game_quaternion      # unit quaternion (mag-free)
        gx, gy, gz = gx * _DEG, gy * _DEG, gz * _DEG
        axg, ayg, azg = ax / _G, ay / _G, az / _G
        if (abs(gx) > _MAX_DPS or abs(gy) > _MAX_DPS or abs(gz) > _MAX_DPS
                or abs(axg) > _MAX_G or abs(ayg) > _MAX_G or abs(azg) > _MAX_G):
            raise ValueError("BNO08x sample out of range — SHTP corruption")
        return {
            "qi": round(qi, 4), "qj": round(qj, 4), "qk": round(qk, 4), "qr": round(qr, 4),
            "ax": round(axg, 4), "ay": round(ayg, 4), "az": round(azg, 4),
            "lax": round(lax / _G, 4), "lay": round(lay / _G, 4), "laz": round(laz / _G, 4),
            "gx": round(gx, 2), "gy": round(gy, 2), "gz": round(gz, 2),
            "amag": round((lax * lax + lay * lay + laz * laz) ** 0.5 / _G, 4),
        }
