#!/usr/bin/env python3
"""sensors_i2c — minimal I²C drivers for the civic recorder (smbus, no heavy deps).

MPU6050  (GY-521, 0x68) : accel in g, gyro in deg/s, die temp in °C.
BME280   (GY-BME280, 0x76): temperature °C, pressure hPa, relative humidity %.

Both return plain dicts and raise on a bad init so the recorder can degrade to
GPS-only if a sensor is missing. Ranges are set for a car: accel ±4 g, gyro ±500 °/s.
Axes are logged RAW (board frame) — the mount-rotation-to-vehicle-frame is solved in
post from real drive data, not assumed here.
"""
import smbus
import time


def _s16(v):  # unsigned 16-bit -> signed
    return v - 65536 if v > 32767 else v


def _s8(v):
    return v - 256 if v > 127 else v


class MPU6050:
    ACCEL_LSB_PER_G = 8192.0      # ±4 g  (AFS_SEL=1)
    GYRO_LSB_PER_DPS = 65.5       # ±500 °/s (FS_SEL=1)

    def __init__(self, bus, addr=0x68):
        self.bus, self.addr = bus, addr
        who = bus.read_byte_data(addr, 0x75)          # WHO_AM_I
        if who != 0x68:
            raise OSError(f"MPU6050 WHO_AM_I=0x{who:02x} (expected 0x68)")
        bus.write_byte_data(addr, 0x6B, 0x80)         # device reset
        time.sleep(0.1)
        bus.write_byte_data(addr, 0x6B, 0x00)         # wake, internal 8 MHz oscillator
        time.sleep(0.05)
        # Counterfeit/dead MPU6050s ACK reads but silently ignore register writes — they'd
        # then log nothing but zeros forever. Verify the wake actually took, and fail loudly.
        pwr = bus.read_byte_data(addr, 0x6B)
        if pwr & 0x40:                                # SLEEP still set -> writes not honored
            raise OSError(f"MPU6050 ignores writes (PWR_MGMT_1=0x{pwr:02x}) — counterfeit/dead module")
        bus.write_byte_data(addr, 0x1A, 0x03)         # DLPF ~44 Hz (anti-alias for ~50 Hz sampling)
        bus.write_byte_data(addr, 0x1B, 0x08)         # gyro ±500 °/s
        bus.write_byte_data(addr, 0x1C, 0x08)         # accel ±4 g

    def read(self):
        d = self.bus.read_i2c_block_data(self.addr, 0x3B, 14)  # accel[6] temp[2] gyro[6]
        ax = _s16((d[0] << 8) | d[1]) / self.ACCEL_LSB_PER_G
        ay = _s16((d[2] << 8) | d[3]) / self.ACCEL_LSB_PER_G
        az = _s16((d[4] << 8) | d[5]) / self.ACCEL_LSB_PER_G
        tc = _s16((d[6] << 8) | d[7]) / 340.0 + 36.53
        gx = _s16((d[8] << 8) | d[9]) / self.GYRO_LSB_PER_DPS
        gy = _s16((d[10] << 8) | d[11]) / self.GYRO_LSB_PER_DPS
        gz = _s16((d[12] << 8) | d[13]) / self.GYRO_LSB_PER_DPS
        return {"ax": round(ax, 4), "ay": round(ay, 4), "az": round(az, 4),
                "gx": round(gx, 2), "gy": round(gy, 2), "gz": round(gz, 2),
                "imu_temp_c": round(tc, 1)}


class BME280:
    def __init__(self, bus, addr=0x76):
        self.bus, self.addr = bus, addr
        cid = bus.read_byte_data(addr, 0xD0)          # chip id
        if cid != 0x60:
            raise OSError(f"BME280 chip-id=0x{cid:02x} (expected 0x60)")
        self._read_calib()
        bus.write_byte_data(addr, 0xF2, 0x01)         # ctrl_hum: humidity oversample x1
        bus.write_byte_data(addr, 0xF4, 0x27)         # ctrl_meas: temp x1, press x1, normal mode
        bus.write_byte_data(addr, 0xF5, 0xA0)         # config: standby 1 s, filter off
        time.sleep(0.02)                              # let the first normal-mode conversion complete

    def _read_calib(self):
        b = self.bus
        t = b.read_i2c_block_data(self.addr, 0x88, 24)  # T1..T3, P1..P9
        self.T1 = (t[1] << 8) | t[0]
        self.T2 = _s16((t[3] << 8) | t[2]); self.T3 = _s16((t[5] << 8) | t[4])
        self.P1 = (t[7] << 8) | t[6]
        self.P2 = _s16((t[9] << 8) | t[8]);   self.P3 = _s16((t[11] << 8) | t[10])
        self.P4 = _s16((t[13] << 8) | t[12]); self.P5 = _s16((t[15] << 8) | t[14])
        self.P6 = _s16((t[17] << 8) | t[16]); self.P7 = _s16((t[19] << 8) | t[18])
        self.P8 = _s16((t[21] << 8) | t[20]); self.P9 = _s16((t[23] << 8) | t[22])
        self.H1 = b.read_byte_data(self.addr, 0xA1)
        h = b.read_i2c_block_data(self.addr, 0xE1, 7)
        self.H2 = _s16((h[1] << 8) | h[0]); self.H3 = h[2]
        self.H4 = _s16((h[3] << 4) | (h[4] & 0x0F))
        self.H5 = _s16((h[5] << 4) | (h[4] >> 4))
        self.H6 = _s8(h[6])

    def read(self):
        d = self.bus.read_i2c_block_data(self.addr, 0xF7, 8)  # press[3] temp[3] hum[2]
        adc_p = (d[0] << 12) | (d[1] << 4) | (d[2] >> 4)
        adc_t = (d[3] << 12) | (d[4] << 4) | (d[5] >> 4)
        adc_h = (d[6] << 8) | d[7]
        # temperature -> t_fine (Bosch float compensation)
        v1 = (adc_t / 16384.0 - self.T1 / 1024.0) * self.T2
        v2 = ((adc_t / 131072.0 - self.T1 / 8192.0) ** 2) * self.T3
        t_fine = v1 + v2
        temp_c = t_fine / 5120.0
        # pressure
        v1 = t_fine / 2.0 - 64000.0
        v2 = v1 * v1 * self.P6 / 32768.0
        v2 = v2 + v1 * self.P5 * 2.0
        v2 = v2 / 4.0 + self.P4 * 65536.0
        v1 = (self.P3 * v1 * v1 / 524288.0 + self.P2 * v1) / 524288.0
        v1 = (1.0 + v1 / 32768.0) * self.P1
        press_hpa = None
        if v1 != 0:
            p = 1048576.0 - adc_p
            p = (p - v2 / 4096.0) * 6250.0 / v1
            v1 = self.P9 * p * p / 2147483648.0
            v2 = p * self.P8 / 32768.0
            p = p + (v1 + v2 + self.P4) / 16.0
            press_hpa = p / 100.0
        # humidity
        h = t_fine - 76800.0
        h = (adc_h - (self.H4 * 64.0 + self.H5 / 16384.0 * h)) * (
            self.H2 / 65536.0 * (1.0 + self.H6 / 67108864.0 * h * (1.0 + self.H3 / 67108864.0 * h)))
        h = h * (1.0 - self.H1 * h / 524288.0)
        hum_pct = max(0.0, min(100.0, h))
        return {"temp_c": round(temp_c, 2),
                "press_hpa": round(press_hpa, 2) if press_hpa is not None else None,
                "hum_pct": round(hum_pct, 1)}


def open_bus(n=1):
    return smbus.SMBus(n)
