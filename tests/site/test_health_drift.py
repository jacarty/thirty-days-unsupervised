"""/health's model-version drift (backlog item 7)."""

from league_site import create_app, model_drift
from league_site.store import MemorySiteStore

DATE = "2026-11-12"
BASE = {"status": "complete", "finished_at": "2026-11-12T20:00:00+00:00"}


def _health(rnd):
    return create_app(MemorySiteStore(rounds={DATE: rnd})).test_client().get("/health")


def test_a_round_from_before_versions_were_recorded():
    assert model_drift(BASE) == {"recorded": False, "drift": [], "versions": []}
    body = _health(BASE).get_data(as_text=True)
    assert "Model drift" in body and "not recorded yet" in body
    assert "Model versions" not in body


def test_no_drift_shows_none_and_the_versions():
    rnd = {**BASE, "model_versions": {"b": ["b-1"], "a": []}, "model_drift": []}
    resp = _health(rnd)
    body = resp.get_data(as_text=True)
    assert resp.status_code == 200
    assert "none since the previous round" in body and "drift detected" not in body
    assert "b: b-1" in body and "none named" in body


def test_drift_is_shown():
    entry = {"player": "a", "before": ["a-1"], "before_date": "2026-11-10", "after": ["a-2"]}
    rnd = {**BASE, "model_versions": {"a": ["a-2"]}, "model_drift": [entry]}
    body = _health(rnd).get_data(as_text=True)
    assert "drift detected" in body
    assert "a: a-1 (2026-11-10) → a-2" in body


def test_drift_text_is_escaped_and_bad_entries_are_dropped():
    entry = {"player": "<b>x</b>", "before": ["<i>"], "before_date": "<s>", "after": [1, "ok"]}
    rnd = {**BASE, "model_versions": {"<b>x</b>": ["ok"]}, "model_drift": [entry, "junk", {}]}
    shown = model_drift(rnd)
    assert shown["drift"] == [
        {"player": "<b>x</b>", "before": ["<i>"], "before_date": None, "after": ["ok"]}
    ]
    body = _health(rnd).get_data(as_text=True)
    assert "<b>x</b>" not in body and "&lt;b&gt;x&lt;/b&gt;" in body
    assert "<i>" not in body and "<s>" not in body


def test_health_without_rounds_still_renders():
    resp = create_app(MemorySiteStore()).test_client().get("/health")
    assert resp.status_code == 200 and "not recorded yet" in resp.get_data(as_text=True)
