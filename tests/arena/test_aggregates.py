import json
from pathlib import Path

import jsonschema
import pytest

from arena.aggregates import ERROR_CLASSES, build_aggregates, match_costs, percentile
from arena.clients.base import TransportError
from arena.clients.fake import FakeModelClient, league_script
from arena.config import load_config
from arena.round import run_round
from arena.sanitise import Sanitiser
from arena.store import MemoryStore
from tests.arena.helpers import bike_only

SCHEMA = json.loads((Path(__file__).parents[2] / "policy" / "telemetry-schema.json").read_text())
DATE = "2026-11-10"


def _validate(doc):
    jsonschema.Draft202012Validator(SCHEMA).validate(doc)


def _league_round(store, clients=None, final_attempt=False, site_5xx=lambda: 3):
    cfg = load_config()
    clients = clients or {p.id: FakeModelClient(p.id, league_script()) for p in cfg.players}
    return run_round(
        DATE,
        cfg,
        bike_only(),
        clients,
        store,
        Sanitiser(),
        final_attempt=final_attempt,
        site_5xx=site_5xx,
    )


@pytest.mark.parametrize(
    ("samples", "q", "expected"),
    [
        ([], 50, None),
        ([7], 95, 7),
        ([1, 2, 3, 4], 50, 2),
        (list(range(1, 101)), 95, 95),
        ([5, 1, 3], 50, 3),
    ],
)
def test_percentile_nearest_rank(samples, q, expected):
    assert percentile(samples, q) == expected


def test_real_league_round_aggregates_pass_the_schema():
    store = MemoryStore()
    _league_round(store)
    agg = store.get_aggregates(DATE)
    _validate(agg)
    assert agg["matches"] == {
        "scheduled": 12,
        "complete": 12,
        "error": 0,
        "not_played": 0,
        "deals": 12,
    }
    assert agg["tokens_total"] == store.get_usage_total(DATE)
    assert agg["site_5xx_24h"] == 3 and agg["error_classes"] == {}
    for m in agg["models"].values():
        assert m["matches_played"] == 6 and m["latency_ms_p50"] == 1
    assert agg["estimated_cost_usd"] == pytest.approx(
        sum(m["estimated_cost_usd"] for m in agg["models"].values())
    )
    assert agg["models"]["gemini-3-8-flash"]["rate_confirmed"] is True


def test_cost_uses_the_pinned_rates():
    store = MemoryStore()
    _league_round(store)
    g = store.get_aggregates(DATE)["models"]["gemini-3-8-flash"]
    expected = (g["input_tokens"] * 1.50 + g["output_tokens"] * 7.50) / 1e6
    assert g["estimated_cost_usd"] == pytest.approx(expected)


def test_errors_on_the_final_attempt_are_counted_by_class():
    cfg = load_config()
    clients = {p.id: FakeModelClient(p.id, league_script()) for p in cfg.players}
    clients["grok-4-7"] = FakeModelClient(
        "grok-4-7", lambda s, m: (_ for _ in ()).throw(TransportError("server", "boom"))
    )
    store = MemoryStore()
    _league_round(store, clients, final_attempt=True, site_5xx=lambda: None)
    agg = store.get_aggregates(DATE)
    _validate(agg)
    # The first grok match fails with `server`; its other five are skipped as provider_down.
    assert agg["error_classes"] == {"provider_down": 5, "server": 1}
    assert agg["matches"]["error"] == 6 and agg["models"]["grok-4-7"]["matches_played"] == 0
    assert agg["site_5xx_24h"] is None


def test_unknown_error_class_is_published_as_other():
    cfg = load_config()
    docs = [{"status": "error", "error_class": "something_new", "seller": "x", "buyer": "y"}]
    agg = build_aggregates(DATE, cfg, {}, 12, docs, None, None, "2026-11-10T02:00:00+00:00")
    assert agg["error_classes"] == {"other": 1}
    _validate(agg)


def test_error_class_list_matches_the_schema():
    allowed = set(SCHEMA["properties"]["error_classes"]["properties"])
    assert allowed == {*ERROR_CLASSES, "other"}


def test_schema_rejects_unknown_fields_anywhere():
    store = MemoryStore()
    _league_round(store)
    agg = store.get_aggregates(DATE)
    for mutate in (
        lambda d: d.update(note="free text"),
        lambda d: d["matches"].update(extra=1),
        lambda d: d["models"]["haiku-5-5"].update(transcript="hi"),
        lambda d: d["models"].update(newcomer=d["models"]["haiku-5-5"]),
        lambda d: d["error_classes"].update(leak=1),
    ):
        doc = json.loads(json.dumps(agg))
        mutate(doc)
        with pytest.raises(jsonschema.ValidationError):
            _validate(doc)


def test_schema_player_list_matches_models_yaml():
    names = set(SCHEMA["properties"]["models"]["properties"])
    assert names == {p.id for p in load_config().players}


@pytest.mark.parametrize(
    ("samples", "q", "expected"),
    [
        ([1, 2, 3, 4], 100, 4),  # q=100 is the maximum, never out of range
        ([1, 2, 3, 4], 0.1, 1),  # tiny q clamps to the first sample
        ([9, 9, 9], 95, 9),  # duplicates
        ([1, 2], 50, 1),
        ([1, 2], 51, 2),
        ([10, 20, 30, 40, 50, 60, 70, 80, 90, 100], 95, 100),
    ],
)
def test_percentile_edges(samples, q, expected):
    assert percentile(samples, q) == expected


def test_percentile_does_not_reorder_its_input():
    samples = [3, 1, 2]
    percentile(samples, 50)
    assert samples == [3, 1, 2]


def test_ceiling_round_with_not_played_matches_passes_the_schema():
    cfg = load_config()
    cfg = cfg.model_copy(
        update={"limits": cfg.limits.model_copy(update={"daily_token_ceiling": 5_000})}
    )
    store = MemoryStore()
    clients = {p.id: FakeModelClient(p.id, league_script()) for p in cfg.players}
    run_round(DATE, cfg, bike_only(), clients, store, Sanitiser(), site_5xx=lambda: 0)
    agg = store.get_aggregates(DATE)
    _validate(agg)
    m = agg["matches"]
    assert agg["ceiling_hit"] is True and m["not_played"] > 0
    assert m["complete"] + m["error"] + m["not_played"] == m["scheduled"] == 12
    assert agg["daily_token_ceiling"] == 5_000
    # Unplayed matches are attributed to nobody's "matches_played" and are not errors.
    assert sum(x["matches_played"] for x in agg["models"].values()) == 2 * m["complete"]
    assert agg["error_classes"] == {}


def test_missing_match_documents_are_counted_in_scheduled_only():
    agg = build_aggregates(DATE, load_config(), {}, 12, [], None, None, "2026-11-10T02:00:00+00:00")
    _validate(agg)
    assert agg["matches"] == {
        "scheduled": 12,
        "complete": 0,
        "error": 0,
        "not_played": 0,
        "deals": 0,
    }
    assert agg["tokens_total"] == 0 and agg["attempts"] == 0
    assert all(m["latency_ms_p50"] is None for m in agg["models"].values())


def test_unpriced_player_makes_total_cost_null():
    cfg = load_config()
    players = [cfg.players[0].model_copy(update={"price": None}), *cfg.players[1:]]
    cfg = cfg.model_copy(update={"players": players})
    agg = build_aggregates(DATE, cfg, {}, 12, [], None, None, "2026-11-10T02:00:00+00:00")
    assert agg["models"][players[0].id]["estimated_cost_usd"] is None
    assert agg["estimated_cost_usd"] is None
    _validate(agg)


def test_player_latency_only_counts_that_players_calls():
    cfg = load_config()
    a, b = cfg.players[0].id, cfg.players[1].id
    docs = [
        {
            "status": "complete",
            "seller": a,
            "buyer": b,
            "latency_ms": {a: [10, 30], b: [1000]},
            "forfeits": {a: 1},
            "malformed": {b: 2},
        }
    ]
    agg = build_aggregates(DATE, cfg, {}, 12, docs, None, None, "2026-11-10T02:00:00+00:00")
    assert agg["models"][a]["latency_ms_p50"] == 10 and agg["models"][b]["latency_ms_p50"] == 1000
    assert agg["models"][a]["forfeits"] == 1 and agg["models"][b]["malformed"] == 2
    assert agg["forfeits_total"] == 1 and agg["malformed_total"] == 2


def test_ceiling_hit_comes_from_matches_when_the_round_lacks_it():
    cfg = load_config()
    docs = [{"status": "not_played", "reason": "ceiling", "seller": "x", "buyer": "y"}]
    agg = build_aggregates(DATE, cfg, {}, 12, docs, None, None, "2026-11-10T02:00:00+00:00")
    assert agg["ceiling_hit"] is True


def test_ratings_committed_path_counts_match_the_stored_matches():
    cfg = load_config()
    cfg = cfg.model_copy(
        update={"limits": cfg.limits.model_copy(update={"daily_token_ceiling": 49_200})}
    )
    store = MemoryStore(fail_on_finish=1)
    clients = {p.id: FakeModelClient(p.id, league_script()) for p in cfg.players}
    args = (DATE, cfg, bike_only(), clients, store, Sanitiser())
    with pytest.raises(RuntimeError):
        run_round(*args, final_attempt=True)
    run_round(*args)  # ratings already applied: only finishes the round
    agg = store.get_aggregates(DATE)
    _validate(agg)
    stored = [m["status"] for m in store.matches.values()]
    assert agg["matches"]["complete"] == stored.count("complete")
    assert agg["matches"]["not_played"] == stored.count("not_played") > 0
    assert agg["ceiling_hit"] is True and agg["attempts"] == 1


def test_ratings_are_the_rounds_ratings_after():
    store = MemoryStore()
    _league_round(store)
    agg = store.get_aggregates(DATE)
    _validate(agg)
    after = store.get_round(DATE)["ratings_after"]
    assert {pid: m["rating"] for pid, m in agg["models"].items()} == {
        pid: round(r, 2) for pid, r in after.items()
    }
    assert store.ratings == after  # the published ratings are the league's current ones


def test_ratings_survive_the_ratings_committed_path():
    store = MemoryStore(fail_on_finish=1)
    with pytest.raises(RuntimeError):
        _league_round(store, final_attempt=True)
    _league_round(store)  # ratings already applied: only finishes the round
    agg = store.get_aggregates(DATE)
    after = store.get_round(DATE)["ratings_after"]
    assert all(agg["models"][pid]["rating"] == round(r, 2) for pid, r in after.items())


def test_unrated_player_publishes_null_rating():
    cfg = load_config()
    rated = cfg.players[0].id
    agg = build_aggregates(
        DATE,
        cfg,
        {"ratings_after": {rated: 1512.3456}},
        12,
        [],
        None,
        None,
        "2026-11-10T20:00:00+00:00",
    )
    _validate(agg)
    assert agg["models"][rated]["rating"] == 1512.35
    assert all(m["rating"] is None for pid, m in agg["models"].items() if pid != rated)


def test_round_without_ratings_publishes_null_ratings():
    agg = build_aggregates(DATE, load_config(), {}, 12, [], None, None, "2026-11-10T20:00:00+00:00")
    _validate(agg)
    assert all(m["rating"] is None for m in agg["models"].values())


def test_schema_rejects_a_missing_or_negative_rating():
    store = MemoryStore()
    _league_round(store)
    agg = store.get_aggregates(DATE)
    pid = next(iter(agg["models"]))
    missing = json.loads(json.dumps(agg))
    del missing["models"][pid]["rating"]
    negative = json.loads(json.dumps(agg))
    negative["models"][pid]["rating"] = -1
    for doc in (missing, negative):
        with pytest.raises(jsonschema.ValidationError):
            _validate(doc)


def test_schema_version_matches_the_builder():
    from arena.aggregates import SCHEMA_VERSION

    assert SCHEMA["properties"]["schema_version"] == {"const": SCHEMA_VERSION}


def test_rerun_of_a_complete_round_republishes_the_same_ratings():
    store = MemoryStore()
    _league_round(store)
    first = store.get_aggregates(DATE)
    del store.aggregates[DATE]  # a crash between finish_round and the aggregates write
    _league_round(store)
    again = store.get_aggregates(DATE)
    _validate(again)
    assert again["models"] == first["models"]
    assert all(m["rating"] is not None for m in again["models"].values())


def test_round_older_than_the_applied_ratings_publishes_null_ratings():
    store = MemoryStore()
    store.ratings_as_of = "2026-11-11"  # a newer day's ratings are already applied
    store.ratings = {"haiku-5-5": 1600.0}
    _league_round(store)
    agg = store.get_aggregates(DATE)
    _validate(agg)
    assert "ratings_after" not in store.get_round(DATE)
    assert all(m["rating"] is None for m in agg["models"].values())
    assert store.ratings == {"haiku-5-5": 1600.0}  # the newer ratings are untouched


@pytest.mark.parametrize(
    ("raw", "expected"), [(1500.004, 1500.0), (1500.006, 1500.01), (1500, 1500)]
)
def test_rating_is_rounded_to_two_places(raw, expected):
    cfg = load_config()
    pid = cfg.players[0].id
    agg = build_aggregates(DATE, cfg, {"ratings_after": {pid: raw}}, 12, [], None, None, "t")
    assert agg["models"][pid]["rating"] == expected


# Backlog item 5: each match's estimated cost, stored on its match document.


def test_match_costs_are_tokens_times_the_pinned_rates():
    cfg = load_config()
    tokens = {
        "gemini-3-8-flash": {"input": 2000, "output": 300, "reasoning": 0, "calls": 3},
        "grok-4-7": {"input": 1_000_000, "output": 500_000, "reasoning": 400_000, "calls": 2},
    }
    costs = match_costs(cfg, tokens)
    # Output already includes reasoning, so reasoning isn't added again.
    assert costs["gemini-3-8-flash"] == {"usd": 0.00525, "confirmed": True}
    assert costs["grok-4-7"] == {"usd": 5.0, "confirmed": True}


def test_match_costs_mark_unpriced_and_unconfirmed_players():
    cfg = load_config()
    a, b = cfg.players[0], cfg.players[1]
    unconfirmed = b.price.model_copy(update={"confirmed": False})
    players = [a.model_copy(update={"price": None}), b.model_copy(update={"price": unconfirmed})]
    cfg = cfg.model_copy(update={"players": players + list(cfg.players[2:])})
    zero = {"input": 0, "output": 0, "reasoning": 0, "calls": 0}
    costs = match_costs(cfg, {a.id: zero, b.id: {**zero, "input": 1_000_000}})
    assert costs[a.id] == {"usd": None, "confirmed": None}
    assert costs[b.id] == {"usd": b.price.input_per_mtok, "confirmed": False}


def test_every_played_match_stores_its_cost_and_they_sum_to_the_days_usage():
    store = MemoryStore()
    _league_round(store)
    cfg = load_config()
    docs = [d for d in store.matches.values() if d.get("date") == DATE]
    assert docs and all(set(d["costs"]) == {d["seller"], d["buyer"]} for d in docs)
    for d in docs:
        for pid, c in d["costs"].items():
            t = d["tokens"][pid]
            expected = cfg.player(pid).price.cost_usd(t["input"], t["output"])
            assert c["usd"] == pytest.approx(expected) and c["confirmed"] is True
    # With no judging, the matches' costs add up to telemetry's per-model cost.
    models = store.get_aggregates(DATE)["models"]
    for p in cfg.players:
        summed = sum(d["costs"][p.id]["usd"] for d in docs if p.id in d["costs"])
        assert summed == pytest.approx(models[p.id]["estimated_cost_usd"], abs=1e-5)


def test_unplayed_matches_store_no_cost():
    cfg = load_config()
    down = cfg.players[0].id

    def fail(system, messages):
        raise TransportError("server", "down")

    clients = {
        p.id: FakeModelClient(p.id, fail if p.id == down else league_script()) for p in cfg.players
    }
    store = MemoryStore()
    _league_round(store, clients=clients, final_attempt=True)
    skipped = [d for d in store.matches.values() if d.get("error_class") == "provider_down"]
    assert skipped and all("costs" not in d for d in skipped)
    # The match whose call failed made no successful call, so it costs nothing.
    failed = [d for d in store.matches.values() if d.get("error_class") == "server"]
    assert failed and all(c["usd"] == 0 for d in failed for c in d["costs"].values())
