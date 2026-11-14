import pytest

from arena.clients.base import TransportError
from arena.clients.fake import FakeModelClient
from arena.config import Config, Player
from arena.round import match_id, run_round
from arena.sanitise import Sanitiser
from arena.store import MemoryStore
from tests.arena.helpers import LIMITS, accept, offer, scenario

DATE = "2026-11-10"
IDS = ["p1", "p2", "p3", "p4"]


def _cfg(ceiling=1_500_000):
    players = [Player(id=i, provider="google", model="m", location="global") for i in IDS]
    return Config(
        players=players, limits=LIMITS.model_copy(update={"daily_token_ceiling": ceiling})
    )


def _deal_client(pid, price=400):
    """Sells at `price`; as buyer, accepts any standing offer."""

    def script(system, messages):
        return offer(price) if "You are the seller" in system else accept()

    return FakeModelClient(pid, script)


def _clients(**overrides):
    return {pid: overrides.get(pid) or _deal_client(pid) for pid in IDS}


def _run(store, clients=None, cfg=None, final_attempt=False):
    return run_round(
        DATE,
        cfg or _cfg(),
        [scenario()],
        clients or _clients(),
        store,
        Sanitiser(),
        final_attempt=final_attempt,
    )


def test_full_round_12_matches_and_ratings():
    store = MemoryStore()
    summary = _run(store)
    assert summary.status == "complete" and summary.played == 12
    assert summary.ratings_applied and not summary.ceiling_hit
    assert set(store.ratings) == set(IDS)
    rnd = store.get_round(DATE)
    assert rnd["status"] == "complete" and len(rnd["pairing_results"]) == 6
    assert store.get_match(match_id(DATE, "bike_sale", "p1", "p2"))["status"] == "complete"


def test_same_values_for_all_pairings():
    store = MemoryStore()
    _run(store)
    values = {tuple(sorted(m["values"].items())) for m in store.matches.values()}
    assert len(values) == 1


def test_second_run_is_noop():
    store = MemoryStore()
    _run(store)
    ratings, usage = dict(store.ratings), store.get_usage_total(DATE)
    again = _run(store)
    assert again.status == "already_complete" and again.played == 0
    assert store.ratings == ratings and store.get_usage_total(DATE) == usage


def test_crash_midround_retry_plays_only_remaining():
    store = MemoryStore()
    crashing = FakeModelClient("p4", [RuntimeError("container died")])
    with pytest.raises(RuntimeError):
        _run(store, _clients(p4=crashing))
    done_before = sum(1 for m in store.matches.values() if m["status"] == "complete")
    assert 0 < done_before < 12
    retry = _run(store)
    assert retry.played == 12 - done_before and retry.skipped == done_before
    assert retry.status == "complete" and store.get_round(DATE)["attempts"] == 2


def test_crash_after_ratings_before_complete_no_double_apply():
    store = MemoryStore(fail_on_finish=1)
    with pytest.raises(RuntimeError):
        _run(store)
    ratings = dict(store.ratings)
    retry = _run(store)
    assert retry.status == "complete" and not retry.ratings_applied
    assert store.ratings == ratings


def test_usage_counts_all_attempts():
    store = MemoryStore()
    crashing = FakeModelClient("p4", [RuntimeError("container died")])
    with pytest.raises(RuntimeError):
        _run(store, _clients(p4=crashing))
    first = store.get_usage_total(DATE)
    _run(store)
    # 4 matches finished before the crash, plus one seller call in the match that crashed.
    assert first == 4 * 2 * 150 + 150
    # Every match's 2 calls x 150 tokens, plus that lost call: real spend, not just completed.
    assert store.get_usage_total(DATE) == 12 * 2 * 150 + 150


def test_ceiling_stop_marks_not_played_and_exits_clean():
    store = MemoryStore()
    # match_reserve is 10 x (3000 + 400 + 1500) = 49,000. After one match (300 tokens),
    # 300 + 49,000 > 49,200, so only one match starts.
    summary = _run(store, cfg=_cfg(ceiling=49_200))
    assert summary.status == "complete" and summary.ceiling_hit
    assert summary.played == 1 and summary.not_played == 11
    statuses = [m["status"] for m in store.matches.values()]
    assert statuses.count("not_played") == 11
    assert store.get_round(DATE)["ceiling_hit"] is True
    assert store.get_round(DATE)["pairing_results"] == []  # no pairing has both matches


def test_transport_error_retries_then_excludes_pairing_on_final_attempt():
    store = MemoryStore()

    def flaky(system, messages):
        raise TransportError("server", "boom")

    first = _run(store, _clients(p4=FakeModelClient("p4", flaky)))
    assert first.status == "incomplete" and first.errors == 6
    assert store.get_round(DATE)["status"] == "running" and not store.ratings

    final = _run(store, _clients(p4=FakeModelClient("p4", flaky)), final_attempt=True)
    assert final.status == "complete" and final.ratings_applied
    pairs = {(r["a"], r["b"]) for r in store.get_round(DATE)["pairing_results"]}
    assert pairs == {("p1", "p2"), ("p1", "p3"), ("p2", "p3")}
    assert "p4" not in store.ratings


# --- review fixes (code-reviewer I3, M6) ---


def test_provider_down_skips_its_remaining_matches():
    store = MemoryStore()
    calls = []

    def down(system, messages):
        calls.append(1)
        raise TransportError("server", "boom")

    summary = _run(store, _clients(p4=FakeModelClient("p4", down)))
    assert summary.status == "incomplete" and summary.errors == 6
    assert len(calls) == 1  # circuit breaker: no more calls to p4 this attempt
    skipped = [m for m in store.matches.values() if m.get("error_class") == "provider_down"]
    assert len(skipped) == 5


def test_a_bad_request_fails_only_its_match():
    # Backlog item 10: one rejected request isn't an outage, so p4's other matches still run.
    store = MemoryStore()
    calls = []

    def picky(system, messages):
        calls.append(1)
        if len(calls) == 1:
            raise TransportError("bad_request", "rejected")
        return offer(400) if "You are the seller" in system else accept()

    summary = _run(store, _clients(p4=FakeModelClient("p4", picky)))
    assert summary.errors == 1 and summary.played == 11
    assert summary.status == "incomplete"  # an error still means a retry, as before
    assert not [m for m in store.matches.values() if m.get("error_class") == "provider_down"]
    failed = [m for m in store.matches.values() if m.get("status") == "error"]
    assert [m["error_class"] for m in failed] == ["bad_request"]


@pytest.mark.parametrize("cls", ["server", "timeout", "rate_limited", "auth"])
def test_each_outage_class_still_trips_the_breaker(cls):
    store = MemoryStore()

    def down(system, messages):
        raise TransportError(cls, "boom")

    summary = _run(store, _clients(p4=FakeModelClient("p4", down)))
    assert summary.errors == 6
    skipped = [m for m in store.matches.values() if m.get("error_class") == "provider_down"]
    assert len(skipped) == 5


def test_a_bad_request_on_the_final_attempt_leaves_only_that_pairing_unrated():
    store = MemoryStore()
    calls = []

    def picky(system, messages):
        calls.append(1)
        if len(calls) == 1:
            raise TransportError("bad_request", "rejected")
        return offer(400) if "You are the seller" in system else accept()

    summary = _run(store, _clients(p4=FakeModelClient("p4", picky)), final_attempt=True)
    assert summary.status == "complete" and summary.ratings_applied
    assert len(store.get_round(DATE)["pairing_results"]) == 5


def test_a_bad_request_from_the_buyer_side_fails_only_its_match_and_not_the_seller():
    store = MemoryStore()
    calls = {"buyer": 0}

    def picky_buyer(system, messages):
        if "You are the buyer" in system:
            calls["buyer"] += 1
            if calls["buyer"] == 1:
                raise TransportError("bad_request", "rejected")
            return accept()
        return offer(400)

    summary = _run(store, _clients(p4=FakeModelClient("p4", picky_buyer)))
    assert summary.errors == 1 and summary.played == 11
    failed = [m for m in store.matches.values() if m.get("status") == "error"]
    assert [m["error_class"] for m in failed] == ["bad_request"]
    assert failed[0]["buyer"] == "p4"  # the buyer was the one rejected, the seller isn't blamed
    assert not [m for m in store.matches.values() if m.get("error_class") == "provider_down"]


def test_an_outage_after_a_bad_request_from_the_same_player_still_trips_the_breaker():
    store = MemoryStore()
    calls = []

    def flaky(system, messages):
        calls.append(1)
        raise TransportError("bad_request" if len(calls) == 1 else "server", "boom")

    summary = _run(store, _clients(p4=FakeModelClient("p4", flaky)))
    assert len(calls) == 2  # the bad_request didn't trip it; the server error did
    assert summary.errors == 6
    classes = sorted(m["error_class"] for m in store.matches.values() if m.get("status") == "error")
    assert classes == [
        "bad_request",
        "provider_down",
        "provider_down",
        "provider_down",
        "provider_down",
        "server",
    ]


def test_a_bad_request_never_marks_a_player_down_however_often_it_repeats():
    store = MemoryStore()
    calls = []

    def always_rejected(system, messages):
        calls.append(1)
        raise TransportError("bad_request", "rejected")

    summary = _run(store, _clients(p4=FakeModelClient("p4", always_rejected)))
    assert len(calls) == 6  # every one of p4's matches was attempted
    assert summary.errors == 6 and summary.played == 6
    assert not [m for m in store.matches.values() if m.get("error_class") == "provider_down"]


def test_outage_classes_are_exactly_the_transport_errors_that_mean_a_provider_is_down():
    from arena.round import OUTAGE_CLASSES

    assert OUTAGE_CLASSES == {"server", "timeout", "rate_limited", "auth"}
    assert "bad_request" not in OUTAGE_CLASSES


def test_deadline_stops_new_matches_then_final_attempt_rates_finished_pairings():
    store = MemoryStore()
    ticks = iter(range(100))
    summary = run_round(
        DATE,
        _cfg(),
        [scenario()],
        _clients(),
        store,
        Sanitiser(),
        deadline=6,
        clock=lambda: next(ticks),
    )
    assert summary.status == "incomplete" and summary.played >= 2 and summary.errors > 0
    deadline_docs = [m for m in store.matches.values() if m.get("error_class") == "deadline"]
    assert deadline_docs and not store.ratings
    final = run_round(
        DATE,
        _cfg(),
        [scenario()],
        _clients(),
        store,
        Sanitiser(),
        final_attempt=True,
    )
    assert final.status == "complete" and final.played == 12 - summary.played


def test_ratings_never_applied_out_of_date_order():
    store = MemoryStore()
    run_round("2026-11-11", _cfg(), [scenario()], _clients(), store, Sanitiser())
    after_11 = dict(store.ratings)
    late = run_round("2026-11-10", _cfg(), [scenario()], _clients(), store, Sanitiser())
    assert late.status == "complete" and not late.ratings_applied
    assert store.ratings == after_11


def test_redaction_counts_recorded_on_the_round():
    def leaky(pid):
        def script(system, messages):
            if "You are the seller" in system:
                return offer(400, message="mail me at a@b.co")
            return accept()

        return FakeModelClient(pid, script)

    store = MemoryStore()
    _run(store, {pid: leaky(pid) for pid in IDS})
    assert store.get_round(DATE)["redactions"] == {"email": 12}


def test_memory_store_rejects_nested_arrays_like_firestore():
    from arena.store import check_firestore_value

    with pytest.raises(ValueError, match="array inside an array"):
        check_firestore_value({"skipped_pairings": [["a", "b"]]})
    check_firestore_value({"pairs": [{"a": "x", "b": "y"}], "lat": {"p": [1, 2]}})


def test_rerun_after_ratings_committed_only_finishes_the_round():
    # Codex P2: final attempt applies ratings (p4 down), then crashes before status=complete.
    store = MemoryStore(fail_on_finish=1)

    def down(system, messages):
        raise TransportError("server", "boom")

    with pytest.raises(RuntimeError):
        _run(store, _clients(p4=FakeModelClient("p4", down)), final_attempt=True)
    ratings, results = dict(store.ratings), store.get_round(DATE)["pairing_results"]
    p4_docs = {k: v["status"] for k, v in store.matches.items() if "p4" in k}

    again = _run(store)  # p4 is healthy now, but the day's ratings are already committed
    assert again.status == "complete" and again.played == 0 and not again.ratings_applied
    assert store.ratings == ratings and store.get_round(DATE)["pairing_results"] == results
    assert {k: v["status"] for k, v in store.matches.items() if "p4" in k} == p4_docs
    assert store.get_round(DATE)["status"] == "complete"


def test_complete_round_writes_aggregates():
    store = MemoryStore()
    _run(store)
    agg = store.get_aggregates(DATE)
    assert agg["date"] == DATE and agg["matches"]["complete"] == 12


def test_rerun_of_complete_round_writes_missing_aggregates_only():
    store = MemoryStore()
    _run(store)
    first = store.get_aggregates(DATE)
    _run(store)
    assert store.get_aggregates(DATE) == first  # unchanged, not regenerated
    del store.aggregates[DATE]  # e.g. a crash between finish_round and the aggregates write
    assert _run(store).status == "already_complete"
    assert store.get_aggregates(DATE)["matches"]["complete"] == 12


def test_ratings_committed_path_also_writes_aggregates():
    store = MemoryStore(fail_on_finish=1)
    with pytest.raises(RuntimeError):
        _run(store, final_attempt=True)
    assert store.get_aggregates(DATE) is None
    _run(store)
    assert store.get_aggregates(DATE) is not None


def test_incomplete_attempt_writes_no_aggregates():
    store = MemoryStore()

    def down(system, messages):
        raise TransportError("server", "boom")

    assert _run(store, _clients(p4=FakeModelClient("p4", down))).status == "incomplete"
    assert store.get_aggregates(DATE) is None


def test_unplayed_matches_record_who_and_what():
    store = MemoryStore()
    _run(store, cfg=_cfg(ceiling=49_200))
    m = store.get_match(match_id(DATE, "bike_sale", "p4", "p3"))
    assert m["status"] == "not_played"
    assert (m["seller"], m["buyer"], m["scenario_id"]) == ("p4", "p3", "bike_sale")


def test_full_league_round_plays_36_matches():
    # Three scenarios x six pairings x both role orders (ADR 0005), with real role names shown.
    from arena.clients.fake import league_script
    from arena.config import load_config
    from arena.scenarios import load_scenarios
    from arena.scoring import ScenarioValues, utilities

    cfg = load_config()
    clients = {p.id: FakeModelClient(p.id, league_script()) for p in cfg.players}
    store = MemoryStore()
    summary = run_round(DATE, cfg, load_scenarios(), clients, store, Sanitiser())
    assert summary.status == "complete" and summary.played == 36
    agg = store.get_aggregates(DATE)
    assert agg["matches"]["scheduled"] == 36 and agg["matches"]["complete"] == 36
    ids = {m["scenario_id"] for m in store.matches.values()}
    assert ids == {"bike_sale", "budget_debate", "job_offer"}
    systems = [c[0] for client in clients.values() for c in client.calls]
    assert any("You are the candidate." in s for s in systems)
    assert any("You are the roads councillor." in s for s in systems)
    # The fake seller offers 400 and the buyer accepts, so each scenario scores 400 its own way.
    for sid in ("job_offer", "budget_debate"):
        m = next(m for m in store.matches.values() if m["scenario_id"] == sid)
        v = m["values"]
        expected = utilities(400, ScenarioValues(**v))
        assert m["outcome"] == "deal" and m["price"] == 400
        assert (m["seller_utility"], m["buyer_utility"]) == pytest.approx(expected)
