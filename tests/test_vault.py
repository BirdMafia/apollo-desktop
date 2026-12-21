from __future__ import annotations

import json
import zipfile

from conftest import FakeClient, response, text_block, tool_block

from apollo.brain import Brain, parse_switch, system_prompt
from apollo.models import HAIKU
from apollo.vault import PROFILE_TEMPLATE, Vault, import_chatgpt

SPACES = ["Personal", "Business", "Private"]


def test_vault_layout_and_profile(vault):
    for folder in ["Profile", "Personal", "Business", "Private", "Imported", ".trash"]:
        assert (vault.root / folder).is_dir()
    assert vault.profile_text() == ""  # template only
    vault.profile_path().write_text(PROFILE_TEMPLATE + "\nI run a sneaker resale business.", encoding="utf-8")
    assert "sneaker resale" in vault.profile_text()


def test_notes_grow_instead_of_overwriting(vault):
    vault.remember("Business", "ShoeBae", "Listed 12 pairs", ["ebay"])
    path = vault.remember("Business", "ShoeBae", "Sold 3 pairs")
    text = path.read_text(encoding="utf-8")
    assert "Listed 12 pairs" in text and "Sold 3 pairs" in text
    assert text.startswith("---\nspace: Business")


def test_spaces_are_separate(vault):
    vault.remember("Private", "Doctor", "Allergy appointment on Friday")
    vault.remember("Business", "Clients", "Call Marcus about the invoice")
    assert vault.search("Business", "allergy appointment") == []
    assert vault.read("Business", "Doctor") is None
    assert vault.search("Private", "allergy")[0].title == "Doctor"
    # The profile is visible everywhere.
    vault.profile_path().write_text("# About me\nI love fishing.", encoding="utf-8")
    assert vault.search("Business", "fishing")[0].title == "About me"


def test_unsafe_titles_are_cleaned(vault):
    path = vault.remember("Personal", "../../etc/passwd: notes?", "x")
    assert path.parent == vault.root / "Personal"


def test_forget_moves_to_trash(vault):
    vault.remember("Personal", "Gym", "Leg day Mondays")
    assert vault.forget("Personal", "Gym")
    assert not (vault.root / "Personal" / "Gym.md").exists()
    assert any((vault.root / ".trash").iterdir())


def test_parse_switch():
    assert parse_switch("switch to business", SPACES) == "Business"
    assert parse_switch("Let's go to my personal stuff.", SPACES) == "Personal"
    assert parse_switch("private mode", SPACES) == "Private"
    assert parse_switch("go back to business mode", SPACES) == "Business"
    assert parse_switch("switch to dark mode in windows settings", SPACES) is None
    assert parse_switch("what's on my business calendar", SPACES) is None


def _chatgpt_export(tmp_path):
    convs = [
        {
            "title": "Pricing my sneakers",
            "create_time": 1734000000,
            "mapping": {
                "a": {"message": {"author": {"role": "user"}, "content": {"parts": ["How should I price Jordan 4s?"]}, "create_time": 1}},
                "b": {"message": {"author": {"role": "assistant"}, "content": {"parts": ["Check recent sold listings."]}, "create_time": 2}},
                "c": {"message": {"author": {"role": "system"}, "content": {"parts": ["hidden"]}, "create_time": 0}},
                "d": {"message": None},
            },
        },
        {"title": "Empty", "create_time": 1734000000, "mapping": {}},
    ]
    path = tmp_path / "export.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("conversations.json", json.dumps(convs))
    return path


def test_chatgpt_import(vault, tmp_path):
    counts = import_chatgpt(vault, _chatgpt_export(tmp_path), classify=lambda title, text: "Business")
    assert counts == {"Business": 1}
    note = next((vault.root / "Imported" / "Business").glob("*.md"))
    text = note.read_text(encoding="utf-8")
    assert "**Me:** How should I price Jordan 4s?" in text
    assert "hidden" not in text
    # Imported chats are searchable from their space only.
    assert vault.search("Business", "price jordan")
    assert not vault.search("Personal", "price jordan")


def test_system_prompt_mentions_space_and_profile(settings):
    prompt = system_prompt(settings, "Business", "I run ShoeBae.", SPACES)
    assert "Business space" in prompt and "I run ShoeBae." in prompt


# -- brain + memory -----------------------------------------------------------------


def test_switch_phrase_costs_nothing(toolbox, meter, settings):
    brain = Brain(FakeClient([]), toolbox, meter, settings)
    reply = brain.ask("switch to business")
    assert reply.cost == 0 and brain.space == "Business"


def test_recall_attached_but_not_kept_in_history(toolbox, meter, settings, vault):
    vault.remember("Personal", "Gym routine", "Leg day is Monday, push day Wednesday")
    client = FakeClient([response(HAIKU.model, [text_block("Monday.")])])
    brain = Brain(client, toolbox, meter, settings)
    brain.ask("when is leg day")
    sent = client.calls[0]["messages"][-1]["content"]
    assert sent.startswith("[memory]") and "Gym routine" in sent
    assert brain.history[0]["content"] == "[spoken] when is leg day"


def test_model_cannot_open_private_on_its_own(toolbox, meter, settings):
    script = [
        response(HAIKU.model, [tool_block("switch_space", {"space": "Private"})], "tool_use"),
        response(HAIKU.model, [text_block("ok")]),
    ]
    client = FakeClient(script)
    brain = Brain(client, toolbox, meter, settings)
    brain.ask("how am I doing")
    assert brain.space == "Personal"
    assert client.calls[1]["messages"][-1]["content"][0]["is_error"] is True


def test_model_can_move_to_business(toolbox, meter, settings):
    script = [
        response(HAIKU.model, [tool_block("switch_space", {"space": "Business"})], "tool_use"),
        response(HAIKU.model, [text_block("Your invoices...")]),
    ]
    brain = Brain(FakeClient(script), toolbox, meter, settings)
    brain.ask("what invoices are outstanding for my clients")
    assert brain.space == "Business"
