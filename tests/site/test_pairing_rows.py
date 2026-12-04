"""Backlog 18: malformed pairing results don't break `/` or a round page."""

import pytest

from league_site import create_app, head_to_head, pairing_result_ok, pairing_rows
from league_site.store import MemorySiteStore

DATE = "2026-11-10"
GOOD_AB = {"a": "alpha", "b": "beta", "total_a": 1.25, "total_b": 0.5, "score_a": 1}
GOOD_CD = {"a": "gamma", "b": "delta", "total_a": 0.75, "total_b": 0.75, "score_a": 0.5}
BAD = [
    "not a dict",
    None,
    ["alpha", "beta"],
    {"a": "omega", "b": "zeta", "total_a": "lots", "total_b": 0.5, "score_a": 1},
    {"a": "omega", "b": "zeta", "total_a": 1.0, "total_b": None, "score_a": 0},
    {"a": "omega", "b": "zeta", "total_a": True, "total_b": 0.5, "score_a": 1},
    {"a": "omega", "b": "zeta", "total_a": 1.0, "total_b": 0.5, "score_a": 2},
    {"a": "omega", "b": "zeta", "total_a": 1.0, "total_b": 0.5, "score_a": True},
    {"a": "omega", "b": "omega", "total_a": 1.0, "total_b": 0.5, "score_a": 1},
    {"a": 1, "b": "zeta", "total_a": 1.0, "total_b": 0.5, "score_a": 1},
    {"b": "zeta", "total_a": 1.0, "total_b": 0.5, "score_a": 1},
]


def _round(results):
    return {
        "status": "complete",
        "finished_at": f"{DATE}T02:04:00+00:00",
        "ratings_before": {"alpha": 1500.0, "beta": 1500.0},
        "ratings_after": {"alpha": 1508.0, "beta": 1492.0},
        "pairing_results": results,
    }


def _pages(rnd):
    c = create_app(MemorySiteStore(rounds={DATE: rnd})).test_client()
    return [c.get("/"), c.get(f"/round/{DATE}")]


@pytest.mark.parametrize("bad", BAD, ids=range(len(BAD)))
def test_a_malformed_entry_is_skipped_and_the_rest_render(bad):
    for resp in _pages(_round([GOOD_AB, bad, GOOD_CD])):
        assert resp.status_code == 200
        body = resp.get_data(as_text=True)
        assert "alpha v beta" in body and "1.25 – 0.50" in body and "alpha wins" in body
        assert "gamma v delta" in body and "0.75 – 0.75" in body and "draw" in body
        assert "omega" not in body and "zeta" not in body


@pytest.mark.parametrize("results", [BAD, "alpha v beta", {"a": "alpha"}, 3, None, []])
def test_no_well_formed_entry_leaves_the_table_out(results):
    for resp in _pages(_round(results)):
        assert resp.status_code == 200
        body = resp.get_data(as_text=True)
        assert ">Pairing<" not in body and "<h2>Pairings</h2>" not in body
        assert "omega" not in body


def test_well_formed_rounds_render_as_before():
    for resp in _pages(_round([GOOD_AB, GOOD_CD])):
        body = resp.get_data(as_text=True)
        assert body.index("alpha v beta") < body.index("gamma v delta")
        assert ">Pairing<" in body


def test_pairing_rows_keeps_stored_order_and_entries():
    assert pairing_rows(_round([GOOD_CD, *BAD, GOOD_AB])) == [GOOD_CD, GOOD_AB]
    assert pairing_rows(None) == [] and pairing_rows("x") == [] and pairing_rows({}) == []


def test_head_to_head_counts_the_same_entries_the_pages_show():
    entries = [GOOD_AB, GOOD_CD, *BAD]
    counted = {(r["a"], r["b"]) for r in head_to_head([(DATE, _round(entries))]) if r["days"]}
    shown = {tuple(sorted((r["a"], r["b"]))) for r in pairing_rows(_round(entries))}
    assert counted == shown == {("alpha", "beta"), ("delta", "gamma")}
    assert all(pairing_result_ok(r) for r in [GOOD_AB, GOOD_CD])
    assert not any(pairing_result_ok(r) for r in BAD)
