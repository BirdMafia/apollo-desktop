"""Draws each frame of the popup with Pillow, at twice the size and then scaled
down, so every edge is smooth (Tk's own canvas can't anti-alias shapes).

No Tk here: frames can be rendered and tested anywhere.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from PIL import Image, ImageDraw, ImageFont

from .visuals import envelope_polygon

SUPERSAMPLE = 2

# Logical sizes (at 100% Windows scaling); everything is multiplied by the screen scale.
WIN_W = 640
CORE_R = 30  # badge disk
INNER_R = CORE_R + 5  # inner white outline
OUTER_R = 70  # furthest the waves reach
OUTLINE_GAP = 5  # space between the waves and the outline that follows them
CENTER_Y = OUTER_R + 14  # badge center, fixed in every state so it never jumps
BUBBLE_GAP = 10
BUBBLE_MAX_W = 560
BUBBLE_PAD_Y = 12
BUBBLE_MAX_LINES = 4
FONT_PX = 16  # Segoe UI 12 pt at 96 DPI

WHITE = (244, 244, 244)
BLACK = (11, 11, 12)
BUBBLE_EDGE = (44, 44, 49)

FONT_CANDIDATES = ["segoeui.ttf", "SegoeUI.ttf", "Inter-Regular.otf", "DejaVuSans.ttf", "Arial.ttf"]


def ease_out_cubic(x: float) -> float:
    x = min(max(x, 0.0), 1.0)
    return 1 - (1 - x) ** 3


def ease_in_cubic(x: float) -> float:
    x = min(max(x, 0.0), 1.0)
    return x ** 3


def ease_out_back(x: float, overshoot: float = 1.4) -> float:
    """Ease out with a slight overshoot, for a soft 'pop'."""
    x = min(max(x, 0.0), 1.0)
    return 1 + (overshoot + 1) * (x - 1) ** 3 + overshoot * (x - 1) ** 2


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def mix(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(round(lerp(a, b, t)) for a, b in zip(c1, c2))  # type: ignore[return-value]


def load_font(px: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for name in FONT_CANDIDATES:
        try:
            return ImageFont.truetype(name, px)
        except OSError:
            continue
    try:
        return ImageFont.load_default(px)
    except TypeError:  # very old Pillow
        return ImageFont.load_default()


@dataclass
class TextLayout:
    lines: list[str]
    line_widths: list[float]
    width: float
    height: float
    line_h: float


@dataclass
class Frame:
    """Everything that changes from one frame to the next."""

    badge_scale: float = 1.0
    energy: float = 0.0  # 0 = no waves, 1 = full
    phase: float = 0.0  # wave motion clock
    darkness: float = 0.0  # 0 = white waves (you talking), 1 = black waves (thinking)
    bubble: float = 0.0  # 0..1 how far the answer bubble has grown in
    typed: int = 0  # characters of the answer shown so far
    layout: TextLayout | None = field(default=None)


class Renderer:
    def __init__(self, scale: float = 1.0):
        self.k = scale
        self.font = load_font(round(FONT_PX * scale * SUPERSAMPLE))
        ascent, descent = self.font.getmetrics() if hasattr(self.font, "getmetrics") else (12, 4)
        self.line_h = (ascent + descent) * 1.12 / SUPERSAMPLE
        self.width = round(WIN_W * scale)
        self.height = round((CENTER_Y + CORE_R + BUBBLE_GAP + 2 * BUBBLE_PAD_Y + 8) * scale
                            + BUBBLE_MAX_LINES * self.line_h)

    # -- text ------------------------------------------------------------------------------
    def _w(self, text: str) -> float:
        return self.font.getlength(text) / SUPERSAMPLE

    def _wrap(self, words: list[str], max_w: float) -> list[str]:
        lines, cur = [], ""
        for word in words:
            trial = f"{cur} {word}".strip()
            if cur and self._w(trial) > max_w:
                lines.append(cur)
                cur = word
            else:
                cur = trial
        if cur:
            lines.append(cur)
        return lines

    def bubble_padding_x(self, height: float) -> float:
        return max(18 * self.k, height / 2 * 0.62)

    def layout(self, text: str) -> TextLayout:
        """Wrap the answer into even lines, so the round bubble has no empty space."""
        words = text.split()
        one_line_h = self.line_h + 2 * BUBBLE_PAD_Y * self.k
        max_w = BUBBLE_MAX_W * self.k - 2 * self.bubble_padding_x(one_line_h)
        lines = self._wrap(words, max_w)
        # Narrowest width that keeps the same number of lines (balanced lines).
        lo, hi = 40.0, max_w
        for _ in range(14):
            mid = (lo + hi) / 2
            if len(self._wrap(words, mid)) > len(lines):
                lo = mid
            else:
                hi = mid
        lines = self._wrap(words, hi) or [""]
        if len(lines) > BUBBLE_MAX_LINES:
            lines = lines[: BUBBLE_MAX_LINES - 1] + [" ".join(lines[BUBBLE_MAX_LINES - 1:])]
            while self._w(lines[-1] + "…") > max_w and " " in lines[-1]:
                lines[-1] = lines[-1].rsplit(" ", 1)[0]
            lines[-1] += "…"
        widths = [self._w(line) for line in lines]
        height = len(lines) * self.line_h + 2 * BUBBLE_PAD_Y * self.k
        return TextLayout(lines, widths, max(widths), height, self.line_h)

    # -- drawing -----------------------------------------------------------------------------
    def render(self, f: Frame) -> Image.Image:
        s = SUPERSAMPLE
        k = self.k
        img = Image.new("RGBA", (self.width * s, self.height * s), (0, 0, 0, 0))
        d = ImageDraw.Draw(img, "RGBA")  # blend, so faded pieces mix instead of punching holes
        cx, cy = self.width / 2, CENTER_Y * k

        def scaled(points: list[float]) -> list[tuple[float, float]]:
            return [(points[i] * s, points[i + 1] * s) for i in range(0, len(points), 2)]

        # Waves: one solid shape, white while you talk, black while Apollo thinks,
        # with a white outline following its edge.
        if f.energy > 0.003:
            body = envelope_polygon(cx, cy, INNER_R * k, OUTER_R * k, f.energy, f.phase, gap=0, steps=144)
            # The outline starts on the badge's inner ring and lifts off as the waves grow,
            # so it never pops in.
            gap = OUTLINE_GAP * k * min(1.0, f.energy / 0.25)
            ring = envelope_polygon(cx, cy, INNER_R * k, OUTER_R * k, f.energy, f.phase, gap=gap, steps=144)
            d.polygon(scaled(body), fill=mix(WHITE, BLACK, f.darkness) + (255,))
            pts = scaled(ring)
            d.line(pts + pts[:2], fill=WHITE + (255,), width=max(2, round(1.6 * k * s)), joint="curve")

        # The answer bubble grows out from under the badge, then the text types in.
        if f.bubble > 0 and f.layout:
            lay = f.layout
            e = ease_out_cubic(f.bubble)
            full_h = lay.height
            full_w = lay.width + 2 * self.bubble_padding_x(full_h) + 4 * k
            bw = lerp(2 * CORE_R * k, full_w, e)
            bh = lerp(full_h * 0.72, full_h, e)
            top = cy + (CORE_R + BUBBLE_GAP) * k
            x0 = cx - bw / 2
            alpha = round(255 * min(1.0, f.bubble * 1.8))
            d.rounded_rectangle(
                [x0 * s, top * s, (x0 + bw) * s, (top + bh) * s], radius=bh / 2 * s,
                fill=BLACK + (alpha,), outline=BUBBLE_EDGE + (alpha,), width=max(1, round(k * s)),
            )
            # Text is fully there once the bubble is open and fades out first when it folds away.
            text_alpha = round(255 * min(1.0, max(0.0, (f.bubble - 0.6) / 0.4)))
            if f.typed > 0 and text_alpha > 0:
                remaining = f.typed
                y = top + BUBBLE_PAD_Y * k
                for line, lw in zip(lay.lines, lay.line_widths):
                    if remaining <= 0:
                        break
                    shown = line[:remaining]
                    remaining -= len(line) + 1
                    # Each line starts where its finished version will, so typing never shifts the text.
                    d.text(((cx - lw / 2) * s, y * s), shown, font=self.font, fill=WHITE + (text_alpha,))
                    y += lay.line_h

        self._draw_badge(d, cx, cy, f.badge_scale)
        return img.reduce(s)

    def _draw_badge(self, d: ImageDraw.ImageDraw, cx: float, cy: float, scale: float) -> None:
        s, k = SUPERSAMPLE, self.k * scale
        w = max(2, round(1.8 * k * s))

        def circle(r: float, fill, outline, width):
            d.ellipse([(cx - r) * s, (cy - r) * s, (cx + r) * s, (cy + r) * s], fill=fill, outline=outline,
                      width=width)

        circle(INNER_R * k, BLACK + (255,), WHITE + (255,), w)
        circle(CORE_R * k, BLACK + (255,), WHITE + (255,), max(2, round(2 * k * s)))
        pr = CORE_R * k * 0.42
        rx, ry, tilt = pr * 1.9, pr * 0.55, math.radians(-18)

        def ring(t0: float, t1: float) -> list[tuple[float, float]]:
            pts = []
            for i in range(49):
                t = t0 + (t1 - t0) * i / 48
                x, y = rx * math.cos(t), ry * math.sin(t)
                pts.append(((cx + x * math.cos(tilt) - y * math.sin(tilt)) * s,
                            (cy + x * math.sin(tilt) + y * math.cos(tilt)) * s))
            return pts

        lw = max(2, round(2 * k * s))
        d.line(ring(math.pi, 2 * math.pi), fill=WHITE + (255,), width=lw, joint="curve")
        circle(pr, BLACK + (255,), WHITE + (255,), max(2, round(2.4 * k * s)))
        d.line(ring(0, math.pi), fill=WHITE + (255,), width=lw, joint="curve")


EDGE_GRAY = (128, 128, 128)
KEY_CUTOFF = 72  # alpha below this becomes fully see-through


def keyed(img: Image.Image, key: tuple[int, int, int]) -> Image.Image:
    """Flatten a frame for a window whose see-through areas are one exact color (Windows
    `-transparentcolor`). Faint edge pixels become see-through; the rest of each soft edge is
    blended toward neutral gray, which reads as smoothing on both light and dark wallpapers
    (blending toward the near-black key would leave a dark rim on light ones)."""
    alpha = img.getchannel("A")
    over_gray = Image.new("RGB", img.size, EDGE_GRAY)
    over_gray.paste(img, mask=alpha)
    mask = alpha.point(lambda a: 255 if a >= KEY_CUTOFF else 0)
    out = Image.new("RGB", img.size, key)
    out.paste(over_gray, mask=mask)
    return out
