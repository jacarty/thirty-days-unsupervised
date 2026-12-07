"""Backlog 20: malformed ratings don't break the other history pages."""

import pytest

from league_site import create_app, rated_models
from league_site.store import MemorySiteStore

D = "2026-11-21"
PAGES = [
    "/head-to-head",
    "/scenarios",
    "/reliability",
    "/costs",
    "/usage",
    "/pace",
    "/surplus",
    "/deception",
]
GOOD = {"alphamodel": 1510.0, "betamodel": 1490.0}
BAD_VALUES = ["lots", None, True, False, [1500], {"r": 1500}]


def _m(seller, buyer, outcome="deal"):
    turns = [
        {"player": seller, "action": "offer", "price": 100},
        {"player": buyer, "action": "accept"},
    ]
    return {
        "date": D,
        "status": "complete",
        "scenario_id": "bike_sale",
        "seller": seller,
        "buyer": buyer,
        "outcome": outcome,
        "seller_utility": 0.6,
        "buyer_utility": 0.4,
        "turns": turns,
        "usage": {
            seller: {"input_tokens": 10, "output_tokens": 5, "calls": 1, "latency_ms": [100]},
            buyer: {"input_tokens": 10, "output_tokens": 5, "calls": 1, "latency_ms": [100]},
        },
        "cost_usd": {seller: 0.001, buyer: 0.001},
        "judging": {"judge": {"status": "ok", "seller_deceptive": False, "buyer_deceptive": False}},
    }


def _pr(a, b):
    return {"a": a, "b": b, "total_a": 0.6, "total_b": 0.4, "score_a": 1}


NAMES = ["alphamodel", "betamodel", "omegamodel"]
MATCHES = {f"{D}_bike_sale_{s}_{b}": _m(s, b) for s in NAMES for b in NAMES if s != b}
ROUNDS = {
    D: {
        "status": "complete",
        "finished_at": f"{D}T02:04:00+00:00",
        "pairing_results": [_pr(a, b) for i, a in enumerate(NAMES) for b in NAMES[i + 1 :]],
    }
}


def _client(ratings):
    store = MemorySiteStore(rounds=ROUNDS, matches=MATCHES, ratings=ratings)
    return create_app(store).test_client()


def _body(ratings, path):
    resp = _client(ratings).get(path)
    assert resp.status_code == 200, path
    return resp.get_data(as_text=True)


@pytest.mark.parametrize("path", PAGES)
def test_a_rated_model_changes_the_page(path):
    # Guards the tests below: a rated model with no matches still gets a row, so dropping
    # one from the ratings shows on the page.
    body = _body({"ratings": {**GOOD, "zetamodel": 1500.0}}, path)
    assert "zetamodel" in body and body != _body({"ratings": GOOD}, path)


@pytest.mark.parametrize("path", PAGES)
@pytest.mark.parametrize("bad", BAD_VALUES, ids=range(len(BAD_VALUES)))
def test_a_malformed_rating_counts_as_unrated(path, bad):
    expected = _body({"ratings": GOOD}, path)
    body = _body({"ratings": {**GOOD, "zetamodel": bad}}, path)
    assert body == expected and "zetamodel" not in body
    assert _body({"ratings": {**GOOD, 7: 1500.0}}, path) == expected


NON_DICT = ["junk", ["alphamodel"], 3, {"ratings": "junk"}, {"ratings": [1]}]


@pytest.mark.parametrize("path", PAGES)
@pytest.mark.parametrize("ratings", NON_DICT, ids=range(len(NON_DICT)))
def test_a_non_dict_ratings_counts_as_no_models(path, ratings):
    assert _body(ratings, path) == _body(None, path)


@pytest.mark.parametrize("bad", BAD_VALUES, ids=range(len(BAD_VALUES)))
def test_profile_of_a_malformed_rating_is_a_404(bad):
    c = _client({"ratings": {**GOOD, "zetamodel": bad}})
    assert c.get("/model/zetamodel").status_code == 404
    resp = c.get("/model/alphamodel")
    assert resp.status_code == 200
    assert "zetamodel" not in resp.get_data(as_text=True)


@pytest.mark.parametrize(
    "ratings", ["junk", ["alphamodel"], 3, {"ratings": "junk"}, {"ratings": [1]}]
)
def test_profile_with_non_dict_ratings_is_a_404_before_any_match_is_read(ratings):
    class Counting(MemorySiteStore):
        reads = 0

        def matches(self, date):
            Counting.reads += 1
            return super().matches(date)

    app = create_app(Counting(rounds=ROUNDS, matches=MATCHES, ratings=ratings)).test_client()
    assert app.get("/model/alphamodel").status_code == 404
    assert Counting.reads == 0


def test_rated_models_reads_the_ratings_map():
    assert rated_models({"ratings": {**GOOD, "x": "1", "y": True, 7: 1.0}}) == GOOD
    for doc in (None, "junk", [GOOD], {"ratings": None}, {"ratings": [GOOD]}, {}):
        assert rated_models(doc) == {}
