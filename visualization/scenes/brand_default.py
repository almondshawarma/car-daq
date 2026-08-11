"""
brand_default.py -- the committed, brand-neutral fallback skin.

theme.py loads this whenever there's no local brand.py, so a fresh clone renders
in a clean generic look with zero setup and no fonts to install.

MAKE IT YOURS:
    1. copy this file to  brand.py   (which is gitignored)
    2. edit the values below to your palette / fonts / timings
    3. render -- theme.py picks up brand.py automatically

The contract is just these four dicts. Fill every key; theme.py also back-fills
any you omit from this default.
"""

# Colour ROLES (not literal names), so any skin fills the same slots.
PALETTE = {
    "bg":     "#0E0E12",   # background / the void
    "accent": "#4C86C6",   # primary accent, focal element   (generic blue)
    "ink":    "#EAEAEA",   # primary text / foreground
    "ground": "#444A54",   # structural / grounding
    "flow":   "#6FA3CC",   # anything that flows
    "warm":   "#C6884C",   # secondary warm / hover
    "muted":  "#7A7A85",   # de-emphasized but readable
}

# "" means "use Manim's default font" -- so the neutral skin needs nothing installed.
FONTS = {
    "display": "",
    "body":    "",
    "mono":    "",
}

OPACITY = {
    "solid":   1.00,
    "default": 0.75,
    "dim":     0.40,
    "whisper": 0.08,   # motion trails, field lines, background texture
}

MOTION = {   # seconds
    "explainer": 2.25,   # mathematical reveals (the slow ones)
    "transform": 1.15,   # one-thing-becomes-another
    "reveal":    0.60,   # element entering view
}
