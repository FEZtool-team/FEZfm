import math

import pytest

from fezfm.beachball import _plane_vectors, _polarity, beachball_svg


def close(a, b, tol=1e-9):
    return all(abs(x - y) < tol for x, y in zip(a, b))


def test_plane_vectors_thrust():
    # Strike 0, dip 45, rake 90: normal has -z, slip is downdip (east-down).
    n, s = _plane_vectors(0, 45, 90)
    assert close(n, (0, math.sqrt(2) / 2, -math.sqrt(2) / 2))
    assert close(s, (0, -math.sqrt(2) / 2, -math.sqrt(2) / 2))
    # Pressure axis = n - s (horizontal EW), tension = n + s (vertical).
    p = tuple((a - b) for a, b in zip(n, s))
    t = tuple((a + b) for a, b in zip(n, s))
    assert close((p[0] / math.hypot(*p), p[1] / math.hypot(*p), p[2] / math.hypot(*p)), (0, 1, 0))
    assert close((t[0] / math.hypot(*t), t[1] / math.hypot(*t), t[2] / math.hypot(*t)), (0, 0, -1))


def test_plane_vectors_strike_slip():
    n, s = _plane_vectors(0, 90, 0)
    assert close(n, (0, 1, 0))
    assert close(s, (1, 0, 0))


def test_polarity_thrust():
    n, s = _plane_vectors(0, 45, 90)
    # The centre of the ball (rays leaving near-vertically) is compressional,
    # matching the classic dark-centred 45-degree thrust ball.
    assert _polarity(n, s, 0.2, 0)
    assert _polarity(n, s, 0.2, math.pi)
    # Horizontal rays on the east-west sides are dilatational (white).
    assert not _polarity(n, s, math.pi / 2, math.pi / 2)  # east
    assert not _polarity(n, s, math.pi / 2, 3 * math.pi / 2)  # west


def test_polarity_strike_slip():
    n, s = _plane_vectors(0, 90, 0)
    # Tension axis is NE-SW horizontal: the NE and SW quadrants are
    # compressional, NW and SE dilatational.
    assert _polarity(n, s, math.pi / 4, math.pi / 4)  # NE
    assert _polarity(n, s, math.pi / 4, 5 * math.pi / 4)  # SW
    assert not _polarity(n, s, math.pi / 4, 3 * math.pi / 4)  # NW
    assert not _polarity(n, s, math.pi / 4, 7 * math.pi / 4)  # SE


def test_svg_structure():
    svg = beachball_svg(0, 45, 90, size=32)
    assert svg.startswith('<svg xmlns="http://www.w3.org/2000/svg"')
    assert 'viewBox="0 0 32 32"' in svg
    assert "<circle" in svg and svg.count("<path") > 4  # several filled rings
    assert "</svg>" in svg


def test_svg_contains_center_for_thrust():
    # A thrust ball's centre is inside the filled region: the innermost
    # ring's inner arc closes at the centre coordinates.
    svg = beachball_svg(0, 45, 90, size=40)
    assert "L20.00,20.00" in svg


def test_svg_strike_slip_has_two_runs():
    # Strike-slip: two compressional runs per ring, so twice as many paths
    # as the thrust (one run per ring); its centre is on a nodal plane and
    # never closes an arc there.
    ss = beachball_svg(0, 90, 0, size=40)
    thrust = beachball_svg(0, 45, 90, size=40)
    assert ss.count("<path") == 32  # two runs in every ring
    assert 16 <= thrust.count("<path") < 32  # one run inside 45 deg, two beyond
