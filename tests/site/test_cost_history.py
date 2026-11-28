"""Cost history (backlog item 14): `/costs`."""

import pytest

from league_site import SECURITY_HEADERS, cost_history, create_app, round_costs
from league_site.store import MemorySiteStore

# D0 predates per-match costs; D1 and D2 have them.
D0, D1, D2 = "2026-11-19", "2026-11-21", "2026-11-22"


def _c(usd, confirmed=True):
    return {"usd": usd, "confirmed": confirmed}


def _m(day, seller, buyer, costs=None, status="complete", outcome="deal"):
    m = {"date": day, "status": status, "seller": seller, "buyer": buyer, "outcome": outcome}
    if costs is not None:
        m["costs"] = costs
    return m


MATCHES = {
    f"{D0}_1": _m(D0, "a", "b"),
    # D1: a deal, a walk-away with one unconfirmed rate, and an error match that still cost.
    f"{D1}_1": _m(D1, "a", "b", {"a": _c(0.10), "b": _c(0.02)}),
    f"{D1}_2": _m(D1, "b", "a", {"a": _c(0.05), "b": _c(0.03, False)}, outcome="walk_away"),
    f"{D1}_3": _m(D1, "a", "b", {"a": _c(0.01), "b": _c(0.01)}, status="error", outcome=None),
    # D2: one good deal; the rest have a cost that doesn't read, no costs, or are malformed.
    f"{D2}_1": _m(D2, "a", "b", {"a": _c(0.20), "b": _c(0.04)}),
    f"{D2}_2": _m(D2, "b", "a", {"a": _c(0.50), "b": _c("0.1")}),
    f"{D2}_3": _m(D2, "a", "b", {"a": _c(0.50), "b": _c(-1.0)}),
    f"{D2}_4": _m(D2, "a", "b", {"a": _c(0.50), "b": "x"}),
    f"{D2}_5": _m(D2, "a", "b"),
    f"{D2}_6": {**_m(D2, "a", "b"), "costs": [0.5, 0.5]},
    f"{D2}_7": {**_m(D2, "a", "b"), "costs": {}},
}
ROUNDS = {d: {"status": "complete"} for d in (D0, D1, D2)}
RATINGS = {"ratings": {"a": 1510.0, "b": 1490.0, "c": 1500.0}, "as_of": D2}


def _store():
    return MemorySiteStore(rounds=ROUNDS, matches=MATCHES, ratings=RATINGS)


@pytest.fixture
def client():
    return create_app(_store()).test_client()


def _history():
    store = _store()
    days = [(d, store.matches(d)) for d in (D2, D1, D0)]
    return cost_history(days, RATINGS["ratings"].keys())


def _row(rows, player):
    return next(r for r in rows if r["player"] == player)


def test_day_totals_newest_first():
    d2, d1, d0 = _history()["days"]
    assert [d["date"] for d in (d2, d1, d0)] == [D2, D1, D0]
    assert _row(d1["rows"], "a") == {
        "player": "a",
        "usd": pytest.approx(0.16),
        "matches": 3,
        "confirmed": True,
    }
    assert _row(d1["rows"], "b") == {
        "player": "b",
        "usd": pytest.approx(0.06),
        "matches": 3,
        "confirmed": False,
    }
    assert d1["total"] == pytest.approx(0.22) and d1["confirmed"] is False
    assert d2["total"] == pytest.approx(0.24) and d2["confirmed"] is True


def test_a_match_whose_costs_dont_all_read_is_left_out():
    d2 = _history()["days"][0]
    # Only D2_1 counts: _2 to _4 have a cost that isn't a non-negative number, _5 to _7 none.
    assert _row(d2["rows"], "a")["usd"] == pytest.approx(0.20)
    assert _row(d2["rows"], "a")["matches"] == 1
    assert _row(d2["rows"], "b")["usd"] == pytest.approx(0.04)


def test_day_rows_match_the_round_page_for_well_formed_costs():
    store = _store()
    d1 = _history()["days"][1]
    expected = {r["player"]: r for r in round_costs(store.matches(D1))}
    for row in d1["rows"]:
        if row["player"] in expected:
            assert row == expected[row["player"]]


def test_a_round_with_no_costs_shows_none_and_adds_nothing():
    h = _history()
    d0 = h["days"][2]
    assert d0["total"] is None
    assert all(r["usd"] is None and r["matches"] == 0 for r in d0["rows"])
    assert h["total"] == pytest.approx(0.46)


def test_league_totals_and_cost_per_deal():
    league = _history()["league"]
    assert [r["player"] for r in league] == ["a", "b", "c"]
    a, b, c = league
    assert a == {
        "player": "a",
        "usd": pytest.approx(0.36),
        "matches": 4,
        "deals": 2,
        "per_deal": pytest.approx(0.18),
        "confirmed": True,
    }
    assert b["usd"] == pytest.approx(0.10) and b["deals"] == 2
    assert b["per_deal"] == pytest.approx(0.05) and b["confirmed"] is False
    assert c == {
        "player": "c",
        "usd": None,
        "matches": 0,
        "deals": 0,
        "per_deal": None,
        "confirmed": True,
    }
    assert _history()["unconfirmed"] is True


def test_no_deals_gives_no_cost_per_deal():
    h = cost_history([(D1, [_m(D1, "a", "b", {"a": _c(0.1), "b": _c(0.2)}, outcome="walk_away")])])
    assert [r["per_deal"] for r in h["league"]] == [None, None]
    assert h["league"][0]["usd"] == pytest.approx(0.1)


def test_no_days_and_non_dicts():
    assert cost_history([]) == {"days": [], "league": [], "total": None, "unconfirmed": False}
    h = cost_history([(D1, [None, "x", 3, {}])])
    assert h["days"] == [{"date": D1, "rows": [], "total": None, "confirmed": True}]
    assert h["total"] is None


def test_page_shows_the_totals(client):
    r = client.get("/costs")
    assert r.status_code == 200
    body = r.get_data(as_text=True)
    assert (
        '<tr><td>a</td><td class="num">4</td><td class="num">2</td>'
        '<td class="num">0.3600</td><td class="num">0.1800</td></tr>'
    ) in body
    assert (
        '<tr><td>b</td><td class="num">4</td><td class="num">2</td>'
        '<td class="num">0.1000 *</td><td class="num">0.0500 *</td></tr>'
    ) in body
    assert '<td class="num">0.4600</td>' in body
    assert (
        f'<tr><td><a href="/round/{D1}">{D1}</a></td><td>All models</td><td class="num"></td>'
        '<td class="num">0.2200 *</td></tr>'
    ) in body
    assert "use an unconfirmed rate" in body
    # Newest first.
    assert body.index(f'href="/round/{D2}"') < body.index(f'href="/round/{D1}"')


def test_no_costs_and_no_matches_show_dashes(client):
    body = client.get("/costs").get_data(as_text=True)
    dash = '<td class="num">—</td>'
    assert f"<tr><td>c</td>{dash * 4}</tr>" in body
    assert f'<tr><td><a href="/round/{D0}">{D0}</a></td><td>a</td>{dash * 2}</tr>' in body
    assert (
        f'<tr><td><a href="/round/{D0}">{D0}</a></td><td>All models</td><td class="num"></td>'
        f"{dash}</tr>"
    ) in body
    assert "0.0000" not in body


def test_reads_every_round_not_just_recent():
    rounds = {f"2026-10-{d:02d}": {"status": "complete"} for d in range(1, 31)}
    matches = {"2026-10-01_m": _m("2026-10-01", "old_a", "old_b", {"old_a": _c(0.1)})}
    body = create_app(MemorySiteStore(rounds=rounds, matches=matches)).test_client()
    assert "<td>old_a</td>" in body.get("/costs").get_data(as_text=True)


def test_renders_with_no_rounds():
    r = create_app(MemorySiteStore()).test_client().get("/costs")
    assert r.status_code == 200
    assert "No rounds yet" in r.get_data(as_text=True)


def test_escapes_model_ids():
    matches = {f"{D1}_x": _m(D1, "<i>a</i>", "b", {"<i>a</i>": _c(0.1), "b": _c(0.1)})}
    store = MemorySiteStore(rounds={D1: {"status": "complete"}}, matches=matches)
    body = create_app(store).test_client().get("/costs").get_data(as_text=True)
    assert "<i>a</i>" not in body and "&lt;i&gt;a&lt;/i&gt;" in body


def test_linked_from_the_index(client):
    assert 'href="/costs"' in client.get("/").get_data(as_text=True)


def test_headers_and_read_only(client):
    r = client.get("/costs")
    for name, value in SECURITY_HEADERS.items():
        assert r.headers[name] == value
    assert client.get("/costs?day=<script>").data == r.data
    assert client.head("/costs").status_code == 200
    assert client.post("/costs").status_code == 405
    assert "<script" not in r.get_data(as_text=True)
