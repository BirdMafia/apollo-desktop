from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from apollo.stores import Reminders
from apollo.tools import find_start_menu_app
from apollo.voice.listen import SAMPLE_RATE, SpeechEndDetector, strip_wake_word


def test_every_tool_schema_is_strict(toolbox):
    for tool in toolbox.definitions():
        schema = tool["input_schema"]
        assert tool["strict"] is True
        assert schema["additionalProperties"] is False
        assert set(schema["required"]) == set(schema["properties"]), tool["name"]


def test_unknown_tool_is_error(toolbox):
    result, is_error = toolbox.run("launch_rockets", {})
    assert is_error


def test_memory_round_trip(toolbox):
    toolbox.run("remember", {"title": "ShoeBae", "content": "Sold Jordan 4s for $310", "tags": ["sneakers"]})
    result, _ = toolbox.run("search_memory", {"query": "jordan sales"})
    assert json.loads(result)[0]["note"] == "ShoeBae"
    assert "ShoeBae" in json.loads(toolbox.run("list_memory", {})[0])["notes"]
    _, is_error = toolbox.run("forget_memory", {"title": "ShoeBae"})
    assert not is_error
    assert "Nothing" in toolbox.run("search_memory", {"query": "jordan"})[0]


def test_reminder_minutes_and_clock(toolbox):
    result, is_error = toolbox.run("set_reminder", {"message": "stretch", "minutes_from_now": 20, "at_time": None})
    assert not is_error and "Reminder" in result
    _, is_error = toolbox.run("set_reminder", {"message": "call mom", "minutes_from_now": None, "at_time": "18:30"})
    assert not is_error
    pending = json.loads(toolbox.run("list_reminders", {})[0])
    assert {r["message"] for r in pending} == {"stretch", "call mom"}
    _, is_error = toolbox.run("set_reminder", {"message": "x", "minutes_from_now": None, "at_time": "nonsense"})
    assert is_error


def test_reminders_fire_once(tmp_path):
    fired = []
    rem = Reminders(tmp_path / "r.json", on_due=fired.append)
    rem.add("past", datetime.now() - timedelta(seconds=1))
    rem.add("future", datetime.now() + timedelta(hours=1))
    due = rem.pop_due()
    assert [r["message"] for r in due] == ["past"]
    assert rem.pop_due() == []
    assert [r["message"] for r in rem.pending()] == ["future"]


def test_find_files(toolbox, tmp_path):
    (tmp_path / "docs" / "Taxes 2026.pdf").write_text("x")
    (tmp_path / "docs" / "sub").mkdir()
    (tmp_path / "docs" / "sub" / "taxes-notes.txt").write_text("x")
    result, _ = toolbox.run("find_files", {"query": "taxes", "max_results": 10})
    assert len(json.loads(result)["matches"]) == 2
    result, _ = toolbox.run("find_files", {"query": "nothing-like-this", "max_results": 5})
    assert "No files" in result


def test_open_file_refuses_programs(toolbox, tmp_path):
    exe = tmp_path / "docs" / "evil.exe"
    exe.write_text("x")
    result, is_error = toolbox.run("open_file", {"path": str(exe)})
    assert is_error and "safety" in result


def test_run_script_only_from_approved_folder(toolbox, settings, tmp_path):
    outside = tmp_path / "outside.py"
    outside.write_text("print('nope')")
    _, is_error = toolbox.run("run_script", {"name": "../outside.py"})
    assert is_error
    folder = settings.resolved_scripts_dir()
    (folder / "hello.py").write_text("print('hi from script')")
    result, is_error = toolbox.run("run_script", {"name": "hello.py"})
    assert not is_error
    assert json.loads(result)["output"] == "hi from script"
    listing = json.loads(toolbox.run("list_scripts", {})[0])
    assert listing["scripts"] == ["hello.py"]


def test_system_status(toolbox):
    result, is_error = toolbox.run("system_status", {})
    assert not is_error
    assert "memory_percent" in json.loads(result)


def test_start_menu_matching(tmp_path):
    base = tmp_path / "Programs"
    (base / "Discord Inc").mkdir(parents=True)
    (base / "Discord Inc" / "Discord.lnk").write_text("")
    (base / "Google Chrome.lnk").write_text("")
    (base / "Uninstall Chrome.lnk").write_text("")
    assert find_start_menu_app("discord", [base]).name == "Discord.lnk"
    assert find_start_menu_app("chrome", [base]).name == "Google Chrome.lnk"
    assert find_start_menu_app("photoshop", [base]) is None


def test_strip_wake_word():
    assert strip_wake_word("Apollo, what's the weather?", "apollo") == "what's the weather?"
    assert strip_wake_word("Hey Apollo open Spotify", "apollo") == "open Spotify"
    assert strip_wake_word("set a timer", "apollo") == "set a timer"


def test_speech_end_detector():
    loud = (np.ones(4000) * 3000).astype(np.int16)
    quiet = np.zeros(4000, dtype=np.int16)
    det = SpeechEndDetector(noise_floor=100)
    assert not det.feed(loud)
    assert not det.feed(quiet)
    assert not det.feed(quiet)
    assert not det.feed(quiet)
    assert det.feed(quiet)  # 1 second of quiet after speech
    silent = SpeechEndDetector(noise_floor=100)
    stops = [silent.feed(quiet) for _ in range(int(5 * SAMPLE_RATE / 4000))]
    assert stops[-1] and not silent.heard_speech


def test_voice_level_scale():
    from apollo.voice.listen import voice_level

    quiet = np.full(4000, 50, dtype=np.int16)
    talk = np.full(4000, 2000, dtype=np.int16)
    shout = np.full(4000, 20000, dtype=np.int16)
    assert voice_level(quiet, 300) == 0.0
    assert 0.2 < voice_level(talk, 300) < 1.0
    assert voice_level(shout, 300) == 1.0
