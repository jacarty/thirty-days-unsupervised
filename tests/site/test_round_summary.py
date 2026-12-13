"""Backlog 27: each round page shows how its matches ended, and the day's deal rate."""

import re

from league_site import create_app, round_summary
from league_site.store import MemorySiteStore

DATE = "2026-11-20"
OTHER = "2026-11-21"


def _round(date: str) -> dict:
    return {
        "status": "complete",
        "finished_at": f"{date}T20:30:00+00:00",
        "ratings_before": {"alpha": 1500.0, "beta": 1500.0},
        "ratings_after": {"alpha": 1508.0, "beta": 1492.0},
        "pairing_results": [],
    }


def _match(date: str, status: str, outcome=None, **extra) -> dict:
    m = {"date": date, "scenario_id": "car", "seller": "alpha", "buyer": "beta", "status": status}
    if outcome is not None:
        m |= {"outcome": outcome, "seller_utility": 0.5, "buyer_utility": 0.5}
    return m | extra


MIXED = [
    _match(DATE, "complete", "deal", price=100),
    _match(DATE, "complete", "deal", price=120),
    _match(DATE, "complete", "deal", price=110),
    _match(DATE, "complete", "walk_away"),
    _match(DATE, "complete", "turn_limit"),
    _match(DATE, "error", error_class="provider_down"),
    _match(DATE, "not_played", reason="ceiling"),
]


def _summary_row(html: str) -> list[str] | None:
    """The summary table's header labels and its one row's cells, or None when it's absent."""
    found = re.search(r"<thead><tr><th scope=\"col\">Deals</th>(.*?)</tbody>", html, re.S)
    if not found:
        return None
    return [c.strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", found.group(1), re.S)]


def _headers(html: str) -> list[str]:
    found = re.search(r"<thead><tr>(<th scope=\"col\">Deals</th>.*?)</tr></thead>", html, re.S)
    return re.findall(r"<th scope=\"col\">(.*?)</th>", found.group(1))


def _client(matches: list[dict], rounds=(DATE,)) -> object:
    store = MemorySiteStore(
        rounds={d: _round(d) for d in rounds},
        matches={f"{m['date']}_m{i:02d}": m for i, m in enumerate(matches)},
    )
    return create_app(store).test_client()


def test_counts_each_outcome_and_the_deal_rate():
    s = round_summary(MIXED)
    assert s == {
        "deal": 3,
        "walk_away": 1,
        "turn_limit": 1,
        "error": 1,
        "not_played": 1,
        "other": 0,
        "total": 7,
        "complete": 5,
        "deal_rate": 3 / 5,
    }


def test_unknown_status_outcome_and_non_dict_count_as_other():
    matches = [
        *MIXED,
        _match(DATE, "running"),
        _match(DATE, "complete", "teleported"),
        _match(DATE, "complete", ["deal"]),
        "not a match",
        None,
    ]
    s = round_summary(matches)
    assert s["other"] == 5
    assert s["deal"] == 3
    # The complete matches with an unknown outcome still count as complete for the rate.
    assert s["complete"] == 7
    assert s["deal_rate"] == 3 / 7
    parts = ("deal", "walk_away", "turn_limit", "error", "not_played", "other")
    assert sum(s[k] for k in parts) == s["total"] == len(matches)


def test_no_complete_match_has_no_deal_rate():
    s = round_summary([_match(DATE, "error"), _match(DATE, "not_played")])
    assert s["complete"] == 0
    assert s["deal_rate"] is None


def test_no_matches_has_no_summary():
    assert round_summary([]) is None


def test_the_round_page_shows_the_summary_above_the_matches_table():
    html = _client(MIXED).get(f"/round/{DATE}").get_data(as_text=True)
    assert _headers(html) == [
        "Deals",
        "Walk-aways",
        "Turn limits",
        "Errors",
        "Not played",
        "Total",
        "Deal rate",
    ]
    assert _summary_row(html) == ["3", "1", "1", "1", "1", "7", "60%"]
    assert html.index('<th scope="col">Deals</th>') < html.index('<th scope="col">Scenario</th>')


def test_the_other_column_shows_only_when_there_is_one():
    html = _client([*MIXED, _match(DATE, "running")]).get(f"/round/{DATE}").get_data(as_text=True)
    assert "Other" in _headers(html)
    assert _summary_row(html) == ["3", "1", "1", "1", "1", "1", "8", "60%"]


def test_a_round_with_no_complete_match_shows_a_dash_for_the_rate():
    r = _client([_match(DATE, "error"), _match(DATE, "not_played")]).get(f"/round/{DATE}")
    assert r.status_code == 200
    assert _summary_row(r.get_data(as_text=True)) == ["0", "0", "0", "1", "1", "2", "—"]


def test_matches_from_another_date_are_not_counted():
    matches = [*MIXED, _match(OTHER, "complete", "deal"), _match(OTHER, "error")]
    html = _client(matches, rounds=(DATE, OTHER)).get(f"/round/{DATE}").get_data(as_text=True)
    assert _summary_row(html) == ["3", "1", "1", "1", "1", "7", "60%"]
    html = _client(matches, rounds=(DATE, OTHER)).get(f"/round/{OTHER}").get_data(as_text=True)
    assert _summary_row(html) == ["1", "0", "0", "1", "0", "2", "100%"]


def test_a_round_with_no_matches_has_no_summary_and_keeps_its_note():
    r = _client([]).get(f"/round/{DATE}")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert _summary_row(html) is None
    assert "No matches stored for this round." in html
