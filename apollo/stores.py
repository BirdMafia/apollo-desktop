"""Notes and reminders, kept as small JSON files in Apollo's data folder."""

from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Callable


class JsonList:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()

    def load(self) -> list[dict]:
        if not self.path.exists():
            return []
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []

    def save(self, items: list[dict]) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(items, indent=2), encoding="utf-8")
        tmp.replace(self.path)


class Notes(JsonList):
    def add(self, text: str) -> dict:
        with self._lock:
            items = self.load()
            note = {"id": uuid.uuid4().hex[:6], "text": text, "created": datetime.now().isoformat(timespec="minutes")}
            items.append(note)
            self.save(items)
            return note

    def all(self) -> list[dict]:
        with self._lock:
            return self.load()

    def delete(self, note_id: str) -> bool:
        with self._lock:
            items = self.load()
            kept = [n for n in items if n["id"] != note_id]
            self.save(kept)
            return len(kept) != len(items)


class Reminders(JsonList):
    """Reminders survive restarts; a background thread fires them on time."""

    def __init__(self, path: Path, on_due: Callable[[dict], None] | None = None, poll_seconds: float = 5.0):
        super().__init__(path)
        self.on_due = on_due
        self.poll_seconds = poll_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def add(self, message: str, due: datetime) -> dict:
        with self._lock:
            items = self.load()
            item = {"id": uuid.uuid4().hex[:6], "message": message, "due": due.isoformat(timespec="seconds")}
            items.append(item)
            self.save(items)
            return item

    def pending(self) -> list[dict]:
        with self._lock:
            return sorted(self.load(), key=lambda r: r["due"])

    def cancel(self, reminder_id: str) -> bool:
        with self._lock:
            items = self.load()
            kept = [r for r in items if r["id"] != reminder_id]
            self.save(kept)
            return len(kept) != len(items)

    def pop_due(self, now: datetime | None = None) -> list[dict]:
        now = now or datetime.now()
        with self._lock:
            items = self.load()
            due = [r for r in items if datetime.fromisoformat(r["due"]) <= now]
            if due:
                self.save([r for r in items if r not in due])
            return due

    def start(self) -> None:
        if self._thread:
            return
        self._thread = threading.Thread(target=self._run, name="apollo-reminders", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.wait(self.poll_seconds):
            for reminder in self.pop_due():
                if self.on_due:
                    try:
                        self.on_due(reminder)
                    except Exception:  # never let one bad reminder kill the thread
                        pass
