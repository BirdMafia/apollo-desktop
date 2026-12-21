"""Always-on listening: waits for "Apollo", records the request, turns it into text.

Everything here runs on your PC. Audio is never sent anywhere; only the
final text of your request goes to Claude.

- Wake word: Vosk, a small offline speech recognizer, told to listen only
  for the word "apollo". Uses very little CPU.
- Speech to text: faster-whisper, an offline copy of OpenAI's Whisper model.
"""

from __future__ import annotations

import logging
import queue
import re
import threading
import time
from pathlib import Path
from typing import Callable

import numpy as np

log = logging.getLogger(__name__)

SAMPLE_RATE = 16_000
BLOCK = 4_000  # 0.25 s of audio per block
MAX_REQUEST_SECONDS = 15
SILENCE_TO_STOP = 1.0  # seconds of quiet that end a request
WAIT_FOR_SPEECH = 5.0  # give up if nothing is said after the chime


def rms(block: np.ndarray) -> float:
    if block.size == 0:
        return 0.0
    samples = block.astype(np.float32)
    return float(np.sqrt(np.mean(samples * samples)))


def voice_level(block: np.ndarray, threshold: float) -> float:
    """Loudness from 0 (at the room's noise floor) to 1 (loud speech), on a log scale like a VU meter."""
    level = rms(block)
    if level <= threshold * 0.5:
        return 0.0
    return float(min(1.0, np.log10(level / (threshold * 0.5)) / np.log10(60)))


def strip_wake_word(text: str, wake_word: str) -> str:
    pattern = rf"^\s*(?:hey\s+|ok(?:ay)?\s+)?{re.escape(wake_word)}\b[\s,.!?:-]*"
    return re.sub(pattern, "", text, flags=re.I).strip()


class SpeechEndDetector:
    """Decides when you've finished talking, based on loudness."""

    def __init__(self, noise_floor: float):
        self.threshold = max(noise_floor * 2.5, 300.0)
        self.heard_speech = False
        self.quiet_for = 0.0
        self.elapsed = 0.0

    def feed(self, block: np.ndarray) -> bool:
        """Returns True when recording should stop."""
        seconds = block.size / SAMPLE_RATE
        self.elapsed += seconds
        if rms(block) >= self.threshold:
            self.heard_speech = True
            self.quiet_for = 0.0
        else:
            self.quiet_for += seconds
        if self.elapsed >= MAX_REQUEST_SECONDS:
            return True
        if not self.heard_speech:
            return self.elapsed >= WAIT_FOR_SPEECH
        return self.quiet_for >= SILENCE_TO_STOP


class Listener:
    def __init__(
        self,
        on_request: Callable[[str], None],
        on_wake: Callable[[], None],
        is_busy: Callable[[], bool],
        wake_word: str,
        vosk_model_dir: Path,
        whisper_model: str,
        always_listening: bool,
        on_level: Callable[[float], None] | None = None,
    ):
        self.on_request = on_request
        self.on_wake = on_wake
        self.is_busy = is_busy  # True while Apollo is talking, so it doesn't hear itself
        self.wake_word = wake_word.lower()
        self.vosk_model_dir = vosk_model_dir
        self.whisper_model_name = whisper_model
        self.always_listening = always_listening
        self.on_level = on_level or (lambda _level: None)  # mic loudness 0..1 while you talk (for the popup)
        self._audio: "queue.Queue[np.ndarray]" = queue.Queue()
        self._triggered = threading.Event()
        self._stop = threading.Event()
        self._noise_floor = 300.0
        self._whisper = None
        self._thread = threading.Thread(target=self._run, name="apollo-listen", daemon=True)

    # -- public ------------------------------------------------------------------
    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def trigger(self) -> None:
        """Start listening for a request right now (hotkey or tray menu)."""
        self._triggered.set()

    # -- internals ----------------------------------------------------------------
    def _load_models(self):
        from faster_whisper import WhisperModel

        recognizer = None
        if self.always_listening:
            if self.vosk_model_dir.exists():
                import json

                from vosk import KaldiRecognizer, Model, SetLogLevel

                SetLogLevel(-1)
                grammar = json.dumps([self.wake_word, "[unk]"])
                recognizer = KaldiRecognizer(Model(str(self.vosk_model_dir)), SAMPLE_RATE, grammar)
            else:
                log.warning("Wake word model missing at %s; only the hotkey will work.", self.vosk_model_dir)
        log.info("Loading speech-to-text model %s (first run downloads it)...", self.whisper_model_name)
        self._whisper = WhisperModel(self.whisper_model_name, device="cpu", compute_type="int8")
        return recognizer

    def _callback(self, indata, frames, time_info, status) -> None:  # sounddevice thread
        self._audio.put(np.frombuffer(bytes(indata), dtype=np.int16).copy())

    def _heard_wake_word(self, recognizer, block: np.ndarray) -> bool:
        import json

        data = block.tobytes()
        if recognizer.AcceptWaveform(data):
            text = json.loads(recognizer.Result()).get("text", "")
        else:
            text = json.loads(recognizer.PartialResult()).get("partial", "")
        if self.wake_word in text.split():
            recognizer.Reset()
            return True
        return False

    def _run(self) -> None:
        import sounddevice as sd

        try:
            recognizer = self._load_models()
        except Exception:
            log.exception("Could not load speech models")
            return

        with sd.RawInputStream(samplerate=SAMPLE_RATE, blocksize=BLOCK, dtype="int16", channels=1, callback=self._callback):
            log.info("Listening.")
            while not self._stop.is_set():
                try:
                    block = self._audio.get(timeout=0.5)
                except queue.Empty:
                    block = None

                if self.is_busy():
                    self._drain()
                    if recognizer:
                        recognizer.Reset()
                    continue

                woke = self._triggered.is_set()
                if block is not None and not woke:
                    # Track background noise so the end-of-speech check adapts to the room.
                    self._noise_floor = 0.95 * self._noise_floor + 0.05 * rms(block)
                    if recognizer is not None:
                        woke = self._heard_wake_word(recognizer, block)
                if not woke:
                    continue

                self._triggered.clear()
                self.on_wake()
                audio = self._record(first=block)
                text = self._transcribe(audio)
                if text:
                    self.on_request(text)

    def _drain(self) -> None:
        while not self._audio.empty():
            try:
                self._audio.get_nowait()
            except queue.Empty:
                break

    def _record(self, first: np.ndarray | None) -> np.ndarray:
        detector = SpeechEndDetector(self._noise_floor)
        chunks = [first] if first is not None else []
        deadline = time.monotonic() + MAX_REQUEST_SECONDS + 2
        while time.monotonic() < deadline:
            try:
                block = self._audio.get(timeout=1.0)
            except queue.Empty:
                break
            chunks.append(block)
            self.on_level(voice_level(block, detector.threshold))
            if detector.feed(block):
                break
        self.on_level(0.0)
        if not detector.heard_speech:
            return np.zeros(0, dtype=np.int16)
        return np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.int16)

    def _transcribe(self, audio: np.ndarray) -> str:
        if audio.size < SAMPLE_RATE // 2 or self._whisper is None:
            return ""
        samples = audio.astype(np.float32) / 32768.0
        segments, _info = self._whisper.transcribe(samples, language="en", vad_filter=True, beam_size=1)
        text = " ".join(s.text for s in segments).strip()
        return strip_wake_word(text, self.wake_word)
