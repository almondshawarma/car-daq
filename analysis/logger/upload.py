"""Ship completed trip folders to the Obelisk over Tailscale, where the nightly
`car_ingest.py` cron picks them up. rsync is idempotent + resumable; we only push
folders that contain a session.json (i.e. a cleanly-closed trip)."""
from __future__ import annotations
import argparse
import glob
import os
import subprocess

DEST = os.environ.get("HELIOS_CAR_DEST", "amans@SERVER_TAILSCALE_IP:/mnt/data/helios/car/trips/")


def upload(local_dir: str, dest: str = DEST, delete_after: bool = False) -> int:
    trips = [d for d in glob.glob(os.path.join(local_dir, "*"))
             if os.path.isdir(d) and os.path.exists(os.path.join(d, "session.json"))]
    n = 0
    for t in trips:
        # trailing slash semantics: copy the folder itself into dest/
        cmd = ["rsync", "-az", "--partial", t, dest]
        print("  " + " ".join(cmd))
        if subprocess.call(cmd) == 0:
            n += 1
            if delete_after:
                subprocess.call(["rm", "-rf", t])
    print(f"uploaded {n}/{len(trips)} trips to {dest}")
    return n


def main():
    ap = argparse.ArgumentParser(description="rsync trip folders to the Obelisk")
    ap.add_argument("--dir", default=os.path.join(os.path.dirname(__file__), os.pardir, "data", "raw"))
    ap.add_argument("--dest", default=DEST)
    ap.add_argument("--delete-after", action="store_true", help="remove local trip after a successful push")
    a = ap.parse_args()
    upload(a.dir, a.dest, a.delete_after)


if __name__ == "__main__":
    main()
