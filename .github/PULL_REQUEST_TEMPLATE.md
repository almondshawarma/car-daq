<!-- Contributing a drive? Fill this in. Code PRs: delete this and describe the change. -->

## Drive submission

- **Handle / folder:** `contrib/<handle>/<trip-id>/`
- **Where / when (roughly):** <!-- e.g. "College Station, TX — a highway loop, Aug 2026" -->
- **Capture:** <!-- phyphox / Sensor Logger / DAQ hardware -->

### Checklist
- [ ] `python validate/validate_trip.py contrib/<handle>/<trip-id>` prints **PASS**
- [ ] Coordinates are real (this is a genuine drive, not synthetic/spoofed)
- [ ] This is the copy made by `python publish/zones.py`, and I've looked at it on the map. I know this PR is public
- [ ] I have the right to share this data and release it under the project's [data license](../DATA-LICENSE.md)
