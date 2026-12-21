from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from apollo.config import Settings  # noqa: E402
from apollo.spend import SpendMeter  # noqa: E402
from apollo.stores import Reminders  # noqa: E402
from apollo.tools import Toolbox  # noqa: E402
from apollo.vault import Vault  # noqa: E402


@pytest.fixture(autouse=True)
def apollo_home(tmp_path, monkeypatch):
    monkeypatch.setenv("APOLLO_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


@pytest.fixture
def settings(tmp_path):
    s = Settings()
    s.scripts_dir = str(tmp_path / "scripts")
    s.search_dirs = [str(tmp_path / "docs")]
    (tmp_path / "docs").mkdir()
    return s


@pytest.fixture
def meter(tmp_path):
    return SpendMeter(tmp_path / "spending.json", soft_limit=90, hard_limit=99, budget=100)


@pytest.fixture
def vault(tmp_path):
    return Vault(tmp_path / "vault")


@pytest.fixture
def toolbox(tmp_path, settings, meter, vault):
    return Toolbox(settings, vault, Reminders(tmp_path / "rem.json"), meter)


# -- a fake Anthropic client ------------------------------------------------------


def text_block(text):
    return SimpleNamespace(type="text", text=text)


def tool_block(name, tool_input, block_id="tu_1"):
    return SimpleNamespace(type="tool_use", name=name, input=tool_input, id=block_id)


def response(model, content, stop_reason="end_turn", input_tokens=1000, output_tokens=100):
    usage = SimpleNamespace(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_input_tokens=0,
        cache_creation_input_tokens=0,
        server_tool_use=None,
    )
    return SimpleNamespace(model=model, content=content, stop_reason=stop_reason, usage=usage, container=None)


class FakeStream:
    def __init__(self, result):
        self.result = result

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self.result


class FakeClient:
    """Plays back scripted responses and records every request."""

    def __init__(self, script):
        self.script = list(script)
        self.calls: list[dict] = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))

    def _stream(self, **kwargs):
        # Copy messages so later mutation by the caller doesn't change what we recorded.
        kwargs = {**kwargs, "messages": list(kwargs["messages"])}
        self.calls.append(kwargs)
        if not self.script:
            raise AssertionError("FakeClient ran out of scripted responses")
        return FakeStream(self.script.pop(0))
