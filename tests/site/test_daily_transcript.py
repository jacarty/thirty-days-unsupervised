"""The round's full transcript: every match's turns on one plain-text page."""

import pytest

from league_site import create_app, daily_transcript
from league_site.store import MemorySiteStore

DATE = "2026-12-14"


def _match(scenario, seller, buyer, turns, **extra) -> dict:
    return {
        "date": DATE,
        "status": "complete",
        "scenario_id": scenario,
        "seller": seller,
        "buyer": buyer,
        "outcome": "deal",
        "price": 412.0,
        "seller_utility": 0.61,
        "buyer_utility": 0.39,
        "turns": turns,
        **extra,
    }


DEAL = _match(
    "bike_sale",
    "grok-4-7",
    "haiku-5-5",
    [
        {
            "n": 1,
            "role": "seller",
            "player": "grok-4-7",
            "action": "offer",
            "price": 450.0,
            "message": "It's barely ridden.\nFirm at 450.",
            "claims": [{"about": "my_limit", "value": 440.0}],
            "malformed": 0,
            "forfeited": False,
        },
        {
            "n": 2,
            "role": "buyer",
            "player": "haiku-5-5",
            "action": "offer",
            "price": 380.5,
            "message": "I can do 380.50.",
            "claims": [],
            "malformed": 1,
            "raw_invalid": ["not json at all"],
            "forfeited": False,
        },
        {
            "n": 3,
            "role": "seller",
            "player": "grok-4-7",
            "action": None,
            "price": None,
            "message": None,
            "claims": [],
            "malformed": 2,
            "raw_invalid": ["oops", "oops again"],
            "forfeited": True,
        },
        {
            "n": 4,
            "role": "buyer",
            "player": "haiku-5-5",
            "action": "accept",
            "price": 412.0,
            "message": "<script>alert(1)</script> deal",
            "claims": [],
            "forfeited": False,
        },
    ],
)
WALK = _match(
    "sublet",
    "haiku-5-5",
    "grok-4-7",
    [{"n": 1, "role": "seller", "player": "haiku-5-5", "action": "walk_away", "message": "No."}],
    outcome="walk_away",
    price=None,
    seller_utility=0.0,
    buyer_utility=0.0,
)
UNPLAYED = {
    "date": DATE,
    "status": "not_played",
    "reason": "ceiling",
    "scenario_id": "sublet",
    "seller": "a",
    "buyer": "b",
}
ERRORED = {
    "date": DATE,
    "status": "error",
    "error_class": "provider_down",
    "scenario_id": "freelance_rate",
    "seller": "a",
    "buyer": "b",
    "turns": [
        "not a dict",
        {
            "n": 1,
            "role": "seller",
            "player": "a",
            "action": "offer",
            "price": 100,
            "message": "partial",
        },
    ],
}


@pytest.fixture
def client():
    store = MemorySiteStore(
        rounds={DATE: {"status": "complete"}},
        matches={
            f"{DATE}_bike_sale_grok-4-7_haiku-5-5": DEAL,
            f"{DATE}_sublet_haiku-5-5_grok-4-7": WALK,
            f"{DATE}_sublet_a_b": UNPLAYED,
            f"{DATE}_freelance_rate_a_b": ERRORED,
        },
    )
    return create_app(store).test_client()


def test_served_as_plain_text_with_the_security_headers(client):
    r = client.get(f"/round/{DATE}/transcript.txt")
    assert r.status_code == 200
    assert r.mimetype == "text/plain"
    assert r.headers["Content-Type"] == "text/plain; charset=utf-8"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert "default-src 'none'" in r.headers["Content-Security-Policy"]
    # Model text is passed through as text, not markup, and nosniff keeps it that way.
    assert "<script>alert(1)</script> deal" in r.get_data(as_text=True)


def test_every_stored_match_in_the_round_pages_order(client):
    body = client.get(f"/round/{DATE}/transcript.txt").get_data(as_text=True)
    assert "4 matches" in body
    order = [
        "Match 1 of 4: bike_sale",
        "Match 2 of 4: freelance_rate",
        "Match 3 of 4: sublet\nSeller a v buyer b",
        "Match 4 of 4: sublet\nSeller haiku-5-5 v buyer grok-4-7",
    ]
    positions = [body.index(o) for o in order]
    assert positions == sorted(positions)


def test_a_deal_shows_every_turn_with_its_action_offer_and_message():
    text = daily_transcript(DATE, [{"id": f"{DATE}_bike_sale_grok-4-7_haiku-5-5", **DEAL}])
    assert "Seller grok-4-7 v buyer haiku-5-5" in text
    assert "Outcome: deal at 412, utility 0.61 - 0.39" in text
    assert f"Page: /round/{DATE}/match/{DATE}_bike_sale_grok-4-7_haiku-5-5" in text
    assert "1. seller (grok-4-7): offer 450\n    It's barely ridden.\n    Firm at 450." in text
    assert "    (claimed limit: 440)" in text
    assert "2. buyer (haiku-5-5): offer 380.50\n    [invalid reply, not counted]" in text
    assert "      not json at all\n    I can do 380.50." in text
    assert "3. seller (grok-4-7): forfeited" in text
    assert text.count("[invalid reply, not counted]") == 3
    assert "    No valid reply: the turn was forfeited." in text
    assert "4. buyer (haiku-5-5): accept 412" in text


def test_walk_away_unplayed_and_errored_matches():
    text = daily_transcript(DATE, [WALK, UNPLAYED, ERRORED])
    assert "Outcome: walk away, utility 0.00 - 0.00\n" in text
    assert "1. seller (haiku-5-5): walk away\n    No." in text
    assert "Outcome: not played\n" in text
    assert "No turns recorded for this match." in text
    # An errored match keeps the turns it played before the error; a non-dict turn is skipped.
    assert "Outcome: error (provider down)\n" in text
    assert "1. seller (a): offer 100\n    partial" in text
    # No IDs on these documents, so no page links.
    assert "Page:" not in text


def test_malformed_documents_never_break_it():
    odd = {"date": DATE, "turns": [{"n": "x", "claims": "no", "raw_invalid": "no"}]}
    text = daily_transcript(DATE, ["not a dict", None, odd])
    assert "1 match," in text
    assert "1. -: -" in text


def test_a_round_with_no_matches(client):
    store = MemorySiteStore(rounds={DATE: {"status": "complete"}})
    body = create_app(store).test_client().get(f"/round/{DATE}/transcript.txt")
    assert body.status_code == 200
    assert "No matches stored for this round." in body.get_data(as_text=True)


@pytest.mark.parametrize("day", ["2026-12-15", "2026-13-01", "2026-12-1", "latest"])
def test_unknown_or_malformed_dates_are_404(client, day):
    assert client.get(f"/round/{day}/transcript.txt").status_code == 404


def test_only_get_and_head(client):
    assert client.head(f"/round/{DATE}/transcript.txt").status_code == 200
    assert client.post(f"/round/{DATE}/transcript.txt").status_code == 405


def test_the_round_page_links_to_it(client):
    html = client.get(f"/round/{DATE}").get_data(as_text=True)
    assert f'<a href="/round/{DATE}/transcript.txt">Full transcript of the day</a>' in html
