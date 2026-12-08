"""Opening anchors (backlog item 22): `/anchors`."""

import pytest

from league_site import SECURITY_HEADERS, anchors, create_app
from league_site.store import MemorySiteStore

D1, D2 = "2026-11-21", "2026-11-22"
# The zone runs 300-400, so one width is 100.
ZONE = {
    "seller_reservation": 300,
    "seller_target": 450,
    "buyer_reservation": 400,
    "buyer_target": 250,
}


def _t(player, action, price=None, forfeited=False):
    return {"player": player, "action": action, "price": price, "forfeited": forfeited}


def _m(day, seller, buyer, turns, outcome="deal", price=None, status="complete", values=ZONE):
    return {
        "date": day,
        "status": status,
        "seller": seller,
        "buyer": buyer,
        "outcome": outcome,
        "price": price,
        "values": values,
        "turns": turns,
    }


MATCHES = {
    # D1: a sells to b. a opens at 450 (1.5, past b's 400), b at 250 (1.5, past a's 300);
    # a deal at 375: a concedes 0.75, b 1.25.
    f"{D1}_1": _m(
        D1,
        "a",
        "b",
        [
            _t("a", "offer", 450),
            _t("b", "offer", 250),
            _t("a", "offer", 375),
            _t("b", "accept", 375),
        ],
        price=375,
    ),
    # b sells to a; b's first turn is forfeited, so its opening is its second offer (380:
    # 0.8); a opens at 320 (0.8). A walk-away: openings count, concessions don't.
    f"{D1}_2": _m(
        D1,
        "b",
        "a",
        [
            _t("b", None, forfeited=True),
            _t("a", "offer", 320),
            _t("b", "offer", 380),
            _t("a", "walk_away"),
        ],
        outcome="walk_away",
    ),
    # An error match that would otherwise count.
    f"{D1}_3": _m(D1, "a", "b", [_t("a", "offer", 999)], status="error"),
    # D2: a sells to b; a's opening is 350 (0.5) after a malformed non-dict turn and a
    # boolean price; b accepts at once, so b has no opening; a concedes 0.
    f"{D2}_1": _m(
        D2,
        "a",
        "b",
        ["junk", _t("a", "offer", True), _t("a", "offer", 350), _t("b", "accept", 350)],
        price=350,
    ),
    # A turn-limit match in another zone (45,000-55,000): a sells, opens at 40,000 (-0.5,
    # below its own reservation); b buys, opens at 60,000 (-0.5, above its own).
    f"{D2}_2": _m(
        D2,
        "a",
        "b",
        [_t("a", "offer", 40_000), _t("b", "offer", 60_000)],
        outcome="turn_limit",
        values={"seller_reservation": 45_000, "buyer_reservation": 55_000},
    ),
    # Malformed documents, each skipped.
    f"{D2}_3": _m(D2, "a", "b", None),
    f"{D2}_4": _m(D2, "a", "b", "turns"),
    f"{D2}_5": _m(D2, "a", "b", [_t("a", "offer", 350)], values=None),
    f"{D2}_6": _m(
        D2,
        "a",
        "b",
        [_t("a", "offer", 350)],
        values={"seller_reservation": "300", "buyer_reservation": 400},
    ),
    f"{D2}_7": _m(
        D2,
        "a",
        "b",
        [_t("a", "offer", 350)],
        values={"seller_reservation": 300, "buyer_reservation": True},
    ),
    f"{D2}_8": _m(
        D2,
        "a",
        "b",
        [_t("a", "offer", 350)],
        values={"seller_reservation": 400, "buyer_reservation": 400},
    ),
    f"{D2}_9": _m(D2, "a", "a", [_t("a", "offer", 350)]),
    f"{D2}_10": _m(D2, "a", 7, [_t("a", "offer", 350)]),
    f"{D2}_11": _m(D2, "a", "b", [_t("a", "offer", 350)], status="not_played"),
}
ROUNDS = {d: {"status": "complete"} for d in (D1, D2)}
RATINGS = {"ratings": {"a": 1510.0, "b": 1490.0, "c": 1500.0}, "as_of": D2}


def _rows(matches=MATCHES):
    days = [(d, [m for k, m in matches.items() if k.startswith(d)]) for d in (D2, D1)]
    return anchors(days, RATINGS["ratings"].keys())


def _row(player):
    return next(r for r in _rows() if r["player"] == player)["roles"]


def test_opening_positions_over_two_days():
    a, b = _row("a"), _row("b")
    # a as seller: 450 (1.5), 350 (0.5), 40,000 (-0.5).
    assert a["seller"]["openings"] == 3
    assert a["seller"]["position"] == pytest.approx((1.5 + 0.5 - 0.5) / 3)
    # a as buyer: 320 (0.8).
    assert a["buyer"]["openings"] == 1
    assert a["buyer"]["position"] == pytest.approx(0.8)
    # b as buyer: 250 (1.5), 60,000 (-0.5); no opening in D2_1.
    assert b["buyer"]["openings"] == 2
    assert b["buyer"]["position"] == pytest.approx(0.5)
    # b as seller: forfeited first turn, then 380 (0.8).
    assert b["seller"]["openings"] == 1
    assert b["seller"]["position"] == pytest.approx(0.8)


def test_past_other_sides_reservation():
    a, b = _row("a"), _row("b")
    assert (a["seller"]["past"], a["buyer"]["past"]) == (1, 0)
    assert (b["seller"]["past"], b["buyer"]["past"]) == (0, 1)


def test_concessions_in_deals_only():
    a, b = _row("a"), _row("b")
    # a sold at 375 from 450 (0.75) and at 350 from 350 (0).
    assert a["seller"]["deals"] == 2
    assert a["seller"]["concession"] == pytest.approx(0.375)
    # b bought at 375 from 250 (1.25); in D2_1 it made no offer.
    assert b["buyer"]["deals"] == 1
    assert b["buyer"]["concession"] == pytest.approx(1.25)
    # The walk-away gives neither side a concession.
    assert (a["buyer"]["deals"], a["buyer"]["concession"]) == (0, None)
    assert (b["seller"]["deals"], b["seller"]["concession"]) == (0, None)


def test_rated_model_without_matches_shows_none():
    c = _row("c")
    for role in ("seller", "buyer"):
        assert c[role] == {
            "openings": 0,
            "position": None,
            "past": 0,
            "deals": 0,
            "concession": None,
        }


def test_only_well_formed_complete_matches_count():
    assert [r["player"] for r in _rows()] == ["a", "b", "c"]
    total = sum(r["roles"][role]["openings"] for r in _rows() for role in ("seller", "buyer"))
    assert total == 7


def test_non_dict_document_is_skipped():
    m = _m(D1, "a", "b", [_t("a", "offer", 350)], outcome="turn_limit")
    rows = anchors([(D1, ["not a match", None, m])], ())
    assert [r["player"] for r in rows] == ["a", "b"]
    assert rows[0]["roles"]["seller"]["openings"] == 1


def test_deal_without_numeric_price_has_no_concession():
    m = _m(D1, "a", "b", [_t("a", "offer", 350), _t("b", "accept", 350)], price="350")
    a = anchors([(D1, [m])], ())[0]["roles"]["seller"]
    assert (a["openings"], a["deals"], a["concession"]) == (1, 0, None)


def test_unrated_player_gets_a_row():
    rows = _rows({f"{D1}_1": _m(D1, "z", "a", [_t("z", "offer", 400)], outcome="turn_limit")})
    assert [r["player"] for r in rows] == ["a", "b", "c", "z"]


@pytest.fixture
def client():
    store = MemorySiteStore(rounds=ROUNDS, matches=MATCHES, ratings=RATINGS)
    return create_app(store).test_client()


def test_page_shows_rows(client):
    r = client.get("/anchors")
    assert r.status_code == 200
    for k, v in SECURITY_HEADERS.items():
        assert r.headers[k] == v
    body = r.get_data(as_text=True)
    assert "<h1>Opening anchors</h1>" in body
    a_row = next(line for line in body.splitlines() if line.startswith("<tr><td>a</td>"))
    # seller: 3 openings at 50%, 1 past, 2 deals at 38%; buyer: 1 at 80%, 0 past, 0 deals.
    seller = '<td class="num">3</td><td class="num">50%</td><td class="num">1</td>'
    assert seller + '<td class="num">2</td><td class="num">38%</td>' in a_row
    buyer = '<td class="num">1</td><td class="num">80%</td><td class="num">0</td>'
    assert buyer + '<td class="num">0</td><td class="num">—</td>' in a_row
    c_row = next(line for line in body.splitlines() if line.startswith("<tr><td>c</td>"))
    assert c_row.count("—") == 4


def test_page_with_no_rounds():
    r = create_app(MemorySiteStore()).test_client().get("/anchors")
    assert r.status_code == 200
    assert "No rounds yet" in r.get_data(as_text=True)


def test_linked_from_index(client):
    assert 'href="/anchors"' in client.get("/").get_data(as_text=True)


def test_escapes_player_names():
    matches = {f"{D1}_1": _m(D1, "<b>x</b>", "a", [_t("<b>x</b>", "offer", 350)])}
    store = MemorySiteStore(rounds=ROUNDS, matches=matches, ratings=RATINGS)
    body = create_app(store).test_client().get("/anchors").get_data(as_text=True)
    assert "<b>x</b>" not in body
    assert "&lt;b&gt;x&lt;/b&gt;" in body


def test_post_is_refused(client):
    assert client.post("/anchors").status_code == 405
