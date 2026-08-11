"""
scene_example.py -- starter scene for a new project. Delete or replace.

Shows the theme layer in use: the house background + eyebrow, a title that drops
in with the bounce ease, and a ball that falls under real gravity with squash and
a motion trail. Renders in your private look if brand.py is present, else in the
committed neutral skin -- so this works the moment someone clones the repo.

    manim -pql scene_example.py Example
"""

from __future__ import annotations

from manim import (
    Text, ValueTracker, Create, Write, FadeIn, DOWN, UP, ORIGIN,
)

from theme import THEME, BaseScene, ball as make_ball, drop_in, motion_trail, bounce_out


class Example(BaseScene):
    def construct(self) -> None:
        eyebrow = self.house_eyebrow("project template — theme demo")
        eyebrow.to_edge(UP, buff=0.6)
        title = self.house_title("Natural motion, one skin away")
        title.next_to(eyebrow, DOWN, buff=0.4)

        self.play(FadeIn(eyebrow))
        # bounce_out is for *arrivals*: the title drops in and settles with hops.
        self.play(Write(title), rate_func=bounce_out, run_time=THEME.t_transform)

        # A physical drop: gravity + restitution + squash, with a whisper trail.
        landing = ORIGIN + DOWN * 2.2
        b = make_ball(radius=0.18, color=THEME.accent, glint=False)
        clock = ValueTracker(0.0)
        drop_in(b, clock, landing, H=3.0, e=0.6, radius=0.18)
        trail = motion_trail(b, color=THEME.accent)
        self.add(trail, b)
        self.play(clock.animate.set_value(3.6), run_time=3.2, rate_func=lambda a: a)
        b.clear_updaters()
        self.wait(0.8)
