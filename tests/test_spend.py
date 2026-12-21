from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from apollo.models import FABLE, HAIKU, OPUS, SONNET
from apollo.spend import SpendMeter, cost_of_usage


def usage(i=0, o=0, cr=0, cw=0, searches=0):
    return SimpleNamespace(
        input_tokens=i,
        output_tokens=o,
        cache_read_input_tokens=cr,
        cache_creation_input_tokens=cw,
        server_tool_use=SimpleNamespace(web_search_requests=searches),
    )


def test_cost_per_model():
    assert cost_of_usage(HAIKU.model, usage(1_000_000, 1_000_000)) == pytest.approx(0.60)
    assert cost_of_usage(SONNET.model, usage(1_000_000, 1_000_000)) == pytest.approx(12.0)
    assert cost_of_usage(OPUS.model, usage(1_000_000, 1_000_000)) == pytest.approx(24.0)
    assert cost_of_usage(FABLE.model, usage(1_000_000, 1_000_000)) == pytest.approx(48.0)


def test_cache_and_search_costs():
    cost = cost_of_usage(SONNET.model, usage(cr=1_000_000, cw=1_000_000, searches=2))
    assert cost == pytest.approx(0.10 + 2.5 + 0.02)


def test_unknown_model_billed_like_opus():
    assert cost_of_usage("claude-something-new", usage(1_000_000)) == pytest.approx(4.0)


def test_meter_totals_by_month_and_persists(tmp_path):
    path = tmp_path / "s.json"
    meter = SpendMeter(path, 90, 99, 100)
    dec, jan = date(2026, 12, 5), date(2027, 1, 2)
    meter.record(SONNET.model, usage(1_000_000), today=dec)
    meter.record(HAIKU.model, usage(1_000_000), today=dec)
    meter.record(SONNET.model, usage(1_000_000), today=jan)
    assert meter.month_total(dec) == pytest.approx(2.10)
    assert meter.month_total(jan) == pytest.approx(2.0)
    again = SpendMeter(path, 90, 99, 100)
    assert again.month_breakdown(dec)["requests"] == 2
    assert "sonnet $2.00" in again.summary(dec)


def test_ceiling_steps_down(tmp_path):
    meter = SpendMeter(tmp_path / "s.json", 90, 99, 100)
    today = date(2026, 12, 21)
    assert meter.ceiling(today) is FABLE
    meter._data[meter._month(today)] = {"total": 91.0, "by_model": {}, "requests": 0}
    assert meter.ceiling(today) is SONNET
    assert meter.clamp(OPUS, today) is SONNET
    assert meter.clamp(HAIKU, today) is HAIKU
    meter._data[meter._month(today)]["total"] = 99.5
    assert meter.ceiling(today) is HAIKU
