"""Apollo's long-term memory: a folder of Markdown notes you can open in Obsidian.

Layout (inside the vault folder):

    Profile/About me.md     who you are; Apollo reads this in every space
    Business/               one folder per "space"
    Personal/
    Private/
    Imported/ChatGPT/...    conversations imported from a ChatGPT export
    .trash/                 notes Apollo was asked to forget

Spaces keep things apart. In a space, Apollo can only search, read and
write that space's notes plus your profile. Private never leaks into
the others, and Apollo only goes into Private when you ask it to.
"""

from __future__ import annotations

import json
import re
import shutil
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

PROFILE_DIR = "Profile"
PROFILE_NOTE = "About me.md"
IMPORT_DIR = "Imported"
TRASH_DIR = ".trash"
DEFAULT_SPACES = ["Personal", "Business", "Private"]
PRIVATE = "Private"

PROFILE_TEMPLATE = """---
type: profile
---
# About me

Write anything you want Apollo to always know about you here: what you do,
your projects, your goals, how you like answers. Apollo reads this note
in every space. You can paste in the summary from ChatGPT (see README).
"""

_WORD = re.compile(r"[a-z0-9']+")
_STOP = set(
    "a an and are as at be but by can do does for from have how i if in is it its me my of on or our so that the "
    "this to was we what when where which who why will with you your please apollo hey tell about".split()
)
_BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_title(title: str) -> str:
    title = _BAD_NAME.sub("-", title).strip(" .")
    return title[:80] or "Untitled"


def words(text: str) -> list[str]:
    return [w for w in _WORD.findall(text.lower()) if w not in _STOP and len(w) > 1]


@dataclass
class Hit:
    path: Path
    title: str
    score: float
    snippet: str


class Vault:
    def __init__(self, root: Path, spaces: list[str] | None = None):
        self.root = root
        self.spaces = spaces or list(DEFAULT_SPACES)
        self._lock = threading.Lock()
        root.mkdir(parents=True, exist_ok=True)
        for folder in [PROFILE_DIR, IMPORT_DIR, TRASH_DIR, *self.spaces]:
            (root / folder).mkdir(exist_ok=True)
        profile = self.profile_path()
        if not profile.exists():
            profile.write_text(PROFILE_TEMPLATE, encoding="utf-8")

    # -- spaces -------------------------------------------------------------------
    def match_space(self, name: str) -> str | None:
        name = name.strip().lower()
        for space in self.spaces:
            if space.lower() == name or space.lower().startswith(name) or name.startswith(space.lower()):
                return space
        return None

    def folders_for(self, space: str) -> list[Path]:
        """Folders a space may read: its own notes, your profile, and imported chats sorted into it."""
        folders = [self.root / space, self.root / PROFILE_DIR]
        imported = self.root / IMPORT_DIR / space
        if imported.exists():
            folders.append(imported)
        return folders

    # -- profile ------------------------------------------------------------------
    def profile_path(self) -> Path:
        return self.root / PROFILE_DIR / PROFILE_NOTE

    def profile_text(self, limit: int = 6000) -> str:
        text = self.profile_path().read_text(encoding="utf-8")
        if text.strip() == PROFILE_TEMPLATE.strip():
            return ""
        text = re.sub(r"^---.*?---\s*", "", text, flags=re.S)
        return text.strip()[:limit]

    # -- notes ----------------------------------------------------------------------
    def note_titles(self, space: str, limit: int = 60) -> list[str]:
        notes = sorted((self.root / space).rglob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
        return [p.stem for p in notes[:limit]]

    def _note_path(self, space: str, title: str) -> Path:
        return self.root / space / f"{safe_title(title)}.md"

    def remember(self, space: str, title: str, content: str, tags: list[str] | None = None) -> Path:
        """Add to a note (creating it if needed). Notes grow over time instead of being overwritten."""
        path = self._note_path(space, title)
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
        with self._lock:
            if path.exists():
                with path.open("a", encoding="utf-8") as f:
                    f.write(f"\n\n## {stamp}\n{content.strip()}\n")
            else:
                tag_line = ", ".join(t.strip().lstrip("#") for t in (tags or []) if t.strip())
                front = f"---\nspace: {space}\ncreated: {stamp}\ntags: [{tag_line}]\n---\n"
                path.write_text(f"{front}# {safe_title(title)}\n\n## {stamp}\n{content.strip()}\n", encoding="utf-8")
        return path

    def read(self, space: str, title: str) -> str | None:
        wanted = safe_title(title).lower()
        for folder in self.folders_for(space):
            for path in folder.rglob("*.md"):
                if path.stem.lower() == wanted:
                    return path.read_text(encoding="utf-8")
        return None

    def forget(self, space: str, title: str) -> bool:
        path = self._note_path(space, title)
        if not path.exists():
            return False
        dest = self.root / TRASH_DIR / f"{space} - {path.stem} {datetime.now():%Y%m%d%H%M%S}.md"
        shutil.move(str(path), str(dest))
        return True

    def search(self, space: str, query: str, limit: int = 5) -> list[Hit]:
        """Keyword search over the notes this space can see. Runs locally, costs nothing."""
        terms = set(words(query))
        if not terms:
            return []
        hits: list[Hit] = []
        for folder in self.folders_for(space):
            for path in folder.rglob("*.md"):
                try:
                    text = path.read_text(encoding="utf-8")
                except OSError:
                    continue
                body_words = words(text)
                if not body_words:
                    continue
                title_words = set(words(path.stem))
                counts: dict[str, int] = {}
                for w in body_words:
                    if w in terms:
                        counts[w] = counts.get(w, 0) + 1
                matched = set(counts) | (terms & title_words)
                if not matched:
                    continue
                score = len(matched) * 3 + sum(min(c, 5) for c in counts.values()) + 4 * len(terms & title_words)
                score /= 1 + len(body_words) / 2000  # don't let huge notes win by size alone
                hits.append(Hit(path, path.stem, score, self._snippet(text, terms)))
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:limit]

    @staticmethod
    def _snippet(text: str, terms: set[str], width: int = 300) -> str:
        text = re.sub(r"^---.*?---\s*", "", text, flags=re.S)
        lower = text.lower()
        positions = [lower.find(t) for t in terms if lower.find(t) >= 0]
        start = max(min(positions) - 80, 0) if positions else 0
        snippet = text[start : start + width].replace("\n", " ").strip()
        return ("…" if start else "") + snippet + ("…" if start + width < len(text) else "")


# -- ChatGPT import ----------------------------------------------------------------------


def _conversation_messages(conv: dict) -> list[tuple[str, str]]:
    """(role, text) pairs from one conversation in ChatGPT's export format, in order."""
    items = []
    for node in (conv.get("mapping") or {}).values():
        msg = (node or {}).get("message") or {}
        role = (msg.get("author") or {}).get("role")
        if role not in ("user", "assistant"):
            continue
        parts = (msg.get("content") or {}).get("parts") or []
        text = "\n".join(p for p in parts if isinstance(p, str)).strip()
        if text:
            items.append((msg.get("create_time") or 0, role, text))
    items.sort(key=lambda x: x[0])
    return [(role, text) for _t, role, text in items]


def load_chatgpt_export(path: Path) -> list[dict]:
    """Read conversations.json, or the export .zip that contains it."""
    if path.suffix.lower() == ".zip":
        import zipfile

        with zipfile.ZipFile(path) as z:
            name = next(n for n in z.namelist() if n.endswith("conversations.json"))
            return json.loads(z.read(name).decode("utf-8"))
    return json.loads(path.read_text(encoding="utf-8"))


def conversation_markdown(conv: dict) -> tuple[str, str]:
    title = safe_title(conv.get("title") or "Untitled chat")
    created = conv.get("create_time")
    date = datetime.fromtimestamp(created).strftime("%Y-%m-%d") if created else "unknown"
    lines = [f"---\nsource: chatgpt\ndate: {date}\n---\n# {title}\n"]
    for role, text in _conversation_messages(conv):
        lines.append(f"**{'Me' if role == 'user' else 'ChatGPT'}:** {text}\n")
    return title, "\n".join(lines)


def import_chatgpt(vault: Vault, export_path: Path, classify=None) -> dict[str, int]:
    """Save each ChatGPT conversation as a note under Imported/<space>/.

    ``classify(title, text) -> space`` sorts conversations into spaces; without
    it, everything goes to Personal. Returns how many went to each space.
    """
    counts: dict[str, int] = {}
    for conv in load_chatgpt_export(export_path):
        title, markdown = conversation_markdown(conv)
        if markdown.count("**Me:**") == 0:
            continue
        space = "Personal"
        if classify:
            space = vault.match_space(classify(title, markdown[:4000]) or "") or "Personal"
        folder = vault.root / IMPORT_DIR / space
        folder.mkdir(parents=True, exist_ok=True)
        date = re.search(r"date: (\S+)", markdown).group(1)
        path = folder / f"{date} {title}.md"
        n = 2
        while path.exists():
            path = folder / f"{date} {title} ({n}).md"
            n += 1
        path.write_text(markdown, encoding="utf-8")
        counts[space] = counts.get(space, 0) + 1
    return counts
