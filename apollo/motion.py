"""The popup's motion: every transition eased, nothing ever jumps.

`Motion` holds the popup's animated state and moves it forward by real
elapsed time, so the animation runs at the same speed whatever the frame rate.
It has no Tk in it: the overlay feeds it events and draws what `step()` returns,
and tests or previews can drive it with a fake clock.

What each change looks like:

- Appear: fades in (160 ms) while the badge settles from 86% with a soft pop.
- You start talking: white waves swell out from the badge, rising fast with
  your voice and falling back gently between words.
- Thinking: the waves stay where they are and blend to solid black (no flash),
  then breathe on their own. Their motion never restarts between states.
- Answer: the waves sink back into the badge, the round bubble grows out
  from under it (240 ms), then the text types in.
- Clear: fades out (220 ms) while shrinking slightly. A click, Esc or
  "got it" uses a quicker fade (130 ms).
- Saying "Apollo" while an answer is up: the bubble folds away (140 ms) as
  the listening state comes in.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .commands import typing_seconds
from .render import Frame, TextLayout, ease_in_cubic, ease_out_back, ease_out_cubic, lerp

SPEECH_START = 0.06  # below this mic level, no waves at all

FADE_IN_S = 0.16
FADE_OUT_S = 0.22
QUICK_FADE_S = 0.13
POP_FROM = 0.86
POP_S = 0.30
BUBBLE_GROW_S = 0.24
BUBBLE_FOLD_S = 0.14
ANSWER_DELAY_S = 0.08  # let the waves start sinking before the bubble grows

RISE_TAU = 0.05  # waves follow your voice up fast...
FALL_TAU = 0.18  # ...and settle back gently
THINK_TAU = 0.15
SINK_TAU = 0.09
DARK_TAU = 0.12
SPEED_TAU = 0.25

MAX_DT = 0.05  # a stalled frame never makes the animation leap


def approach(value: float, target: float, tau: float, dt: float) -> float:
    """Move `value` toward `target` smoothly (exponential, frame-rate independent)."""
    if tau <= 0:
        return target
    return target + (value - target) * math.exp(-dt / tau)


@dataclass
class Motion:
    mode: str = "idle"  # idle | listening | thinking | answer
    visible: bool = False  # the window is up (including while fading out)
    alpha: float = 0.0
    phase: float = 0.0
    energy: float = 0.0
    darkness: float = 0.0
    bubble: float = 0.0
    typed: float = 0.0
    layout: TextLayout | None = None
    text: str = ""

    _level: float = 0.0
    _speed: float = 1.0
    _t: float = 0.0  # time since the popup appeared
    _answer_t: float = 0.0  # time since the current answer arrived
    _fade: str = ""  # "" | "in" | "out"
    _fade_t: float = 0.0
    _fade_len: float = FADE_OUT_S
    _fade_from: float = 1.0
    _pending: tuple[str, TextLayout] | None = field(default=None)
    typing_done: bool = False

    # -- events ------------------------------------------------------------------------------
    def _appear(self) -> None:
        if not self.visible or self._fade == "out":
            if not self.visible:
                self._t = 0.0
                self.energy = 0.0
                self.bubble = 0.0
                self.layout = None
            self.visible = True
            self._fade, self._fade_t, self._fade_from = "in", 0.0, self.alpha

    def listening(self) -> None:
        self._appear()
        self.mode = "listening"
        self._level = 0.0
        self._pending = None
        self.typing_done = False

    def thinking(self) -> None:
        self._appear()
        self.mode = "thinking"
        self._pending = None
        self.typing_done = False

    def answer(self, text: str, layout: TextLayout) -> None:
        self._appear()
        self.mode = "answer"
        self.typing_done = False
        if self.bubble > 0 and self.layout is not None:
            self._pending = (text, layout)  # fold the old answer away first
        else:
            self._set_answer(text, layout)

    def _set_answer(self, text: str, layout: TextLayout) -> None:
        self.text, self.layout = text, layout
        self.typed = 0.0
        self.bubble = 0.0
        self._answer_t = 0.0
        self._pending = None

    def hide(self, quick: bool = False) -> None:
        if not self.visible or self._fade == "out":
            return
        self._fade, self._fade_t = "out", 0.0
        self._fade_len = QUICK_FADE_S if quick else FADE_OUT_S
        self._fade_from = self.alpha

    # -- time ------------------------------------------------------------------------------
    def step(self, dt: float, level: float = 0.0) -> Frame | None:
        """Advance by `dt` seconds; `level` is the mic loudness 0..1. Returns the frame to draw,
        or None once the popup has fully faded out."""
        if not self.visible:
            return None
        dt = min(max(dt, 0.0), MAX_DT)
        self._t += dt

        # Fade in or out.
        badge_scale = 1.0
        if self._fade == "in":
            self._fade_t += dt
            x = self._fade_t / FADE_IN_S
            self.alpha = lerp(self._fade_from, 1.0, ease_out_cubic(x))
            if x >= 1:
                self._fade, self.alpha = "", 1.0
        elif self._fade == "out":
            self._fade_t += dt
            x = self._fade_t / self._fade_len
            self.alpha = lerp(self._fade_from, 0.0, ease_in_cubic(x))
            badge_scale = lerp(1.0, 0.94, ease_out_cubic(x))
            if x >= 1:
                self.visible, self.alpha, self._fade, self.mode = False, 0.0, "", "idle"
                return None
        if self._t < POP_S:
            badge_scale *= lerp(POP_FROM, 1.0, ease_out_back(self._t / POP_S))

        # Waves.
        if self.mode == "listening":
            self._level = approach(self._level, level, RISE_TAU if level > self._level else FALL_TAU, dt)
            target = 0.0 if self._level < SPEECH_START else min(1.0, 0.25 + self._level)
            tau = RISE_TAU if target > self.energy else FALL_TAU
            speed = 1.0 + self._level
            dark = 0.0
        elif self.mode == "thinking":
            target, tau, speed, dark = 0.7 + 0.2 * math.sin(self._t * 1.8), THINK_TAU, 0.8, 1.0
        else:  # answer or idle: the waves sink back into the badge
            target, tau, speed, dark = 0.0, SINK_TAU, 0.8, self.darkness
        self.energy = approach(self.energy, target, tau, dt)
        if self.energy < 0.002 and target == 0:
            self.energy = 0.0
        self.darkness = approach(self.darkness, dark, DARK_TAU, dt)
        self._speed = approach(self._speed, speed, SPEED_TAU, dt)
        self.phase += dt * self._speed  # one continuous clock: the waves never restart

        # Answer bubble.
        if self.mode != "answer" or self._pending is not None:
            if self.bubble > 0:
                self.bubble = max(0.0, self.bubble - dt / BUBBLE_FOLD_S)
                self.typed = min(self.typed, len(self.text))
            if self.bubble == 0:
                self.typed = 0.0
                if self._pending is not None:
                    self._set_answer(*self._pending)
                elif self.mode != "answer":
                    self.layout = None
        else:
            self._answer_t += dt
            if self._answer_t > ANSWER_DELAY_S:
                self.bubble = min(1.0, self.bubble + dt / BUBBLE_GROW_S)
            if self.bubble >= 1.0 and self.typed < len(self.text):
                self.typed = min(len(self.text), self.typed + dt * len(self.text) / typing_seconds(self.text))
                if self.typed >= len(self.text):
                    self.typing_done = True

        return Frame(
            badge_scale=badge_scale,
            energy=self.energy,
            phase=self.phase,
            darkness=self.darkness,
            bubble=self.bubble,
            typed=int(self.typed),
            layout=self.layout,
        )

    @property
    def settled(self) -> bool:
        """Nothing on screen is moving, so the last frame can stay as it is."""
        bubble_still = (self.bubble >= 1.0 and self.typed >= len(self.text)) or self.bubble == 0.0
        return (
            self.visible
            and self._fade == ""
            and self._t >= POP_S
            and self.energy == 0.0
            and self._pending is None
            and bubble_still
            and not (self.mode == "answer" and self.bubble == 0.0)  # bubble about to grow
            and not (self.mode == "listening" and self._level > 0.0)
        )
