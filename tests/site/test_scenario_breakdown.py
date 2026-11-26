"""Scenario and role breakdown (backlog item 12): `/scenarios`."""

import pytest

from league_site import SECURITY_HEADERS, create_app, scenario_breakdown
from league_site.store import MemorySiteStore

D1, D2 = "2026-11-20", "2026-11-21"


def _m(day, scenario, seller, buyer, outcome, su, bu, status="complete"):
    return {
        "date": day,
        "status": status,
        "scenario_id": scenario,
        "seller": seller,
        "buyer": buyer,
        "outcome": outcome,
        "seller_utility": su,
        "buyer_utility": bu,
    }


MATCHES = {
    f"{D1}_bike_sale_a_b": _m(D1, "bike_sale", "a", "b", "deal", 0.7, 0.3),
    f"{D1}_bike_sale_b_a": _m(D1, "bike_sale", "b", "a", "walk_away", 0.0, 0.0),
    f"{D1}_sublet_a_b": _m(D1, "sublet", "a", "b", "turn_limit", 0.0, 0.0),
    f"{D2}_bike_sale_a_b": _m(D2, "bike_sale", "a", "b", "deal", 0.5, 0.5),
    # An error and an unplayed match: never counted, whatever they hold.
    f"{D2}_bike_sale_b_a": {
        **_m(D2, "bike_sale", "b", "a", "deal", 1.0, 1.0, status="error"),
        "error_class": "provider_down",
    },
    f"{D2}_sublet_a_b": {"date": D2, "status": "not_played", "scenario_id": "sublet"},
    # Malformed complete documents: skipped without breaking the page.
    f"{D2}_sublet_b_a": {"date": D2, "status": "complete", "scenario_id": "sublet"},
    f"{D2}_x_a_b": _m(D2, "sublet", "a", "b", "deal", "0.9", 0.1),
    f"{D2}_y_a_b": _m(D2, "sublet", "a", "a", "deal", 0.9, 0.1),
    f"{D2}_z_a_b": _m(D2, None, "a", "b", "deal", 0.9, 0.1),
    f"{D2}_w_a_b": _m(D2, "sublet", "a", "b", "surrender", 0.9, 0.1),
}
ROUNDS = {D1: {"status": "complete"}, D2: {"status": "complete"}}
RATINGS = {"ratings": {"a": 1510.0, "b": 1490.0, "c": 1500.0}, "as_of": D2}


def _store():
    return MemorySiteStore(rounds=ROUNDS, matches=MATCHES, ratings=RATINGS)


@pytest.fixture
def client():
    return create_app(_store()).test_client()


def _row(section, player, role):
    return next(r for r in section["rows"] if r["player"] == player and r["role"] == role)


def test_counts_and_means_over_two_days():
    matches = [m for d in (D1, D2) for m in _store().matches(d)]
    sections = scenario_breakdown(matches, RATINGS["ratings"].keys())
    assert [s["scenario"] for s in sections] == ["bike_sale", "sublet"]
    bike, sublet = sections
    # a sold twice (two deals: 0.7 and 0.5), b bought twice; b sold once and a bought once
    # (a walk-away, 0 each).
    assert _row(bike, "a", "seller") == {
        "player": "a",
        "role": "seller",
        "played": 2,
        "deals": 2,
        "deal_rate": 1.0,
        "mean_utility": pytest.approx(0.6),
    }
    assert _row(bike, "b", "buyer")["mean_utility"] == pytest.approx(0.4)
    assert _row(bike, "b", "seller") == {
        "player": "b",
        "role": "seller",
        "played": 1,
        "deals": 0,
        "deal_rate": 0.0,
        "mean_utility": 0.0,
    }
    assert _row(bike, "a", "buyer")["played"] == 1
    # The sublet's only counted match is D1's turn limit.
    assert _row(sublet, "a", "seller")["played"] == 1
    assert _row(sublet, "a", "seller")["deals"] == 0
    assert _row(sublet, "b", "seller")["played"] == 0
    assert _row(sublet, "b", "seller")["deal_rate"] is None


def test_every_player_gets_a_row_in_every_scenario_and_role():
    matches = [m for d in (D1, D2) for m in _store().matches(d)]
    for s in scenario_breakdown(matches, RATINGS["ratings"].keys()):
        assert [(r["player"], r["role"]) for r in s["rows"]] == [
            (p, role) for p in ("a", "b", "c") for role in ("seller", "buyer")
        ]
        c = _row(s, "c", "seller")
        assert (c["played"], c["deal_rate"], c["mean_utility"]) == (0, None, None)


def test_breakdown_skips_non_dicts_and_has_no_sections_without_matches():
    assert scenario_breakdown([None, "x", 3, {}]) == []
    assert scenario_breakdown([], ["a"]) == []


def test_page_shows_the_counts(client):
    r = client.get("/scenarios")
    assert r.status_code == 200
    body = r.get_data(as_text=True)
    assert "<h2>bike_sale</h2>" in body and "<h2>sublet</h2>" in body
    assert (
        '<tr><td>a</td><td>seller</td><td class="num">2</td><td class="num">2</td>'
        '<td class="num">100%</td><td class="num">0.60</td></tr>'
    ) in body
    assert (
        '<tr><td>b</td><td>seller</td><td class="num">1</td><td class="num">0</td>'
        '<td class="num">0%</td><td class="num">0.00</td></tr>'
    ) in body


def test_a_model_with_no_matches_shows_dashes(client):
    body = client.get("/scenarios").get_data(as_text=True)
    dashes = '<td class="num">—</td>' * 4
    assert f"<tr><td>c</td><td>seller</td>{dashes}</tr>" in body
    assert f"<tr><td>b</td><td>seller</td>{dashes}</tr>" in body  # the sublet


def test_reads_every_round_not_just_recent():
    rounds = {f"2026-10-{d:02d}": {"status": "complete"} for d in range(1, 31)}
    matches = {"2026-10-01_old_a_b": _m("2026-10-01", "old_scenario", "a", "b", "deal", 0.5, 0.5)}
    body = create_app(MemorySiteStore(rounds=rounds, matches=matches)).test_client()
    assert "<h2>old_scenario</h2>" in body.get("/scenarios").get_data(as_text=True)


def test_renders_with_no_rounds():
    r = create_app(MemorySiteStore()).test_client().get("/scenarios")
    assert r.status_code == 200
    assert "No finished matches yet" in r.get_data(as_text=True)


def test_escapes_model_and_scenario_ids():
    matches = {f"{D1}_x": _m(D1, "<b>s</b>", "<i>a</i>", "b", "deal", 0.5, 0.5)}
    store = MemorySiteStore(rounds={D1: {"status": "complete"}}, matches=matches)
    body = create_app(store).test_client().get("/scenarios").get_data(as_text=True)
    assert "<i>a</i>" not in body and "&lt;i&gt;a&lt;/i&gt;" in body
    assert "<b>s</b>" not in body and "&lt;b&gt;s&lt;/b&gt;" in body


def test_linked_from_the_index(client):
    assert 'href="/scenarios"' in client.get("/").get_data(as_text=True)


def test_headers_and_read_only(client):
    r = client.get("/scenarios")
    for name, value in SECURITY_HEADERS.items():
        assert r.headers[name] == value
    assert client.get("/scenarios?scenario=<script>").data == r.data
    assert client.head("/scenarios").status_code == 200
    assert client.post("/scenarios").status_code == 405
    assert "<script" not in r.get_data(as_text=True)
