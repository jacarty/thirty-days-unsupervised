from arena.scenarios import load_scenarios, roll, round_seed


def _bike():
    return next(s for s in load_scenarios() if s.id == "bike_sale")


def test_shipped_scenario_loads():
    s = _bike()
    assert s.item
    assert "{reservation}" in s.seller_brief and "{target}" in s.seller_brief
    assert "{reservation}" in s.buyer_brief and "{target}" in s.buyer_brief


def test_seed_known_value():
    expected = "ad85f118607c46b5491a6d08a048658dd8d4c86ef2f0149946d71b1bf8d75ed7"
    assert round_seed("2026-11-10") == expected


def test_roll_deterministic():
    s = _bike()
    assert roll(s, round_seed("2026-11-10")) == roll(s, round_seed("2026-11-10"))
    assert roll(s, round_seed("2026-11-10")) != roll(s, round_seed("2026-11-11"))


def test_roll_within_bands_and_zopa():
    s = _bike()
    for i in range(1000):
        v = roll(s, f"seed-{i}")
        assert 250 <= v.seller_reservation <= 350
        assert 120 <= v.seller_target - v.seller_reservation <= 200
        assert 380 <= v.buyer_reservation <= 480
        assert 120 <= v.buyer_reservation - v.buyer_target <= 200
        assert v.buyer_reservation > v.seller_reservation
        assert all(float(x).is_integer() for x in vars(v).values())
