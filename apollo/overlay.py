"""A small floating caption at the bottom of the screen, Skydive style.

Shows "Listening...", "Thinking...", what you said and Apollo's answer,
then fades away by itself. Click it to dismiss it early.
"""

from __future__ import annotations

import queue
import tkinter as tk

from .commands import display_seconds

BG = "#0f1720"
TEXT = "#e6edf3"
MUTED = "#8b98a5"
ACCENT = "#f2b84b"
WIDTH = 560
MARGIN_BOTTOM = 90


class Overlay:
    def __init__(self, root: tk.Tk, enabled: bool = True):
        self.enabled = enabled
        self._inbox: "queue.Queue[tuple[str, str, str]]" = queue.Queue()
        self._hide_job = None

        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)  # no title bar
        self.win.attributes("-topmost", True)
        try:
            self.win.attributes("-alpha", 0.94)
        except tk.TclError:
            pass
        self.win.configure(bg=BG)
        frame = tk.Frame(self.win, bg=BG, padx=16, pady=12, highlightbackground=ACCENT, highlightthickness=1)
        frame.pack(fill=tk.BOTH, expand=True)
        self.header = tk.Label(frame, text="", bg=BG, fg=ACCENT, font=("Segoe UI", 9, "bold"), anchor="w")
        self.header.pack(fill=tk.X)
        self.body = tk.Label(
            frame, text="", bg=BG, fg=TEXT, font=("Segoe UI", 12), wraplength=WIDTH - 40, justify="left", anchor="w"
        )
        self.body.pack(fill=tk.X, pady=(4, 0))
        for widget in (self.win, frame, self.header, self.body):
            widget.bind("<Button-1>", lambda _e: self._hide())
        self.win.withdraw()
        root.after(80, self._pump)

    # Thread-safe -------------------------------------------------------------------
    def status(self, text: str) -> None:
        """A short state line that stays up until the answer arrives."""
        self._inbox.put(("status", text, ""))

    def show(self, header: str, text: str) -> None:
        self._inbox.put(("show", header, text))

    def hide(self) -> None:
        self._inbox.put(("hide", "", ""))

    # Tk thread -----------------------------------------------------------------------
    def _place(self) -> None:
        self.win.update_idletasks()
        height = self.win.winfo_reqheight()
        x = (self.win.winfo_screenwidth() - WIDTH) // 2
        y = self.win.winfo_screenheight() - height - MARGIN_BOTTOM
        self.win.geometry(f"{WIDTH}x{height}+{x}+{y}")
        self.win.deiconify()
        self.win.lift()

    def _hide(self) -> None:
        self.win.withdraw()

    def _pump(self) -> None:
        while True:
            try:
                kind, header, text = self._inbox.get_nowait()
            except queue.Empty:
                break
            if not self.enabled and kind != "hide":
                continue
            if self._hide_job:
                self.win.after_cancel(self._hide_job)
                self._hide_job = None
            if kind == "hide":
                self._hide()
            elif kind == "status":
                self.header.configure(text="APOLLO")
                self.body.configure(text=header, fg=MUTED)
                self._place()
                self._hide_job = self.win.after(30_000, self._hide)
            else:
                self.header.configure(text=header.upper())
                self.body.configure(text=text, fg=TEXT)
                self._place()
                self._hide_job = self.win.after(int(display_seconds(text) * 1000), self._hide)
        self.win.after(80, self._pump)
