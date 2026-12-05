"""Backlog 19: malformed ratings don't break `/` or a round page."""

import pytest

from league_site import create_app, rating_entries, rating_history
from league_site.store import MemorySiteStore

DATE = "2026-11-10"
GOOD = {"alpha": 1508.0, "beta": 1492.0}
BAD_VALUES = ["lots", None, True, False, [1500], {"r": 1500}]


def _round(before, after):
    return {
        "status": "complete",
        "finished_at": f"{DATE}T02:04:00+00:00",
        "ratings_before": before,
        "ratings_after": after,
        "pairing_results": [],
    }


def _client(ratings=None, rnd=None):
    rounds = {DATE: rnd} if rnd is not None else {}
    return create_app(MemorySiteStore(rounds=rounds, ratings=ratings)).test_client()


@pytest.mark.parametrize("bad", BAD_VALUES, ids=range(len(BAD_VALUES)))
def test_index_skips_a_malformed_rating(bad):
    ratings = {"ratings": {**GOOD, "omega": bad, 7: 1600.0}, "as_of": DATE}
    resp = _client(ratings).get("/")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "1508.0" in body and "1492.0" in body
    assert body.index("/model/alpha") < body.index("/model/beta")
    assert "omega" not in body and "1600.0" not in body


@pytest.mark.parametrize("ratings", ["junk", ["alpha"], 3, {"ratings": "junk"}, {"ratings": [1]}])
def test_index_with_no_well_formed_ratings_says_none_yet(ratings):
    resp = _client(ratings).get("/")
    assert resp.status_code == 200
    assert "No ratings yet" in resp.get_data(as_text=True)


def test_index_with_only_malformed_entries_says_none_yet():
    resp = _client({"ratings": {"omega": "x", "zeta": True}}).get("/")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "No ratings yet" in body and "omega" not in body


@pytest.mark.parametrize("bad", BAD_VALUES, ids=range(len(BAD_VALUES)))
def test_round_skips_a_malformed_rating_after(bad):
    resp = _client(rnd=_round({"alpha": 1500.0, "beta": 1500.0}, {**GOOD, "omega": bad})).get(
        f"/round/{DATE}"
    )
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "+8.0" in body and "-8.0" in body
    assert "omega" not in body


@pytest.mark.parametrize("bad", BAD_VALUES, ids=range(len(BAD_VALUES)))
def test_round_treats_a_malformed_rating_before_as_the_start(bad):
    resp = _client(rnd=_round({"alpha": bad, "beta": 1500.0}, GOOD)).get(f"/round/{DATE}")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "+8.0" in body and "-8.0" in body
    assert body.count("1500.0") == 2


@pytest.mark.parametrize("before", ["junk", ["alpha"], 3, None])
def test_round_with_a_non_dict_ratings_before_starts_everyone_at_1500(before):
    resp = _client(rnd=_round(before, GOOD)).get(f"/round/{DATE}")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "<h2>Ratings</h2>" in body and "+8.0" in body and "-8.0" in body


@pytest.mark.parametrize("after", ["junk", ["alpha"], 3, None, {}, {"omega": "x", 7: 1500.0}])
def test_round_with_no_well_formed_ratings_after_leaves_the_table_out(after):
    resp = _client(rnd=_round({"alpha": 1500.0}, after)).get(f"/round/{DATE}")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "<h2>Ratings</h2>" not in body and "omega" not in body


def test_well_formed_ratings_render_as_before():
    c = _client({"ratings": GOOD, "as_of": DATE}, _round({"alpha": 1500.0, "beta": 1500.0}, GOOD))
    index = c.get("/").get_data(as_text=True)
    assert index.index("/model/alpha") < index.index("/model/beta")
    page = c.get(f"/round/{DATE}").get_data(as_text=True)
    assert page.index(">alpha<") < page.index(">beta<")
    assert "1508.0" in page and "+8.0" in page and "-8.0" in page


def test_rating_entries_is_the_shared_check():
    assert rating_entries({**GOOD, "x": True, "y": "1", 3: 1.0, "z": 1500}) == {**GOOD, "z": 1500}
    assert rating_entries(None) == {} and rating_entries([("a", 1.0)]) == {}
    history = rating_history([(DATE, _round({}, {**GOOD, "x": True, 3: 1.0}))])
    assert history == [(DATE, rating_entries(GOOD))]
