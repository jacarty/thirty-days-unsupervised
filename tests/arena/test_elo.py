import random

import pytest

from arena.elo import apply_day, expected
from arena.scoring import PairingResult


def _r(a, b, score_a):
    return PairingResult(a=a, b=b, total_a=0.0, total_b=0.0, score_a=score_a)


def test_expected_equal_ratings_half():
    assert expected(1500, 1500) == pytest.approx(0.5)
    assert expected(1900, 1500) == pytest.approx(1 / (1 + 10 ** (-1)))


def test_apply_day_winner_plus_8_at_equal():
    out = apply_day({}, [_r("a", "b", 1.0)])
    assert out == {"a": pytest.approx(1508), "b": pytest.approx(1492)}


def test_apply_day_draw_no_change_at_equal():
    out = apply_day({"a": 1500, "b": 1500}, [_r("a", "b", 0.5)])
    assert out == {"a": pytest.approx(1500), "b": pytest.approx(1500)}


def test_apply_day_uses_start_of_day_ratings():
    # a beats b and c on the same day; both deltas come from a's start-of-day 1500.
    out = apply_day({}, [_r("a", "b", 1.0), _r("a", "c", 1.0)])
    assert out["a"] == pytest.approx(1516)


def test_apply_day_order_independent():
    results = [_r("a", "b", 1.0), _r("a", "c", 0.0), _r("b", "c", 0.5), _r("a", "d", 1.0)]
    start = {"a": 1520.0, "b": 1480.0, "c": 1500.0, "d": 1510.0}
    base = apply_day(start, results)
    shuffled = results[:]
    random.Random(1).shuffle(shuffled)
    assert apply_day(start, shuffled) == pytest.approx(base)


def test_apply_day_zero_sum():
    start = {"a": 1600.0, "b": 1400.0, "c": 1500.0}
    out = apply_day(start, [_r("a", "b", 0.0), _r("b", "c", 1.0)])
    assert sum(out.values()) == pytest.approx(sum(start.values()))


def test_apply_day_keeps_players_without_results():
    out = apply_day({"x": 1610.0}, [_r("a", "b", 1.0)])
    assert out["x"] == 1610.0
