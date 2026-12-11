"""Backlog 25: the league table on `/` shows each model's won, drawn and lost pairing days."""

import re

from league_site import create_app, league_records, model_profile
from league_site.store import MemorySiteStore

RATINGS = {"ratings": {"alpha": 1520.0, "beta": 1490.0, "gamma": 1500.0, "delta": 1480.0}}


def _result(a, b, score_a, ta=1.5, tb=1.0):
    return {"a": a, "b": b, "total_a": ta, "total_b": tb, "score_a": score_a}


def _round(date, results):
    return {
        "status": "complete",
        "finished_at": f"{date}T20:30:00+00:00",
        "ratings_before": {},
        "ratings_after": {},
        "pairing_results": results,
    }


ROUNDS = {
    "2026-11-10": _round(
        "2026-11-10",
        [
            _result("alpha", "beta", 1),
            _result("alpha", "gamma", 0.5),
            _result("beta", "gamma", 0),
            # An unrated model in the results: counts for gamma, never gets a row.
            _result("gamma", "omega", 1),
            # Malformed results are skipped.
            _result("alpha", "alpha", 1),
            _result("alpha", "beta", 0.25),
            {"a": "alpha", "b": "beta", "total_a": True, "total_b": 1.0, "score_a": 1},
            "junk",
        ],
    ),
    "2026-11-11": _round(
        "2026-11-11",
        [
            # Stored as b v a: alpha loses to beta.
            _result("beta", "alpha", 1),
            _result("gamma", "alpha", 0.5),
            _result("gamma", "beta", 1),
        ],
    ),
    # No pairing_results list: counts for nothing.
    "2026-11-12": {**_round("2026-11-12", []), "pairing_results": "junk"},
}

WANT = {
    "alpha": {"won": 1, "drawn": 2, "lost": 1},
    "beta": {"won": 1, "drawn": 0, "lost": 3},
    "gamma": {"won": 3, "drawn": 2, "lost": 0},
    "delta": {"won": 0, "drawn": 0, "lost": 0},
}


def _rounds():
    return sorted(ROUNDS.items(), reverse=True)


def test_records_count_won_drawn_and_lost():
    assert league_records(_rounds(), RATINGS["ratings"].keys()) == WANT


def test_records_match_the_model_profiles_summed_over_opponents():
    for name in RATINGS["ratings"]:
        record = model_profile(name, _rounds(), [], RATINGS["ratings"])["record"]
        summed = {
            "won": sum(r["wins"] for r in record),
            "drawn": sum(r["draws"] for r in record),
            "lost": sum(r["losses"] for r in record),
        }
        assert league_records(_rounds(), RATINGS["ratings"].keys())[name] == summed


def test_records_with_no_rounds_are_zero():
    assert league_records([], ["alpha"]) == {"alpha": {"won": 0, "drawn": 0, "lost": 0}}


def test_records_ignore_non_string_players():
    assert league_records(_rounds(), [7, None]) == {}


def _rows(body: str) -> list[tuple[str, ...]]:
    table = body.split("<h1>League table</h1>")[1].split("</table>")[0]
    return re.findall(
        r'<tr><td class="num">\d+</td><td><a href="/model/([^"]+)">[^<]+</a></td>'
        r'<td class="num">([\d.]+)</td><td class="num">(\d+)</td>'
        r'<td class="num">(\d+)</td><td class="num">(\d+)</td></tr>',
        table,
    )


def test_index_table_shows_records_in_rating_order():
    c = create_app(MemorySiteStore(rounds=ROUNDS, ratings=RATINGS)).test_client()
    r = c.get("/")
    assert r.status_code == 200
    body = r.get_data(as_text=True)
    assert _rows(body) == [
        ("alpha", "1520.0", "1", "2", "1"),
        ("gamma", "1500.0", "3", "2", "0"),
        ("beta", "1490.0", "1", "0", "3"),
        ("delta", "1480.0", "0", "0", "0"),
    ]
    head = body.split("<h1>League table</h1>")[1].split("</thead>")[0]
    for col in ("Won", "Drawn", "Lost"):
        assert f'<th scope="col" class="num">{col}</th>' in head
    assert "/model/omega" not in body


def test_index_with_ratings_and_no_rounds_shows_zero_records():
    c = create_app(MemorySiteStore(ratings=RATINGS)).test_client()
    body = c.get("/").get_data(as_text=True)
    assert all(row[2:] == ("0", "0", "0") for row in _rows(body))
    assert len(_rows(body)) == 4


def test_index_with_no_ratings_still_says_none_yet():
    c = create_app(MemorySiteStore(rounds=ROUNDS)).test_client()
    body = c.get("/").get_data(as_text=True)
    assert "No ratings yet" in body
