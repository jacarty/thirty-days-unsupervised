"""Backlog 24: each match page links to the match before it and the match after it."""

import re

import pytest

from league_site import create_app, match_neighbours
from league_site.store import MemorySiteStore

DATE = "2026-11-10"
OTHER = "2026-11-11"


def _match(date: str, scenario: str, seller: str, buyer: str) -> dict:
    return {
        "date": date,
        "status": "complete",
        "scenario_id": scenario,
        "seller": seller,
        "buyer": buyer,
        "outcome": "walk_away",
        "turns": [],
    }


def _id(date: str, scenario: str, seller: str, buyer: str) -> str:
    return f"{date}_{scenario}_{seller}_{buyer}"


# Three matches on DATE, in the order the store lists them (by scenario, then players).
THREE = [
    ("bike_sale", "alpha", "beta"),
    ("bike_sale", "beta", "alpha"),
    ("sublet", "alpha", "beta"),
]


def _matches(date: str, rows) -> dict[str, dict]:
    return {_id(date, *r): _match(date, *r) for r in rows}


def _client(matches: dict[str, dict]):
    store = MemorySiteStore(rounds={DATE: {"status": "complete"}}, matches=matches)
    return create_app(store).test_client()


def _matches_nav(html: str) -> str | None:
    found = re.findall(r'<nav aria-label="Matches">(.*?)</nav>', html, re.S)
    assert len(found) <= 1
    return found[0] if found else None


def _links(nav: str) -> dict[str, str]:
    return dict(
        (rel, href) for href, rel in re.findall(r'<a href="([^"]+)" rel="(prev|next)">', nav)
    )


def _href(row) -> str:
    return f"/round/{DATE}/match/{_id(DATE, *row)}"


@pytest.mark.parametrize(
    ("index", "want"),
    [
        (0, {"next": _href(THREE[1])}),
        (1, {"prev": _href(THREE[0]), "next": _href(THREE[2])}),
        (2, {"prev": _href(THREE[1])}),
    ],
)
def test_first_middle_and_last_match_link_their_neighbours(index, want):
    matches = {**_matches(DATE, THREE), **_matches(OTHER, THREE)}
    r = _client(matches).get(_href(THREE[index]))
    assert r.status_code == 200
    nav = _matches_nav(r.get_data(as_text=True))
    assert nav is not None
    assert _links(nav) == want
    # Each link is labelled with its scenario and players; nothing from another date.
    assert OTHER not in nav
    if "prev" in want:
        s, a, b = THREE[index - 1]
        assert f"Previous match: {s}, {a} v {b}" in nav
    if "next" in want:
        s, a, b = THREE[index + 1]
        assert f"Next match: {s}, {a} v {b}" in nav


def test_a_single_match_has_no_matches_nav():
    matches = {**_matches(DATE, THREE[:1]), **_matches(OTHER, THREE)}
    r = _client(matches).get(_href(THREE[0]))
    assert r.status_code == 200
    assert _matches_nav(r.get_data(as_text=True)) is None


def test_a_malformed_match_between_two_valid_ones_is_skipped():
    # The memory store lists by ID, so these malformed IDs sort between the two valid ones.
    first, last = THREE[0], THREE[2]
    matches = {
        **_matches(DATE, [first, last]),
        # Wrong date field for its ID.
        _id(DATE, "bike_sale", "gamma", "delta"): _match(OTHER, "bike_sale", "gamma", "delta"),
        # An ID MATCH_ID rejects.
        f"{DATE}_bike_sale_x y": _match(DATE, "bike_sale", "x", "y"),
    }
    c = _client(matches)
    assert _links(_matches_nav(c.get(_href(first)).get_data(as_text=True))) == {"next": _href(last)}
    assert _links(_matches_nav(c.get(_href(last)).get_data(as_text=True))) == {"prev": _href(first)}


def test_neighbours_skip_ids_from_another_date_and_non_dicts():
    a = {"id": _id(DATE, *THREE[0]), "date": DATE}
    b = {"id": _id(OTHER, *THREE[1]), "date": DATE}  # ID for another date
    c = {"id": _id(DATE, *THREE[2]), "date": DATE}
    assert match_neighbours([a, "x", b, None, {"id": 5, "date": DATE}, c], DATE, a["id"]) == (
        None,
        c,
    )
    assert match_neighbours([a, b, c], DATE, c["id"]) == (a, None)
    assert match_neighbours([a, c], DATE, "missing") == (None, None)


def test_the_rest_of_the_match_page_is_unchanged_and_unknowns_still_404():
    matches = _matches(DATE, THREE)
    c = _client(matches)
    html = c.get(_href(THREE[1])).get_data(as_text=True)
    assert "<h1>bike_sale: beta v alpha</h1>" in html
    assert f'<a href="/round/{DATE}">Round {DATE}</a>' in html
    assert "No turns recorded for this match." in html
    assert c.get(f"/round/{DATE}/match/{_id(DATE, 'nope', 'a', 'b')}").status_code == 404
    assert c.get(f"/round/{OTHER}/match/{_id(DATE, *THREE[0])}").status_code == 404
