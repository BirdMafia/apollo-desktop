"""Settings and file locations.

Everything Apollo keeps (settings, history, notes, reminders, spending)
lives in one folder on this PC: %APPDATA%\\Apollo on Windows, or
~/.apollo elsewhere. Nothing here is uploaded anywhere.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path


def data_dir() -> Path:
    override = os.environ.get("APOLLO_HOME")
    if override:
        base = Path(override)
    elif os.name == "nt" and os.environ.get("APPDATA"):
        base = Path(os.environ["APPDATA"]) / "Apollo"
    else:
        base = Path.home() / ".apollo"
    base.mkdir(parents=True, exist_ok=True)
    return base


@dataclass
class Settings:
    assistant_name: str = "Apollo"
    wake_word: str = "apollo"
    always_listening: bool = True
    hotkey: str = "ctrl+alt+space"  # push-to-talk / backup trigger
    # Monthly API credit and where Apollo starts holding back.
    monthly_budget: float = 100.0
    soft_limit: float = 90.0  # above this, no Opus or Fable
    hard_limit: float = 99.0  # above this, Haiku only
    # Highest tier the router may pick on its own: haiku | sonnet | opus | fable
    max_auto_tier: str = "fable"
    # Say replies out loud (turn off for text-only, like Skydive)
    speak_replies: bool = True
    # Floating caption at the bottom of the screen for voice requests
    show_popup: bool = True
    # Speech to text (runs locally): tiny.en | base.en | small.en
    whisper_model: str = "base.en"
    # Spoken voice: "default" uses the Windows voice; or a voice name substring
    voice: str = "default"
    speech_rate: int = 185
    # Where you keep scripts Apollo is allowed to run
    scripts_dir: str = ""
    # Folders Apollo searches when you ask it to find a file
    search_dirs: list[str] = field(default_factory=list)
    # Your city, so the weather and "near me" questions work
    home_location: str = ""
    # Long-term memory: a folder of Markdown notes (open it in Obsidian as a vault)
    vault_dir: str = ""
    spaces: list[str] = field(default_factory=lambda: ["Personal", "Business", "Private"])
    default_space: str = "Personal"
    # Forget the conversation after this many idle minutes
    conversation_timeout_min: int = 10

    def resolved_scripts_dir(self) -> Path:
        path = Path(self.scripts_dir) if self.scripts_dir else data_dir() / "scripts"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def resolved_vault_dir(self) -> Path:
        if self.vault_dir:
            return Path(self.vault_dir).expanduser()
        return Path.home() / "Documents" / "Apollo Vault"

    def resolved_search_dirs(self) -> list[Path]:
        if self.search_dirs:
            return [Path(p).expanduser() for p in self.search_dirs]
        home = Path.home()
        return [p for p in (home / "Desktop", home / "Documents", home / "Downloads") if p.exists()]


SETTINGS_FILE = "settings.json"


def load_settings(path: Path | None = None) -> Settings:
    path = path or data_dir() / SETTINGS_FILE
    settings = Settings()
    if path.exists():
        raw = json.loads(path.read_text(encoding="utf-8"))
        known = {f.name for f in fields(Settings)}
        for key, value in raw.items():
            if key in known:
                setattr(settings, key, value)
    else:
        save_settings(settings, path)
    return settings


def save_settings(settings: Settings, path: Path | None = None) -> None:
    path = path or data_dir() / SETTINGS_FILE
    path.write_text(json.dumps(asdict(settings), indent=2), encoding="utf-8")
