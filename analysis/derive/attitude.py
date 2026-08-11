"""Attitude & mount calibration — turn raw phone/board IMU into vehicle-frame acceleration.

The phone sits at an unknown orientation, so its X/Y/Z aren't the car's forward/lateral/
vertical. `auto_calibrate` solves the fixed rotation from a whole trip:
  - 'up'      = the gravity direction during the initial stationary segment (GPS speed ~ 0).
  - 'forward' = the horizontal acceleration direction during straight speed changes
                (accelerating OR braking, sign-corrected by dv/dt), with turns excluded.
  - 'left'    = up x forward.
The rows [forward, left, up] form R (phone -> vehicle); vehicle accel = R @ a, so gravity
lands in the vertical channel (vert_g ~ 1 at rest) exactly as car_ingest.py expects.

Also a one-axis complementary filter for orientation over time (drift-free g's).
"""
from __future__ import annotations
import math

G = 9.80665


def gravity_from_still(accel_rows) -> tuple:
    """Mean accel over a stationary segment, normalized -> unit 'up' in board frame."""
    n = len(accel_rows) or 1
    sx = sum(r[0] for r in accel_rows) / n
    sy = sum(r[1] for r in accel_rows) / n
    sz = sum(r[2] for r in accel_rows) / n
    mag = math.sqrt(sx * sx + sy * sy + sz * sz) or 1.0
    return (sx / mag, sy / mag, sz / mag)


def auto_calibrate(imu, gps, still_max_kph=3.0, yaw_max_dps=12.0, dvdt_min=0.5):
    """Solve R (3x3, list of rows) mapping phone accel -> (long, lat, vert). Needs numpy.
    imu: [(ts, ax, ay, az, gx, gy, gz), ...]   gps: [(ts, speed_kph), ...]
    Returns (R, report). R is None (with report['error']) if segments can't be found."""
    import numpy as np
    if len(imu) < 50 or len(gps) < 5:
        return None, {"error": "not enough data"}
    A = np.array([[r[1], r[2], r[3]] for r in imu], float)     # accel N x 3
    gz = np.array([r[6] for r in imu], float)                  # yaw rate (deg/s)
    t = np.array([r[0] for r in imu], float)
    gt = np.array([g[0] for g in gps], float)
    gs = np.array([g[1] for g in gps], float)                  # speed kph

    # --- up: initial stationary segment ---
    moving = gt[gs > still_max_kph]
    t_move = float(moving.min()) if moving.size else t[0] + 5.0
    still = A[t < t_move]
    if len(still) < 10:
        return None, {"error": "no stationary segment at trip start"}
    u = still.mean(0)
    u = u / np.linalg.norm(u)

    # --- forward: horizontal accel during straight speed changes (sign-corrected) ---
    Ah = A - np.outer(A @ u, u)                                # strip the vertical/gravity part
    speed = np.interp(t, gt, gs) / 3.6                          # m/s on imu clock
    dvdt = np.gradient(speed, t)
    sel = (np.abs(gz) < yaw_max_dps) & (np.abs(dvdt) > dvdt_min)
    if sel.sum() < 20:
        return None, {"error": "no straight accel/brake segment"}
    signed = Ah[sel] * np.sign(dvdt[sel])[:, None]             # brake -> flip so all point forward
    f = signed.mean(0)
    f = f - (f @ u) * u
    fn = np.linalg.norm(f)
    if fn < 1e-6:
        return None, {"error": "degenerate forward direction"}
    f = f / fn
    l = np.cross(u, f)
    R = np.vstack([f, l, u])
    report = {
        "still_samples": int(len(still)), "straight_samples": int(sel.sum()),
        "phone_tilt_deg": round(float(np.degrees(np.arccos(np.clip(u[2], -1, 1)))), 1),
        "up": [round(x, 3) for x in u], "forward": [round(x, 3) for x in f],
    }
    return R.tolist(), report


def apply_rotation(R, ax, ay, az):
    """vehicle (long, lat, vert) = R @ (ax, ay, az)."""
    return (R[0][0] * ax + R[0][1] * ay + R[0][2] * az,
            R[1][0] * ax + R[1][1] * ay + R[1][2] * az,
            R[2][0] * ax + R[2][1] * ay + R[2][2] * az)


def complementary(prev_angle, accel_angle, gyro_rate, dt, alpha=0.98):
    """One-axis complementary filter (deg). alpha weights gyro (fast) vs accel (stable)."""
    return alpha * (prev_angle + gyro_rate * dt) + (1 - alpha) * accel_angle
