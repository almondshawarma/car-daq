#!/usr/bin/env python3
"""can_decode — decode raw civic-recorder CAN logs into named signals (POST-processing).

The recorder banks RAW frames (can.jsonl: id + hex bytes) so nothing is lost. This turns
them into named Civic signals with cantools + a DBC, and is safe to re-run whenever the DBC
improves — which is the point: the DBC is validated against a real `candump` and refined,
never trusted blind.

    python3 can_decode.py <can.jsonl> [--dbc dbc/_honda_common.dbc]
                          [--out decoded.jsonl] [--top N]

Default DBC is opendbc's Honda common set (wheel speeds, transmission speed, gas, brake).
The 11th-gen Civic (2023 Sport, Bosch B) maps to `honda_civic_ex_2022_can_generated` in
openpilot — generate that from a full opendbc checkout and pass it with --dbc once you've
confirmed the IDs against candump. Unknown IDs are counted, not decoded, so the summary
tells you how well the DBC matches the bus.

Needs cantools:  pip install cantools
"""
import argparse
import json
import os
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DBC = os.path.join(HERE, "dbc", "_honda_common.dbc")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("can_jsonl", help="raw can.jsonl from a drive folder")
    ap.add_argument("--dbc", default=DEFAULT_DBC)
    ap.add_argument("--out", default=None, help="decoded.jsonl (default: alongside input)")
    ap.add_argument("--top", type=int, default=15, help="how many IDs to show in the summary")
    args = ap.parse_args()

    try:
        import cantools
    except ImportError:
        sys.exit("cantools not installed — run: pip install cantools")

    db = cantools.database.load_file(args.dbc)
    known = {m.frame_id for m in db.messages}
    out_path = args.out or os.path.join(os.path.dirname(os.path.abspath(args.can_jsonl)), "decoded.jsonl")

    total = decoded = 0
    seen = Counter()          # every arbitration id, decoded or not
    dec_ids = Counter()       # ids we successfully decoded
    errors = 0
    with open(args.can_jsonl) as f, open(out_path, "w") as out:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                fr = json.loads(line)
            except ValueError:
                continue
            total += 1
            fid = fr["id"]
            seen[fid] += 1
            if fid not in known:
                continue
            try:
                data = bytes.fromhex(fr["data"])
                sig = db.decode_message(fid, data, decode_choices=False, allow_truncated=True)
            except Exception:
                errors += 1
                continue
            decoded += 1
            dec_ids[fr["id"]] += 1
            rec = {"t": fr.get("t"), "id": fid,
                   "name": db.get_message_by_frame_id(fid).name,
                   "sig": {k: (round(v, 4) if isinstance(v, float) else v) for k, v in sig.items()}}
            out.write(json.dumps(rec) + "\n")

    print(f"frames: {total}   decoded: {decoded}   decode-errors: {errors}   "
          f"unique ids: {len(seen)}   ids in DBC: {len(known)}")
    print(f"-> {out_path}")
    matched = [i for i in seen if i in known]
    unmatched = [i for i in seen if i not in known]
    print(f"\nDBC coverage: {len(matched)}/{len(seen)} ids on the bus are in the DBC")
    print("top decoded messages:")
    for fid, n in dec_ids.most_common(args.top):
        print(f"  0x{fid:03X} ({fid:>4})  x{n:<7}  {db.get_message_by_frame_id(fid).name}")
    if unmatched:
        print("top UNMATCHED ids (candidates to add to the DBC):")
        for fid, n in Counter({i: seen[i] for i in unmatched}).most_common(args.top):
            print(f"  0x{fid:03X} ({fid:>4})  x{n}")


if __name__ == "__main__":
    main()
