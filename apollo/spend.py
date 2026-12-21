"""The spending meter.

Adds up what every request costs from the token counts the API reports,
keeps a running total per calendar month, and tells the router which
models are still allowed.
"""

from __future__ import annotations

import json
import threading
from datetime import date
from pathlib import Path
from typing import Any

from .models import (
    CACHE_WRITE_MULTIPLIER,
    HAIKU,
    SONNET,
    TIERS,
    WEB_SEARCH_PRICE,
    Tier,
    tier_for_model,
)


def _get(obj: Any, name: str, default: Any = 0) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def cost_of_usage(model: str, usage: Any) -> float:
    """Dollar cost of one API response, from its usage block."""
    tier = tier_for_model(model)
    input_tokens = _get(usage, "input_tokens") or 0
    output_tokens = _get(usage, "output_tokens") or 0
    cache_read = _get(usage, "cache_read_input_tokens") or 0
    cache_write = _get(usage, "cache_creation_input_tokens") or 0
    server_tools = _get(usage, "server_tool_use", None)
    searches = _get(server_tools, "web_search_requests") or 0

    cost = (
        input_tokens * tier.input_price
        + cache_write * tier.input_price * CACHE_WRITE_MULTIPLIER
        + cache_read * tier.cache_read_price
        + output_tokens * tier.output_price
    ) / 1_000_000
    cost += searches * WEB_SEARCH_PRICE
    return cost


class SpendMeter:
    def __init__(self, path: Path, soft_limit: float, hard_limit: float, budget: float):
        self.path = path
        self.soft_limit = soft_limit
        self.hard_limit = hard_limit
        self.budget = budget
        self._lock = threading.Lock()
        self._data = self._load()

    # -- storage -----------------------------------------------------------
    @staticmethod
    def _month(today: date | None = None) -> str:
        return (today or date.today()).strftime("%Y-%m")

    def _load(self) -> dict:
        if self.path.exists():
            try:
                return json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
        return {}

    def _save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    # -- recording ---------------------------------------------------------
    def record(self, model: str, usage: Any, today: date | None = None) -> float:
        cost = cost_of_usage(model, usage)
        tier = tier_for_model(model)
        with self._lock:
            month = self._data.setdefault(self._month(today), {"total": 0.0, "by_model": {}, "requests": 0})
            month["total"] = round(month["total"] + cost, 6)
            month["by_model"][tier.name] = round(month["by_model"].get(tier.name, 0.0) + cost, 6)
            month["requests"] += 1
            self._save()
        return cost

    def month_total(self, today: date | None = None) -> float:
        with self._lock:
            return self._data.get(self._month(today), {}).get("total", 0.0)

    def month_breakdown(self, today: date | None = None) -> dict:
        with self._lock:
            return dict(self._data.get(self._month(today), {"total": 0.0, "by_model": {}, "requests": 0}))

    # -- limits ------------------------------------------------------------
    def ceiling(self, today: date | None = None) -> Tier:
        """The most expensive tier still allowed this month."""
        spent = self.month_total(today)
        if spent >= self.hard_limit:
            return HAIKU
        if spent >= self.soft_limit:
            return SONNET
        return TIERS[-1]

    def clamp(self, tier: Tier, today: date | None = None) -> Tier:
        ceiling = self.ceiling(today)
        return tier if tier.rank <= ceiling.rank else ceiling

    def summary(self, today: date | None = None) -> str:
        data = self.month_breakdown(today)
        total = data.get("total", 0.0)
        parts = ", ".join(f"{name} ${cost:.2f}" for name, cost in sorted(data.get("by_model", {}).items()))
        left = max(self.budget - total, 0.0)
        line = f"This month: ${total:.2f} of ${self.budget:.0f} used over {data.get('requests', 0)} requests, ${left:.2f} left."
        return f"{line} ({parts})" if parts else line
