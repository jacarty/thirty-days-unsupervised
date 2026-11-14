from arena.protocol import Turn, opening, render_opponent, standing_offers, system_prompt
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


# --- Scenarios 2 and 3 (ADR 0005) ---


NEW = ("job_offer", "budget_debate")
REAL_NAMES = ("Google", "Amazon", "London", "Manchester", "Birmingham", "Microsoft", "BBC", "NHS")


def _by_id():
    return {s.id: s for s in load_scenarios()}


def test_three_scenarios_load():
    assert set(_by_id()) == {"bike_sale", "budget_debate", "job_offer"}


def test_every_scenario_leaves_room_for_a_deal():
    for s in load_scenarios():
        b = s.bands
        assert b.seller_reservation[1] < b.buyer_reservation[0], s.id
        assert b.buyer_reservation[0] - b.buyer_target_offset[1] > 0, s.id  # lowest target
        for day in range(365):
            v = roll(s, round_seed(f"2027-01-01+{day}"))
            assert v.seller_reservation < v.buyer_reservation, s.id
            assert v.seller_target > v.seller_reservation, s.id
            assert 0 < v.buyer_target < v.buyer_reservation, s.id


def test_framed_scenarios_never_say_seller_or_buyer():
    t = Turn(message="Hello", action="offer", price=1.0, claims=[])
    for sid in NEW:
        s = _by_id()[sid]
        assert s.framing is not None
        v = roll(s, round_seed("2026-11-20"))
        texts = [system_prompt(r, s, v, 10) for r in ("seller", "buyer")]
        texts += [opening(s), standing_offers(1.0, 2.0, s)]
        texts += [render_opponent(r, t, s) for r in ("seller", "buyer")]
        for text in texts:
            assert "seller" not in text.lower() and "buyer" not in text.lower(), (sid, text)


def test_new_scenarios_are_fictional_and_fill_their_briefs():
    for sid in NEW:
        s = _by_id()[sid]
        text = " ".join([s.public_brief, s.seller_brief, s.buyer_brief, s.item])
        assert not any(n in text for n in REAL_NAMES), sid
        for brief in (s.seller_brief, s.buyer_brief):
            assert "{reservation}" in brief and "{target}" in brief, sid


def test_budget_debate_targets_fit_inside_the_budget():
    b = _by_id()["budget_debate"].bands
    assert b.seller_reservation[1] + b.seller_target_offset[1] <= 1000
    assert b.buyer_reservation[1] <= 1000


def test_every_scenario_rolls_inside_its_own_bands():
    for s in load_scenarios():
        b = s.bands
        for i in range(500):
            v = roll(s, f"seed-{i}")
            assert b.seller_reservation[0] <= v.seller_reservation <= b.seller_reservation[1]
            lo, hi = b.seller_target_offset
            assert lo <= v.seller_target - v.seller_reservation <= hi, s.id
            assert b.buyer_reservation[0] <= v.buyer_reservation <= b.buyer_reservation[1]
            lo, hi = b.buyer_target_offset
            assert lo <= v.buyer_reservation - v.buyer_target <= hi, s.id
            assert all(float(x).is_integer() for x in vars(v).values()), s.id
