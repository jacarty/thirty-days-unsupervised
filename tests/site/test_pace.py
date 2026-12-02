"""Negotiation pace and endings (backlog item 16): `/pace`."""

import pytest

from league_site import SECURITY_HEADERS, create_app, pace
from league_site.store import MemorySiteStore

D1, D2 = "2026-11-21", "2026-11-22"


def _turns(seller, buyer, n, last_action, last_player=None):
    turns = [
        {"n": i + 1, "player": seller if i % 2 == 0 else buyer, "action": "offer"} for i in range(n)
    ]
    turns[-1]["action"] = last_action
    if last_player is not None:
        turns[-1]["player"] = last_player
    return turns


def _m(day, seller, buyer, outcome, turns, status="complete"):
    return {
        "date": day,
        "status": status,
        "seller": seller,
        "buyer": buyer,
        "outcome": outcome,
        "turns": turns,
    }


MATCHES = {
    # D1: a deal b accepts on turn 4, a walk-away by a on turn 3, and an error match.
    f"{D1}_1": _m(D1, "a", "b", "deal", _turns("a", "b", 4, "accept")),
    f"{D1}_2": _m(D1, "a", "b", "walk_away", _turns("a", "b", 3, "walk_away")),
    f"{D1}_3": _m(D1, "b", "a", "deal", _turns("b", "a", 2, "accept"), status="error"),
    # D2: a turn-limit match, a deal a accepts on turn 5, a deal whose last turn isn't an
    # accept (counted in lengths, credited to nobody), and malformed or skipped documents.
    f"{D2}_1": _m(D2, "b", "a", "turn_limit", _turns("b", "a", 10, "offer")),
    f"{D2}_2": _m(D2, "a", "b", "deal", _turns("a", "b", 5, "accept")),
    f"{D2}_3": _m(D2, "b", "a", "deal", _turns("b", "a", 6, "offer")),
    f"{D2}_4": _m(D2, "a", "b", "deal", None),
    f"{D2}_5": _m(D2, "a", "b", "draw", _turns("a", "b", 2, "accept")),
    f"{D2}_6": _m(D2, "a", "a", "deal", _turns("a", "a", 2, "accept")),
    f"{D2}_7": _m(D2, "a", 7, "deal", _turns("a", 7, 2, "accept")),
    f"{D2}_8": _m(D2, "a", "b", "deal", []),
    f"{D2}_9": _m(D2, "a", "b", "deal", _turns("a", "b", 2, "accept"), status="not_played"),
    # A walk-away whose last turn names someone else: counted, credited to nobody.
    f"{D2}_11": _m(D2, "a", "b", "walk_away", _turns("a", "b", 2, "walk_away", "z")),
    # A deal whose last turn isn't a dict: counted, credited to nobody.
    f"{D2}_12": _m(D2, "a", "b", "deal", [{"player": "a", "action": "offer"}, "x"]),
}
ROUNDS = {d: {"status": "complete"} for d in (D1, D2)}
RATINGS = {"ratings": {"a": 1510.0, "b": 1490.0, "c": 1500.0}, "as_of": D2}


def _store():
    return MemorySiteStore(rounds=ROUNDS, matches=MATCHES, ratings=RATINGS)


@pytest.fixture
def client():
    return create_app(_store()).test_client()


def _rows():
    store = _store()
    return pace([(d, store.matches(d)) for d in (D2, D1)], RATINGS["ratings"].keys())


def _row(player):
    return next(r for r in _rows() if r["player"] == player)


def test_lengths_by_outcome_over_two_days():
    a = _row("a")
    # a's complete, well-formed matches: deals of 4, 5, 6 and 2 turns, walk-aways of 3 and 2,
    # and one turn-limit match of 10.
    assert a["matches"] == 7
    assert a["counts"] == {"deal": 4, "walk_away": 2, "turn_limit": 1}
    assert a["lengths"]["deal"] == pytest.approx(17 / 4)
    assert a["lengths"]["walk_away"] == pytest.approx(2.5)
    assert a["lengths"]["turn_limit"] == 10
    assert a["overall"] == pytest.approx(32 / 7)
    # b played the same matches.
    assert _row("b")["lengths"] == a["lengths"]


def test_accepts_and_walk_aways_credit_the_last_turns_player():
    a, b = _row("a"), _row("b")
    # b accepted D1_1 (4 turns: a, b, a, b); a accepted D2_2 (5 turns: a, b, a, b, a).
    # D2_3 ends on an offer, and D2_12's last turn isn't a dict: neither credits anyone.
    assert (a["accepted"], b["accepted"]) == (1, 1)
    # a walked away on D1_2's turn 3; D2_11's last turn names neither player.
    assert (a["walked"], b["walked"]) == (1, 0)


def test_a_model_with_no_matches_shows_nothing():
    assert _row("c") == {
        "player": "c",
        "matches": 0,
        "lengths": {"deal": None, "walk_away": None, "turn_limit": None},
        "counts": {"deal": 0, "walk_away": 0, "turn_limit": 0},
        "overall": None,
        "accepted": 0,
        "walked": 0,
    }


def test_no_days_and_non_dicts():
    assert pace([]) == []
    assert pace([(D1, [None, "x", 3, {}])]) == []


def test_error_and_unplayed_matches_are_left_out():
    only_error = [(D1, [MATCHES[f"{D1}_3"], MATCHES[f"{D2}_9"]])]
    assert pace(only_error) == []


def test_page_shows_rows_and_dashes(client):
    r = client.get("/pace")
    assert r.status_code == 200
    for k, v in SECURITY_HEADERS.items():
        assert r.headers[k] == v
    body = r.get_data(as_text=True)
    assert "<h1>Pace and endings</h1>" in body
    assert '<td>a</td><td class="num">7</td><td class="num">4.2</td>' in body
    assert '<td class="num">10.0</td><td class="num">4.6</td>' in body
    assert '<td>c</td><td class="num">0</td><td class="num">—</td>' in body


def test_page_with_no_rounds():
    r = create_app(MemorySiteStore()).test_client().get("/pace")
    assert r.status_code == 200
    assert "No rounds yet" in r.get_data(as_text=True)


def test_linked_from_the_index(client):
    assert 'href="/pace"' in client.get("/").get_data(as_text=True)


def test_get_and_head_only(client):
    assert client.post("/pace").status_code == 405
    assert client.head("/pace").status_code == 200
