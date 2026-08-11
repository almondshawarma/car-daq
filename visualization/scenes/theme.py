"""
theme.py -- the render machinery for these scenes (public, MIT-friendly).

This file is deliberately brand-neutral: it holds the *technique* (a base scene,
gravity/bounce/squash physics, motion trails, opacity + motion conventions) but
none of anyone's proprietary look. The actual palette, fonts, and timings come
from a `brand` module that this file loads at import time:

    * If a local `brand.py` exists (gitignored), its values are used.
    * Otherwise it falls back to `brand_default.py` (committed), a tasteful
      generic skin -- so a fresh `git clone && manim ...` just works.

Make it yours: copy brand_default.py to brand.py and edit the values (or generate
brand.py from your own design tokens). brand.py is gitignored, so your look stays
yours while the repo stays fully runnable for everyone else.

    from theme import THEME, BaseScene, ball, drop_in, motion_trail, bounce_y
"""

from __future__ import annotations

import math

import numpy as np
from manim import (
    Circle, Dot, Text, VGroup, Scene, TracedPath, config,
    UP, LEFT, rate_functions,
)

# ── Load the brand values: local override first, committed default otherwise ──
try:
    import brand as _b                     # your private look (gitignored)
    _SOURCE = "brand.py"
except ImportError:
    import brand_default as _b             # committed neutral fallback
    _SOURCE = "brand_default.py"


class _Theme:
    """Role-named handles over whatever the brand module provides. Roles (not
    literal colour names) so any skin -- yours or the default -- fills the same
    slots. Missing keys fall back to the default skin, so a partial brand.py is
    still valid."""

    def __init__(self, brand):
        import brand_default as d
        pal = {**d.PALETTE, **getattr(brand, "PALETTE", {})}
        fonts = {**d.FONTS, **getattr(brand, "FONTS", {})}
        op = {**d.OPACITY, **getattr(brand, "OPACITY", {})}
        mo = {**d.MOTION, **getattr(brand, "MOTION", {})}

        # colour roles
        self.bg     = pal["bg"]       # background / the void
        self.accent = pal["accent"]   # primary accent, "it works", the focal warm
        self.ink    = pal["ink"]      # primary text / foreground
        self.ground = pal["ground"]   # structural / grounding
        self.flow   = pal["flow"]     # anything that flows (fields, fluid)
        self.warm   = pal["warm"]     # secondary warm / hover
        self.muted  = pal["muted"]    # de-emphasized but readable

        # fonts ("" -> Manim's default, so the neutral skin needs nothing installed)
        self.font_display = fonts["display"] or None
        self.font_body    = fonts["body"] or None
        self.font_mono    = fonts["mono"] or None

        # opacity tiers
        self.SOLID   = op["solid"]
        self.DEFAULT = op["default"]
        self.DIM     = op["dim"]
        self.WHISPER = op["whisper"]    # motion trails, field lines, texture

        # motion timings (seconds)
        self.t_explainer = mo["explainer"]
        self.t_transform = mo["transform"]
        self.t_reveal    = mo["reveal"]

        self.source = _SOURCE


THEME = _Theme(_b)


# ── Easing ────────────────────────────────────────────────────────────────────
# Manim ships no bounce. Classic ease-out-bounce (CSS-style): overshoots to 1 and
# settles with decaying hops. Use as a rate_func for *arrivals* (a title dropping
# into place); use bounce_y for true drop physics of a physical object.

def bounce_out(t: float) -> float:
    n, d = 7.5625, 2.75
    if t < 1 / d:
        return n * t * t
    if t < 2 / d:
        t -= 1.5 / d
        return n * t * t + 0.75
    if t < 2.5 / d:
        t -= 2.25 / d
        return n * t * t + 0.9375
    t -= 2.625 / d
    return n * t * t + 0.984375


house_ease = rate_functions.ease_in_out_sine    # default for reveals/transforms


# ── True drop physics (height above a floor, in scene units) ──────────────────
# Deterministic analytic bounce: one free-fall descent from H, then decaying
# parabolic hops with coefficient of restitution e (energy lost e^2 per bounce).
# It reads as real gravity because it is -- constant g.

def bounce_y(t: float, H: float, g: float = 12.0, e: float = 0.55) -> float:
    if t <= 0:
        return H
    t0 = math.sqrt(2 * H / g)
    if t <= t0:
        return H - 0.5 * g * t * t
    t -= t0
    h = H * e * e
    while h > 1e-3:
        T = 2 * math.sqrt(2 * h / g)
        if t <= T:
            tau = t - T / 2
            return h - 0.5 * g * tau * tau
        t -= T
        h *= e * e
    return 0.0


def _bounce_speed(t: float, H: float, g: float, e: float) -> float:
    dt = 1e-3
    return abs(bounce_y(t + dt, H, g, e) - bounce_y(t - dt, H, g, e)) / (2 * dt)


def ball(radius: float = 0.15, color: str | None = None, glint: bool = True) -> VGroup:
    """A little shaded sphere. glint=False for physics balls that get squashed
    (a single body is cleaner to stretch)."""
    color = color or THEME.accent
    body = Circle(radius=radius, color=color, fill_opacity=1.0, stroke_width=0)
    body.set_sheen(0.35, direction=UP + LEFT)
    if not glint:
        return VGroup(body)
    spark = Dot(radius=radius * 0.3, color=THEME.ink)
    spark.move_to(body.get_center() + (UP + LEFT) * radius * 0.4)
    return VGroup(body, spark)


def drop_in(mob: VGroup, clock, landing_point, H: float = 2.6, g: float = 12.0,
            e: float = 0.55, radius: float = 0.15, phase: float = 0.0,
            squash: float = 0.35):
    """Attach a gravity + bounce + squash updater to `mob`, driven by
    ValueTracker `clock` (seconds). `landing_point` is the scene-space resting
    point of the ball's CENTER at yb=0.

    Squash-and-stretch is what actually sells weight: the body flattens at impact
    (fast + near floor) and widens to preserve volume."""
    base_h = 2 * radius

    def _update(m: VGroup):
        t = max(0.0, clock.get_value() - phase)
        yb = bounce_y(t, H, g, e)
        speed = _bounce_speed(t, H, g, e)
        contact = math.exp(-(yb / (0.5 * radius)) ** 2)      # 1 at floor, ->0 aloft
        s = squash * contact * min(1.0, speed / 6.0)
        sy, sx = 1.0 - s, 1.0 / (1.0 - s)                    # volume-preserving
        m.stretch_to_fit_height(base_h * sy)
        m.stretch_to_fit_width(base_h * sx)
        m.move_to(landing_point + UP * (yb + radius * sy))   # bottom stays planted

    mob.add_updater(_update)


def motion_trail(mob, color: str | None = None, width: float = 3.0,
                 dissipating_time: float = 0.45) -> TracedPath:
    """A dissipating path -- the on-brand motion trail, read at ~WHISPER*5."""
    color = color or THEME.accent
    return TracedPath(mob.get_center, stroke_color=color, stroke_width=width,
                      stroke_opacity=THEME.WHISPER * 5, dissipating_time=dissipating_time)


# ── Base scene ────────────────────────────────────────────────────────────────

class BaseScene(Scene):
    """Scene with the house background and title/eyebrow helpers."""

    def setup(self):
        config.background_color = THEME.bg
        self.camera.background_color = THEME.bg

    def house_title(self, text: str, **kw) -> Text:
        return Text(text, font=THEME.font_display, color=THEME.ink,
                    font_size=kw.pop("font_size", 54), **kw)

    def house_eyebrow(self, text: str, **kw) -> Text:
        return Text(text.upper(), font=THEME.font_mono, color=THEME.accent,
                    font_size=kw.pop("font_size", 22), **kw).set_opacity(THEME.DEFAULT)
