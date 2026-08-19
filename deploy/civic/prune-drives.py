#!/usr/bin/env python3
"""prune-drives.py — reclaim space by removing RAW recorded drives that are safely offloaded
or are junk (too few GPS fixes to ever become a trip). Dry-run by default.

A drive is prunable when it is older than --days AND (already a trip — i.e. pushed via the
Drives-page "-> Homelab" — OR has < 2 usable GPS fixes). Recent drives, and valid drives not
yet offloaded, are KEPT so nothing un-synced is lost. Only the bulky raw drive folder is
removed; the small derived trip (local + on the Obelisk) stays as the record.

Usage:  prune-drives.py [--days N] [--apply]      (default: --days 14, dry-run)
Env:    CIVIC_DRIVES (default ~/civic/data/drives), CIVIC_TRIPS (default ~/civic/data/trips)
"""
import os, sys, shutil, time
from datetime import datetime, timezone

DRIVES = os.environ.get("CIVIC_DRIVES", "/home/amans/civic/data/drives")
TRIPS  = os.environ.get("CIVIC_TRIPS",  "/home/amans/civic/data/trips")


def dir_size(p):
    total = 0
    for root, _, files in os.walk(p):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def age_days(drive_id, path):
    try:                                   # drive_id encodes the start time: 20260818T031408Z
        t = datetime.strptime(drive_id, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        t = os.path.getmtime(path)
    return (time.time() - t) / 86400.0


def usable_fixes(path):
    n = 0
    try:
        with open(os.path.join(path, "track.jsonl")) as f:
            for line in f:
                if '"lat":' in line and '"lat": null' not in line and '"mode": 0' not in line:
                    n += 1
                    if n >= 2:
                        break
    except OSError:
        pass
    return n


def is_recording(path):
    tr = os.path.join(path, "track.jsonl")
    return os.path.exists(tr) and (time.time() - os.path.getmtime(tr) < 60)


def main():
    days = 14.0
    apply = "--apply" in sys.argv
    if "--days" in sys.argv:
        try:
            days = float(sys.argv[sys.argv.index("--days") + 1])
        except (ValueError, IndexError):
            pass
    try:
        ids = sorted(d for d in os.listdir(DRIVES) if os.path.isdir(os.path.join(DRIVES, d)))
    except OSError:
        print("no drives dir"); return

    prunable, freed = [], 0
    print(f"{'drive':22} {'age(d)':>7} {'size':>8}  status")
    for did in ids:
        p = os.path.join(DRIVES, did)
        a, sz = age_days(did, p), dir_size(p)
        if is_recording(p):
            reason = "recording — keep"
        elif a <= days:
            reason = f"recent (<{days:g}d) — keep"
        elif os.path.isdir(os.path.join(TRIPS, did)):
            reason = "offloaded — PRUNE"
        elif usable_fixes(p) < 2:
            reason = "no GPS (junk) — PRUNE"
        else:
            reason = "not offloaded — keep"
        if reason.endswith("PRUNE"):
            prunable.append(p); freed += sz
        print(f"{did:22} {a:7.1f} {sz/1e6:7.1f}M  {reason}")

    print(f"\n{len(prunable)} drive(s) prunable, {freed/1e6:.0f} MB reclaimable.")
    if not apply:
        print("dry-run — re-run with --apply to delete."); return
    for p in prunable:
        shutil.rmtree(p, ignore_errors=True)
    print(f"deleted {len(prunable)} drive(s), freed ~{freed/1e6:.0f} MB.")


if __name__ == "__main__":
    main()
