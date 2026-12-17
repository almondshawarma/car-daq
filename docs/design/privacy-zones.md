# Privacy zones: need, acceptance check, limits

Tier 1. The need is Aman's, 2026-12-16. The rest is **drafted by Claude, not yet reviewed by Aman.**

## Need

People contributing to the dataset must be able to easily create and edit privacy zones, and have options to omit
potentially identifying or compromising data from their contributions. They keep the full original for their own use.

## Acceptance check

| # | It's done when | Checked by |
|---|---|---|
| 1 | **The preview is the truth.** Over 40 random sets of zones, the squares it calls public are exactly the squares `publish.py` writes: 0 differences | `test_the_preview_shows_exactly_what_gets_published` |
| 2 | **A shared copy has nothing from a private place.** 0 GPS fixes inside a zone, and 0 samples from any other sensor taken there or while GPS was out | `test_nothing_recorded_near_home_is_in_the_copy_from_any_sensor` |
| 3 | **Every option does what it says.** Start and end, date and time, and each sensor. Video, radio logs, VIN and odometer never go | `test_the_start_and_end…`, `test_hiding_the_date…`, `test_only_the_chosen_sensors…`, `test_video_radio_logs…` |
| 4 | **Originals don't change,** byte for byte | `test_the_original_is_untouched…` |
| 5 | **The zones don't leak.** They're not in the copy, git ignores their files, the page answers only this computer, and the browser blocks every outside server but the map and address search | `test_the_copy_says_nothing…`, `test_git_ignores…`, `test_only_this_computer…` |
| 6 | **When unsure, it refuses.** No zones and nothing else hidden, a zone it can't read, or an original sent to the validator | `test_it_refuses…`, `test_a_zone_it_cannot_read…`, `test_the_validator…` |
| 7 | **It's easy.** Someone who has never seen it protects their home and makes a copy in 5 minutes without help | **Open.** Needs a real person |
| 8 | **Two computers can't quietly disagree** (added 2026-12-16, after a zone saved on the laptop didn't reach the server). Opening shows every zone from both, Save makes the lists identical, and a zone the page hasn't shown is never replaced | `test_opening_shows_every_zone…`, `test_saving_puts_the_same_zones…`, `test_it_never_drops_a_zone…`, `test_an_empty_list…`, `test_a_server_that_does_not_answer…` |
| 9 | **An old copy gets flagged.** A copy you made that shows a place your zones now hide is named on the page. Other people's copies aren't | `test_a_copy_made_before_a_zone_existed_is_flagged` |
| 10 | **Contributed drives reach the map without exposing yours.** Two drives of yours plus any number of contributed ones publish nothing about yours | `test_contributed_drives_reach_the_map`, `test_contributed_drives_never_reveal…`, `test_your_own_copies…` |

## Why it's a small local program and not a web page

A page with no Python would be one less step, but it would need its own copy of the zone rule in JavaScript. The worst failure
here is a preview that says "hidden" for a square that gets published, and two copies of a rule can drift apart. Contributors
already need Python to convert and validate a drive. This would be worth revisiting if the upload form (Tier 1 in
[`../PUBLISH.md`](../PUBLISH.md)) gets built.

## What it can't do

- The copy is precise outside the zones, and speed can be worked out from it.
- Many drives that stop at the edge of the same zone outline it. Cutting on the 300 m grid and keeping the zone off-center blur
  this, but don't remove it.
- Map pictures tell OpenStreetMap which area is on screen, and an address search sends the address. Both can be avoided on
  the page.
- Trips from the in-car recorder share GPS only. Their motion sensor runs on the Pi's clock, which can be minutes away from GPS
  time, so a cut could land in the wrong place.
- The validator trusts the mark the tool leaves in `session.json`. It stops accidents, not someone faking it.
- Nobody can check a contributor's zones for them. The validator knows a copy was cut, but not whether they forgot a place.
- Your own zones also hide contributed squares. Where strangers' public tracks cross a spot the map leaves blank, someone could
  guess a zone is there.
- If you change a zone while the other computer is unreachable, the next time they talk you'll see the old version and the new one.
  Remove the one you don't want. It errs toward hiding too much.
- A zone works from the next publish onward. It can't take back what was already public.
