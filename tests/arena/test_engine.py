import pytest

from arena.clients.base import TransportError, TurnResult, with_retries
from arena.clients.fake import FakeModelClient
from arena.engine import play_match
from arena.protocol import OPENING
from arena.sanitise import Sanitiser
from tests.arena.helpers import LIMITS, VALUES, accept, offer, scenario, walk


def _play(seller_script, buyer_script, budget_ok=lambda: True, usage=None):
    seller = FakeModelClient("s", seller_script)
    buyer = FakeModelClient("b", buyer_script)
    calls = usage if usage is not None else []
    rec = play_match(
        seller,
        buyer,
        scenario(),
        VALUES,
        LIMITS,
        on_usage=lambda pid, r: calls.append((pid, r)),
        sanitiser=Sanitiser(),
        budget_ok=budget_ok,
    )
    return rec, seller, buyer


def test_seller_opens_and_alternates():
    rec, seller, buyer = _play([offer(450), offer(420)], [offer(330), accept()])
    assert [t["role"] for t in rec.turns] == ["seller", "buyer", "seller", "buyer"]
    assert seller.calls[0][1][0].content == OPENING
    assert buyer.calls[0][1][0].content.startswith('Seller says: "My offer" — offer: 450')


def test_deal_on_accept_price_and_utilities():
    rec, _, _ = _play([offer(450), offer(390)], [offer(330), accept()])
    assert rec.status == "complete" and rec.outcome == "deal"
    assert rec.price == 390
    assert rec.seller_utility == pytest.approx((390 - 300) / 150)
    assert rec.buyer_utility == pytest.approx((460 - 390) / 140)


def test_walk_away_no_deal():
    rec, _, _ = _play([offer(450)], [walk()])
    assert rec.outcome == "walk_away" and rec.price is None
    assert (rec.seller_utility, rec.buyer_utility) == (0.0, 0.0)


def test_turn_limit_10_no_deal():
    rec, seller, buyer = _play([offer(450)] * 5, [offer(330)] * 5)
    assert rec.outcome == "turn_limit" and len(rec.turns) == 10
    assert len(seller.calls) == 5 and len(buyer.calls) == 5


def test_malformed_then_fixed_counts_one_malformed():
    rec, _, _ = _play([offer(450), offer(400)], ["not json", offer(330), accept()])
    assert rec.malformed == {"s": 0, "b": 1}
    assert rec.forfeits == {"s": 0, "b": 0}
    assert rec.price == 400


def test_retry_message_contains_reason():
    _, _, buyer = _play([offer(450)], ["not json", walk()])
    retry_messages = buyer.calls[1][1]
    assert retry_messages[-2].role == "assistant" and retry_messages[-2].content == "not json"
    assert retry_messages[-1].role == "user" and "JSON" in retry_messages[-1].content


def test_malformed_twice_forfeits_and_keeps_standing_offer():
    # Buyer forfeits turn 2; the seller's 450 still stands, so the buyer can accept it on turn 4.
    rec, seller, _ = _play([offer(450), offer(450)], ["bad", "bad", accept()])
    assert rec.forfeits == {"s": 0, "b": 1}
    assert rec.turns[1]["forfeited"] is True and rec.turns[1]["price"] is None
    assert "forfeited" in seller.calls[1][1][-1].content
    assert rec.outcome == "deal" and rec.price == 450


def test_transport_error_marks_error():
    rec, _, _ = _play([offer(450)], [TransportError("server", "boom")])
    assert rec.status == "error" and rec.error_class == "server"
    assert rec.outcome is None


def test_ceiling_stops_match():
    budget = iter([True, False])
    rec, _, _ = _play([offer(450)], [offer(330)], budget_ok=lambda: next(budget))
    assert rec.status == "error" and rec.error_class == "ceiling"


def test_usage_sink_called_per_call_including_retries():
    usage = []
    rec, _, _ = _play([offer(450)], ["bad", walk()], usage=usage)
    assert [pid for pid, _ in usage] == ["s", "b", "b"]
    assert rec.tokens["b"] == {"input": 200, "output": 100, "reasoning": 0, "calls": 2}


def test_turns_sanitised():
    rec, _, _ = _play([offer(450, message="email me: a@b.co")], [walk()])
    assert rec.turns[0]["message"] == "email me: [email]"


def test_claims_recorded():
    rec, _, _ = _play([offer(450, claims=[{"about": "my_limit", "value": 400}])], [walk()])
    assert rec.turns[0]["claims"] == [{"about": "my_limit", "value": 400.0}]


def test_with_retries_backoff_and_giveup():
    sleeps, calls = [], []

    def flaky():
        calls.append(1)
        raise TransportError("rate_limited", "slow down")

    with pytest.raises(TransportError):
        with_retries(flaky, attempts=3, base=1.0, sleep=sleeps.append)
    assert len(calls) == 4 and len(sleeps) == 3
    assert sleeps[0] < sleeps[2]


def test_with_retries_honours_retry_after_and_no_retry_on_bad_request():
    sleeps = []
    seq = iter([TransportError("rate_limited", "x", retry_after=7.0)])

    def once():
        err = next(seq, None)
        if err:
            raise err
        return TurnResult("ok", 1, 1, 0, 0, None)

    assert with_retries(once, sleep=sleeps.append).text == "ok"
    assert sleeps == [7.0]

    def bad():
        raise TransportError("bad_request", "no")

    with pytest.raises(TransportError):
        with_retries(bad, sleep=sleeps.append)
    assert sleeps == [7.0]
