"""Backlog 23: each round page links to the round before it and the round after it."""

import re

import pytest

from league_site import create_app, round_neighbours
from league_site.store import MemorySiteStore

# Three rounds with a gap (no round on the 11th or 12th).
DATES = ["2026-11-10", "2026-11-13", "2026-11-14"]


def _round(date: str) -> dict:
    return {
        "status": "complete",
        "finished_at": f"{date}T20:30:00+00:00",
        "ratings_before": {"alpha": 1500.0, "beta": 1500.0},
        "ratings_after": {"alpha": 1508.0, "beta": 1492.0},
        "pairing_results": [],
    }


def _client(dates) -> object:
    return create_app(MemorySiteStore(rounds={d: _round(d) for d in dates})).test_client()


def _rounds_nav(html: str) -> str | None:
    found = re.findall(r'<nav aria-label="Rounds">(.*?)</nav>', html, re.S)
    assert len(found) <= 1
    return found[0] if found else None


def _links(nav: str) -> dict[str, str]:
    return dict(
        (rel, href) for href, rel in re.findall(r'<a href="([^"]+)" rel="(prev|next)">', nav)
    )


@pytest.mark.parametrize(
    ("date", "want"),
    [
        ("2026-11-10", {"next": "/round/2026-11-13"}),
        ("2026-11-13", {"prev": "/round/2026-11-10", "next": "/round/2026-11-14"}),
        ("2026-11-14", {"prev": "/round/2026-11-13"}),
    ],
)
def test_first_middle_and_last_round_link_their_neighbours(date, want):
    r = _client(DATES).get(f"/round/{date}")
    assert r.status_code == 200
    nav = _rounds_nav(r.get_data(as_text=True))
    assert nav is not None
    assert _links(nav) == want
    for href in want.values():
        assert f"round: {href.rsplit('/', 1)[1]}" in nav  # labelled with its date


def test_a_single_round_has_no_rounds_nav():
    r = _client(["2026-11-10"]).get("/round/2026-11-10")
    assert r.status_code == 200
    assert _rounds_nav(r.get_data(as_text=True)) is None


def test_a_malformed_round_id_is_never_linked():
    store = MemorySiteStore(
        rounds={
            "2026-11-10": _round("2026-11-10"),
            "2026-11-11x": _round("2026-11-11"),
            "2026-02-30": _round("2026-02-30"),
            "2026-11-9": _round("2026-11-09"),
            "2026-11-13": _round("2026-11-13"),
        }
    )
    c = create_app(store).test_client()
    nav = _rounds_nav(c.get("/round/2026-11-10").get_data(as_text=True))
    assert _links(nav) == {"next": "/round/2026-11-13"}
    nav = _rounds_nav(c.get("/round/2026-11-13").get_data(as_text=True))
    assert _links(nav) == {"prev": "/round/2026-11-10"}


def test_round_neighbours_helper():
    rounds = [(d, {}) for d in reversed(DATES)] + [("bad", {}), (None, {}), ("2026-13-01", {})]
    assert round_neighbours(rounds, "2026-11-10") == (None, "2026-11-13")
    assert round_neighbours(rounds, "2026-11-13") == ("2026-11-10", "2026-11-14")
    assert round_neighbours(rounds, "2026-11-14") == ("2026-11-13", None)
    assert round_neighbours(rounds, "2026-11-12") == ("2026-11-10", "2026-11-13")
    assert round_neighbours([], "2026-11-12") == (None, None)


def test_the_rest_of_the_round_page_is_unchanged():
    with_nav = _client(DATES).get("/round/2026-11-13").get_data(as_text=True)
    alone = _client(["2026-11-13"]).get("/round/2026-11-13").get_data(as_text=True)
    stripped = re.sub(r'<nav aria-label="Rounds">.*?</nav>\n', "", with_nav, flags=re.S)
    # Only the footer's latest round differs between the two stores.
    footer = re.compile(r'<span class="last-round">.*?</span>', re.S)
    assert footer.sub("", stripped) == footer.sub("", alone)
