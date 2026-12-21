"""Everything Apollo can do on your PC.

Each ability is a "tool": a name, a description Claude reads, an input
schema, and a Python function that does the work. Claude decides when to
call them; this file decides what they are allowed to do.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
import webbrowser
from dataclasses import dataclass
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Callable

from .config import Settings
from .spend import SpendMeter
from .stores import Reminders
from .vault import Vault

IS_WINDOWS = os.name == "nt"

# File types Apollo will never open or run from find/open requests.
BLOCKED_OPEN_SUFFIXES = {
    ".exe", ".msi", ".bat", ".cmd", ".ps1", ".vbs", ".vbe", ".js", ".jse", ".wsf",
    ".wsh", ".scr", ".com", ".pif", ".reg", ".hta", ".cpl", ".jar", ".lnk",
}
SCRIPT_SUFFIXES = {".ps1", ".bat", ".cmd", ".py"}

# Common names people say, mapped to what Windows understands.
APP_ALIASES = {
    "calculator": "calc.exe",
    "notepad": "notepad.exe",
    "paint": "mspaint.exe",
    "file explorer": "explorer.exe",
    "explorer": "explorer.exe",
    "files": "explorer.exe",
    "task manager": "taskmgr.exe",
    "command prompt": "cmd.exe",
    "terminal": "wt.exe",
    "powershell": "powershell.exe",
    "settings": "ms-settings:",
    "windows settings": "ms-settings:",
    "bluetooth settings": "ms-settings:bluetooth",
    "wifi settings": "ms-settings:network-wifi",
    "display settings": "ms-settings:display",
    "sound settings": "ms-settings:sound",
    "camera": "microsoft.windows.camera:",
    "mail": "outlookmail:",
    "store": "ms-windows-store:",
    "spotify": "spotify:",
}


class ToolError(Exception):
    """A tool failed in a way Claude should hear about and explain."""


@dataclass
class Tool:
    name: str
    description: str
    schema: dict
    func: Callable[..., Any]

    def definition(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.schema,
            "strict": True,
        }


def _schema(properties: dict | None = None, required: list[str] | None = None) -> dict:
    return {
        "type": "object",
        "properties": properties or {},
        "required": required or [],
        "additionalProperties": False,
    }


def _similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


def _start_menu_dirs() -> list[Path]:
    dirs = []
    program_data = os.environ.get("PROGRAMDATA")
    app_data = os.environ.get("APPDATA")
    if program_data:
        dirs.append(Path(program_data) / "Microsoft/Windows/Start Menu/Programs")
    if app_data:
        dirs.append(Path(app_data) / "Microsoft/Windows/Start Menu/Programs")
    return [d for d in dirs if d.exists()]


def find_start_menu_app(name: str, dirs: list[Path] | None = None) -> Path | None:
    """Best Start Menu shortcut for a spoken app name, or None."""
    best: tuple[float, Path | None] = (0.0, None)
    for base in dirs if dirs is not None else _start_menu_dirs():
        for shortcut in base.rglob("*.lnk"):
            stem = shortcut.stem.lower()
            if "uninstall" in stem:
                continue
            score = _similarity(name, stem)
            if name.lower() in stem:
                score = max(score, 0.8 + 0.2 * len(name) / max(len(stem), 1))
            if score > best[0]:
                best = (score, shortcut)
    return best[1] if best[0] >= 0.6 else None


def _launch(target: str) -> None:
    if IS_WINDOWS:
        os.startfile(target)  # type: ignore[attr-defined]  # noqa: S606 - opens like a double-click
    elif sys.platform == "darwin":
        subprocess.Popen(["open", target])
    else:
        subprocess.Popen(["xdg-open", target])


def _press_media_key(action: str) -> None:
    if not IS_WINDOWS:
        raise ToolError("Media keys only work on Windows.")
    import ctypes

    codes = {
        "play_pause": 0xB3,
        "next": 0xB0,
        "previous": 0xB1,
        "stop": 0xB2,
        "volume_up": 0xAF,
        "volume_down": 0xAE,
        "mute": 0xAD,
    }
    vk = codes[action]
    presses = 5 if action in ("volume_up", "volume_down") else 1  # each press is 2%
    for _ in range(presses):
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)  # key down
        ctypes.windll.user32.keybd_event(vk, 0, 2, 0)  # key up


class Toolbox:
    def __init__(self, settings: Settings, vault: Vault, reminders: Reminders, meter: SpendMeter):
        self.settings = settings
        self.vault = vault
        self.space = vault.match_space(settings.default_space) or vault.spaces[0]
        self.reminders = reminders
        self.meter = meter
        self.tools: dict[str, Tool] = {t.name: t for t in self._build()}

    # -- public --------------------------------------------------------------
    def definitions(self) -> list[dict]:
        # Sorted so the list is identical on every request (keeps the prompt cache warm).
        return [self.tools[name].definition() for name in sorted(self.tools)]

    def run(self, name: str, tool_input: dict) -> tuple[str, bool]:
        """Run a tool. Returns (result text, is_error)."""
        tool = self.tools.get(name)
        if tool is None:
            return f"Unknown tool: {name}", True
        try:
            result = tool.func(**tool_input)
        except ToolError as exc:
            return str(exc), True
        except TypeError as exc:
            return f"Bad input for {name}: {exc}", True
        except Exception as exc:  # report, don't crash the assistant
            return f"{name} failed: {type(exc).__name__}: {exc}", True
        if not isinstance(result, str):
            result = json.dumps(result, default=str)
        return result, False

    # -- tool implementations -------------------------------------------------
    def get_datetime(self) -> str:
        now = datetime.now().astimezone()
        return now.strftime("%A %B %d %Y, %I:%M %p %Z").replace(" 0", " ")

    def open_app(self, name: str) -> str:
        key = name.strip().lower()
        if key in APP_ALIASES:
            _launch(APP_ALIASES[key])
            return f"Opened {name}."
        shortcut = find_start_menu_app(key) if IS_WINDOWS else None
        if shortcut:
            _launch(str(shortcut))
            return f"Opened {shortcut.stem}."
        exe = shutil.which(key) or shutil.which(key.replace(" ", ""))
        if exe:
            subprocess.Popen([exe])
            return f"Opened {name}."
        raise ToolError(f"I couldn't find an app called {name!r} in the Start menu.")

    def open_website(self, url: str) -> str:
        url = url.strip()
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
        webbrowser.open(url)
        return f"Opened {url} in your browser."

    def find_files(self, query: str, max_results: int) -> str:
        query_l = query.lower()
        limit = max(1, min(max_results, 25))
        hits: list[str] = []
        scanned = 0
        for base in self.settings.resolved_search_dirs():
            for root, dirs, files in os.walk(base):
                dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__", "AppData")]
                for filename in files:
                    scanned += 1
                    if query_l in filename.lower():
                        hits.append(str(Path(root) / filename))
                        if len(hits) >= limit:
                            return json.dumps({"matches": hits})
                if scanned > 200_000:
                    break
        if not hits:
            searched = ", ".join(str(p) for p in self.settings.resolved_search_dirs()) or "no folders"
            return f"No files with {query!r} in the name. Searched: {searched}."
        return json.dumps({"matches": hits})

    def open_file(self, path: str) -> str:
        target = Path(path).expanduser()
        if not target.exists():
            raise ToolError(f"{path} doesn't exist.")
        if target.suffix.lower() in BLOCKED_OPEN_SUFFIXES:
            raise ToolError(
                f"For safety I don't open {target.suffix} files. Put scripts in your Apollo scripts folder to run them."
            )
        _launch(str(target))
        return f"Opened {target.name}."

    def remember(self, title: str, content: str, tags: list[str]) -> str:
        path = self.vault.remember(self.space, title, content, tags)
        return f"Saved to {self.space}/{path.stem}."

    def search_memory(self, query: str) -> str:
        hits = self.vault.search(self.space, query, limit=6)
        if not hits:
            return f"Nothing in {self.space} memory matches {query!r}."
        return json.dumps([{"note": h.title, "snippet": h.snippet} for h in hits])

    def read_memory(self, title: str) -> str:
        text = self.vault.read(self.space, title)
        if text is None:
            raise ToolError(f"No note called {title!r} in {self.space}. Try search_memory.")
        return text[-8000:]

    def list_memory(self) -> str:
        titles = self.vault.note_titles(self.space)
        return json.dumps({"space": self.space, "notes": titles}) if titles else f"No notes in {self.space} yet."

    def forget_memory(self, title: str) -> str:
        if self.vault.forget(self.space, title):
            return f"Moved {title} to the vault's trash folder."
        raise ToolError(f"No note called {title!r} in {self.space}.")

    def set_reminder(self, message: str, minutes_from_now: float | None, at_time: str | None) -> str:
        now = datetime.now()
        if at_time:
            try:
                due = datetime.fromisoformat(at_time)
            except ValueError:
                try:
                    clock = datetime.strptime(at_time.strip().upper(), "%H:%M").time()
                except ValueError:
                    raise ToolError("at_time must be HH:MM (24-hour) or YYYY-MM-DDTHH:MM.") from None
                due = datetime.combine(now.date(), clock)
                if due <= now:
                    due += timedelta(days=1)
        elif minutes_from_now is not None:
            if minutes_from_now <= 0:
                raise ToolError("minutes_from_now must be more than 0.")
            due = now + timedelta(minutes=minutes_from_now)
        else:
            raise ToolError("Give either minutes_from_now or at_time.")
        item = self.reminders.add(message, due)
        return f"Reminder {item['id']} set for {due.strftime('%A %I:%M %p').replace(' 0', ' ')}."

    def list_reminders(self) -> str:
        pending = self.reminders.pending()
        return json.dumps(pending) if pending else "No reminders set."

    def cancel_reminder(self, reminder_id: str) -> str:
        if self.reminders.cancel(reminder_id):
            return "Cancelled."
        raise ToolError(f"No reminder with id {reminder_id}.")

    def list_scripts(self) -> str:
        folder = self.settings.resolved_scripts_dir()
        scripts = sorted(p.name for p in folder.iterdir() if p.suffix.lower() in SCRIPT_SUFFIXES)
        if not scripts:
            return f"No scripts yet. Add .ps1, .bat or .py files to {folder}."
        return json.dumps({"folder": str(folder), "scripts": scripts})

    def run_script(self, name: str) -> str:
        folder = self.settings.resolved_scripts_dir().resolve()
        script = (folder / name).resolve()
        # Only files directly inside the approved folder may run.
        if script.parent != folder or not script.is_file() or script.suffix.lower() not in SCRIPT_SUFFIXES:
            raise ToolError(f"{name} isn't in your approved scripts folder ({folder}).")
        suffix = script.suffix.lower()
        if suffix == ".ps1":
            cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)]
        elif suffix in (".bat", ".cmd"):
            cmd = ["cmd", "/c", str(script)]
        else:
            cmd = [sys.executable, str(script)]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, cwd=folder)
        except subprocess.TimeoutExpired:
            raise ToolError(f"{name} took longer than 2 minutes and was stopped.") from None
        output = (proc.stdout + proc.stderr).strip()[-3000:]
        return json.dumps({"exit_code": proc.returncode, "output": output or "(no output)"})

    def system_status(self) -> str:
        import psutil

        info: dict[str, Any] = {
            "computer": platform.node(),
            "cpu_percent": psutil.cpu_percent(interval=0.5),
            "memory_percent": psutil.virtual_memory().percent,
        }
        system_drive = os.environ.get("SystemDrive", "/") + ("\\" if IS_WINDOWS else "")
        disk = psutil.disk_usage(system_drive)
        info["disk_free_gb"] = round(disk.free / 1e9, 1)
        info["disk_percent_used"] = disk.percent
        battery = psutil.sensors_battery()
        if battery:
            info["battery_percent"] = round(battery.percent)
            info["plugged_in"] = battery.power_plugged
        return json.dumps(info)

    def media_control(self, action: str) -> str:
        _press_media_key(action)
        return f"Done: {action.replace('_', ' ')}."

    def spending_report(self) -> str:
        return self.meter.summary()

    # -- registry --------------------------------------------------------------
    def _build(self) -> list[Tool]:
        return [
            Tool("get_datetime", "Get the current local date, time and time zone.", _schema(), self.get_datetime),
            Tool(
                "open_app",
                "Open a desktop app by its everyday name, like 'Spotify', 'Chrome', 'Calculator' or 'Discord'.",
                _schema({"name": {"type": "string", "description": "App name as the user said it"}}, ["name"]),
                self.open_app,
            ),
            Tool(
                "open_website",
                "Open a web page in the user's default browser.",
                _schema({"url": {"type": "string", "description": "Full URL or domain, e.g. youtube.com"}}, ["url"]),
                self.open_website,
            ),
            Tool(
                "find_files",
                "Find files on this PC whose name contains some text. Searches Desktop, Documents and Downloads "
                "unless the user configured other folders.",
                _schema(
                    {
                        "query": {"type": "string", "description": "Part of the file name"},
                        "max_results": {"type": "integer", "description": "1 to 25"},
                    },
                    ["query", "max_results"],
                ),
                self.find_files,
            ),
            Tool(
                "open_file",
                "Open a document, photo, video or folder with its default app. Will not open programs or scripts.",
                _schema({"path": {"type": "string", "description": "Full path from find_files"}}, ["path"]),
                self.open_file,
            ),
            Tool(
                "remember",
                "Save something worth remembering to long-term memory in the current space: facts about the user, "
                "preferences, people, project progress, decisions. Adds to the note if the title already exists, "
                "so reuse titles (one note per project, person or topic).",
                _schema(
                    {
                        "title": {"type": "string", "description": "Note title, e.g. 'ShoeBae' or 'Gym routine'"},
                        "content": {"type": "string", "description": "What to remember, written as a short note"},
                        "tags": {"type": "array", "items": {"type": "string"}},
                    },
                    ["title", "content", "tags"],
                ),
                self.remember,
            ),
            Tool(
                "search_memory",
                "Search long-term memory in the current space (plus the user's profile) by keywords.",
                _schema({"query": {"type": "string"}}, ["query"]),
                self.search_memory,
            ),
            Tool(
                "read_memory",
                "Read a whole memory note by its title.",
                _schema({"title": {"type": "string"}}, ["title"]),
                self.read_memory,
            ),
            Tool("list_memory", "List the memory notes in the current space, newest first.", _schema(), self.list_memory),
            Tool(
                "forget_memory",
                "Delete a memory note the user asks you to forget (it goes to the vault's trash folder).",
                _schema({"title": {"type": "string"}}, ["title"]),
                self.forget_memory,
            ),
            Tool(
                "set_reminder",
                "Set a spoken reminder. Give minutes_from_now OR at_time (24-hour HH:MM today/tomorrow, or "
                "YYYY-MM-DDTHH:MM for another day); set the other to null.",
                _schema(
                    {
                        "message": {"type": "string", "description": "What to remind the user about"},
                        "minutes_from_now": {"anyOf": [{"type": "number"}, {"type": "null"}]},
                        "at_time": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                    },
                    ["message", "minutes_from_now", "at_time"],
                ),
                self.set_reminder,
            ),
            Tool("list_reminders", "List reminders that haven't gone off yet.", _schema(), self.list_reminders),
            Tool(
                "cancel_reminder",
                "Cancel a reminder by id.",
                _schema({"reminder_id": {"type": "string"}}, ["reminder_id"]),
                self.cancel_reminder,
            ),
            Tool("list_scripts", "List the scripts the user has approved Apollo to run.", _schema(), self.list_scripts),
            Tool(
                "run_script",
                "Run one of the user's approved scripts by file name and report its output.",
                _schema({"name": {"type": "string", "description": "File name from list_scripts"}}, ["name"]),
                self.run_script,
            ),
            Tool("system_status", "Check CPU, memory, disk space and battery on this PC.", _schema(), self.system_status),
            Tool(
                "media_control",
                "Control music and volume: play or pause, skip, go back, volume up or down (about 10% a step), mute.",
                _schema(
                    {
                        "action": {
                            "type": "string",
                            "enum": ["play_pause", "next", "previous", "stop", "volume_up", "volume_down", "mute"],
                        }
                    },
                    ["action"],
                ),
                self.media_control,
            ),
            Tool(
                "spending_report",
                "How much of this month's API credit Apollo has used, by model.",
                _schema(),
                self.spending_report,
            ),
        ]
