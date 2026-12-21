"""Apollo's on-screen popup, in the Apollo Threads style.

A round planet badge sits at the bottom of the screen with a message card
beside it: black card, red and white mountain peaks, bold italic type.

- Listening: a white halo pulses around the badge.
- Thinking: a small red moon orbits the planet's ring.
- Answer: the card shows the reply, then the popup fades out by itself.

Click anywhere on it to dismiss it.
"""

from __future__ import annotations

import math
import queue
import tkinter as tk

from .commands import display_seconds

# Apollo Threads palette
BLACK = "#0b0b0c"
CARD = "#121214"
RED = "#c8302c"
RED_DARK = "#8e1f1c"
WHITE = "#f4f4f4"
GREY = "#a3a3a8"
KEY = "#010203"  # see-through color (Windows)

BADGE = 96  # badge diameter
GAP = 14
CARD_W = 470
PAD = 20
PEAKS_H = 62
MARGIN_BOTTOM = 80
FRAME_MS = 40

TITLE_FONT = ("Segoe UI Black", 15, "italic")
SPACE_FONT = ("Segoe UI Semibold", 9)
BODY_FONT = ("Segoe UI", 12)
STATUS_FONT = ("Segoe UI", 12, "bold italic")


def spaced(text: str) -> str:
    """'personal' -> 'P E R S O N A L', like THREADS on the logo."""
    return " ".join(text.upper())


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
        self._inbox: "queue.Queue[tuple[str, str, str]]" = queue.Queue()
        self._hide_job = None
        self._mode = "idle"  # idle | listening | thinking | answer
        self._frame = 0
        self._alpha = 0.0
        self._ring = (0.0, 0.0, 1.0, 1.0, 0.0)

        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self._see_through = True
        try:
            self.win.attributes("-transparentcolor", KEY)  # Windows: the gap is truly see-through
        except tk.TclError:
            self._see_through = False
        bg = KEY if self._see_through else BLACK
        self.win.configure(bg=bg)
        self.canvas = tk.Canvas(self.win, bg=bg, highlightthickness=0, bd=0)
        self.canvas.pack(fill=tk.BOTH, expand=True)
        self.canvas.bind("<Button-1>", lambda _e: self._hide())
        self.win.withdraw()
        root.after(FRAME_MS, self._tick)

    # -- thread-safe API ------------------------------------------------------------------
    def listening(self) -> None:
        self._inbox.put(("listening", "", "Listening..."))

    def thinking(self, heard: str = "") -> None:
        self._inbox.put(("thinking", "", f"\u201c{heard}\u201d" if heard else "Thinking..."))

    def show(self, text: str, label: str = "") -> None:
        self._inbox.put(("answer", label, text))

    def hide(self) -> None:
        self._inbox.put(("hide", "", ""))

    # -- drawing (Tk thread) --------------------------------------------------------------
    def _draw(self, mode: str, label: str, text: str) -> None:
        c = self.canvas
        c.delete("all")
        body_w = CARD_W - 2 * PAD
        font = STATUS_FONT if mode in ("listening", "thinking") else BODY_FONT
        probe = c.create_text(0, 0, text=text, font=font, width=body_w, anchor="nw")
        _x0, y0, _x1, y1 = c.bbox(probe)
        c.delete(probe)
        card_h = max(BADGE + 8, PAD + 34 + (y1 - y0) + 12 + PEAKS_H)
        total_w = BADGE + GAP + CARD_W
        total_h = card_h

        # Badge, vertically centered on the card
        bx, by = BADGE / 2, total_h / 2
        r = BADGE / 2 - 9  # leaves room for the pulsing halo
        c.create_oval(bx - r - 3, by - r - 3, bx + r + 3, by + r + 3, outline="", width=3, tags="halo")  # only shows while listening
        c.create_oval(bx - r, by - r, bx + r, by + r, fill=BLACK, outline=WHITE, width=2)
        self._draw_planet(bx, by, r * 0.42)

        # Card
        cx0 = BADGE + GAP
        cx1 = cx0 + CARD_W
        c.create_polygon(cx0, by - 9, cx0 - 9, by, cx0, by + 9, fill=CARD, outline="")  # pointer to the badge
        c.create_rectangle(cx0, 0, cx1, card_h, fill=CARD, outline="")
        c.create_rectangle(cx0, 0, cx1, 4, fill=RED, outline="")  # red top bar
        self._draw_peaks(cx0, cx1, card_h)

        # Title: APOLLO in red bold italic, then the space name letter-spaced in white, like THREADS
        tx, ty = cx0 + PAD, PAD - 6
        title = c.create_text(tx, ty, text=self.name.upper(), font=TITLE_FONT, fill=RED, anchor="nw")
        sub = spaced(label or (mode if mode in ("listening", "thinking") else ""))
        if sub:
            tb = c.bbox(title)
            c.create_text(tb[2] + 10, tb[3] - 6, text=sub, font=SPACE_FONT, fill=WHITE, anchor="sw")
        fill = GREY if mode in ("listening", "thinking") else WHITE
        c.create_text(tx, ty + 34, text=text, font=font, fill=fill, width=body_w, anchor="nw")

        x = (self.win.winfo_screenwidth() - total_w) // 2
        y = self.win.winfo_screenheight() - total_h - MARGIN_BOTTOM
        self.win.geometry(f"{total_w}x{total_h}+{x}+{y}")
        self.canvas.configure(width=total_w, height=total_h)

    def _draw_planet(self, cx: float, cy: float, pr: float) -> None:
        c = self.canvas
        rx, ry, tilt = pr * 1.9, pr * 0.55, -18
        # back half of the ring, then the planet, then the front half over it
        c.create_line(*ring_points(cx, cy, rx, ry, tilt, math.pi, 2 * math.pi), fill=WHITE, width=2.5, smooth=True)
        c.create_oval(cx - pr, cy - pr, cx + pr, cy + pr, fill=BLACK, outline=WHITE, width=3)
        c.create_line(*ring_points(cx, cy, rx, ry, tilt, 0, math.pi), fill=WHITE, width=2.5, smooth=True)
        self._ring = (cx, cy, rx, ry, tilt)

    def _draw_peaks(self, x0: float, x1: float, bottom: float) -> None:
        """Red and white peaks along the bottom-right of the card, like the business card."""
        c = self.canvas
        w, h = x1 - x0, PEAKS_H

        def p(fx: float, fy: float) -> tuple[float, float]:  # fraction of width from left, of height from bottom
            return (x0 + fx * w, bottom - fy * h)

        # back range (dark red) with snow caps
        c.create_polygon(*p(0.36, 0), *p(0.56, 0.52), *p(0.61, 0.40), *p(0.74, 1.0), *p(0.83, 0.60),
                         *p(0.90, 0.78), *p(1.0, 0.50), *p(1.0, 0), fill=RED_DARK, outline="")
        c.create_polygon(*p(0.74, 1.0), *p(0.705, 0.80), *p(0.725, 0.84), *p(0.74, 0.72), *p(0.757, 0.86),
                         *p(0.772, 0.82), fill=WHITE, outline="")
        c.create_polygon(*p(0.90, 0.78), *p(0.875, 0.68), *p(0.893, 0.70), *p(0.905, 0.64), *p(0.92, 0.72),
                         fill=WHITE, outline="")
        # white zigzag band, like the business card
        c.create_line(*p(0.46, 0), *p(0.63, 0.48), *p(0.69, 0.30), *p(0.81, 0.72), *p(0.87, 0.50), *p(1.0, 0.86),
                      fill=WHITE, width=6, joinstyle="miter")
        # front range (bright red)
        c.create_polygon(*p(0.64, 0), *p(0.81, 0.42), *p(0.86, 0.30), *p(1.0, 0.56), *p(1.0, 0), fill=RED, outline="")

    def _animate(self) -> None:
        c = self.canvas
        self._frame += 1
        c.delete("moon")
        if self._mode == "listening":
            pulse = (math.sin(self._frame / 3) + 1) / 2
            c.itemconfigure("halo", width=1 + pulse * 4, outline=WHITE)
        elif self._mode == "thinking":
            cx, cy, rx, ry, tilt = self._ring
            t = (self._frame / 8) % (2 * math.pi)
            x, y = ring_points(cx, cy, rx, ry, tilt, t, t, steps=1)[:2]
            c.create_oval(x - 4.5, y - 4.5, x + 4.5, y + 4.5, fill=RED, outline=WHITE, width=1, tags="moon")

    def _hide(self) -> None:
        self._mode = "idle"
        self.win.withdraw()

    def _set_alpha(self, value: float) -> None:
        self._alpha = value
        try:
            self.win.attributes("-alpha", value)
        except tk.TclError:
            pass

    def _fade_out(self) -> None:
        if self._alpha > 0.1:
            self._set_alpha(self._alpha - 0.12)
            self._hide_job = self.win.after(FRAME_MS, self._fade_out)
        else:
            self._hide_job = None
            self._hide()

    def _tick(self) -> None:
        while True:
            try:
                kind, label, text = self._inbox.get_nowait()
            except queue.Empty:
                break
            if not self.enabled and kind != "hide":
                continue
            if self._hide_job:
                self.win.after_cancel(self._hide_job)
                self._hide_job = None
            if kind == "hide":
                self._hide()
                continue
            self._mode = kind
            self._draw(kind, label, text)
            self._set_alpha(0.97)
            self.win.deiconify()
            self.win.lift()
            wait = int(display_seconds(text) * 1000) if kind == "answer" else 30_000
            self._hide_job = self.win.after(wait, self._fade_out)
        if self._mode in ("listening", "thinking"):
            self._animate()
        self.win.after(FRAME_MS, self._tick)
