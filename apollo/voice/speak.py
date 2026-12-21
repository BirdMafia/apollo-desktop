"""Apollo's spoken voice, using the voices built into Windows (offline, free)."""

from __future__ import annotations

import logging
import queue
import re
import threading

log = logging.getLogger(__name__)

_MARKDOWN = re.compile(r"[*_`#>\[\]]|\(https?://[^)]*\)")


def clean_for_speech(text: str) -> str:
    text = _MARKDOWN.sub("", text)
    text = re.sub(r"https?://\S+", "a link", text)
    return re.sub(r"\s+", " ", text).strip()


class Speaker:
    def __init__(self, voice: str = "default", rate: int = 185):
        self.voice = voice
        self.rate = rate
        self._queue: "queue.Queue[str | None]" = queue.Queue()
        self.speaking = threading.Event()
        self._thread = threading.Thread(target=self._run, name="apollo-voice", daemon=True)
        self._thread.start()

    def say(self, text: str) -> None:
        text = clean_for_speech(text)
        if text:
            self._queue.put(text)

    def _run(self) -> None:
        try:
            import pyttsx3

            engine = pyttsx3.init()
            engine.setProperty("rate", self.rate)
            if self.voice and self.voice != "default":
                for v in engine.getProperty("voices"):
                    if self.voice.lower() in (v.name or "").lower():
                        engine.setProperty("voice", v.id)
                        break
        except Exception as exc:  # no speech engine: print instead
            log.warning("Text to speech unavailable (%s); replies will only be shown.", exc)
            engine = None

        while True:
            text = self._queue.get()
            if text is None:
                continue
            self.speaking.set()
            try:
                if engine:
                    engine.say(text)
                    engine.runAndWait()
                else:
                    print(f"Apollo: {text}")
            except Exception:
                log.exception("Speaking failed")
            finally:
                if self._queue.empty():
                    self.speaking.clear()
