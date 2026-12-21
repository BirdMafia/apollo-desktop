"""Apollo's brain: picks a model for each request and runs the tool loop.

How the model switching works
-----------------------------
1. Every request starts on the cheapest model (Haiku 5.5) unless you name
   one ("use Opus, ...", "think hard about ...").
2. Each model below the top gets an ``escalate`` tool. When the model sees
   that a request is beyond it, it calls ``escalate`` first thing, and the
   whole request is re-run on the bigger model it asked for.
3. The spending meter can veto an escalation. Then the current model is
   told to do its best, and you hear about it.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable

import anthropic

from .config import Settings
from .models import BY_NAME, HAIKU, OPUS, TIERS, Tier
from .spend import SpendMeter
from .tools import Toolbox
from .vault import PRIVATE

MAX_TOOL_ROUNDS = 12
MAX_HISTORY_MESSAGES = 20
FALLBACK_BETA = "server-side-fallback-2026-07-01"
WEB_SEARCH_TOOL = {"type": "web_search_20260318", "name": "web_search", "max_uses": 3}

ESCALATE_GUIDE = {
    "sonnet": "multi-step tasks, writing a message or summary longer than a few sentences, comparing options, "
    "anything that needs several tool calls chained together",
    "opus": "planning (a week, a trip, a project), coding or debugging, research across several sources, "
    "money or health questions where a mistake matters",
    "fable": "only the hardest problems: long technical analysis, difficult math or code, or when the user "
    "asks for the deepest possible answer",
}

# "use opus, ...", "ask fable: ...", "hey use sonnet for this ..."
_OVERRIDE_RE = re.compile(r"^\s*(?:please\s+)?(?:use|ask|switch to|with)\s+(haiku|sonnet|opus|fable)\b[\s,:.-]*", re.I)
_THINK_HARD_RE = re.compile(r"\b(think (?:really )?hard|think deeply|take your time)\b", re.I)
_SWITCH_RE = re.compile(
    r"^\s*(?:(?:let'?s\s+)?(?:switch|go|change|move|jump)\s+(?:over\s+|back\s+)?(?:to|into)\s+(?:my\s+|the\s+)?(\w+)"
    r"(?:\s+(?:mode|space|stuff|side))?|(\w+)\s+mode)\s*[.!]?\s*$",
    re.I,
)
RECALL_MIN_SCORE = 4.0
_QUICK_RE = re.compile(r"^\s*(?:quick(?:ly)?|quick answer)\b[\s,:.-]*", re.I)


@dataclass
class Reply:
    text: str
    tier: Tier
    cost: float = 0.0
    escalations: list[str] = field(default_factory=list)
    notice: str = ""  # something the user should know, e.g. a spending cap kicked in


@dataclass
class RoutePlan:
    text: str
    start: Tier
    allow_escalation: bool
    forced: bool


def plan_route(text: str) -> RoutePlan:
    """Read the user's words for a model override."""
    match = _OVERRIDE_RE.match(text)
    if match:
        rest = text[match.end():].strip() or text
        return RoutePlan(rest, BY_NAME[match.group(1).lower()], allow_escalation=False, forced=True)
    quick = _QUICK_RE.match(text)
    if quick:
        return RoutePlan(text[quick.end():].strip() or text, HAIKU, allow_escalation=False, forced=True)
    if _THINK_HARD_RE.search(text):
        return RoutePlan(text, OPUS, allow_escalation=True, forced=True)
    return RoutePlan(text, HAIKU, allow_escalation=True, forced=False)


class Escalate(Exception):
    def __init__(self, target: Tier, reason: str, cost: float):
        super().__init__(reason)
        self.target = target
        self.reason = reason
        self.cost = cost  # what the abandoned attempt cost


def system_prompt(settings: Settings, space: str = "Personal", profile: str = "", spaces: list[str] | None = None) -> str:
    location = f" The user lives in {settings.home_location}." if settings.home_location else ""
    about = f"\n\nWhat the user has told you about themselves:\n<profile>\n{profile}\n</profile>" if profile else ""
    space_list = ", ".join(spaces or [])
    return (
        f"You are {settings.assistant_name}, a personal voice assistant running on the user's Windows PC."
        f"{location}{about}\n\n"
        f"Memory: you keep long-term notes in a vault split into spaces ({space_list}). You are in the "
        f"{space} space and can only see its notes and the profile. Messages may begin with a [memory] block of "
        "notes that matched the request; use them, and use search_memory or read_memory when you need more. "
        "When the user shares something lasting (a fact about them, a preference, a person, progress or a "
        "decision on a project), save it with remember, quietly, without making a big deal of it. Never repeat "
        "Private notes outside the Private space. If a request clearly belongs in another space, call "
        "switch_space first; only go into Private when the user asks for it.\n\n"
        "Each user message starts with [spoken] or [typed]. For [spoken] requests your reply is read aloud: "
        "answer in one to three short sentences of plain speech, with no markdown, lists, links or emoji, and "
        "say numbers the way a person would. For [typed] requests you may use short markdown and more detail.\n\n"
        "Act, don't ask: when a tool can do what the user wants, use it, then say briefly what you did. Ask a "
        "question only when the request is truly ambiguous. Use get_datetime whenever the answer depends on the "
        "current date or time. Use web_search for news, weather, scores, prices and anything that may have "
        "changed recently.\n\n"
        "If you have an escalate tool and the request clearly needs a stronger model than you, call escalate "
        "as your very first action, before any other tool or text. Don't escalate simple requests such as "
        "opening apps, the time, reminders, notes, media controls, short facts or small talk.\n\n"
        "Never claim to have done something unless a tool result confirms it."
    )


def escalate_tool(current: Tier, ceiling: Tier) -> dict | None:
    options = [t.name for t in TIERS if current.rank < t.rank <= ceiling.rank]
    if not options:
        return None
    guide = "; ".join(f"{name}: {ESCALATE_GUIDE[name]}" for name in options)
    return {
        "name": "escalate",
        "description": "Hand this request to a stronger model. Use it as your first action only. Levels - " + guide,
        "input_schema": {
            "type": "object",
            "properties": {
                "level": {"type": "string", "enum": options},
                "reason": {"type": "string", "description": "A few words on why"},
            },
            "required": ["level", "reason"],
            "additionalProperties": False,
        },
        "strict": True,
    }


def switch_space_tool(spaces: list[str], current: str) -> dict | None:
    options = [sp for sp in spaces if sp != current]
    if not options:
        return None
    return {
        "name": "switch_space",
        "description": "Move to another memory space so the right notes are used. The conversation starts fresh there.",
        "input_schema": {
            "type": "object",
            "properties": {"space": {"type": "string", "enum": options}},
            "required": ["space"],
            "additionalProperties": False,
        },
        "strict": True,
    }


def parse_switch(text: str, spaces: list[str]) -> str | None:
    """'switch to business', 'private mode', 'go back to personal stuff' -> space name."""
    match = _SWITCH_RE.match(text)
    if not match:
        return None
    word = (match.group(1) or match.group(2) or "").lower()
    for space in spaces:
        if space.lower().startswith(word) or word.startswith(space.lower()):
            return space
    return None


def _text_of(content: list[Any]) -> str:
    return "".join(getattr(b, "text", "") for b in content if getattr(b, "type", None) == "text").strip()


class Brain:
    def __init__(
        self,
        client: anthropic.Anthropic,
        toolbox: Toolbox,
        meter: SpendMeter,
        settings: Settings,
        on_status: Callable[[str], None] | None = None,
        on_space: Callable[[str], None] | None = None,
    ):
        self.client = client
        self.toolbox = toolbox
        self.meter = meter
        self.settings = settings
        self.on_status = on_status or (lambda _msg: None)
        self.on_space = on_space or (lambda _space: None)
        self.history: list[dict] = []
        self._last_activity = 0.0
        self._user_text = ""

    # -- public ---------------------------------------------------------------
    @property
    def space(self) -> str:
        return self.toolbox.space

    def switch_space(self, space: str) -> None:
        if space != self.toolbox.space:
            self.toolbox.space = space
            self.history.clear()  # a fresh conversation in the new space
            self.on_space(space)

    def reset(self) -> None:
        self.history.clear()

    def ask(self, text: str, spoken: bool = True) -> Reply:
        if time.monotonic() - self._last_activity > self.settings.conversation_timeout_min * 60:
            self.history.clear()
        self._last_activity = time.monotonic()

        # "Switch to business" is handled right here, for free.
        target = parse_switch(text, self.toolbox.vault.spaces)
        if target:
            self.switch_space(target)
            return Reply(f"Okay, {target} space.", HAIKU, 0.0)

        plan = plan_route(text)
        self._user_text = plan.text
        auto_ceiling = BY_NAME.get(self.settings.max_auto_tier, TIERS[-1])
        ceiling = self.meter.ceiling()
        if not plan.forced and auto_ceiling.rank < ceiling.rank:
            ceiling = auto_ceiling
        tier = self.meter.clamp(plan.start)
        notice = ""
        if tier.rank < plan.start.rank:
            notice = f"I used {tier.name.title()} because this month's credit is nearly used up."

        user_content = f"[{'spoken' if spoken else 'typed'}] {plan.text}"
        recall = self._recall(plan.text)
        total_cost = 0.0
        escalations: list[str] = []
        while True:
            can_escalate = plan.allow_escalation and tier.rank < ceiling.rank
            try:
                text_out, cost = self._run_turn(tier, recall + user_content, ceiling if can_escalate else tier)
                total_cost += cost
                break
            except Escalate as esc:
                total_cost += esc.cost
                escalations.append(f"{tier.name}->{esc.target.name}")
                self.on_status(f"Handing this to {esc.target.name.title()}...")
                tier = esc.target

        self.history.append({"role": "user", "content": user_content})
        self.history.append({"role": "assistant", "content": text_out or "(no reply)"})
        del self.history[:-MAX_HISTORY_MESSAGES]
        return Reply(text_out, tier, total_cost, escalations, notice)

    # -- internals --------------------------------------------------------------
    def _recall(self, text: str) -> str:
        """Notes that match the request, found locally, attached so the model starts with context."""
        hits = [h for h in self.toolbox.vault.search(self.space, text, limit=3) if h.score >= RECALL_MIN_SCORE]
        if not hits:
            return ""
        lines = "\n".join(f"- {h.title}: {h.snippet}" for h in hits)
        return f"[memory]\n{lines}\n[/memory]\n"

    def _model_switch(self, target_name: str) -> tuple[str, bool]:
        target = self.toolbox.vault.match_space(target_name)
        if not target:
            return f"There's no {target_name} space.", True
        if target == PRIVATE and "private" not in self._user_text.lower():
            return "Only the user can open the Private space. Stay in this space.", True
        self.switch_space(target)
        return f"Now in the {target} space. Its notes are available to search.", False

    def _request(self, tier: Tier, messages: list[dict], tools: list[dict], container: str | None) -> Any:
        kwargs: dict[str, Any] = {
            "model": tier.model,
            "max_tokens": tier.max_tokens,
            "system": system_prompt(
                self.settings, self.space, self.toolbox.vault.profile_text(), self.toolbox.vault.spaces
            ),
            "messages": messages,
            "tools": tools,
            "output_config": {"effort": tier.effort},
            "cache_control": {"type": "ephemeral"},
        }
        if tier.server_fallback:
            # If a safety check declines a request, the API retries it on a fallback model.
            kwargs["betas"] = [FALLBACK_BETA]
            kwargs["fallbacks"] = "default"
        if container:
            kwargs["container"] = container
        with self.client.beta.messages.stream(**kwargs) as stream:
            return stream.get_final_message()

    def _run_turn(self, tier: Tier, user_content: str, ceiling: Tier) -> tuple[str, float]:
        tools = self.toolbox.definitions() + [WEB_SEARCH_TOOL]
        esc_tool = escalate_tool(tier, ceiling)
        if esc_tool:
            tools.append(esc_tool)
        sw_tool = switch_space_tool(self.toolbox.vault.spaces, self.space)
        if sw_tool:
            tools.append(sw_tool)

        messages: list[dict] = [*self.history, {"role": "user", "content": user_content}]
        cost = 0.0
        container: str | None = None
        for _ in range(MAX_TOOL_ROUNDS):
            response = self._request(tier, messages, tools, container)
            cost += self.meter.record(response.model, response.usage)
            if getattr(response, "container", None):
                container = response.container.id

            if response.stop_reason == "refusal":
                return "Sorry, I can't help with that one.", cost
            if response.stop_reason == "pause_turn":
                messages.append({"role": "assistant", "content": response.content})
                continue
            if response.stop_reason != "tool_use":
                text = _text_of(response.content)
                if response.stop_reason == "max_tokens":
                    text += " (I ran out of room and stopped there.)"
                return text, cost

            tool_uses = [b for b in response.content if b.type == "tool_use"]
            for block in tool_uses:
                if block.name == "escalate":
                    target = BY_NAME.get(block.input.get("level", ""))
                    if target and tier.rank < target.rank <= ceiling.rank:
                        raise Escalate(target, block.input.get("reason", ""), cost)

            messages.append({"role": "assistant", "content": response.content})
            results = []
            for block in tool_uses:
                if block.name == "escalate":
                    result, is_error = "Escalation isn't available right now. Answer as well as you can yourself.", True
                elif block.name == "switch_space":
                    result, is_error = self._model_switch(block.input.get("space", ""))
                else:
                    self.on_status(f"Running {block.name.replace('_', ' ')}...")
                    result, is_error = self.toolbox.run(block.name, dict(block.input))
                entry: dict[str, Any] = {"type": "tool_result", "tool_use_id": block.id, "content": result}
                if is_error:
                    entry["is_error"] = True
                results.append(entry)
            messages.append({"role": "user", "content": results})
        return "That took more steps than I'm allowed, so I stopped. Try breaking it into smaller requests.", cost


def friendly_error(exc: Exception) -> str:
    """Turn an API error into one sentence Apollo can say out loud."""
    if isinstance(exc, anthropic.AuthenticationError):
        return "I'm not signed in to the Claude API. Run the sign-in step from the setup guide, then try again."
    if isinstance(exc, anthropic.PermissionDeniedError):
        return "The API account doesn't have permission for that model."
    if isinstance(exc, anthropic.RateLimitError):
        return "I'm being rate limited right now. Give me a minute and try again."
    if isinstance(exc, anthropic.BadRequestError):
        message = str(getattr(exc, "message", exc)).lower()
        if "credit" in message or "billing" in message or "balance" in message:
            return "This month's API credit has run out. It resets at the start of your next billing cycle."
        return "The request was rejected. Details are in the Apollo log."
    if isinstance(exc, anthropic.APIConnectionError):
        return "I can't reach the internet right now."
    if isinstance(exc, anthropic.APIStatusError):
        return "Claude's servers had a problem. Try again in a moment."
    return "Something went wrong. Details are in the Apollo log."
