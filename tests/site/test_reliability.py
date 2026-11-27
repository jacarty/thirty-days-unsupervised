"""Reliability history (backlog item 13): `/reliability`."""

import pytest

from league_site import SECURITY_HEADERS, create_app, reliability
from league_site.store import MemorySiteStore

D1, D2 = "2026-11-20", "2026-11-21"


def _m(day, seller, buyer, status="complete", malformed=None, forfeits=None, **extra):
    return {
        "date": day,
        "status": status,
        "scenario_id": "bike_sale",
        "seller": seller,
        "buyer": buyer,
        "malformed": malformed if malformed is not None else {seller: 0, buyer: 0},
        "forfeits": forfeits if forfeits is not None else {seller: 0, buyer: 0},
        **extra,
    }


MATCHES = {
    # D1: two complete matches, one with a malformed reply and a forfeit from a, and an error
    # that names b.
    f"{D1}_1": _m(D1, "a", "b", malformed={"a": 2, "b": 0}, forfeits={"a": 1, "b": 0}),
    f"{D1}_2": _m(D1, "b", "a", malformed={"a": 0, "b": 1}),
    f"{D1}_3": _m(D1, "a", "b", status="error", error_class="timeout", error_player="b"),
    # D2: an error with no error_player (a provider marked down), one naming a model outside the
    # match, a not_played match and malformed documents.
    f"{D2}_1": _m(D2, "a", "b"),
    f"{D2}_2": {**_m(D2, "b", "a", status="error"), "error_class": "provider_down"},
    f"{D2}_3": _m(D2, "a", "b", status="error", error_class="deadline", error_player="c"),
    f"{D2}_4": {"date": D2, "status": "not_played", "seller": "a", "buyer": "b"},
    f"{D2}_5": {"date": D2, "status": "complete", "seller": "a"},
    f"{D2}_6": _m(D2, "a", "a"),
    f"{D2}_7": _m(D2, "a", "b", status="exploded"),
    f"{D2}_8": _m(D2, "a", "b", malformed={"a": "3", "b": True}, forfeits=[1, 2]),
}
ROUNDS = {D1: {"status": "complete"}, D2: {"status": "complete"}}
RATINGS = {"ratings": {"a": 1510.0, "b": 1490.0, "c": 1500.0}, "as_of": D2}


def _store():
    return MemorySiteStore(rounds=ROUNDS, matches=MATCHES, ratings=RATINGS)


@pytest.fixture
def client():
    return create_app(_store()).test_client()


def _days():
    store = _store()
    return reliability([(d, store.matches(d)) for d in (D2, D1)], RATINGS["ratings"].keys())


def _row(day, player):
    return next(r for r in day["rows"] if r["player"] == player)


def test_counts_over_two_days_newest_first():
    d2, d1 = _days()
    assert (d2["date"], d1["date"]) == (D2, D1)
    assert _row(d1, "a") == {
        "player": "a",
        "scheduled": 3,
        "complete": 2,
        "errors": 0,
        "malformed": 2,
        "forfeits": 1,
    }
    assert _row(d1, "b") == {
        "player": "b",
        "scheduled": 3,
        "complete": 2,
        "errors": 1,
        "malformed": 1,
        "forfeits": 0,
    }
    assert d1["unattributed"] == 0


def test_errors_naming_neither_player_are_unattributed():
    d2, _d1 = _days()
    # D2_2 has no error_player; D2_3 names c, who isn't in the match. Neither counts against a
    # or b, nor against c.
    assert d2["unattributed"] == 2
    assert [_row(d2, p)["errors"] for p in ("a", "b", "c")] == [0, 0, 0]


def test_not_played_is_scheduled_only_and_odd_documents_are_skipped():
    d2, _d1 = _days()
    # D2_1, _2, _3, _4 and _8 count; _5 (one player), _6 (same player) and _7 (unknown status)
    # don't. _8's counts aren't whole numbers or a dict, so they read as 0.
    for p in ("a", "b"):
        assert _row(d2, p) == {
            "player": p,
            "scheduled": 5,
            "complete": 2,
            "errors": 0,
            "malformed": 0,
            "forfeits": 0,
        }


def test_every_player_gets_a_row_every_day():
    for day in _days():
        assert [r["player"] for r in day["rows"]] == ["a", "b", "c"]
        assert _row(day, "c")["scheduled"] == 0
    # A player seen only on one day still gets a row on the other.
    days = reliability([(D2, [_m(D2, "x", "y")]), (D1, [_m(D1, "a", "b")])])
    assert [[r["player"] for r in d["rows"]] for d in days] == [["a", "b", "x", "y"]] * 2


def test_no_days_and_non_dicts():
    assert reliability([]) == []
    assert reliability([(D1, [None, "x", 3, {}])]) == [{"date": D1, "unattributed": 0, "rows": []}]


def test_page_shows_the_counts(client):
    r = client.get("/reliability")
    assert r.status_code == 200
    body = r.get_data(as_text=True)
    assert (
        f'<tr><td><a href="/round/{D1}">{D1}</a></td><td>a</td><td class="num">3</td>'
        '<td class="num">2</td><td class="num">0</td><td class="num">2</td>'
        '<td class="num">1</td></tr>'
    ) in body
    assert (
        f'<tr><td><a href="/round/{D1}">{D1}</a></td><td>b</td><td class="num">3</td>'
        '<td class="num">2</td><td class="num">1</td><td class="num">1</td>'
        '<td class="num">0</td></tr>'
    ) in body
    # Newest first.
    assert body.index(f'href="/round/{D2}"') < body.index(f'href="/round/{D1}"')
    assert f'<li><a href="/round/{D2}">{D2}</a>: 2</li>' in body
    assert f'href="/round/{D1}">{D1}</a>: ' not in body


def test_a_model_with_no_matches_shows_dashes(client):
    body = client.get("/reliability").get_data(as_text=True)
    dashes = '<td class="num">—</td>' * 5
    assert f'<tr><td><a href="/round/{D1}">{D1}</a></td><td>c</td>{dashes}</tr>' in body


def test_reads_every_round_not_just_recent():
    rounds = {f"2026-10-{d:02d}": {"status": "complete"} for d in range(1, 31)}
    matches = {"2026-10-01_m": _m("2026-10-01", "old_a", "old_b")}
    body = create_app(MemorySiteStore(rounds=rounds, matches=matches)).test_client()
    assert "<td>old_a</td>" in body.get("/reliability").get_data(as_text=True)


def test_renders_with_no_rounds():
    r = create_app(MemorySiteStore()).test_client().get("/reliability")
    assert r.status_code == 200
    assert "No rounds yet" in r.get_data(as_text=True)


def test_escapes_model_ids():
    matches = {f"{D1}_x": _m(D1, "<i>a</i>", "b")}
    store = MemorySiteStore(rounds={D1: {"status": "complete"}}, matches=matches)
    body = create_app(store).test_client().get("/reliability").get_data(as_text=True)
    assert "<i>a</i>" not in body and "&lt;i&gt;a&lt;/i&gt;" in body


def test_linked_from_the_index(client):
    assert 'href="/reliability"' in client.get("/").get_data(as_text=True)


def test_headers_and_read_only(client):
    r = client.get("/reliability")
    for name, value in SECURITY_HEADERS.items():
        assert r.headers[name] == value
    assert client.get("/reliability?day=<script>").data == r.data
    assert client.head("/reliability").status_code == 200
    assert client.post("/reliability").status_code == 405
    assert "<script" not in r.get_data(as_text=True)
