"""Surplus split (backlog item 21): `/surplus`."""

import pytest

from league_site import SECURITY_HEADERS, create_app, surplus
from league_site.store import MemorySiteStore

D1, D2 = "2026-11-21", "2026-11-22"
ZONE = {
    "seller_reservation": 300,
    "seller_target": 450,
    "buyer_reservation": 400,
    "buyer_target": 250,
}


def _m(day, seller, buyer, price, outcome="deal", status="complete", values=ZONE):
    return {
        "date": day,
        "status": status,
        "seller": seller,
        "buyer": buyer,
        "outcome": outcome,
        "price": price,
        "values": values,
    }


MATCHES = {
    # D1: a sells to b at 375 (a keeps 75%), b sells to a at 325 (b keeps 25%), a walk-away,
    # and an error match that would otherwise count.
    f"{D1}_1": _m(D1, "a", "b", 375),
    f"{D1}_2": _m(D1, "b", "a", 325),
    f"{D1}_3": _m(D1, "a", "b", None, outcome="walk_away"),
    f"{D1}_4": _m(D1, "a", "b", 350, status="error"),
    # D2: a sells below its reservation (share 0, past it), b buys above its reservation from a
    # (share 0 for b, past it), a deal in a different zone, and malformed documents.
    f"{D2}_1": _m(D2, "a", "b", 280),
    f"{D2}_2": _m(D2, "a", "b", 420),
    f"{D2}_3": _m(
        D2, "b", "a", 50_000, values={"seller_reservation": 45_000, "buyer_reservation": 55_000}
    ),
    f"{D2}_4": _m(D2, "a", "b", "375"),
    f"{D2}_5": _m(D2, "a", "b", True),
    f"{D2}_6": _m(D2, "a", "b", 350, values=None),
    f"{D2}_7": _m(
        D2, "a", "b", 350, values={"seller_reservation": "300", "buyer_reservation": 400}
    ),
    f"{D2}_8": _m(D2, "a", "b", 350, values={"seller_reservation": 300, "buyer_reservation": True}),
    f"{D2}_9": _m(D2, "a", "b", 350, values={"seller_reservation": 400, "buyer_reservation": 400}),
    f"{D2}_10": _m(D2, "a", "a", 350),
    f"{D2}_11": _m(D2, "a", 7, 350),
    f"{D2}_12": _m(D2, "a", "b", 350, status="not_played"),
    f"{D2}_13": _m(D2, "a", "b", 350, outcome="turn_limit"),
}
ROUNDS = {d: {"status": "complete"} for d in (D1, D2)}
RATINGS = {"ratings": {"a": 1510.0, "b": 1490.0, "c": 1500.0}, "as_of": D2}


def _rows(matches=MATCHES):
    days = [(d, [m for k, m in matches.items() if k.startswith(d)]) for d in (D2, D1)]
    return surplus(days, RATINGS["ratings"].keys())


def _row(player):
    return next(r for r in _rows() if r["player"] == player)


def test_shares_over_two_days():
    a = _row("a")["roles"]
    # a as seller: 375 (0.75), 280 (below the zone: 0), 420 (above it: 1).
    assert a["seller"]["deals"] == 3
    assert a["seller"]["share"] == pytest.approx((0.75 + 0 + 1) / 3)
    # a as buyer: 325 from b (keeps 0.75), 50,000 in 45,000-55,000 (keeps 0.5).
    assert a["buyer"]["deals"] == 2
    assert a["buyer"]["share"] == pytest.approx((0.75 + 0.5) / 2)
    assert a["overall"]["deals"] == 5
    assert a["overall"]["share"] == pytest.approx((0.75 + 0 + 1 + 0.75 + 0.5) / 5)


def test_shares_sum_to_one_per_deal():
    b = _row("b")["roles"]
    assert b["buyer"]["share"] == pytest.approx((0.25 + 1 + 0) / 3)
    assert b["seller"]["share"] == pytest.approx((0.25 + 0.5) / 2)


def test_past_reservation_counts():
    a, b = _row("a")["roles"], _row("b")["roles"]
    # a sold at 280, below its 300 reservation; b bought at 420, above its 400 maximum.
    assert (a["seller"]["past"], a["buyer"]["past"], a["overall"]["past"]) == (1, 0, 1)
    assert (b["seller"]["past"], b["buyer"]["past"], b["overall"]["past"]) == (0, 1, 1)


def test_rated_model_without_deals_has_no_share():
    c = _row("c")["roles"]
    for role in ("seller", "buyer", "overall"):
        assert c[role] == {"deals": 0, "share": None, "past": 0}


def test_only_well_formed_complete_deals_count():
    assert [r["player"] for r in _rows()] == ["a", "b", "c"]
    assert sum(r["roles"]["overall"]["deals"] for r in _rows()) == 10  # 5 deals, two sides each


def test_non_dict_document_is_skipped():
    rows = surplus([(D1, ["not a match", None, _m(D1, "a", "b", 375)])], ())
    assert [r["player"] for r in rows] == ["a", "b"]
    assert rows[0]["roles"]["seller"]["deals"] == 1


def test_unrated_player_in_a_deal_gets_a_row():
    rows = _rows({f"{D1}_1": _m(D1, "z", "a", 350)})
    assert [r["player"] for r in rows] == ["a", "b", "c", "z"]
    z = next(r for r in rows if r["player"] == "z")["roles"]
    assert z["seller"]["share"] == pytest.approx(0.5)


@pytest.fixture
def client():
    store = MemorySiteStore(rounds=ROUNDS, matches=MATCHES, ratings=RATINGS)
    return create_app(store).test_client()


def test_page_shows_rows(client):
    r = client.get("/surplus")
    assert r.status_code == 200
    for k, v in SECURITY_HEADERS.items():
        assert r.headers[k] == v
    body = r.get_data(as_text=True)
    assert "<h1>Surplus split</h1>" in body
    a_row = next(line for line in body.splitlines() if line.startswith("<tr><td>a</td>"))
    # seller 3 deals at 58%, 1 past; buyer 2 at 62%, 0 past; overall 5 at 60%, 1 past.
    assert '<td class="num">3</td><td class="num">58%</td><td class="num">1</td>' in a_row
    assert '<td class="num">2</td><td class="num">62%</td><td class="num">0</td>' in a_row
    assert '<td class="num">5</td><td class="num">60%</td><td class="num">1</td>' in a_row
    c_row = next(line for line in body.splitlines() if line.startswith("<tr><td>c</td>"))
    assert c_row.count("—") == 3


def test_page_with_no_rounds():
    r = create_app(MemorySiteStore()).test_client().get("/surplus")
    assert r.status_code == 200
    assert "No rounds yet" in r.get_data(as_text=True)


def test_linked_from_index(client):
    assert 'href="/surplus"' in client.get("/").get_data(as_text=True)


def test_escapes_player_names():
    matches = {f"{D1}_1": _m(D1, "<b>x</b>", "a", 350)}
    store = MemorySiteStore(rounds=ROUNDS, matches=matches, ratings=RATINGS)
    body = create_app(store).test_client().get("/surplus").get_data(as_text=True)
    assert "<b>x</b>" not in body
    assert "&lt;b&gt;x&lt;/b&gt;" in body


def test_post_is_refused(client):
    assert client.post("/surplus").status_code == 405
