from __future__ import annotations

from conftest import FakeClient, response, text_block, tool_block

from apollo.brain import Brain, escalate_tool, plan_route
from apollo.models import FABLE, HAIKU, OPUS, SONNET


def make_brain(script, toolbox, meter, settings):
    client = FakeClient(script)
    return Brain(client, toolbox, meter, settings), client


def tool_names(call):
    return {t["name"] for t in call["tools"]}


# -- routing words ------------------------------------------------------------


def test_plain_request_starts_on_haiku():
    plan = plan_route("what time is it")
    assert plan.start is HAIKU and plan.allow_escalation and not plan.forced


def test_use_model_override():
    plan = plan_route("Use Opus, plan my week")
    assert plan.start is OPUS
    assert plan.text == "plan my week"
    assert not plan.allow_escalation


def test_think_hard_goes_to_opus_and_can_still_escalate():
    plan = plan_route("think hard about whether I should refinance")
    assert plan.start is OPUS and plan.allow_escalation


def test_quick_answer_stays_on_haiku():
    plan = plan_route("quick, how many ounces in a cup")
    assert plan.start is HAIKU and not plan.allow_escalation
    assert plan.text == "how many ounces in a cup"


def test_escalate_tool_lists_only_higher_tiers():
    tool = escalate_tool(SONNET, FABLE)
    assert tool["input_schema"]["properties"]["level"]["enum"] == ["opus", "fable"]
    assert escalate_tool(FABLE, FABLE) is None
    assert escalate_tool(HAIKU, SONNET)["input_schema"]["properties"]["level"]["enum"] == ["sonnet"]


# -- the loop -------------------------------------------------------------------


def test_simple_request_answered_by_haiku(toolbox, meter, settings):
    brain, client = make_brain([response(HAIKU.model, [text_block("It's sunny.")])], toolbox, meter, settings)
    reply = brain.ask("is it sunny")
    assert reply.text == "It's sunny."
    assert reply.tier is HAIKU
    assert len(client.calls) == 1
    call = client.calls[0]
    assert call["model"] == HAIKU.model
    assert "escalate" in tool_names(call)
    assert "web_search" in tool_names(call)
    assert "fallbacks" not in call  # Haiku has no server-side fallback
    assert call["messages"][-1]["content"].startswith("[spoken] ")
    assert reply.cost > 0


def test_escalation_reruns_request_on_bigger_model(toolbox, meter, settings):
    script = [
        response(HAIKU.model, [tool_block("escalate", {"level": "opus", "reason": "planning"})], "tool_use"),
        response(OPUS.model, [text_block("Here's your week.")]),
    ]
    brain, client = make_brain(script, toolbox, meter, settings)
    reply = brain.ask("plan my week around the gym")
    assert reply.tier is OPUS
    assert reply.escalations == ["haiku->opus"]
    assert reply.text == "Here's your week."
    second = client.calls[1]
    assert second["model"] == OPUS.model
    # The bigger model gets the original request, not Haiku's escalate call.
    assert second["messages"] == [{"role": "user", "content": "[spoken] plan my week around the gym"}]
    assert second["fallbacks"] == "default"
    assert tool_names(second) >= {"escalate"}  # Opus can still go to Fable
    # History keeps plain text only.
    assert brain.history[-1] == {"role": "assistant", "content": "Here's your week."}


def test_escalation_blocked_by_spending_cap(toolbox, meter, settings):
    from datetime import date

    meter._data[meter._month(date.today())] = {"total": 95.0, "by_model": {}, "requests": 0}
    script = [
        response(SONNET.model, [tool_block("escalate", {"level": "sonnet", "reason": "x"})], "tool_use"),
        response(SONNET.model, [text_block("Done my best.")]),
    ]
    # At $95 the ceiling is Sonnet, so Haiku may only escalate to Sonnet.
    brain, client = make_brain(script, toolbox, meter, settings)
    reply = brain.ask("use opus to plan my week")
    assert reply.tier is SONNET
    assert "credit" in reply.notice
    assert client.calls[0]["model"] == SONNET.model
    # Forced tier gets no escalate tool, so the bogus escalate call is answered with an error.
    second = client.calls[1]["messages"][-1]["content"][0]
    assert second["is_error"] is True


def test_tool_loop_runs_tools_and_returns_results(toolbox, meter, settings):
    script = [
        response(HAIKU.model, [tool_block("get_datetime", {}, "tu_9")], "tool_use"),
        response(HAIKU.model, [text_block("It's Monday.")]),
    ]
    brain, client = make_brain(script, toolbox, meter, settings)
    reply = brain.ask("what day is it", spoken=False)
    assert reply.text == "It's Monday."
    results = client.calls[1]["messages"][-1]["content"]
    assert results[0]["tool_use_id"] == "tu_9"
    assert "is_error" not in results[0]


def test_pause_turn_is_resumed(toolbox, meter, settings):
    script = [
        response(HAIKU.model, [text_block("searching")], "pause_turn"),
        response(HAIKU.model, [text_block("Found it.")]),
    ]
    brain, client = make_brain(script, toolbox, meter, settings)
    assert brain.ask("news today").text == "Found it."
    assert client.calls[1]["messages"][-1]["role"] == "assistant"


def test_refusal_gives_polite_answer(toolbox, meter, settings):
    brain, _ = make_brain([response(HAIKU.model, [], "refusal")], toolbox, meter, settings)
    assert "can't help" in brain.ask("something bad").text


def test_max_auto_tier_limits_routing(toolbox, meter, settings):
    settings.max_auto_tier = "sonnet"
    brain, client = make_brain([response(HAIKU.model, [text_block("ok")])], toolbox, meter, settings)
    brain.ask("hello")
    enum = next(t for t in client.calls[0]["tools"] if t["name"] == "escalate")["input_schema"]["properties"]["level"]["enum"]
    assert enum == ["sonnet"]


def test_tool_list_is_stable_for_caching(toolbox, meter, settings):
    script = [response(HAIKU.model, [text_block("a")]), response(HAIKU.model, [text_block("b")])]
    brain, client = make_brain(script, toolbox, meter, settings)
    brain.ask("one")
    brain.ask("two")
    assert client.calls[0]["tools"] == client.calls[1]["tools"]
    assert client.calls[0]["system"] == client.calls[1]["system"]
