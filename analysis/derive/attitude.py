"""Attitude & mount calibration — turn raw IMU into vehicle-frame acceleration.

Two jobs:
1. Solve the fixed rotation from phone/board frame -> vehicle frame (forward/left/up),
   using a stationary segment (gravity -> 'up') + a straight accel/brake segment
   (longitudinal axis). Do this once per mount.
2. Fuse accel + gyro (complementary or Madgwick) into orientation for drift-free g's.

Stub: the interface + a minimal complementary filter. Flesh out with numpy in a notebook.
"""
from __future__ import annotations
import math

G = 9.80665


def gravity_from_still(accel_rows) -> tuple:
    """Mean accel over a stationary segment = the gravity vector in board frame -> 'up'."""
    n = len(accel_rows) or 1
    sx = sum(r["ax"] for r in accel_rows) / n
    sy = sum(r["ay"] for r in accel_rows) / n
    sz = sum(r["az"] for r in accel_rows) / n
    mag = math.sqrt(sx * sx + sy * sy + sz * sz) or 1.0
    return (sx / mag, sy / mag, sz / mag)   # unit 'up' in board frame


def complementary(prev_angle, accel_angle, gyro_rate, dt, alpha=0.98):
    """One-axis complementary filter (deg). alpha weights the gyro (fast) vs accel (stable)."""
    return alpha * (prev_angle + gyro_rate * dt) + (1 - alpha) * accel_angle


# TODO: solve_mount_rotation(still_seg, accel_seg) -> 3x3 R; apply_R(R, imu_rows) -> vehicle-frame g's
