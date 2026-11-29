"""Token and latency history (backlog item 15): `/usage`."""

import pytest

from league_site import SECURITY_HEADERS, create_app, percentile, usage_history
from league_site.store import MemorySiteStore

D1, D2 = "2026-11-21", "2026-11-22"


def _t(calls, inp, out, reasoning=0):
    return {"calls": calls, "input": inp, "output": out, "reasoning": reasoning}


def _m(day, seller, buyer, tokens=None, latency=None, status="complete"):
    m = {"date": day, "status": status, "seller": seller, "buyer": buyer, "outcome": "deal"}
    if tokens is not None:
        m["tokens"] = tokens
    if latency is not None:
        m["latency_ms"] = latency
    return m


MATCHES = {
    # D1: a complete match, and an error match whose calls still count.
    f"{D1}_1": _m(
        D1,
        "a",
        "b",
        {"a": _t(3, 300, 60, 40), "b": _t(3, 200, 30)},
        {"a": [100, 300, 200], "b": [50, 60, 70]},
    ),
    f"{D1}_2": _m(
        D1,
        "b",
        "a",
        {"a": _t(1, 100, 40, 20), "b": _t(1, 50, 10)},
        {"a": [400], "b": [80]},
        status="error",
    ),
    # D2: one good match; the rest have odd counts, odd latencies, or are malformed.
    f"{D2}_1": _m(
        D2, "a", "b", {"a": _t(2, 200, 100, 50), "b": _t(2, 100, 20)}, {"a": [10, 20], "b": [5, 15]}
    ),
    f"{D2}_2": _m(
        D2,
        "a",
        "b",
        {"a": {"calls": "2", "input": -5, "output": True, "reasoning": 1.5}, "b": "x"},
        {"a": ["9", -1, True, 2.5, 30], "b": "x"},
    ),
    f"{D2}_3": {**_m(D2, "a", "b", {"a": _t(9, 9, 9)}), "status": "running"},
    f"{D2}_4": _m(D2, "a", "a", {"a": _t(9, 9, 9)}),
    f"{D2}_5": {"date": D2, "status": "complete", "tokens": {"a": _t(9, 9, 9)}},
    f"{D2}_6": {**_m(D2, "a", "b"), "tokens": [1, 2], "latency_ms": [1, 2]},
    f"{D2}_7": _m(D2, "b", "a", status="not_played"),
}
ROUNDS = {d: {"status": "complete"} for d in (D1, D2)}
RATINGS = {"ratings": {"a": 1510.0, "b": 1490.0, "c": 1500.0}, "as_of": D2}


def _store():
    return MemorySiteStore(rounds=ROUNDS, matches=MATCHES, ratings=RATINGS)


@pytest.fixture
def client():
    return create_app(_store()).test_client()


def _history():
    store = _store()
    return usage_history([(d, store.matches(d)) for d in (D2, D1)], RATINGS["ratings"].keys())


def _row(rows, player):
    return next(r for r in rows if r["player"] == player)


def test_day_totals_newest_first_with_error_matches_counted():
    d2, d1 = _history()["days"]
    assert [d2["date"], d1["date"]] == [D2, D1]
    assert _row(d1["rows"], "a") == {
        "player": "a",
        "calls": 4,
        "input": 400,
        "output": 100,
        "reasoning": 60,
        "p50": 200,
        "p95": 400,
    }
    assert _row(d1["rows"], "b") == {
        "player": "b",
        "calls": 4,
        "input": 250,
        "output": 40,
        "reasoning": 0,
        "p50": 60,
        "p95": 80,
    }


def test_odd_counts_and_latencies_are_ignored_not_summed():
    d2 = _history()["days"][0]
    # Only D2_1's counts read; D2_2's latencies add only its one whole number, 30.
    assert _row(d2["rows"], "a") == {
        "player": "a",
        "calls": 2,
        "input": 200,
        "output": 100,
        "reasoning": 50,
        "p50": 20,
        "p95": 30,
    }
    assert _row(d2["rows"], "b")["calls"] == 2 and _row(d2["rows"], "b")["p95"] == 15


def test_a_model_with_no_calls_has_an_empty_row():
    for day in _history()["days"]:
        assert _row(day["rows"], "c") == {
            "player": "c",
            "calls": 0,
            "input": 0,
            "output": 0,
            "reasoning": 0,
            "p50": None,
            "p95": None,
        }


def test_league_totals_share_per_call_and_percentiles():
    a, b, c = _history()["league"]
    assert a["calls"] == 6 and a["input"] == 600 and a["output"] == 200 and a["reasoning"] == 110
    assert a["reasoning_share"] == pytest.approx(0.55)
    assert a["per_call"] == pytest.approx(800 / 6)
    # a's samples: 100, 300, 200, 400, 10, 20, 30.
    assert (a["p50"], a["p95"]) == (100, 400)
    assert b["reasoning_share"] == 0 and b["per_call"] == pytest.approx(410 / 6)
    assert (b["p50"], b["p95"]) == (50, 80)
    assert c["reasoning_share"] is None and c["per_call"] is None and c["p50"] is None


def test_no_output_gives_no_share():
    h = usage_history([(D1, [_m(D1, "a", "b", {"a": _t(1, 10, 0), "b": _t(0, 0, 0)})])])
    a, b = h["league"]
    assert a["reasoning_share"] is None and a["per_call"] == 10
    assert b["per_call"] is None


def test_no_days_and_non_dicts():
    assert usage_history([]) == {"days": [], "league": []}
    assert usage_history([(D1, [None, "x", 3, {}])]) == {
        "days": [{"date": D1, "rows": []}],
        "league": [],
    }


@pytest.mark.parametrize(
    "samples", [[], [5], [3, 1, 2], list(range(1, 21)), [7, 7, 1, 9, 100, 2, 3]]
)
@pytest.mark.parametrize("q", [50, 95, 100, 1])
def test_percentile_matches_telemetrys(samples, q):
    from arena.aggregates import percentile as arena_percentile

    assert percentile(samples, q) == arena_percentile(samples, q)


def test_page_shows_rows_and_dashes(client):
    r = client.get("/usage")
    assert r.status_code == 200
    for k, v in SECURITY_HEADERS.items():
        assert r.headers[k] == v
    body = r.get_data(as_text=True)
    assert "<h1>Usage</h1>" in body
    assert f'<a href="/round/{D1}">{D1}</a>' in body
    assert '<td>c</td><td class="num">—</td>' in body
    assert '<td class="num">55%</td>' in body
    assert body.index(D2) < body.index(D1)


def test_page_with_no_rounds():
    r = create_app(MemorySiteStore()).test_client().get("/usage")
    assert r.status_code == 200
    assert "No rounds yet" in r.get_data(as_text=True)


def test_linked_from_the_index(client):
    assert 'href="/usage"' in client.get("/").get_data(as_text=True)


def test_get_and_head_only(client):
    assert client.post("/usage").status_code == 405
    assert client.head("/usage").status_code == 200
