"""A small typed-chat window, for when you'd rather not talk out loud."""

from __future__ import annotations

import queue
import tkinter as tk
from tkinter import scrolledtext
from typing import Callable

BG = "#0f1720"
PANEL = "#16212d"
TEXT = "#e6edf3"
MUTED = "#8b98a5"
ACCENT = "#f2b84b"  # Apollo gold


class ChatWindow:
    def __init__(self, root: tk.Tk, title: str, on_send: Callable[[str], None]):
        self.root = root
        self.on_send = on_send
        self._inbox: "queue.Queue[tuple[str, str]]" = queue.Queue()

        root.title(title)
        root.geometry("460x600")
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW", self.hide)

        self.log = scrolledtext.ScrolledText(
            root, wrap=tk.WORD, bg=PANEL, fg=TEXT, insertbackground=TEXT, relief=tk.FLAT,
            font=("Segoe UI", 11), padx=10, pady=10, state=tk.DISABLED,
        )
        self.log.tag_configure("you", foreground=MUTED, spacing1=8)
        self.log.tag_configure("apollo", foreground=TEXT, spacing1=4, spacing3=4)
        self.log.tag_configure("name", foreground=ACCENT, font=("Segoe UI", 11, "bold"))
        self.log.tag_configure("meta", foreground=MUTED, font=("Segoe UI", 9))
        self.log.pack(fill=tk.BOTH, expand=True, padx=10, pady=(10, 4))

        self.status = tk.Label(root, text="Ready", anchor="w", bg=BG, fg=MUTED, font=("Segoe UI", 9))
        self.status.pack(fill=tk.X, padx=12)

        row = tk.Frame(root, bg=BG)
        row.pack(fill=tk.X, padx=10, pady=10)
        self.entry = tk.Entry(row, bg=PANEL, fg=TEXT, insertbackground=TEXT, relief=tk.FLAT, font=("Segoe UI", 11))
        self.entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=6)
        self.entry.bind("<Return>", self._send)
        tk.Button(
            row, text="Send", command=self._send, bg=ACCENT, fg="#1b1300", relief=tk.FLAT,
            activebackground="#ffd27a", font=("Segoe UI", 10, "bold"), padx=14,
        ).pack(side=tk.LEFT, padx=(8, 0))

        self.root.after(100, self._pump)

    # Thread-safe: other threads call these; the Tk thread does the drawing.
    def add_user(self, text: str) -> None:
        self._inbox.put(("you", text))

    def add_reply(self, text: str, meta: str = "") -> None:
        self._inbox.put(("apollo", text))
        if meta:
            self._inbox.put(("meta", meta))

    def set_status(self, text: str) -> None:
        self._inbox.put(("status", text))

    def show(self) -> None:
        self._inbox.put(("show", ""))

    def hide(self) -> None:
        self.root.withdraw()

    # -- Tk thread only --------------------------------------------------------
    def _send(self, _event=None) -> None:
        text = self.entry.get().strip()
        if text:
            self.entry.delete(0, tk.END)
            self.on_send(text)

    def _append(self, kind: str, text: str) -> None:
        self.log.configure(state=tk.NORMAL)
        if kind == "you":
            self.log.insert(tk.END, "You  ", ("you", "name"))
            self.log.insert(tk.END, text + "\n", "you")
        elif kind == "apollo":
            self.log.insert(tk.END, "Apollo  ", ("apollo", "name"))
            self.log.insert(tk.END, text + "\n", "apollo")
        else:
            self.log.insert(tk.END, text + "\n", "meta")
        self.log.configure(state=tk.DISABLED)
        self.log.see(tk.END)

    def _pump(self) -> None:
        while True:
            try:
                kind, text = self._inbox.get_nowait()
            except queue.Empty:
                break
            if kind == "status":
                self.status.configure(text=text)
            elif kind == "show":
                self.root.deiconify()
                self.root.lift()
                self.entry.focus_set()
            else:
                self._append(kind, text)
        self.root.after(100, self._pump)
