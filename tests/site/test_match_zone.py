"""Backlog 28: the match page shows the zone of agreement and a deal's split of it."""

import re

import pytest

from league_site import create_app, match_zone, surplus
from league_site.store import MemorySiteStore

DATE = "2026-11-21"
ZONE = {
    "seller_reservation": 300,
    "seller_target": 450,
    "buyer_reservation": 400,
    "buyer_target": 250,
}
_MISSING = object()


def _m(price, outcome="deal", status="complete", values=ZONE) -> dict:
    m = {
        "date": DATE,
        "status": status,
        "scenario_id": "bike_sale",
        "seller": "a",
        "buyer": "b",
        "outcome": outcome,
        "price": price,
        "turns": [],
    }
    if values is not _MISSING:
        m["values"] = values
    return m


MID = f"{DATE}_bike_sale_a_b"


def _page(m: dict) -> str:
    store = MemorySiteStore(rounds={DATE: {"status": "complete"}}, matches={MID: m})
    resp = create_app(store).test_client().get(f"/round/{DATE}/match/{MID}")
    assert resp.status_code == 200
    return resp.get_data(as_text=True)


def _section(html: str) -> str | None:
    found = re.findall(r"<h2>Zone of agreement</h2>(.*?)<h2>Turns</h2>", html, re.S)
    return found[0] if found else None


def _rows(section: str) -> dict[str, list[str]]:
    rows = {}
    for row in re.findall(r"<tr><td>(seller|buyer)</td>(.*?)</tr>", section, re.S):
        rows[row[0]] = re.findall(r'<td class="num">([^<]*)</td>', row[1])
    return rows


def test_a_deal_inside_the_zone_shows_reservations_and_shares():
    section = _section(_page(_m(375)))
    assert section is not None
    assert _rows(section) == {"seller": ["300", "75%"], "buyer": ["400", "25%"]}
    assert "past the" not in section
    assert match_zone(_m(375)) == {
        "seller": 300,
        "buyer": 400,
        "zone": True,
        "shares": {"seller": 0.75, "buyer": 0.25, "past": None},
    }


@pytest.mark.parametrize(
    ("price", "side", "want"),
    [
        (280, "seller", {"seller": ["300", "0%"], "buyer": ["400", "100%"]}),
        (420, "buyer", {"seller": ["300", "100%"], "buyer": ["400", "0%"]}),
    ],
)
def test_a_deal_past_a_reservation_is_clamped_and_named(price, side, want):
    section = _section(_page(_m(price)))
    assert _rows(section) == want
    assert f"The price is past the {side}'s reservation" in section
    assert match_zone(_m(price))["shares"]["past"] == side


@pytest.mark.parametrize(
    "m",
    [
        _m(None, outcome="walk_away"),
        _m(350, outcome="turn_limit"),
        _m(350, status="error"),
        _m("375"),
        _m(True),
    ],
)
def test_no_deal_or_no_numeric_price_shows_reservations_without_shares(m):
    section = _section(_page(m))
    assert _rows(section) == {"seller": ["300"], "buyer": ["400"]}
    assert "Share of zone" not in section
    assert match_zone(m)["shares"] is None


@pytest.mark.parametrize("hi", [300, 250])
def test_reservations_with_no_zone_say_so_and_show_no_shares(hi):
    m = _m(300, values={"seller_reservation": 300, "buyer_reservation": hi})
    section = _section(_page(m))
    assert "No zone: the buyer's reservation isn't above the seller's" in section
    assert _rows(section) == {"seller": ["300"], "buyer": [str(hi)]}
    assert match_zone(m) == {"seller": 300, "buyer": hi, "zone": False, "shares": None}


@pytest.mark.parametrize(
    "values",
    [
        _MISSING,
        None,
        [300, 400],
        "300-400",
        {"seller_reservation": "300", "buyer_reservation": 400},
        {"seller_reservation": 300, "buyer_reservation": True},
        {"seller_reservation": 300},
    ],
)
def test_missing_or_malformed_values_show_no_section(values):
    m = _m(375, values=values)
    html = _page(m)
    assert _section(html) is None
    assert "Zone of agreement" not in html
    assert "<h2>Turns</h2>" in html
    assert match_zone(m) is None


def test_non_dict_match_has_no_zone():
    assert match_zone(None) is None
    assert match_zone("match") is None


@pytest.mark.parametrize("price", [375, 280, 420, 333])
def test_shares_match_surplus_for_a_single_deal(price):
    m = _m(price)
    shares = match_zone(m)["shares"]
    rows = {r["player"]: r["roles"] for r in surplus([(DATE, [m])])}
    assert shares["seller"] == pytest.approx(rows["a"]["seller"]["share"])
    assert shares["buyer"] == pytest.approx(rows["b"]["buyer"]["share"])
    assert (shares["past"] == "seller") == bool(rows["a"]["seller"]["past"])
    assert (shares["past"] == "buyer") == bool(rows["b"]["buyer"]["past"])


def test_the_rest_of_the_match_page_is_unchanged_and_unknowns_still_404():
    html = _page(_m(375))
    assert "<h1>bike_sale: a v b</h1>" in html
    assert f'<a href="/round/{DATE}">Round {DATE}</a>' in html
    assert "deal at 375" in html
    assert "No turns recorded for this match." in html
    assert html.index("<h2>Zone of agreement</h2>") < html.index("<h2>Turns</h2>")
    store = MemorySiteStore(rounds={DATE: {"status": "complete"}}, matches={MID: _m(375)})
    c = create_app(store).test_client()
    assert c.get(f"/round/{DATE}/match/{DATE}_nope").status_code == 404
    assert c.get(f"/round/2026-11-22/match/{MID}").status_code == 404
