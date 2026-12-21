"""Apollo's on-screen popup: minimal, Skydive style, in the Apollo Threads look.

- Listening: only the planet badge shows, with a soft white ring pulsing.
- Thinking: the badge stays; a small white moon circles the planet's ring.
- Answer: a plain dark card appears beside the badge and the reply types
  itself out. A small tag above it shows the space (APOLLO · PERSONAL).

The popup stays until you acknowledge it: click it, press Esc, or say
"got it". If you don't, it fades out after a minute.
"""

from __future__ import annotations

import math
import queue
import tkinter as tk

from .commands import FRAME_MS, typing_step

BLACK = "#0b0b0c"
CARD = "#111113"
EDGE = "#2a2a2f"
RED = "#c8302c"
WHITE = "#f4f4f4"
GREY = "#8d8d94"
KEY = "#010203"  # see-through color (Windows)

BADGE = 84
GAP = 12
CARD_W = 440
PAD = 18
RADIUS = 14
MARGIN_BOTTOM = 80
UNACKNOWLEDGED_TIMEOUT_MS = 60_000

TAG_FONT = ("Segoe UI Semibold", 8)
BODY_FONT = ("Segoe UI", 12)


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


def rounded_rect(c, x0, y0, x1, y1, r, **kw):
    pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r,
           x0, y0 + r, x0, y0]
    return c.create_polygon(*pts, smooth=True, **kw)


class Overlay:
    def __init__(self, root: tk.Tk, enabled: bool = True, assistant_name: str = "Apollo"):
        self.enabled = enabled
        self.name = assistant_name
        self.visible = False
        self._inbox: "queue.Queue[tuple[str, str, str]]" = queue.Queue()
        self._hide_job = None
        self._mode = "idle"  # idle | listening | thinking | answer
        self._frame = 0
        self._alpha = 0.0
        self._ring = (0.0, 0.0, 1.0, 1.0, 0.0)
        self._full_text = ""
        self._shown = 0
        self._step = 1
        self._text_item = None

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
        self._inbox.put(("listening", "", ""))

    def thinking(self, heard: str = "") -> None:
        self._inbox.put(("thinking", "", ""))

    def show(self, text: str, label: str = "") -> None:
        self._inbox.put(("answer", label, text))

    def hide(self) -> None:
        self._inbox.put(("hide", "", ""))

    # -- drawing (Tk thread) --------------------------------------------------------------
    def _layout(self, card_h: float) -> tuple[int, int]:
        total_w = BADGE + GAP + CARD_W
        total_h = int(max(BADGE, card_h))
        x = (self.win.winfo_screenwidth() - total_w) // 2
        y = self.win.winfo_screenheight() - total_h - MARGIN_BOTTOM
        self.win.geometry(f"{total_w}x{total_h}+{x}+{y}")
        self.canvas.configure(width=total_w, height=total_h)
        return total_w, total_h

    def _draw_badge(self, cx: float, cy: float) -> None:
        c = self.canvas
        r = BADGE / 2 - 7
        c.create_oval(cx - r - 3, cy - r - 3, cx + r + 3, cy + r + 3, outline="", width=2, tags="halo")
        c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=BLACK, outline=WHITE, width=2)
        pr = r * 0.42
        rx, ry, tilt = pr * 1.9, pr * 0.55, -18
        c.create_line(*ring_points(cx, cy, rx, ry, tilt, math.pi, 2 * math.pi), fill=WHITE, width=2.2, smooth=True)
        c.create_oval(cx - pr, cy - pr, cx + pr, cy + pr, fill=BLACK, outline=WHITE, width=2.6)
        c.create_line(*ring_points(cx, cy, rx, ry, tilt, 0, math.pi), fill=WHITE, width=2.2, smooth=True)
        self._ring = (cx, cy, rx, ry, tilt)

    def _draw(self, mode: str, label: str, text: str) -> None:
        c = self.canvas
        c.delete("all")
        self._text_item = None
        if mode != "answer":
            _w, h = self._layout(BADGE)  # badge only, no words
            self._draw_badge(BADGE / 2, h / 2)
            return

        body_w = CARD_W - 2 * PAD
        probe = c.create_text(0, 0, text=text, font=BODY_FONT, width=body_w, anchor="nw")
        _x0, y0, _x1, y1 = c.bbox(probe)
        c.delete(probe)
        card_h = PAD + 16 + (y1 - y0) + PAD
        _w, h = self._layout(card_h)
        self._draw_badge(BADGE / 2, h / 2)

        cx0 = BADGE + GAP
        top = (h - card_h) / 2
        rounded_rect(c, cx0, top, cx0 + CARD_W, top + card_h - 1, RADIUS, fill=CARD, outline=EDGE, width=1)
        # Small category tag: APOLLO in red, then the space in grey, letter-spaced like THREADS.
        tag = c.create_text(cx0 + PAD, top + PAD - 4, text=spaced(self.name), font=TAG_FONT, fill=RED, anchor="nw")
        if label:
            tb = c.bbox(tag)
            c.create_text(tb[2] + 8, tb[1], text="\u00b7  " + spaced(label), font=TAG_FONT, fill=GREY, anchor="nw")
        self._full_text = text
        self._shown = 0
        self._step = typing_step(text)
        self._text_item = c.create_text(
            cx0 + PAD, top + PAD + 14, text="", font=BODY_FONT, fill=WHITE, width=body_w, anchor="nw"
        )

    def _type_more(self) -> None:
        if self._text_item is None or self._shown >= len(self._full_text):
            return
        self._shown = min(len(self._full_text), self._shown + self._step)
        cursor = "\u258d" if self._shown < len(self._full_text) else ""
        self.canvas.itemconfigure(self._text_item, text=self._full_text[: self._shown] + cursor)

    def _animate(self) -> None:
        c = self.canvas
        self._frame += 1
        c.delete("moon")
        if self._mode == "listening":
            pulse = (math.sin(self._frame / 4) + 1) / 2
            c.itemconfigure("halo", width=1 + pulse * 3, outline=WHITE)
        elif self._mode == "thinking":
            cx, cy, rx, ry, tilt = self._ring
            t = (self._frame / 10) % (2 * math.pi)
            x, y = ring_points(cx, cy, rx, ry, tilt, t, t, steps=1)[:2]
            c.create_oval(x - 3.5, y - 3.5, x + 3.5, y + 3.5, fill=WHITE, outline=BLACK, width=1, tags="moon")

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
                kind, label, text = self._inbox.get_nowait()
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
            self._draw(kind, label, text)
            self._set_alpha(0.97)
            self.win.deiconify()
            self.win.lift()
            self.visible = True
            # It stays until you acknowledge it; this is only the fallback if you never do.
            self._hide_job = self.win.after(UNACKNOWLEDGED_TIMEOUT_MS, self._fade_out)
        if self._mode in ("listening", "thinking"):
            self._animate()
        elif self._mode == "answer":
            self._type_more()
        self.win.after(FRAME_MS, self._tick)
