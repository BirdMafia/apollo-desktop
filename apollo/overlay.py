"""Apollo's on-screen popup: minimal, Skydive style, in the Apollo Threads look.

It lives at the top center of the screen.

- Say "Apollo": the white planet badge appears with its two white outlines.
  Nothing moves until you start talking.
- While you talk: layered white "cloudy" waves radiate from the badge in
  every direction, driven by the loudness of your voice, like a music
  visualizer. A white outline traces their outer edge and moves with them.
- While Apollo thinks: the waves turn black and move on their own, still
  inside the white outer outline so they show on any wallpaper.
- The answer: plain white text types itself out quickly in a round black
  bubble under the badge, sized to the words, then clears itself once
  you've had time to read it (longer answers stay longer; resting the
  mouse on it keeps it up). Click it, press Esc or say "got it" to clear
  it right away.
"""

from __future__ import annotations

import math
import queue
import tkinter as tk

from .commands import FRAME_MS, reading_seconds, typing_step
from .visuals import LAYERS, bubble_radius, bubble_side_padding, envelope_polygon, pill_points, wave_polygon

BLACK = "#0b0b0c"
WHITE = "#f4f4f4"
KEY = "#010203"  # see-through color (Windows)
# Wave layers, outermost first. Tk has no per-shape transparency, so depth comes from shade.
WHITE_WAVES = ["#7a7a80", "#a8a8ae", "#d2d2d6", "#ffffff"]
BLACK_WAVES = ["#000000", "#1b1b1e", "#2e2e33", "#44444a"]
THINKING_FILL = "#5d5d63"  # fills the space behind the black waves so they read on dark wallpapers

WIN_W = 640
BADGE_AREA = 172
CORE_R = 30  # badge disk radius
INNER_R = CORE_R + 5  # inner white outline, separating the icon from the waves
OUTER_R = 70  # furthest the waves reach; the outer outline follows their edge
BUBBLE_MAX_W = 560
BUBBLE_PAD_Y = 12
BUBBLE_GAP = 8
MARGIN_TOP = 14
SPEECH_START = 0.06  # below this mic level, no waves at all
UNACKNOWLEDGED_TIMEOUT_MS = 60_000

BODY_FONT = ("Segoe UI", 12)


def ring_points(cx: float, cy: float, rx: float, ry: float, tilt_deg: float, t0: float, t1: float, steps: int = 40):
    tilt = math.radians(tilt_deg)
    pts = []
    for i in range(steps + 1):
        t = t0 + (t1 - t0) * i / steps
        x, y = rx * math.cos(t), ry * math.sin(t)
        pts += [cx + x * math.cos(tilt) - y * math.sin(tilt), cy + x * math.sin(tilt) + y * math.cos(tilt)]
    return pts


class Overlay:
    def __init__(self, root: tk.Tk, enabled: bool = True, assistant_name: str = "Apollo"):
        self.enabled = enabled
        self.name = assistant_name
        self.visible = False
        self._inbox: "queue.Queue[tuple[str, str]]" = queue.Queue()
        self._hide_job = None
        self._mode = "idle"  # idle | listening | thinking | answer
        self._t = 0.0
        self._alpha = 0.0
        self._level_in = 0.0  # latest mic loudness, 0..1, set from the audio thread
        self._level = 0.0  # smoothed
        self._full_text = ""
        self._shown = 0
        self._step = 1
        self._text_item = None
        self._cx = WIN_W / 2
        self._cy = BADGE_AREA / 2

        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        try:
            self.win.attributes("-transparentcolor", KEY)  # Windows: everything but the shapes is see-through
            bg = KEY
        except tk.TclError:
            bg = BLACK
        self.win.configure(bg=bg)
        self.canvas = tk.Canvas(self.win, bg=bg, highlightthickness=0, bd=0)
        self.canvas.pack(fill=tk.BOTH, expand=True)
        self.canvas.bind("<Button-1>", lambda _e: self._dismiss())
        self.win.bind("<Escape>", lambda _e: self._dismiss())
        self.win.withdraw()
        root.after(FRAME_MS, self._tick)

    # -- thread-safe API ------------------------------------------------------------------
    def listening(self) -> None:
        self._inbox.put(("listening", ""))

    def thinking(self, heard: str = "") -> None:
        self._inbox.put(("thinking", ""))

    def show(self, text: str, label: str = "") -> None:
        self._inbox.put(("answer", text))

    def hide(self) -> None:
        self._inbox.put(("hide", ""))

    def set_level(self, level: float) -> None:
        """Microphone loudness from 0 (quiet) to 1 (loud). Safe to call from any thread."""
        self._level_in = max(0.0, min(1.0, level))

    # -- layout (Tk thread) -----------------------------------------------------------------
    def _text_size(self, text: str, wrap: int) -> tuple[int, int]:
        c = self.canvas
        probe = c.create_text(0, 0, text=text, font=BODY_FONT, width=wrap, anchor="nw")
        x0, y0, x1, y1 = c.bbox(probe)
        c.delete(probe)
        return x1 - x0, y1 - y0

    def _fit_text(self, text: str, max_wrap: int) -> tuple[int, int, int]:
        """Narrowest wrap width with the same number of lines, so lines come out even and the
        bubble has no empty space."""
        _width, height = self._text_size(text, max_wrap)
        lo, hi = 80, max_wrap
        while lo < hi:
            mid = (lo + hi) // 2
            _w, h = self._text_size(text, mid)
            if h > height:
                lo = mid + 1
            else:
                hi = mid
        width, height = self._text_size(text, lo)
        return lo, width, height

    def _layout(self, height: float) -> None:
        x = (self.win.winfo_screenwidth() - WIN_W) // 2
        self.win.geometry(f"{WIN_W}x{int(height)}+{x}+{MARGIN_TOP}")
        self.canvas.configure(width=WIN_W, height=int(height))

    def _draw(self, mode: str, text: str) -> None:
        c = self.canvas
        c.delete("all")
        self._text_item = None
        self._cx = WIN_W / 2
        height: float = BADGE_AREA
        if mode == "answer":
            # Answers sit right under the badge; the room for waves isn't needed.
            self._cy = CORE_R + 8
            one_line_h = self._text_size("Ag", 1000)[1]
            pad_x = bubble_side_padding(one_line_h + 2 * BUBBLE_PAD_Y)
            wrap, text_w, text_h = self._fit_text(text, int(BUBBLE_MAX_W - 2 * pad_x))
            bubble_h = text_h + 2 * BUBBLE_PAD_Y
            pad_x = bubble_side_padding(bubble_h)
            bubble_w = text_w + 2 * pad_x + 4
            top = self._cy + CORE_R + BUBBLE_GAP
            x0 = (WIN_W - bubble_w) / 2
            c.create_polygon(*pill_points(x0, top, x0 + bubble_w, top + bubble_h, bubble_radius(bubble_h)),
                             fill=BLACK, outline="#2c2c31", width=1)
            self._full_text = text
            self._shown = 0
            self._step = typing_step(text)
            self._text_item = c.create_text(
                WIN_W / 2, top + BUBBLE_PAD_Y, text="", font=BODY_FONT, fill=WHITE, width=wrap, anchor="n",
                justify="center",
            )
            height = top + bubble_h + 2
        else:
            self._cy = BADGE_AREA / 2
        self._layout(height)
        self._draw_badge(outlines=mode != "answer")

    def _draw_badge(self, outlines: bool) -> None:
        """Black disk with the white ringed planet; plus the inner and outer outlines while listening or thinking."""
        c = self.canvas
        cx, cy, r = self._cx, self._cy, CORE_R
        if outlines:
            c.create_oval(cx - INNER_R, cy - INNER_R, cx + INNER_R, cy + INNER_R, outline=WHITE, width=1.6,
                          fill=BLACK, tags="badge")
        c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=BLACK, outline=WHITE, width=2, tags="badge")
        pr = r * 0.42
        rx, ry, tilt = pr * 1.9, pr * 0.55, -18
        c.create_line(*ring_points(cx, cy, rx, ry, tilt, math.pi, 2 * math.pi), fill=WHITE, width=2, smooth=True,
                      tags="badge")
        c.create_oval(cx - pr, cy - pr, cx + pr, cy + pr, fill=BLACK, outline=WHITE, width=2.4, tags="badge")
        c.create_line(*ring_points(cx, cy, rx, ry, tilt, 0, math.pi), fill=WHITE, width=2, smooth=True, tags="badge")

    # -- animation ----------------------------------------------------------------------------
    def _draw_waves(self) -> None:
        c = self.canvas
        c.delete("wave")
        cx, cy = self._cx, self._cy
        if self._mode == "listening":
            # Follow the voice: rise fast, fall slowly, like a VU meter.
            target = self._level_in
            self._level += (target - self._level) * (0.6 if target > self._level else 0.15)
            if self._level < SPEECH_START:
                return  # you haven't started talking: no waves
            energy = min(1.0, 0.25 + self._level)
            shades, t = WHITE_WAVES, self._t * (1.0 + self._level)
        else:  # thinking: black waves that move on their own
            energy = 0.7 + 0.2 * math.sin(self._t * 1.8)
            shades, t = BLACK_WAVES, self._t * 0.8
        # The outer outline traces the edge of the waves and moves with them.
        outline = envelope_polygon(cx, cy, INNER_R, OUTER_R, energy, t, gap=4, steps=96)
        backing = THINKING_FILL if self._mode == "thinking" else ""
        c.create_polygon(*outline, smooth=True, fill=backing, outline=WHITE, width=1.6, tags="wave")
        for layer in range(len(LAYERS)):
            pts = wave_polygon(cx, cy, INNER_R, OUTER_R, energy, t, layer, steps=96)
            c.create_polygon(*pts, smooth=True, fill=shades[layer], outline="", tags="wave")
        c.tag_lower("wave")
        c.tag_raise("badge")

    def _type_more(self) -> None:
        if self._text_item is None or self._shown >= len(self._full_text):
            return
        self._shown = min(len(self._full_text), self._shown + self._step)
        self.canvas.itemconfigure(self._text_item, text=self._full_text[: self._shown])
        if self._shown >= len(self._full_text):
            # Typed out: clear itself once there's been time to read it.
            if self._hide_job:
                self.win.after_cancel(self._hide_job)
            self._hide_job = self.win.after(int(reading_seconds(self._full_text) * 1000), self._clear_if_idle)

    def _clear_if_idle(self) -> None:
        """Fade out, unless the mouse is resting on the answer (then wait a little longer)."""
        x, y = self.win.winfo_pointerxy()
        wx, wy = self.win.winfo_rootx(), self.win.winfo_rooty()
        if wx <= x <= wx + self.win.winfo_width() and wy <= y <= wy + self.win.winfo_height():
            self._hide_job = self.win.after(2000, self._clear_if_idle)
        else:
            self._fade_out()

    # -- showing and hiding ---------------------------------------------------------------
    def _dismiss(self) -> None:
        if self._hide_job:
            self.win.after_cancel(self._hide_job)
            self._hide_job = None
        self._mode = "idle"
        self.visible = False
        self.win.withdraw()

    def _set_alpha(self, value: float) -> None:
        self._alpha = value
        try:
            self.win.attributes("-alpha", value)
        except tk.TclError:
            pass

    def _fade_out(self) -> None:
        if self._alpha > 0.1:
            self._set_alpha(self._alpha - 0.1)
            self._hide_job = self.win.after(FRAME_MS, self._fade_out)
        else:
            self._hide_job = None
            self._dismiss()

    def _tick(self) -> None:
        while True:
            try:
                kind, text = self._inbox.get_nowait()
            except queue.Empty:
                break
            if not self.enabled and kind != "hide":
                continue
            if self._hide_job:
                self.win.after_cancel(self._hide_job)
                self._hide_job = None
            if kind == "hide":
                self._dismiss()
                continue
            self._mode = kind
            self._level = 0.0
            self._level_in = 0.0
            self._draw(kind, text)
            self._set_alpha(0.98)
            self.win.deiconify()
            self.win.lift()
            self.visible = True
            # Safety net: never stay up longer than this. Answers clear sooner, once read.
            self._hide_job = self.win.after(UNACKNOWLEDGED_TIMEOUT_MS, self._fade_out)
        self._t += FRAME_MS / 1000
        if self._mode in ("listening", "thinking"):
            self._draw_waves()
        elif self._mode == "answer":
            self._type_more()
        self.win.after(FRAME_MS, self._tick)
