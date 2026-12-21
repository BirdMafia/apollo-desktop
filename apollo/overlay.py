"""Apollo's on-screen popup: minimal, Skydive style, in the Apollo Threads look.

It lives at the top center of the screen.

- Say "Apollo": the white planet badge appears.
- While you talk: white "cloudy bits" swirl between the badge's outline and
  a second white ring, and they swell with the loudness of your voice,
  like a music visualizer.
- While Apollo thinks: the cloudy bits turn red and drift on their own.
- The answer: plain white text types itself out in a slim black bar under
  the badge. No labels.

It stays until you acknowledge it: click it, press Esc, or say "got it".
If you don't, it fades out after a minute.
"""

from __future__ import annotations

import math
import queue
import random
import tkinter as tk

from .commands import FRAME_MS, typing_step

BLACK = "#0b0b0c"
WHITE = "#f4f4f4"
KEY = "#010203"  # see-through color (Windows)
# Cloud shades, brightest first (Tk has no per-item transparency, so depth comes from shade).
WHITE_CLOUD = ["#ffffff", "#d9d9dc", "#a9a9ae", "#6e6e74"]
RED_CLOUD = ["#ff4a43", "#d8322c", "#a32420", "#6b1714"]

WIN_W = 600
BADGE_AREA = 150  # square at the top holding the badge and its clouds
CORE_R = 30  # badge disk radius
BAND = 16  # cloud band thickness between the badge outline and the second ring
BAR_MAX_W = 540
BAR_PAD_X, BAR_PAD_Y = 20, 12
BAR_GAP = 6
MARGIN_TOP = 18
PUFFS = 84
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


def rounded_rect(c, x0, y0, x1, y1, r, **kw):
    pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r,
           x0, y0 + r, x0, y0]
    return c.create_polygon(*pts, smooth=True, **kw)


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
        rng = random.Random(7)
        # Each puff: angle, phase, speed, size factor, shade index
        self._puffs = [
            (rng.uniform(0, 2 * math.pi), rng.uniform(0, 2 * math.pi), rng.uniform(0.6, 1.4), rng.uniform(0.6, 1.2),
             rng.randrange(len(WHITE_CLOUD)))
            for _ in range(PUFFS)
        ]
        self._puffs.sort(key=lambda p: -p[4])  # draw darker puffs first, brighter on top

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

    # -- layout and drawing (Tk thread) ---------------------------------------------------
    def _layout(self, height: int) -> None:
        x = (self.win.winfo_screenwidth() - WIN_W) // 2
        self.win.geometry(f"{WIN_W}x{height}+{x}+{MARGIN_TOP}")
        self.canvas.configure(width=WIN_W, height=height)

    def _draw(self, mode: str, text: str) -> None:
        c = self.canvas
        c.delete("all")
        self._text_item = None
        self._cx, self._cy = WIN_W / 2, BADGE_AREA / 2
        height = BADGE_AREA
        if mode == "answer":
            body_w = BAR_MAX_W - 2 * BAR_PAD_X
            probe = c.create_text(0, 0, text=text, font=BODY_FONT, width=body_w, anchor="nw")
            x0, y0, x1, y1 = c.bbox(probe)
            c.delete(probe)
            bar_w = min(BAR_MAX_W, (x1 - x0) + 2 * BAR_PAD_X + 12)
            bar_h = (y1 - y0) + 2 * BAR_PAD_Y
            top = BADGE_AREA / 2 + CORE_R + 14 + BAR_GAP
            height = int(top + bar_h + 2)
            bx0 = (WIN_W - bar_w) / 2
            rounded_rect(c, bx0, top, bx0 + bar_w, top + bar_h, min(18, bar_h / 2), fill=BLACK, outline="#2a2a2f")
            self._full_text = text
            self._shown = 0
            self._step = typing_step(text)
            self._text_item = c.create_text(
                bx0 + BAR_PAD_X, top + BAR_PAD_Y, text="", font=BODY_FONT, fill=WHITE, width=body_w, anchor="nw"
            )
        self._layout(height)
        self._draw_badge()

    def _draw_badge(self) -> None:
        """The static badge: black disk, white outline, white ringed planet. Clouds are drawn under it."""
        c = self.canvas
        cx, cy, r = self._cx, self._cy, CORE_R
        c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=BLACK, outline=WHITE, width=2, tags="badge")
        pr = r * 0.42
        rx, ry, tilt = pr * 1.9, pr * 0.55, -18
        c.create_line(*ring_points(cx, cy, rx, ry, tilt, math.pi, 2 * math.pi), fill=WHITE, width=2, smooth=True,
                      tags="badge")
        c.create_oval(cx - pr, cy - pr, cx + pr, cy + pr, fill=BLACK, outline=WHITE, width=2.4, tags="badge")
        c.create_line(*ring_points(cx, cy, rx, ry, tilt, 0, math.pi), fill=WHITE, width=2, smooth=True, tags="badge")

    def _draw_clouds(self) -> None:
        """Cloudy bits between the badge outline and the second ring."""
        c = self.canvas
        c.delete("cloud")
        cx, cy = self._cx, self._cy
        if self._mode == "listening":
            # Follow the voice: rise fast, fall slowly, like a VU meter.
            target = self._level_in
            self._level += (target - self._level) * (0.55 if target > self._level else 0.12)
            energy = 0.15 + 0.85 * self._level
            shades, drift = WHITE_CLOUD, 0.8
        else:  # thinking: a calm red swirl that breathes on its own
            energy = 0.45 + 0.2 * math.sin(self._t * 2.2)
            shades, drift = RED_CLOUD, 1.6
        outer = CORE_R + BAND * (0.6 + 0.9 * energy)
        for angle, phase, speed, size, shade in self._puffs:
            a = angle + self._t * 0.35 * drift * speed
            wobble = math.sin(self._t * 3 * speed + phase)
            dist = CORE_R + 3 + (outer - CORE_R - 3) * (0.45 + 0.4 * wobble * energy + 0.15)
            rad = (4 + 7 * energy) * size
            x, y = cx + dist * math.cos(a), cy + dist * math.sin(a)
            c.create_oval(x - rad, y - rad, x + rad, y + rad, fill=shades[shade], outline="", tags="cloud")
        # The second white ring, just outside the clouds.
        ring_r = outer + 6
        c.create_oval(cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r, outline=WHITE, width=1.5, tags="cloud")
        c.tag_raise("badge")

    def _type_more(self) -> None:
        if self._text_item is None or self._shown >= len(self._full_text):
            return
        self._shown = min(len(self._full_text), self._shown + self._step)
        cursor = "\u258d" if self._shown < len(self._full_text) else ""
        self.canvas.itemconfigure(self._text_item, text=self._full_text[: self._shown] + cursor)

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
            self._draw(kind, text)
            self._set_alpha(0.98)
            self.win.deiconify()
            self.win.lift()
            self.visible = True
            # It stays until you acknowledge it; this is only the fallback if you never do.
            self._hide_job = self.win.after(UNACKNOWLEDGED_TIMEOUT_MS, self._fade_out)
        self._t += FRAME_MS / 1000
        if self._mode in ("listening", "thinking"):
            self._draw_clouds()
        elif self._mode == "answer":
            self._type_more()
        self.win.after(FRAME_MS, self._tick)
