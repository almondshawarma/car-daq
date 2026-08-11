# Visualization — rendering & design

Manim scenes for this project. Map timestamps → scenes in the repo README.

## Render a scene

```bash
# with the project venv active (see ../setup.md)
cd visualization/scenes
manim -pql scene_example.py Example     # fast preview
manim -qh  scene_example.py Example     # final 1080p
```

Output lands in `media/` (gitignored). Move keepers to `Renders/` before editing.

## Design system: `theme.py` + `brand.py`

Scenes get their look from a small theme layer, split so the repo stays fully
runnable while the author's personal design tokens stay private.

| File | Committed | Role |
|---|---|---|
| `scenes/theme.py` | yes | **Machinery** (public technique): `BaseScene`, gravity/bounce/squash physics, `motion_trail`, opacity + motion plumbing. Brand-neutral. |
| `scenes/brand_default.py` | yes | **Neutral fallback tokens.** Fonts default to Manim's, so nothing to install. |
| `scenes/brand.py` | **no** (gitignored) | **The author's real tokens** (palette / fonts / opacity / motion). Overrides the default when present. |

The split follows one rule: **tokens are private, technique is public.** Colours,
fonts, opacity tiers, and motion timings are what make a look recognizable, so
they live in `brand.py`. Everything about *how* things move — the bounce physics,
squash-and-stretch, trails — is generic craft and stays in `theme.py`.

`theme.py` loads `brand.py` if it exists, else `brand_default.py`. **So a fresh
clone just renders** — in a clean generic skin — with no setup. Someone can use
all the code; matching the exact look means re-creating the tokens on purpose.

### Use your own look

```bash
cp scenes/brand_default.py scenes/brand.py   # brand.py is already gitignored
# edit scenes/brand.py: set PALETTE / FONTS / OPACITY / MOTION
```

Scenes reference **roles**, not colour names, so any skin drops in:
`THEME.accent`, `THEME.ink`, `THEME.flow`, `THEME.ground`, `THEME.muted`.

### Motion helpers (why things don't look flat)

`theme.py` provides, for natural weight:
- `bounce_y(t, H, g, e)` — true drop physics (free-fall + restitution).
- `drop_in(mob, clock, landing, …)` — attaches bounce **and** squash-and-stretch.
- `bounce_out` — an ease-out-bounce rate-func for *arrivals* (labels, titles).
- `motion_trail(mob)` — a dissipating trail at the theme's whisper opacity.
