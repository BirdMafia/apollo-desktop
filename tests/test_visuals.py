import math

from apollo.visuals import bubble_radius, envelope_polygon, bubble_side_padding, pill_points, wave_polygon, wave_radius


def test_waves_stay_between_outlines_in_every_direction():
    for layer in range(4):
        for t in (0.0, 1.3, 7.7):
            pts = wave_polygon(0, 0, 35, 70, 1.0, t, layer)
            radii = [math.hypot(pts[i], pts[i + 1]) for i in range(0, len(pts), 2)]
            assert min(radii) >= 35 - 1e-9
            assert max(radii) <= 70
    # It bulges out all the way around, not only at the sides.
    pts = wave_polygon(0, 0, 35, 70, 1.0, 0.4, 0, steps=8)
    radii = [math.hypot(pts[i], pts[i + 1]) for i in range(0, len(pts), 2)]
    assert all(r > 35 for r in radii)


def test_no_energy_means_no_bulge():
    pts = wave_polygon(0, 0, 35, 70, 0.0, 2.0, 1)
    assert all(abs(math.hypot(pts[i], pts[i + 1]) - 35) < 1e-9 for i in range(0, len(pts), 2))


def test_wave_shape_changes_over_time():
    assert wave_radius(1.0, 0.0, 0) != wave_radius(1.0, 0.5, 0)
    assert all(0 <= wave_radius(a / 10, 3.3, 2) <= 1 for a in range(63))


def test_bubble_is_fully_round():
    assert bubble_radius(44) == 22
    pts = pill_points(0, 0, 200, 44, bubble_radius(44))
    xs, ys = pts[0::2], pts[1::2]
    assert min(xs) >= 0 and max(xs) <= 200 and min(ys) >= 0 and max(ys) <= 44
    assert bubble_side_padding(100) > bubble_side_padding(44)


def test_outline_hugs_the_waves():
    t, energy = 2.2, 0.8
    env = envelope_polygon(0, 0, 35, 70, energy, t, gap=4, steps=64)
    env_r = [math.hypot(env[i], env[i + 1]) for i in range(0, len(env), 2)]
    for layer in range(4):
        wave = wave_polygon(0, 0, 35, 70, energy, t, layer, steps=64)
        wave_r = [math.hypot(wave[i], wave[i + 1]) for i in range(0, len(wave), 2)]
        assert all(e >= w + 4 - 1e-9 for e, w in zip(env_r, wave_r))
    # It moves with them.
    later = envelope_polygon(0, 0, 35, 70, energy, t + 0.5, gap=4, steps=64)
    assert later != env
