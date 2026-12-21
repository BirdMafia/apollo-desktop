"""Wires everything together: tray icon, chat window, voice, and the brain."""

from __future__ import annotations

import logging
import os
import queue
import sys
import threading
from pathlib import Path

import anthropic

from .brain import Brain, Reply, friendly_error
from .commands import is_dismiss, parse_voice_toggle
from .config import Settings, data_dir, load_settings, save_settings
from .spend import SpendMeter
from .stores import Reminders
from .tools import Toolbox
from .vault import Vault

log = logging.getLogger("apollo")

VOSK_MODEL_DIRNAME = "vosk-model-small-en-us-0.15"


def setup_logging() -> Path:
    path = data_dir() / "apollo.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.FileHandler(path, encoding="utf-8"), logging.StreamHandler()],
    )
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    return path


KEYRING_SERVICE = "Apollo"
KEYRING_USER = "anthropic-api-key"


def saved_api_key() -> str | None:
    """The API key saved with `python -m apollo --set-key`, from Windows Credential Manager."""
    try:
        import keyring

        return keyring.get_password(KEYRING_SERVICE, KEYRING_USER)
    except Exception:
        return None


def make_client() -> anthropic.Anthropic:
    """Credentials, in order: ANTHROPIC_API_KEY variable, the key saved in
    Windows Credential Manager, then an `ant auth login` sign-in."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        key = saved_api_key()
        if key:
            return anthropic.Anthropic(api_key=key, max_retries=2, timeout=120.0)
    return anthropic.Anthropic(max_retries=2, timeout=120.0)


def build_core(
    settings: Settings, on_reminder=None, on_status=None, on_space=None
) -> tuple[Brain, Reminders, SpendMeter]:
    home = data_dir()
    meter = SpendMeter(home / "spending.json", settings.soft_limit, settings.hard_limit, settings.monthly_budget)
    vault = Vault(settings.resolved_vault_dir(), settings.spaces)
    reminders = Reminders(home / "reminders.json", on_due=on_reminder)
    toolbox = Toolbox(settings, vault, reminders, meter)
    client = make_client()
    brain = Brain(client, toolbox, meter, settings, on_status=on_status, on_space=on_space)
    return brain, reminders, meter


def describe(reply: Reply) -> str:
    route = f"{reply.tier.name.title()}"
    if reply.escalations:
        route += " (handed up from Haiku)" if reply.escalations[0].startswith("haiku") else " (handed up)"
    return f"{route} · ${reply.cost:.4f}"


def chime(kind: str = "wake") -> None:
    if os.name != "nt":
        return
    try:
        import winsound

        if kind == "wake":
            winsound.Beep(880, 90)
            winsound.Beep(1320, 90)
        else:
            winsound.Beep(660, 120)
    except Exception:
        pass


def enable_sharp_text() -> None:
    """Tell Windows Apollo draws at the screen's real resolution (no blurry upscaling at 125%/150%)."""
    if sys.platform != "win32":
        return
    import ctypes

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor
    except (AttributeError, OSError):
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            pass


class ApolloApp:
    def __init__(self):
        self.log_path = setup_logging()
        self.settings = load_settings()
        self._requests: "queue.Queue[tuple[str, bool]]" = queue.Queue()
        self.thinking = threading.Event()
        self.listening_paused = threading.Event()

        import tkinter as tk

        from .chat_window import ChatWindow
        from .overlay import Overlay
        from .voice.speak import Speaker

        self.speaker = Speaker(self.settings.voice, self.settings.speech_rate)
        enable_sharp_text()  # before the first window, or Windows blurs it on scaled screens
        self.root = tk.Tk()
        scale = max(1.0, self.root.winfo_fpixels("1i") / 96)
        self.window = ChatWindow(self.root, self.settings.assistant_name, on_send=lambda t: self.submit(t, spoken=False))
        self.overlay = Overlay(
            self.root, enabled=self.settings.show_popup, assistant_name=self.settings.assistant_name, scale=scale
        )
        self.brain, self.reminders, self.meter = build_core(
            self.settings,
            on_reminder=self._reminder_due,
            on_status=self.window.set_status,
            on_space=lambda space: self.window.set_status(f"Space: {space}"),
        )
        self.listener = None

    # -- requests ------------------------------------------------------------------
    def submit(self, text: str, spoken: bool) -> None:
        self.window.add_user(text)
        self._requests.put((text, spoken))

    def set_speak_replies(self, on: bool) -> None:
        self.settings.speak_replies = on
        save_settings(self.settings)

    def set_popup(self, on: bool) -> None:
        self.settings.show_popup = on
        self.overlay.enabled = on
        if not on:
            self.overlay.hide()
        save_settings(self.settings)

    def _deliver(self, answer: str, spoken: bool, meta: str = "") -> None:
        """Show the answer everywhere it should go, and say it if voice replies are on."""
        self.window.add_reply(answer, meta)
        if spoken:
            self.overlay.show(answer, self.brain.space)
            if self.settings.speak_replies:
                self.speaker.say(answer)

    def _worker(self) -> None:
        while True:
            text, spoken = self._requests.get()
            if spoken and is_dismiss(text):
                self.overlay.hide()  # acknowledged: close the popup, no API call
                continue
            toggle = parse_voice_toggle(text)
            if toggle is not None:
                self.set_speak_replies(toggle)
                answer = "Okay, I'll talk back again." if toggle else "Okay, text only. I'll just show my answers."
                self.window.add_reply(answer)
                self.overlay.show(answer, "voice on" if toggle else "text only")
                if toggle:
                    self.speaker.say(answer)
                continue
            self.thinking.set()
            self.window.set_status("Thinking...")
            if spoken:
                self.overlay.thinking(text)
            meta = ""
            try:
                reply = self.brain.ask(text, spoken=spoken)
                answer = reply.text or "Done."
                if reply.notice:
                    answer = f"{answer} {reply.notice}"
                meta = describe(reply)
                log.info("route=%s cost=%.5f escalations=%s", reply.tier.name, reply.cost, reply.escalations)
            except Exception as exc:
                log.exception("Request failed")
                answer = friendly_error(exc)
            finally:
                self.thinking.clear()
                self.window.set_status(f"Ready · {self.brain.space} space")
            self._deliver(answer, spoken, meta)

    def _reminder_due(self, reminder: dict) -> None:
        chime("reminder")
        self._deliver(f"Reminder: {reminder['message']}", spoken=True)

    # -- voice ----------------------------------------------------------------------
    def _start_voice(self) -> None:
        try:
            from .voice.listen import Listener
        except ImportError as exc:
            log.warning("Voice is off: %s", exc)
            self.window.add_reply("Voice is off because a speech package is missing. Re-run the setup script.")
            return

        def on_wake():
            chime("wake")
            self.window.set_status("Listening...")
            self.overlay.listening()

        self.listener = Listener(
            on_request=lambda text: self.submit(text, spoken=True),
            on_wake=on_wake,
            is_busy=lambda: self.speaker.speaking.is_set() or self.thinking.is_set() or self.listening_paused.is_set(),
            wake_word=self.settings.wake_word,
            vosk_model_dir=data_dir() / "models" / VOSK_MODEL_DIRNAME,
            whisper_model=self.settings.whisper_model,
            always_listening=self.settings.always_listening,
            on_level=self.overlay.set_level,
        )
        self.listener.start()
        try:
            import keyboard

            keyboard.add_hotkey(self.settings.hotkey, self._hotkey)
            # Esc closes the popup while it's showing (Esc still reaches your other apps too).
            keyboard.add_hotkey("esc", lambda: self.overlay.visible and self.overlay.hide())
        except Exception as exc:
            log.warning("Hotkey unavailable: %s", exc)

    def _hotkey(self) -> None:
        if self.listener:
            self.listening_paused.clear()
            self.listener.trigger()

    # -- tray --------------------------------------------------------------------------
    def _start_tray(self) -> None:
        try:
            import pystray
            from PIL import Image, ImageDraw
        except ImportError:
            log.warning("Tray icon unavailable; showing the chat window instead.")
            self.window.show()
            return

        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.ellipse((4, 4, 60, 60), fill=(242, 184, 75, 255))
        draw.polygon([(32, 14), (48, 50), (16, 50)], fill=(15, 23, 32, 255))

        def toggle_pause(icon, item):
            if self.listening_paused.is_set():
                self.listening_paused.clear()
            else:
                self.listening_paused.set()

        def quit_app(icon, item):
            icon.stop()
            self.root.after(0, self.root.destroy)

        menu = pystray.Menu(
            pystray.MenuItem("Talk now", lambda: self._hotkey()),
            pystray.MenuItem("Open chat", lambda: self.window.show(), default=True),
            pystray.MenuItem("Spending this month", lambda: self.window.add_reply(self.meter.summary()) or self.window.show()),
            pystray.MenuItem(
                "Speak replies",
                lambda: self.set_speak_replies(not self.settings.speak_replies),
                checked=lambda item: self.settings.speak_replies,
            ),
            pystray.MenuItem(
                "Show popup",
                lambda: self.set_popup(not self.settings.show_popup),
                checked=lambda item: self.settings.show_popup,
            ),
            pystray.MenuItem("Pause listening", toggle_pause, checked=lambda item: self.listening_paused.is_set()),
            pystray.MenuItem(
                "Space",
                pystray.Menu(
                    *[
                        pystray.MenuItem(
                            sp,
                            (lambda name: lambda: self.brain.switch_space(name))(sp),
                            checked=(lambda name: lambda item: self.brain.space == name)(sp),
                            radio=True,
                        )
                        for sp in self.brain.toolbox.vault.spaces
                    ]
                ),
            ),
            pystray.MenuItem(
                "Open memory vault",
                lambda: os.startfile(str(self.brain.toolbox.vault.root)) if os.name == "nt" else None,
            ),
            pystray.MenuItem("Open Apollo folder", lambda: os.startfile(str(data_dir())) if os.name == "nt" else None),
            pystray.MenuItem("Quit", quit_app),
        )
        self.tray = pystray.Icon("apollo", img, self.settings.assistant_name, menu)
        self.tray.run_detached()

    # -- run ------------------------------------------------------------------------------
    def run(self, show_window: bool = False) -> None:
        threading.Thread(target=self._worker, name="apollo-brain", daemon=True).start()
        self.reminders.start()
        self._start_tray()
        self._start_voice()
        if show_window:
            self.window.show()
        else:
            self.root.withdraw()
        hint = f'Say "{self.settings.wake_word.title()}" or press {self.settings.hotkey}. You\'re in the {self.brain.space} space.'
        self.window.add_reply(f"{self.settings.assistant_name} is running. {hint}")
        self.root.mainloop()
