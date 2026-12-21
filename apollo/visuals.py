"""Shape math for the popup (no Tk here, so it can be tested anywhere)."""

from __future__ import annotations

import math

# Each wave layer: (sine harmonics, cosine harmonics, speed, phase). Mixing
# sine and cosine terms at different speeds makes the outline look random.
LAYERS = [
    ((3, 7), (5, 2), 1.7, 0.0),
    ((4, 9), (2, 6), -1.3, 1.9),
    ((5, 2), (7, 3), 2.1, 3.7),
    ((2, 6), (3, 8), -2.4, 5.1),
]


def wave_radius(theta: float, t: float, layer: int) -> float:
    """How far a layer bulges out at angle theta and time t, from 0 to 1."""
    (s1, s2), (c1, c2), speed, phase = LAYERS[layer % len(LAYERS)]
    v = (
        0.38 * math.sin(s1 * theta + speed * t + phase)
        + 0.22 * math.sin(s2 * theta - 0.7 * speed * t + 2 * phase)
        + 0.26 * math.cos(c1 * theta - 1.3 * speed * t + phase)
        + 0.14 * math.cos(c2 * theta + 0.5 * speed * t)
    )
    return (v + 1) / 2  # -1..1 -> 0..1


def wave_polygon(cx: float, cy: float, inner: float, outer: float, energy: float, t: float, layer: int,
                 steps: int = 120) -> list[float]:
    """Points of one blobby ring that reaches from `inner` toward `outer` in every direction."""
    pts: list[float] = []
    reach = (outer - inner) * max(0.0, min(1.0, energy))
    # Outer layers reach further, inner layers sit closer, so they stack like the reference.
    scale = 1.0 - 0.18 * (layer % len(LAYERS))
    for i in range(steps):
        theta = 2 * math.pi * i / steps
        r = inner + reach * scale * (0.25 + 0.75 * wave_radius(theta, t, layer))
        r = min(r, outer - 2)
        pts += [cx + r * math.cos(theta), cy + r * math.sin(theta)]
    return pts


def envelope_polygon(cx: float, cy: float, inner: float, outer: float, energy: float, t: float, gap: float = 4.0,
                     steps: int = 96) -> list[float]:
    """An outline that hugs the outside of all the wave layers, so it moves with them."""
    layers = [wave_polygon(cx, cy, inner, outer, energy, t, k, steps) for k in range(len(LAYERS))]
    pts: list[float] = []
    for i in range(steps):
        theta = 2 * math.pi * i / steps
        r = max(math.hypot(lp[2 * i] - cx, lp[2 * i + 1] - cy) for lp in layers) + gap
        pts += [cx + r * math.cos(theta), cy + r * math.sin(theta)]
    return pts


def pill_points(x0: float, y0: float, x1: float, y1: float, radius: float, per_corner: int = 12) -> list[float]:
    """A rounded box outline; with radius = half the height it's a full pill."""
    r = max(0.0, min(radius, (x1 - x0) / 2, (y1 - y0) / 2))
    corners = [(x1 - r, y0 + r, -90), (x1 - r, y1 - r, 0), (x0 + r, y1 - r, 90), (x0 + r, y0 + r, 180)]
    pts: list[float] = []
    for ccx, ccy, start in corners:
        for i in range(per_corner + 1):
            a = math.radians(start + 90 * i / per_corner)
            pts += [ccx + r * math.cos(a), ccy + r * math.sin(a)]
    return pts


def bubble_radius(height: float) -> float:
    """Fully round ends, like Skydive's bubble."""
    return height / 2


def bubble_side_padding(height: float, base: float = 18.0) -> float:
    """Extra room at the round ends so text never touches the curve."""
    return max(base, bubble_radius(height) * 0.62)
