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
stretching. Wiring INT/RST (GPIO4/GPIO17) makes it more robust but isn't required here.
"""
import time
import board
import digitalio
from adafruit_bno08x.i2c import BNO08X_I2C
from adafruit_bno08x import (
    BNO_REPORT_ACCELEROMETER,
    BNO_REPORT_LINEAR_ACCELERATION,
    BNO_REPORT_GYROSCOPE,
    BNO_REPORT_GAME_ROTATION_VECTOR,
)

_G = 9.80665        # m/s^2 per g
_DEG = 57.295780    # deg per rad


class BNO08xIMU:
    def __init__(self, address=0x4B, reset_pin=None):
        self._i2c = board.I2C()                       # default bus 1, uses the kernel baudrate
        # RST is wired to GPIO17 (pin 11) and INT to GPIO4 (pin 7), but software-driven reset
        # over the slow 50 kHz bus threw a Remote I/O error, and polling mode is reliable — so
        # reset is OPT-IN (pass reset_pin=board.D17 to try it). The PCB will handle reset in HW.
        reset = None
        if reset_pin is not None:
            try:
                reset = digitalio.DigitalInOut(reset_pin)
            except Exception:
                reset = None
        self.dev = BNO08X_I2C(self._i2c, reset=reset, address=address)
        for feat in (BNO_REPORT_ACCELEROMETER, BNO_REPORT_LINEAR_ACCELERATION,
                     BNO_REPORT_GYROSCOPE, BNO_REPORT_GAME_ROTATION_VECTOR):
            self.dev.enable_feature(feat)
        time.sleep(0.3)                               # let the first reports stream in

    def read(self):
        ax, ay, az = self.dev.acceleration            # m/s^2, incl. gravity
        lax, lay, laz = self.dev.linear_acceleration   # m/s^2, gravity removed
        gx, gy, gz = self.dev.gyro                      # rad/s
        qi, qj, qk, qr = self.dev.game_quaternion       # unit quaternion (mag-free)
        return {
            "qi": round(qi, 4), "qj": round(qj, 4), "qk": round(qk, 4), "qr": round(qr, 4),
            "ax": round(ax / _G, 4), "ay": round(ay / _G, 4), "az": round(az / _G, 4),
            "lax": round(lax / _G, 4), "lay": round(lay / _G, 4), "laz": round(laz / _G, 4),
            "gx": round(gx * _DEG, 2), "gy": round(gy * _DEG, 2), "gz": round(gz * _DEG, 2),
            "amag": round((lax * lax + lay * lay + laz * laz) ** 0.5 / _G, 4),
        }
