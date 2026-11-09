import pytest

from arena.scoring import MatchOutcome, ScenarioValues, pairing_results, utilities

V = ScenarioValues(
    seller_reservation=300, seller_target=450, buyer_reservation=450, buyer_target=300
)


def test_seller_utility_midpoint():
    seller, _ = utilities(375, V)
    assert seller == pytest.approx(0.5)


def test_buyer_mirror():
    _, buyer = utilities(375, V)
    assert buyer == pytest.approx(0.5)


def test_clamped_below_and_above():
    assert utilities(200, V)[0] == 0.0  # below the seller's reservation
    assert utilities(200, V)[1] == 1.0  # below the buyer's target
    assert utilities(600, V)[0] == 1.0  # above the seller's target
    assert utilities(600, V)[1] == 0.0  # above the buyer's reservation


def test_no_deal_zero():
    assert utilities(None, V) == (0.0, 0.0)


def test_rollup_sums_both_roles():
    # a sells to b and gets 0.6; b sells to a and gets 0.3 while a (buyer) gets 0.5.
    results = pairing_results(
        [
            MatchOutcome(seller="a", buyer="b", seller_utility=0.6, buyer_utility=0.2),
            MatchOutcome(seller="b", buyer="a", seller_utility=0.3, buyer_utility=0.5),
        ]
    )
    assert len(results) == 1
    r = results[0]
    assert (r.a, r.b) == ("a", "b")
    assert r.total_a == pytest.approx(1.1)
    assert r.total_b == pytest.approx(0.5)
    assert r.score_a == 1.0


def test_rollup_ids_sorted_and_loss():
    r = pairing_results(
        [MatchOutcome(seller="z", buyer="m", seller_utility=0.9, buyer_utility=0.1)]
    )[0]
    assert (r.a, r.b) == ("m", "z")
    assert r.score_a == 0.0


def test_rollup_draw_within_epsilon():
    r = pairing_results(
        [
            MatchOutcome(seller="a", buyer="b", seller_utility=0.5, buyer_utility=0.5 + 1e-9),
        ]
    )[0]
    assert r.score_a == 0.5
