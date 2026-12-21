"""Quick commands Apollo handles itself, with no API call."""

from __future__ import annotations

import re

_VOICE_OFF = re.compile(
    r"^\s*(?:(?:turn|switch)\s+off\s+(?:your\s+)?(?:voice|talking|speech)|(?:voice|talking|speech)\s+off|"
    r"stop\s+talking(?:\s+back)?|don'?t\s+talk(?:\s+back)?|text\s+only(?:\s+mode)?|mute\s+(?:your|the)\s+voice|be\s+quiet)"
    r"\s*[.!]?\s*$",
    re.I,
)
_VOICE_ON = re.compile(
    r"^\s*(?:(?:turn|switch)\s+on\s+(?:your\s+)?(?:voice|talking|speech)|(?:voice|talking|speech)\s+on|"
    r"talk\s+(?:back\s+)?to\s+me(?:\s+again)?|start\s+talking(?:\s+again)?|speak\s+(?:to\s+me\s+)?again|unmute\s+(?:your|the)\s+voice)"
    r"\s*[.!]?\s*$",
    re.I,
)


def parse_voice_toggle(text: str) -> bool | None:
    """True = speak replies, False = text popup only, None = not a voice command."""
    if _VOICE_OFF.match(text):
        return False
    if _VOICE_ON.match(text):
        return True
    return None


def display_seconds(text: str) -> float:
    """How long the popup stays up: about 4 words a second, between 4 and 20 seconds."""
    return min(max(len(text.split()) / 4 + 2, 4), 20)
