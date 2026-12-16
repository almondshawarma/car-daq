# contrib/ — community-submitted drives

**Everything in here is public.** Only put in copies made by `python publish/zones.py`, never an original recording.

One folder per contributor: `contrib/<handle>/<trip-id>/` containing a validated trip
(`gps.csv`, `imu.csv`, `session.json` — the schema in `analysis/README.md`).

See [`../CONTRIBUTING.md`](../CONTRIBUTING.md). Every submission must pass
`validate/validate_trip.py` and is human-reviewed before merge. Merged drives feed the aggregate on
daq.amansharmanuclear.com as **de-identified density only** — never a precise track.
