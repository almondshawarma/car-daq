# CAN DBCs — decoding the Civic bus

The recorder logs **raw** frames (`can.jsonl`); [`../can_decode.py`](../can_decode.py) turns them
into named signals with [cantools](https://github.com/cantools/cantools) + a DBC. Log-raw / decode-in-post
means the DBC can be fixed and re-run any time — nothing is lost.

## Files

- **`_honda_common.dbc`** — the working DBC. From commaai/opendbc
  (`opendbc/dbc/generator/honda/_honda_common.dbc`). 23 messages shared across the Honda range, incl. the
  high-value ones: `WHEEL_SPEEDS` (0x1D0/464 — FL/FR/RL/RR), `GAS_PEDAL` (0x13C/316 — `XMISSION_SPEED`,
  gas, brake), `POWERTRAIN_DATA`, steering/yaw. Two malformed `CM_ SG_` comment lines (an opendbc
  generator-source quirk) were stripped so cantools can parse it. **Verified**: encodes+decodes
  `WHEEL_SPEEDS` cleanly.
- **`honda_civic_hatchback_ex_2017_can.dbc`** — the opendbc *manifest* for the 2017 Civic (a list of
  `CM_ "IMPORT …"` fragments — NOT directly loadable). Kept only to show which fragments the full Civic
  DBC is built from (`_honda_common`, `_bosch_2018`, `_steering_sensors_a`, `_gearbox_common`, …).

## The real 11th-gen DBC (to validate against the car)

The **2023 Civic Sport Hatchback (11th gen, Bosch B)** maps to `honda_civic_ex_2022_can_generated` in
openpilot. That file is *generated* (concatenated + address-resolved from the fragments above), not
committed to opendbc, so we start from `_honda_common.dbc`. To get the full one: clone opendbc, run its
generator, and copy `honda_civic_ex_2022_can_generated.dbc` here, then pass it with
`can_decode.py --dbc …`.

## Validation workflow (once frames exist)

```bash
python3 analysis/can_decode.py <drive>/can.jsonl            # uses _honda_common.dbc
```
The summary prints **DBC coverage** and the **top UNMATCHED ids** on the bus — those are your candidates
to add/fix. Cross-check a decoded signal against ground truth (e.g. `WHEEL_SPEEDS` avg vs the GPS speed in
`track.jsonl`) to confirm scaling/endianness before trusting a signal.

Source: commaai/opendbc (MIT). SAFETY: we only ever READ the bus — see CLAUDE.md.
