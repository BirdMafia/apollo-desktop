"""Apollo's on-screen popup: minimal, Skydive style, in the Apollo Threads look.

It lives at the top center of the screen.

- Say "Apollo": the white planet badge fades in with a soft pop. Nothing
  moves until you start talking.
- While you talk: solid white waves radiate from the badge in every
  direction, driven by the loudness of your voice, like a music
  visualizer. A white outline lifts off the badge and traces their edge.
- While Apollo thinks: the waves blend to solid black and move on their own.
- The answer: the waves sink back, a round black bubble grows out from under
  the badge, sized to the words, and the text types itself out quickly. It
  clears itself once you've had time to read it (longer answers stay longer;
  resting the mouse on it keeps it up). Click it, press Esc or say "got it"
  to clear it right away.

Every frame is drawn smooth-edged by `render.Renderer` and every change is
eased by `motion.Motion`; this file only connects them to a Tk window.
"""

from __future__ import annotations

import queue
import time
import tkinter as tk

from PIL import ImageTk

from .commands import reading_seconds
from .motion import Motion
from .render import Renderer, keyed

KEY = "#010203"  # see-through color (Windows)
KEY_RGB = (1, 2, 3)
DESK_RGB = (11, 11, 12)  # where see-through windows aren't supported
FRAME_MS = 16  # ~60 fps while showing
IDLE_MS = 50  # just checking for news while hidden
MARGIN_TOP = 0
UNACKNOWLEDGED_TIMEOUT_S = 60.0


class Overlay:
    def __init__(self, root: tk.Tk, enabled: bool = True, assistant_name: str = "Apollo", scale: float = 1.0):
        self.enabled = enabled
        self.name = assistant_name
        self._inbox: "queue.Queue[tuple[str, str]]" = queue.Queue()
        self._level_in = 0.0  # latest mic loudness, 0..1, set from the audio thread
        self._motion = Motion()
        self._renderer = Renderer(scale)
        self._clear_at: float | None = None  # when the answer clears itself
        self._timeout_at: float | None = None  # safety net
        self._last = time.perf_counter()
        self._last_frame = None
        self._alpha_shown = -1.0

        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        try:
            self.win.attributes("-transparentcolor", KEY)  # Windows: everything but the shapes is see-through
            bg, self._back = KEY, KEY_RGB
        except tk.TclError:
            bg, self._back = "#0b0b0c", DESK_RGB
        w, h = self._renderer.width, self._renderer.height
        self.win.configure(bg=bg)
        x = (self.win.winfo_screenwidth() - w) // 2
        self.win.geometry(f"{w}x{h}+{x}+{MARGIN_TOP}")  # fixed size and place: nothing ever jumps
        self.canvas = tk.Canvas(self.win, bg=bg, width=w, height=h, highlightthickness=0, bd=0)
        self.canvas.pack()
        self._photo = ImageTk.PhotoImage("RGB", (w, h))
        self.canvas.create_image(0, 0, image=self._photo, anchor="nw")
        self.canvas.bind("<Button-1>", lambda _e: self._dismiss())
        self.win.bind("<Escape>", lambda _e: self._dismiss())
        self.win.withdraw()
        root.after(FRAME_MS, self._tick)

    @property
    def visible(self) -> bool:
        return self._motion.visible and self._motion._fade != "out"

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

    # -- Tk thread -----------------------------------------------------------------------------
    def _dismiss(self) -> None:
        self._clear_at = None
        self._motion.hide(quick=True)

    def _pointer_inside(self) -> bool:
        x, y = self.win.winfo_pointerxy()
        wx, wy = self.win.winfo_rootx(), self.win.winfo_rooty()
        return wx <= x <= wx + self.win.winfo_width() and wy <= y <= wy + self.win.winfo_height()

    def _handle(self, kind: str, text: str) -> None:
        m = self._motion
        if kind == "hide":
            self._dismiss()
            return
        if not self.enabled:
            return
        self._clear_at = None
        was_hidden = not m.visible
        if kind == "listening":
            self._level_in = 0.0
            m.listening()
        elif kind == "thinking":
            m.thinking()
        else:
            m.answer(text, self._renderer.layout(text))
        self._timeout_at = time.perf_counter() + UNACKNOWLEDGED_TIMEOUT_S
        if was_hidden:
            self._last_frame = None
            self._set_alpha(m.alpha)
            self.win.deiconify()
        self.win.lift()

    def _set_alpha(self, value: float) -> None:
        value = round(value, 3)
        if value == self._alpha_shown:
            return
        self._alpha_shown = value
        try:
            self.win.attributes("-alpha", value)
        except tk.TclError:
            pass

    def _tick(self) -> None:
        now = time.perf_counter()
        dt, self._last = now - self._last, now
        while True:
            try:
                self._handle(*self._inbox.get_nowait())
            except queue.Empty:
                break

        m = self._motion
        if m.visible:
            if m.typing_done and self._clear_at is None and m.mode == "answer":
                self._clear_at = now + reading_seconds(m.text)
                m.typing_done = False
            if self._clear_at is not None and now >= self._clear_at:
                if self._pointer_inside():
                    self._clear_at = now + 2.0  # still reading: wait a little longer
                else:
                    self._clear_at = None
                    m.hide()
            if self._timeout_at is not None and now >= self._timeout_at:
                self._timeout_at = None
                m.hide()

            frame = m.step(dt, self._level_in)
            if frame is None:  # finished fading out
                self.win.withdraw()
                self._last_frame = None
            else:
                self._set_alpha(m.alpha)
                if not (m.settled and self._last_frame is not None):  # nothing moved: keep the last frame
                    self._photo.paste(keyed(self._renderer.render(frame), self._back))
                    self._last_frame = frame
        self.win.after(FRAME_MS if m.visible else IDLE_MS, self._tick)
