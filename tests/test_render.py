from apollo.motion import Motion
from apollo.render import Frame, Renderer, ease_in_cubic, ease_out_back, ease_out_cubic, keyed

TEXT = "It's 3:42 PM. Your next meeting is at 4 with the design team, and you're free after 5."


def test_easing_ends_where_it_should():
    for ease in (ease_out_cubic, ease_in_cubic, ease_out_back):
        assert abs(ease(0.0)) < 1e-9
        assert abs(ease(1.0) - 1.0) < 1e-9
    assert ease_out_back(0.7) > 1.0  # the soft pop overshoots a little


def test_frame_size_follows_screen_scale():
    small, big = Renderer(1.0), Renderer(1.5)
    assert small.render(Frame()).size == (small.width, small.height)
    assert big.width == round(small.width * 1.5)


def test_layout_lines_are_balanced_and_capped():
    r = Renderer(1.0)
    lay = r.layout(TEXT)
    assert " ".join(lay.lines) == TEXT
    assert max(lay.line_widths) - min(lay.line_widths) < 0.5 * max(lay.line_widths)
    long = r.layout("word " * 400)
    assert len(long.lines) == 4 and long.lines[-1].endswith("…")


def test_keyed_frame_has_only_key_or_drawn_pixels():
    r = Renderer(1.0)
    img = keyed(r.render(Frame(energy=0.6, phase=1.0)), (1, 2, 3))
    assert img.mode == "RGB"
    assert img.getpixel((2, 2)) == (1, 2, 3)  # corner: see-through
    assert img.getpixel((r.width // 2, 84)) != (1, 2, 3)  # badge


def run(m: Motion, seconds: float, level: float = 0.0):
    frame = None
    for _ in range(int(seconds * 60)):
        frame = m.step(1 / 60, level)
    return frame


def test_no_waves_until_you_talk_then_they_follow_your_voice():
    m = Motion()
    m.listening()
    assert run(m, 0.5).energy == 0.0
    loud = run(m, 0.3, level=0.8).energy
    assert loud > 0.8
    assert run(m, 1.5, level=0.0).energy == 0.0  # settles back between words


def test_fade_in_is_gradual_and_badge_pops_in():
    m = Motion()
    m.listening()
    f = m.step(1 / 60)
    assert 0.0 < m.alpha < 0.5 and f.badge_scale < 1.0
    run(m, 0.4)
    assert m.alpha == 1.0 and run(m, 0.1).badge_scale == 1.0


def test_thinking_blends_to_black_without_jumps():
    m = Motion()
    m.listening()
    run(m, 0.5, level=0.7)
    phase_before = m.phase
    m.thinking()
    f = m.step(1 / 60)
    assert 0.0 < f.darkness < 0.3  # blends, no flash
    assert 0 < f.phase - phase_before < 0.1  # waves keep flowing
    assert run(m, 1.0).darkness > 0.99


def test_answer_grows_then_types_then_reports_done():
    m = Motion()
    r = Renderer(1.0)
    m.thinking()
    run(m, 0.5)
    m.answer(TEXT, r.layout(TEXT))
    f = run(m, 0.2)
    assert 0 < f.bubble < 1 and f.typed == 0  # bubble grows first
    run(m, 0.2)
    assert m.bubble == 1.0
    run(m, 2.5)
    assert m.typed == len(TEXT) and m.typing_done and m.energy == 0.0 and m.settled


def test_new_listen_folds_the_answer_away():
    m = Motion()
    r = Renderer(1.0)
    m.answer("Done.", r.layout("Done."))
    run(m, 1.0)
    m.listening()
    run(m, 0.2)
    assert m.bubble == 0.0 and m.layout is None


def test_quick_dismiss_is_faster_than_auto_clear():
    def fade_time(quick):
        m = Motion()
        m.listening()
        run(m, 0.5)
        m.hide(quick=quick)
        n = 0
        while m.step(1 / 60) is not None:
            n += 1
        return n

    assert fade_time(True) < fade_time(False) <= 15
