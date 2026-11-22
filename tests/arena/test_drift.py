"""Model-version drift detection (backlog item 7)."""

import json
from pathlib import Path

import pytest

from arena.clients.anthropic import AnthropicClient
from arena.clients.base import MAX_VERSION_CHARS, clean_version
from arena.clients.fake import FakeModelClient
from arena.clients.gemini import GeminiClient
from arena.clients.mistral import MistralClient
from arena.clients.openai_compat import OpenAICompatClient
from arena.config import Config, Player
from arena.drift import detect_drift, previous_versions, round_versions
from arena.engine import play_match
from arena.round import run_round
from arena.sanitise import Sanitiser
from arena.scoring import ScenarioValues
from arena.store import MemoryStore
from tests.arena.helpers import LIMITS, accept, offer, scenario

FIX = Path(__file__).parent / "fixtures"
IDS = ["p1", "p2", "p3", "p4"]
DAY1, DAY2, DAY3 = "2026-11-10", "2026-11-11", "2026-11-12"


def _fx(name):
    return json.loads((FIX / name).read_text())


# --- what each client records ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("cls", "fixture", "key"),
    [
        (AnthropicClient, "anthropic_turn.json", "model"),
        (OpenAICompatClient, "grok_turn.json", "model"),
        (MistralClient, "mistral_turn.json", "model"),
        (GeminiClient, "gemini_turn.json", "model_version"),
    ],
)
def test_each_client_records_the_version_its_provider_returns(cls, fixture, key):
    raw = _fx(fixture)
    raw[key] = "provider-model-2026-11-01"
    assert cls.parse_response(raw).model_version == "provider-model-2026-11-01"
    raw.pop(key)
    assert cls.parse_response(raw).model_version is None


def test_the_fixtures_versions_are_read():
    assert AnthropicClient.parse_response(_fx("anthropic_turn.json")).model_version
    assert OpenAICompatClient.parse_response(_fx("grok_turn.json")).model_version


def test_clean_version_keeps_only_safe_characters_and_caps_length():
    assert clean_version("gemini-3.8-flash-001") == "gemini-3.8-flash-001"
    assert clean_version("xai/grok-4.7@2026:1+b") == "xai/grok-4.7@2026:1+b"
    assert clean_version("<script>x</script> y") == "scriptx/scripty"
    assert clean_version("m" * 500) == "m" * MAX_VERSION_CHARS
    for junk in (None, 7, ["m"], "", "   ", "<>"):
        assert clean_version(junk) is None


# --- the engine ------------------------------------------------------------------------------


def _seller(version):
    return FakeModelClient("s", [offer(400)], version=version)


def _buyer(version):
    return FakeModelClient("b", [accept()], version=version)


def _play(seller, buyer):
    return play_match(
        seller,
        buyer,
        scenario(),
        ScenarioValues(300, 450, 420, 280),
        LIMITS,
        on_usage=lambda pid, r: None,
        sanitiser=Sanitiser(),
        should_stop=lambda: None,
    )


def test_a_match_records_each_players_distinct_versions():
    rec = _play(_seller("v1"), _buyer(None))
    assert rec.to_doc()["model_versions"] == {"s": ["v1"], "b": []}


def test_a_version_change_mid_match_keeps_both_in_order():
    versions = iter(["v2", "v1", "v2"])
    seller = FakeModelClient("s", [offer(400), offer(410)], version=lambda: next(versions))
    buyer = FakeModelClient("b", [offer(300), accept()], version="b1")
    rec = _play(seller, buyer)
    assert rec.model_versions["s"] == ["v2", "v1"]
    assert rec.model_versions["b"] == ["b1"]


# --- the pure functions -----------------------------------------------------------------------


def test_round_versions_unions_and_sorts_per_player():
    docs = [
        {"model_versions": {"p1": ["b", "a"], "p2": []}},
        {"model_versions": {"p1": ["a"], "p3": ["x"], "stranger": ["z"]}},
        {"status": "error"},  # an unplayed match records none
        {"model_versions": {"p2": "not-a-list", "p4": [3, "", "y"]}},
    ]
    assert round_versions(docs, IDS) == {"p1": ["a", "b"], "p2": [], "p3": ["x"], "p4": ["y"]}


def test_no_drift_when_versions_match():
    prev = {"p1": {"date": DAY1, "versions": ["v1"]}}
    assert detect_drift(prev, {"p1": ["v1"]}) == []


def test_drift_when_a_version_changes():
    prev = {"p1": {"date": DAY1, "versions": ["v1"]}, "p2": {"date": DAY1, "versions": ["w"]}}
    assert detect_drift(prev, {"p1": ["v2"], "p2": ["w"]}) == [
        {"player": "p1", "before": ["v1"], "before_date": DAY1, "after": ["v2"]}
    ]


def test_no_drift_without_a_baseline_or_without_calls_today():
    assert detect_drift({}, {"p1": ["v1"]}) == []
    assert detect_drift({"p1": {"date": DAY1, "versions": ["v1"]}}, {"p1": []}) == []


def test_previous_versions_skips_missing_days_and_rounds_without_versions():
    store = MemoryStore()
    store.rounds = {
        "2026-11-01": {"model_versions": {"p2": ["old"]}},
        "2026-11-05": {"model_versions": {"p1": ["v0"], "p2": []}},  # p2 had an outage
        "2026-11-08": {"status": "complete"},  # from before versions were recorded
    }
    assert previous_versions(store, DAY1) == {
        "p1": {"date": "2026-11-05", "versions": ["v0"]},
        "p2": {"date": "2026-11-01", "versions": ["old"]},
    }
    assert previous_versions(store, DAY1, lookback=3) == {}


# --- the round --------------------------------------------------------------------------------


def _cfg():
    players = [Player(id=i, provider="google", model="m", location="global") for i in IDS]
    return Config(players=players, limits=LIMITS)


def _clients(versions):
    def client(pid):
        def script(system, messages):
            return offer(400) if "You are the seller" in system else accept()

        return FakeModelClient(pid, script, version=versions.get(pid))

    return {pid: client(pid) for pid in IDS}


def _run(store, date, versions):
    cfg = _cfg()
    run_round(date, cfg, [scenario()], _clients(versions), store, Sanitiser(), final_attempt=True)
    return store.get_round(date)


def test_the_first_recorded_round_has_versions_and_no_drift():
    rnd = _run(MemoryStore(), DAY1, {"p1": "a-1", "p2": "b-1"})
    assert rnd["model_versions"] == {"p1": ["a-1"], "p2": ["b-1"], "p3": [], "p4": []}
    assert rnd["model_drift"] == []


def test_a_round_with_the_same_versions_has_no_drift():
    store = MemoryStore()
    versions = {pid: f"{pid}-1" for pid in IDS}
    _run(store, DAY1, versions)
    assert _run(store, DAY2, versions)["model_drift"] == []


def test_a_round_records_a_changed_version_against_the_previous_round():
    store = MemoryStore()
    _run(store, DAY1, {pid: f"{pid}-1" for pid in IDS})
    rnd = _run(store, DAY3, {**{pid: f"{pid}-1" for pid in IDS}, "p3": "p3-2"})
    assert rnd["model_drift"] == [
        {"player": "p3", "before": ["p3-1"], "before_date": DAY1, "after": ["p3-2"]}
    ]


def test_drift_doesnt_change_ratings():
    a, b = MemoryStore(), MemoryStore()
    _run(a, DAY1, {pid: "v1" for pid in IDS})
    _run(b, DAY1, {pid: "v1" for pid in IDS})
    _run(a, DAY2, {pid: "v1" for pid in IDS})
    _run(b, DAY2, {pid: "v2" for pid in IDS})
    assert a.get_round(DAY2)["ratings_after"] == b.get_round(DAY2)["ratings_after"]
    assert b.get_round(DAY2)["model_drift"] and not a.get_round(DAY2)["model_drift"]


def test_the_ratings_committed_path_also_records_versions():
    store = MemoryStore(fail_on_finish=1)
    cfg = _cfg()
    with pytest.raises(RuntimeError):
        run_round(DAY1, cfg, [scenario()], _clients({"p1": "v"}), store, Sanitiser())
    run_round(DAY1, cfg, [scenario()], _clients({"p1": "v"}), store, Sanitiser())
    assert store.get_round(DAY1)["model_versions"]["p1"] == ["v"]
