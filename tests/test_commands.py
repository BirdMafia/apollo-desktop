from apollo.commands import parse_voice_toggle


def test_voice_off_phrases():
    for text in ["stop talking", "Voice off.", "text only", "turn off your voice", "don't talk back", "be quiet"]:
        assert parse_voice_toggle(text) is False, text


def test_voice_on_phrases():
    for text in ["talk to me", "Voice on", "start talking again", "turn on your voice", "talk back to me"]:
        assert parse_voice_toggle(text) is True, text


def test_normal_requests_are_not_toggles():
    for text in ["stop talking about the weather and open spotify", "what's the voice of the year", "turn off the lights"]:
        assert parse_voice_toggle(text) is None, text


def test_dismiss_phrases():
    from apollo.commands import is_dismiss

    for text in ["got it", "Thanks!", "thank you", "okay", "close it", "never mind"]:
        assert is_dismiss(text), text
    for text in ["okay open spotify", "thanks for the reminder, set another for 5", "got it, now play music"]:
        assert not is_dismiss(text), text


def test_typing_is_fast_and_dynamic():
    from apollo.commands import FRAME_MS, reading_seconds, typing_seconds, typing_step

    assert typing_seconds("Opening Spotify.") < 0.3
    long = "x" * 2000
    assert typing_seconds(long) == 2.0
    frames = len(long) / typing_step(long)
    assert frames * FRAME_MS / 1000 <= 2.05
    assert typing_step("hi") >= 1
    assert reading_seconds("Done.") == 4.0
    assert 6 < reading_seconds(" ".join(["word"] * 20)) < 9
    assert reading_seconds(" ".join(["word"] * 400)) == 15.0
