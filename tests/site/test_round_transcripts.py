"""Every match's transcript in a collapsible section on its round page."""

import re

from league_site import create_app
from league_site.store import MemorySiteStore

DATE = "2026-12-14"
DEAL_ID = f"{DATE}_bike_sale_a_b"
TURNS = [
    {
        "n": 1,
        "role": "seller",
        "player": "a",
        "action": "offer",
        "price": 450.0,
        "message": "Barely ridden. <b>Firm</b> at 450.",
    },
    {"n": 2, "role": "buyer", "player": "b", "forfeited": True, "action": None, "price": None},
    {
        "n": 3,
        "role": "buyer",
        "player": "b",
        "action": "accept",
        "price": 450.0,
        "message": "Deal.",
    },
]


def _m(scenario, seller, buyer, **extra) -> dict:
    return {
        "date": DATE,
        "status": "complete",
        "scenario_id": scenario,
        "seller": seller,
        "buyer": buyer,
        "outcome": "deal",
        "price": 450.0,
        "seller_utility": 0.6,
        "buyer_utility": 0.4,
        **extra,
    }


def _html(matches: dict) -> str:
    store = MemorySiteStore(rounds={DATE: {"status": "complete"}}, matches=matches)
    r = create_app(store).test_client().get(f"/round/{DATE}")
    assert r.status_code == 200
    return r.get_data(as_text=True)


def _sections(html: str) -> list[str]:
    return re.findall(r"<details>(.*?)</details>", html, re.S)


def test_one_collapsed_section_per_match_in_round_order():
    html = _html(
        {
            DEAL_ID: _m("bike_sale", "a", "b", turns=TURNS),
            f"{DATE}_sublet_b_a": _m(
                "sublet", "b", "a", outcome="walk_away", price=None, turns=TURNS[:1]
            ),
            f"{DATE}_sublet_a_b": {
                "date": DATE,
                "status": "not_played",
                "scenario_id": "sublet",
                "seller": "a",
                "buyer": "b",
            },
        }
    )
    assert "<h2>Transcripts</h2>" in html
    sections = _sections(html)
    assert len(sections) == 3
    assert "<details open" not in html
    summaries = [re.search(r"<summary>(.*?)</summary>", s).group(1) for s in sections]
    assert summaries == [
        "bike_sale: a v b · deal at 450 · 3 turns",
        "sublet: a v b · not played · 0 turns",
        "sublet: b v a · walk away · 1 turn",
    ]


def test_a_section_shows_the_same_turns_table_as_the_match_page():
    matches = {DEAL_ID: _m("bike_sale", "a", "b", turns=TURNS)}
    section = _sections(_html(matches))[0]
    store = MemorySiteStore(rounds={DATE: {"status": "complete"}}, matches=matches)
    match_html = create_app(store).test_client().get(f"/round/{DATE}/match/{DEAL_ID}")
    table = re.search(
        r'<div class="scroll"><table>\s*<thead><tr><th scope="col" class="num">#'
        r".*?</table></div>",
        match_html.get_data(as_text=True),
        re.S,
    ).group(0)
    assert table in section
    # Model text is escaped, never markup.
    assert "&lt;b&gt;Firm&lt;/b&gt;" in section and "<b>Firm</b>" not in section
    assert "No valid reply: the turn was forfeited." in section
    assert f'<a href="/round/{DATE}/match/{DEAL_ID}">Match page</a>' in section


def test_missing_or_malformed_turns_never_break_the_page():
    html = _html(
        {
            f"{DATE}_a_x_y": _m("a", "x", "y"),
            f"{DATE}_b_x_y": _m("b", "x", "y", turns="not a list"),
            f"{DATE}_c_x_y": _m("c", "x", "y", turns={"n": 1}),
            f"{DATE}_d_x_y": _m("d", "x", "y", turns=["nope", None, TURNS[0]]),
        }
    )
    sections = _sections(html)
    assert len(sections) == 4
    for s in sections[:3]:
        assert "0 turns" in s and "No turns recorded for this match." in s
    assert "1 turn<" in sections[3] and "Barely ridden." in sections[3]


def test_a_round_with_no_matches_has_no_transcripts_section():
    html = _html({})
    assert "Transcripts" not in html and "<details" not in html
    assert "No matches stored for this round." in html
