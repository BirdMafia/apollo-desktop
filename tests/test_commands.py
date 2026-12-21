from apollo.commands import display_seconds, parse_voice_toggle


def test_voice_off_phrases():
    for text in ["stop talking", "Voice off.", "text only", "turn off your voice", "don't talk back", "be quiet"]:
        assert parse_voice_toggle(text) is False, text


def test_voice_on_phrases():
    for text in ["talk to me", "Voice on", "start talking again", "turn on your voice", "talk back to me"]:
        assert parse_voice_toggle(text) is True, text


def test_normal_requests_are_not_toggles():
    for text in ["stop talking about the weather and open spotify", "what's the voice of the year", "turn off the lights"]:
        assert parse_voice_toggle(text) is None, text


def test_popup_stays_long_enough_to_read():
    assert display_seconds("ok") == 4
    assert 4 < display_seconds(" ".join(["word"] * 30)) < 20
    assert display_seconds(" ".join(["word"] * 500)) == 20
