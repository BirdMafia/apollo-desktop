"""Quick commands Apollo handles itself, with no API call."""

from __future__ import annotations

import math
import re

FRAME_MS = 30  # popup animation frame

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


_DISMISS = re.compile(
    r"^\s*(?:got\s+it|thanks?(?:\s+you)?|thank\s+you|ok(?:ay)?|cool|perfect|dismiss|close(?:\s+(?:it|that))?|"
    r"hide(?:\s+(?:it|that))?|never\s*mind|that'?s\s+all)\s*[.!]?\s*$",
    re.I,
)


def is_dismiss(text: str) -> bool:
    """'got it', 'thanks', 'okay': close the popup without asking Claude anything."""
    return bool(_DISMISS.match(text))


def typing_seconds(text: str) -> float:
    """How long the answer takes to type out: near-instant for short answers, never more than 2 seconds."""
    return min(2.0, 0.15 + len(text) / 140)


def typing_step(text: str) -> int:
    """Characters the popup reveals per frame."""
    frames = max(1.0, typing_seconds(text) * 1000 / FRAME_MS)
    return max(1, math.ceil(len(text) / frames))


def reading_seconds(text: str) -> float:
    """How long a typed answer stays up before clearing itself: about 4 words a second plus a moment."""
    return min(max(len(text.split()) / 4 + 2.5, 4.0), 15.0)
