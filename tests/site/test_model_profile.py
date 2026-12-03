"""Model profile (backlog item 17): `/model/<name>`."""

import pytest

from league_site import (
    SECURITY_HEADERS,
    create_app,
    head_to_head,
    model_profile,
    scenario_breakdown,
)
from league_site.store import MemorySiteStore

D1, D2 = "2026-11-21", "2026-11-22"


def _m(day, scenario, seller, buyer, outcome, su, bu, status="complete", **extra):
    return {
        "date": day,
        "status": status,
        "scenario_id": scenario,
        "seller": seller,
        "buyer": buyer,
        "outcome": outcome,
        "seller_utility": su,
        "buyer_utility": bu,
        **extra,
    }


MATCHES = {
    # D1: a sells to b (deal), b sells to a (walk-away), an error match a played.
    f"{D1}_bike_sale_a_b": _m(D1, "bike_sale", "a", "b", "deal", 0.7, 0.3),
    f"{D1}_bike_sale_b_a": _m(D1, "bike_sale", "b", "a", "walk_away", 0.0, 0.0),
    f"{D1}_rent_a_c": _m(
        D1, "rent", "a", "c", None, None, None, status="error", error_class="server"
    ),
    # D2: a buys from c (deal), a sells to c (turn limit), a match a doesn't play, and
    # malformed documents.
    f"{D2}_rent_c_a": _m(D2, "rent", "c", "a", "deal", 0.4, 0.6),
    f"{D2}_rent_a_c": _m(D2, "rent", "a", "c", "turn_limit", 0.0, 0.0),
    f"{D2}_bike_sale_b_c": _m(D2, "bike_sale", "b", "c", "deal", 0.5, 0.5),
    f"{D2}_x_a_a": _m(D2, "bike_sale", "a", "a", "deal", 0.5, 0.5),
    f"{D2}_x_a_7": _m(D2, "bike_sale", "a", 7, "deal", 0.5, 0.5),
    f"{D2}_x_bad_util": _m(D2, "bike_sale", "a", "b", "deal", "high", 0.5),
    f"{D2}_x_bad_outcome": _m(D2, "bike_sale", "b", "a", "draw", 0.5, 0.5),
    f"{D2}_x_not_played": _m(D2, "bike_sale", "a", "b", None, None, None, status="not_played"),
}


def _pr(a, b, ta, tb, score):
    return {"a": a, "b": b, "total_a": ta, "total_b": tb, "score_a": score}


ROUNDS = {
    D1: {
        "status": "complete",
        "pairing_results": [_pr("a", "b", 0.7, 0.3, 1), _pr("a", "c", 1, 1, 0.5)],
    },
    D2: {
        "status": "complete",
        "pairing_results": [_pr("b", "a", 0.9, 0.1, 1), _pr("c", "a", 0.4, 0.6, 0)],
    },
}
RATINGS = {"ratings": {"a": 1510.0, "b": 1520.0, "c": 1490.0, "<d>": 1500.0}, "as_of": D2}


def _store(**kw):
    args = {"rounds": ROUNDS, "matches": MATCHES, "ratings": RATINGS} | kw
    return MemorySiteStore(**args)


@pytest.fixture
def client():
    return create_app(_store()).test_client()


def _profile(name="a"):
    store = _store()
    rounds = store.recent_rounds(1000)
    days = [(d, store.matches(d)) for d, _r in rounds]
    return model_profile(name, rounds, days, RATINGS["ratings"])


def test_rating_and_rank_follow_the_league_table():
    p = _profile("a")
    assert p["rating"] == 1510.0
    # b 1520, a 1510, <d> 1500, c 1490.
    assert (p["rank"], p["of"]) == (2, 4)
    assert _profile("c")["rank"] == 4


def test_pairing_record_matches_head_to_head():
    p = _profile("a")
    by = {r["opponent"]: r for r in p["record"]}
    assert by["b"] == {
        "opponent": "b",
        "days": 2,
        "wins": 1,
        "draws": 0,
        "losses": 1,
        "rated": True,
    }
    assert by["c"] == {
        "opponent": "c",
        "days": 2,
        "wins": 1,
        "draws": 1,
        "losses": 0,
        "rated": True,
    }
    assert by["<d>"]["days"] == 0
    rows = head_to_head(_store().recent_rounds(1000), RATINGS["ratings"].keys())
    ab = next(r for r in rows if (r["a"], r["b"]) == ("a", "b"))
    assert (ab["a_wins"], ab["draws"], ab["b_wins"]) == (1, 0, 1)


def test_totals_by_role_count_complete_well_formed_matches_only():
    t = {r["role"]: r for r in _profile("a")["totals"]}
    # Seller: deal 0.7 (D1 a_b), turn limit 0.0 (D2 a_c). Buyer: walk-away 0.0, deal 0.6.
    assert t["seller"] == {
        "role": "seller",
        "played": 2,
        "deals": 1,
        "deal_rate": 0.5,
        "mean_utility": 0.35,
    }
    assert t["buyer"]["played"] == 2 and t["buyer"]["deals"] == 1
    assert t["buyer"]["mean_utility"] == pytest.approx(0.3)
    assert t["overall"]["played"] == 4 and t["overall"]["deals"] == 2
    assert t["overall"]["mean_utility"] == pytest.approx(1.3 / 4)


def test_totals_equal_scenarios_summed_over_scenarios():
    store = _store()
    matches = [m for d in (D1, D2) for m in store.matches(d)]
    sections = scenario_breakdown(matches, RATINGS["ratings"].keys())
    t = {r["role"]: r for r in _profile("a")["totals"]}
    for role in ("seller", "buyer"):
        rows = [r for s in sections for r in s["rows"] if r["player"] == "a" and r["role"] == role]
        assert sum(r["played"] for r in rows) == t[role]["played"]
        assert sum(r["deals"] for r in rows) == t[role]["deals"]


def test_recent_matches_newest_first_with_errors_and_links():
    recent = _profile("a")["recent"]
    # D2 first (store order within a day), then D1; the malformed a_a and a_7 are skipped.
    ids = [m["id"] for m in recent]
    assert ids[:2] == [f"{D2}_rent_a_c", f"{D2}_rent_c_a"]
    assert f"{D2}_x_a_a" not in ids and f"{D2}_x_a_7" not in ids
    assert ids[-3:] == [f"{D1}_bike_sale_a_b", f"{D1}_bike_sale_b_a", f"{D1}_rent_a_c"]
    err = next(m for m in recent if m["id"] == f"{D1}_rent_a_c")
    assert err["outcome"] == "error (server)" and err["utility"] is None
    np = next(m for m in recent if m["id"] == f"{D2}_x_not_played")
    assert np["outcome"] == "not played" and np["utility"] is None
    buy = next(m for m in recent if m["id"] == f"{D2}_rent_c_a")
    assert (buy["role"], buy["opponent"], buy["utility"], buy["outcome"]) == (
        "buyer",
        "c",
        0.6,
        "deal",
    )


def test_recent_list_is_capped_at_twenty():
    many = {
        f"{D1}_s{i:02d}_a_b": _m(D1, f"s{i:02d}", "a", "b", "deal", 0.5, 0.5) for i in range(25)
    }
    store = _store(matches=many)
    rounds = store.recent_rounds(1000)
    p = model_profile("a", rounds, [(d, store.matches(d)) for d, _r in rounds], RATINGS["ratings"])
    assert len(p["recent"]) == 20
    assert {r["role"]: r["played"] for r in p["totals"]}["seller"] == 25


def test_a_match_id_for_another_date_is_not_linked():
    store = _store(matches={"odd": _m(D1, "bike_sale", "a", "b", "deal", 0.5, 0.5)})
    rounds = store.recent_rounds(1000)
    p = model_profile("a", rounds, [(d, store.matches(d)) for d, _r in rounds], RATINGS["ratings"])
    assert p["recent"][0]["id"] is None


def test_page_renders_record_totals_and_transcript_links(client):
    r = client.get("/model/a")
    assert r.status_code == 200
    for k, v in SECURITY_HEADERS.items():
        assert r.headers[k] == v
    body = r.get_data(as_text=True)
    assert "<h1>a</h1>" in body
    assert "2 of 4" in body
    assert f'href="/round/{D1}/match/{D1}_bike_sale_a_b"' in body
    assert "error (server)" in body
    assert 'href="/model/b"' in body
    assert "50%" in body


def test_unknown_name_is_a_404_before_any_match_is_read():
    class Counting(MemorySiteStore):
        reads = 0

        def matches(self, date):
            Counting.reads += 1
            return super().matches(date)

    app = create_app(Counting(rounds=ROUNDS, matches=MATCHES, ratings=RATINGS)).test_client()
    for path in ("/model/zed", "/model/a.b", "/model/%3Cscript%3E"):
        assert app.get(path).status_code == 404, path
    assert Counting.reads == 0
    assert create_app(MemorySiteStore()).test_client().get("/model/a").status_code == 404


def test_name_is_escaped(client):
    body = client.get("/model/%3Cd%3E").get_data(as_text=True)
    assert "<h1>&lt;d&gt;</h1>" in body
    assert "<d>" not in body
    index = client.get("/").get_data(as_text=True)
    assert 'href="/model/%3Cd%3E"' in index


def test_league_table_links_each_model(client):
    body = client.get("/").get_data(as_text=True)
    for name in ("a", "b", "c"):
        assert f'<a href="/model/{name}">{name}</a>' in body


def test_renders_for_a_rated_model_with_no_rounds():
    app = create_app(MemorySiteStore(ratings=RATINGS)).test_client()
    r = app.get("/model/a")
    assert r.status_code == 200
    body = r.get_data(as_text=True)
    assert "No rounds yet" in body
    assert "1510.0" in body


def test_a_rated_model_with_no_matches_shows_dashes():
    t = {r["role"]: r for r in _profile("<d>")["totals"]}
    assert t["overall"] == {
        "role": "overall",
        "played": 0,
        "deals": 0,
        "deal_rate": None,
        "mean_utility": None,
    }
    assert _profile("<d>")["recent"] == []
