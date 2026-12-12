"""Backlog 26: `/model/<name>` shows the model's rating before and after each stored round."""

import re

import pytest

from league_site import ELO_START, create_app, model_rating_days
from league_site.store import MemorySiteStore

RATINGS = {"ratings": {"alpha": 1512.5, "beta": 1487.5, "gamma": 1500.0}}


def _round(date, before, after):
    rnd = {
        "status": "complete",
        "finished_at": f"{date}T20:30:00+00:00",
        "pairing_results": [],
    }
    if before is not None:
        rnd["ratings_before"] = before
    if after is not None:
        rnd["ratings_after"] = after
    return rnd


ROUNDS = {
    # alpha's first day: no ratings_before entry, so it starts at ELO_START.
    "2026-11-10": _round("2026-11-10", {}, {"alpha": 1510.0, "beta": 1490.0}),
    # A malformed ratings_before entry for alpha counts as missing.
    "2026-11-11": _round(
        "2026-11-11", {"alpha": True, "beta": 1490.0}, {"alpha": 1504.0, "beta": 1496.0}
    ),
    # alpha has no rating this day (it sat out): no row for alpha, a row for beta.
    "2026-11-12": _round("2026-11-12", {"beta": 1496.0}, {"beta": 1487.5, "gamma": 1500.0}),
    # A running round with no ratings_after gives no row.
    "2026-11-13": _round("2026-11-13", {"alpha": 1504.0}, None),
    # ratings_after that isn't a dict gives no row.
    "2026-11-14": _round("2026-11-14", {"alpha": 1504.0}, ["alpha", 1520.0]),
    # A normal day with both sides well-formed.
    "2026-11-15": _round("2026-11-15", {"alpha": 1504.0}, {"alpha": 1512.5}),
    # A malformed round ID is never a row.
    "2026-11-1x": _round("2026-11-1x", {"alpha": 1512.5}, {"alpha": 1600.0}),
}


def _client(rounds=ROUNDS, ratings=RATINGS):
    return create_app(MemorySiteStore(rounds=rounds, ratings=ratings)).test_client()


def test_rows_newest_first_with_before_after_and_change():
    rows = model_rating_days("alpha", list(ROUNDS.items()))
    assert rows == [
        {"date": "2026-11-15", "before": 1504.0, "after": 1512.5, "change": 8.5},
        {"date": "2026-11-11", "before": ELO_START, "after": 1504.0, "change": 4.0},
        {"date": "2026-11-10", "before": ELO_START, "after": 1510.0, "change": 10.0},
    ]


def test_a_day_the_model_sat_out_is_left_out_for_it_only():
    rows = model_rating_days("beta", list(ROUNDS.items()))
    assert [r["date"] for r in rows] == ["2026-11-12", "2026-11-11", "2026-11-10"]
    assert rows[0]["change"] == pytest.approx(-8.5)
    assert rows[2]["before"] == ELO_START


def test_odd_round_documents_give_no_row():
    rounds = [("2026-11-10", None), ("2026-11-11", "junk"), ("2026-11-12", {})]
    assert model_rating_days("alpha", rounds) == []


def _table(html: str) -> list[list[str]]:
    section = html.split("<h2>Rating by day</h2>", 1)[1].split("<h2>", 1)[0]
    rows = re.findall(r"<tr>(.*?)</tr>", section, re.S)
    return [
        [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        for row in rows[1:]  # skip the header row
    ]


def test_model_page_shows_the_rows_linked_to_their_rounds():
    r = _client().get("/model/alpha")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert _table(html) == [
        ["2026-11-15", "1504.0", "1512.5", "+8.5"],
        ["2026-11-11", "1500.0", "1504.0", "+4.0"],
        ["2026-11-10", "1500.0", "1510.0", "+10.0"],
    ]
    section = html.split("<h2>Rating by day</h2>", 1)[1].split("<h2>", 1)[0]
    assert re.findall(r'<a href="(/round/[^"]+)">', section) == [
        "/round/2026-11-15",
        "/round/2026-11-11",
        "/round/2026-11-10",
    ]
    assert "2026-11-1x" not in section
    assert '<th scope="col">Round</th>' in section


@pytest.mark.parametrize("date", ["2026-11-10", "2026-11-11", "2026-11-12"])
def test_each_row_matches_the_round_page(date):
    client = _client()
    model_rows = {
        row[0]: row[1:] for row in _table(client.get("/model/beta").get_data(as_text=True))
    }
    round_html = client.get(f"/round/{date}").get_data(as_text=True)
    m = re.search(
        r"<tr><td>beta</td><td class=\"num\">([^<]+)</td><td class=\"num\">([^<]+)</td>"
        r"<td class=\"num[^\"]*\">([^<]+)</td></tr>",
        round_html,
    )
    assert m is not None
    assert model_rows[date] == list(m.groups())


def test_a_rated_model_with_no_rated_rounds_shows_a_note():
    rounds = {"2026-11-10": _round("2026-11-10", {}, {"beta": 1490.0})}
    html = _client(rounds=rounds).get("/model/alpha").get_data(as_text=True)
    section = html.split("<h2>Rating by day</h2>", 1)[1].split("<h2>", 1)[0]
    assert "<table>" not in section
    assert "No rated rounds stored for this model." in section


def test_unrated_and_unknown_models_still_404():
    client = _client()
    assert client.get("/model/omega").status_code == 404
    assert client.get("/model/nobody").status_code == 404
