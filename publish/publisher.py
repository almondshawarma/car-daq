"""Keep the zones on this computer and the ones on the computer that publishes the map the same.

Only needed if another machine runs the nightly publish. Describe it once, in ~/.car-daq/publisher.json:

    {"name": "the server", "host": "you@server",
     "config": "~/publish-work/publish-config.json", "code": "~/publish-work/car-daq"}

`host` is anything `ssh` accepts and must work without typing a password. `config` is the config publish.py
reads over there, and `code` is the checkout of this repo it runs.

When the two lists differ, the editor shows every zone from both. That can hide too much but never too little.
"""
import json, os, subprocess

LINK = os.path.join(os.path.expanduser("~"), ".car-daq", "publisher.json")

# Runs on the publishing computer, with its own copy of zones.py, so its zones are read, checked and written by the
# same code as here. It refuses to write if the file changed since we read it.
PROGRAM = r'''
import hashlib, json, os, sys
sys.dont_write_bytecode = True
ask = json.loads(ASK)
sys.path.insert(0, os.path.join(os.path.expanduser(ask["code"]), "publish"))
import zones
path = os.path.expanduser(ask["config"])
def version():
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()
v = version()
ws = zones.Workspace(path, "", "")
written = ask["zones"] is not None and ask["version"] == v
if written:
    ws.save(zones.clean_zones(ask["zones"]))
    v = version()
print(json.dumps({"zones": ws.saved(), "version": v, "written": written, "grid": ws.g, "R": ws.R, "k_min": ws.cfg.get("k_min", 3),
                  "squares": [[*c, len(d), n] for c, (d, n) in (ws.squares or {}).items()]}))
'''


class Unreachable(Exception):
    """The publishing computer didn't answer, or couldn't do it."""


def load(path=LINK):
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as f:
        link = json.load(f)
    missing = [k for k in ("host", "config", "code") if not link.get(k)]
    if missing:
        raise ValueError(f"{path} needs {', '.join(missing)}")
    return {"name": link["host"]} | link


def run(link, program):
    """The program goes in through stdin, so your zones never show up in a process list."""
    return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", link["host"], "python3 -"],
                          input=program, capture_output=True, text=True, encoding="utf-8", timeout=90)


def talk(link, zones=None, version=None):
    """Read what the publishing computer has. With `zones`, replace its list first if it's still at `version`."""
    ask = json.dumps({"code": link["code"], "config": link["config"], "zones": zones, "version": version})
    try:
        r = run(link, f"ASK = {ask!r}\n{PROGRAM}")
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Unreachable(type(e).__name__) from e
    if r.returncode:
        raise Unreachable((r.stderr.strip().splitlines() or ["no answer"])[-1])
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError) as e:
        raise Unreachable("it sent back something unreadable") from e


def shape(zone):
    """A zone without its name, so the same place counts as the same zone whatever it's called."""
    return json.dumps({k: v for k, v in zone.items() if k != "_label"}, sort_keys=True)


def not_in(zones, others):
    """The zones that aren't among the others."""
    have = {shape(z) for z in others}
    return [z for z in zones if shape(z) not in have]
