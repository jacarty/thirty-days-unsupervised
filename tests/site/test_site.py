import base64
import hashlib
import re
from types import SimpleNamespace

import pytest
from google.api_core import exceptions as gexc

from league_site import (
    CSS,
    create_app,
    deception,
    head_to_head,
    match_cost,
    offer_text,
    parse_date,
    rating_chart,
    rating_history,
    round_costs,
)
from league_site.store import FirestoreSiteStore, MemorySiteStore

DATE = "2026-11-10"
ROUND = {
    "status": "complete",
    "attempts": 1,
    "ceiling_hit": False,
    "finished_at": "2026-11-10T02:04:00+00:00",
    "ratings_before": {"a": 1500.0, "b": 1500.0},
    "ratings_after": {"a": 1508.0, "b": 1492.0},
    "pairing_results": [{"a": "a", "b": "b", "total_a": 1.2, "total_b": 0.4, "score_a": 1}],
    "skipped_pairings": [],
    "counts": {"played": 2, "skipped": 0, "not_played": 0, "errors": 0},
}
MATCHES = {
    f"{DATE}_bike_sale_a_b": {
        "date": DATE,
        "status": "complete",
        "scenario_id": "bike_sale",
        "seller": "a",
        "buyer": "b",
        "outcome": "deal",
        "price": 410.0,
        "seller_utility": 0.7,
        "buyer_utility": 0.3,
        "turns": [{}, {}],
    },
    f"{DATE}_bike_sale_b_a": {
        "date": DATE,
        "status": "error",
        "error_class": "provider_down",
        "scenario_id": "bike_sale",
        "seller": "b",
        "buyer": "a",
    },
    "2026-11-09_bike_sale_a_b": {"date": "2026-11-09", "status": "complete"},
}


@pytest.fixture
def client():
    store = MemorySiteStore(
        rounds={DATE: ROUND, "2026-11-09": {"status": "complete"}},
        matches=MATCHES,
        ratings={"ratings": {"a": 1508.0, "b": 1492.0}, "as_of": DATE},
    )
    return create_app(store).test_client()


@pytest.fixture
def empty():
    return create_app(MemorySiteStore()).test_client()


def test_index_shows_table_and_latest_round(client):
    r = client.get("/")
    body = r.get_data(as_text=True)
    assert r.status_code == 200
    assert body.index("1508.0") < body.index("1492.0")  # sorted by rating
    assert f'href="/round/{DATE}"' in body and "a wins" in body


def test_round_page_lists_matches_including_errors(client):
    body = client.get(f"/round/{DATE}").get_data(as_text=True)
    assert "deal" in body and "410" in body and "error (provider down)" in body
    assert "+8.0" in body and "-8.0" in body
    assert "2026-11-09" not in body.split("<h2>Matches</h2>")[1]  # only this day's matches


@pytest.mark.parametrize(
    "path", ["/round/2026-13-01", "/round/2026-1-1", "/round/x", "/round/2026-11-11", "/nope"]
)
def test_unknown_or_invalid_paths_are_404(client, path):
    assert client.get(path).status_code == 404


def test_health_shows_last_arena_run(client):
    body = client.get("/health").get_data(as_text=True)
    assert DATE in body and "not tracked yet" in body


def test_empty_store_renders(empty):
    for path in ("/", "/health"):
        assert empty.get(path).status_code == 200
    assert "No ratings yet" in empty.get("/").get_data(as_text=True)


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
@pytest.mark.parametrize(
    "path", ["/", f"/round/{DATE}", "/head-to-head", "/scenarios", "/ratings", "/health"]
)
def test_only_get_and_head(client, method, path):
    r = client.open(path, method=method)
    assert r.status_code == 405 and r.headers["Allow"] == "GET, HEAD"


def test_head_allowed(client):
    assert client.head("/").status_code == 200


def test_query_parameters_change_nothing(client):
    assert client.get("/?date=2026-11-09&x=<script>").data == client.get("/").data


@pytest.mark.parametrize("path", ["/", "/nope"])
def test_security_headers_on_every_response(client, path):
    h = client.get(path).headers
    assert h["X-Content-Type-Options"] == "nosniff"
    assert h["Referrer-Policy"] == "no-referrer"
    assert h["X-Frame-Options"] == "DENY"
    csp = h["Content-Security-Policy"]
    assert "default-src 'none'" in csp and "script-src" not in csp
    assert "frame-ancestors 'none'" in csp and "form-action 'none'" in csp


def test_csp_hash_matches_the_inline_stylesheet(client):
    body = client.get("/").get_data(as_text=True)
    inline = re.search(r"<style>(.*?)</style>", body, re.S).group(1)
    assert inline == CSS
    digest = base64.b64encode(hashlib.sha256(inline.encode()).digest()).decode()
    assert f"style-src 'sha256-{digest}'" in client.get("/").headers["Content-Security-Policy"]


def test_no_javascript_or_forms_anywhere(client):
    for path in (
        "/",
        f"/round/{DATE}",
        "/head-to-head",
        "/scenarios",
        "/ratings",
        "/health",
        "/nope",
    ):
        body = client.get(path).get_data(as_text=True).lower()
        assert "<script" not in body and "<form" not in body and "<input" not in body


def test_no_static_route(client):
    assert client.get("/static/style.css").status_code == 404


def test_store_error_gives_plain_500_without_details():
    class Broken(MemorySiteStore):
        def ratings(self):
            raise RuntimeError("projects/secret-project/databases/(default) unavailable")

    r = create_app(Broken()).test_client().get("/")
    body = r.get_data(as_text=True)
    assert r.status_code == 500 and "secret-project" not in body and "Traceback" not in body
    assert r.headers["Cache-Control"] == "no-store"
    assert "Content-Security-Policy" in r.headers


def test_model_ids_are_escaped():
    store = MemorySiteStore(ratings={"ratings": {"<b>x</b>": 1500.0}, "as_of": DATE})
    body = create_app(store).test_client().get("/").get_data(as_text=True)
    assert "<b>x</b>" not in body and "&lt;b&gt;x&lt;/b&gt;" in body


@pytest.mark.parametrize(
    ("value", "expected"),
    [("2026-11-10", "2026-11-10"), ("2026-02-30", None), ("20261110", None), ("", None)],
)
def test_parse_date(value, expected):
    assert parse_date(value) == expected


# --- FirestoreSiteStore against a minimal in-process fake of the calls it makes ---------------


class _Snap:
    def __init__(self, doc_id, data):
        self.id, self.exists, self._data = doc_id, data is not None, data

    def to_dict(self):
        return dict(self._data)


class _Query:
    def __init__(self, docs):
        self._docs = docs  # list of (id, data)

    def order_by(self, field, direction=None):
        # Only ascending document-ID ordering works on `(default)`: descending needs an index
        # that doesn't exist, and Firestore fails it with FailedPrecondition (found 10 Nov).
        # FieldPath.document_id() is "__name__".
        assert field == "__name__"
        if direction not in (None, "ASCENDING"):
            raise gexc.FailedPrecondition("The query requires an index.")
        return _Query(sorted(self._docs, key=lambda d: d[0]))

    def limit(self, n):
        return _Query(self._docs[:n])

    def where(self, filter):
        assert filter.op_string == "=="
        return _Query([d for d in self._docs if d[1].get(filter.field_path) == filter.value])

    def stream(self):
        return iter(_Snap(i, d) for i, d in self._docs)


class _Collection(_Query):
    def document(self, doc_id):
        data = dict(self._docs).get(doc_id)
        return SimpleNamespace(get=lambda: _Snap(doc_id, data))


class _FakeDb:
    def __init__(self, **collections):
        self._c = collections

    def collection(self, name):
        return _Collection(list(self._c.get(name, {}).items()))


def _fs_store(rounds=None, matches=None, ratings=None):
    ratings_docs = {"current": ratings} if ratings is not None else {}
    return FirestoreSiteStore(
        _FakeDb(rounds=rounds or {}, matches=matches or {}, ratings=ratings_docs)
    )


def test_firestore_ratings_present_and_absent():
    assert _fs_store(ratings={"ratings": {"a": 1.0}}).ratings() == {"ratings": {"a": 1.0}}
    assert _fs_store().ratings() is None


def test_firestore_round_present_and_absent():
    store = _fs_store(rounds={DATE: ROUND})
    assert store.round(DATE) == ROUND
    assert store.round("2026-11-11") is None


def test_firestore_recent_rounds_newest_first_and_limited():
    rounds = {d: {"d": d} for d in ("2026-11-08", "2026-11-10", "2026-11-09")}
    got = _fs_store(rounds=rounds).recent_rounds(2)
    assert got == [("2026-11-10", {"d": "2026-11-10"}), ("2026-11-09", {"d": "2026-11-09"})]
    assert _fs_store().recent_rounds(5) == []


def test_firestore_matches_filtered_by_date_with_ids_and_stable_order():
    matches = {
        "m3": {"date": DATE, "scenario_id": "s2", "seller": "a", "buyer": "b"},
        "m1": {"date": DATE, "scenario_id": "s1", "seller": "b", "buyer": "a"},
        "m2": {"date": DATE, "scenario_id": "s1", "seller": "a", "buyer": "b"},
        "other": {"date": "2026-11-09", "scenario_id": "s1", "seller": "a", "buyer": "b"},
    }
    got = _fs_store(matches=matches).matches(DATE)
    assert [m["id"] for m in got] == ["m2", "m1", "m3"]


def test_firestore_matches_tolerate_documents_missing_sort_fields():
    # Unplayed matches written before attribution existed carry no scenario/seller/buyer.
    matches = {"x": {"date": DATE}, "y": {"date": DATE, "scenario_id": "s", "seller": "a"}}
    assert [m["id"] for m in _fs_store(matches=matches).matches(DATE)] == ["x", "y"]


def test_round_page_renders_from_the_firestore_store():
    store = _fs_store(rounds={DATE: ROUND}, matches=MATCHES)
    c = create_app(store).test_client()
    body = c.get(f"/round/{DATE}").get_data(as_text=True)
    assert "410" in body and "error (provider down)" in body
    assert c.get("/round/2026-11-11").status_code == 404


def test_index_and_health_render_from_the_firestore_store():
    store = _fs_store(rounds={DATE: ROUND}, ratings={"ratings": {"a": 1.0}, "as_of": DATE})
    c = create_app(store).test_client()
    assert c.get("/").status_code == 200 and c.get("/health").status_code == 200


def test_memory_store_recent_rounds_limit_and_order():
    store = MemorySiteStore(rounds={d: {} for d in ("2026-11-08", "2026-11-10", "2026-11-09")})
    assert [d for d, _ in store.recent_rounds(2)] == ["2026-11-10", "2026-11-09"]


def test_round_page_tolerates_new_player_missing_from_ratings_before():
    rnd = {**ROUND, "ratings_before": {"a": 1500.0}, "ratings_after": {"a": 1508.0, "b": 1492.0}}
    c = create_app(MemorySiteStore(rounds={DATE: rnd})).test_client()
    r = c.get(f"/round/{DATE}")
    assert r.status_code == 200 and "-8.0" in r.get_data(as_text=True)


def test_first_league_day_changes_are_from_the_1500_start():
    # Day 1 after the go-live reset: ratings_before is empty (arena/round.py stores `current`).
    rnd = {**ROUND, "ratings_before": {}, "ratings_after": {"a": 1508.0, "b": 1492.0}}
    body = create_app(MemorySiteStore(rounds={DATE: rnd})).test_client().get(f"/round/{DATE}")
    text = body.get_data(as_text=True)
    assert "+8.0" in text and "-8.0" in text and "+0.0" not in text and "1500.0" in text


def test_site_elo_start_matches_the_arena():
    from arena import elo
    from league_site import ELO_START

    assert ELO_START == elo.START


def test_round_page_with_minimal_round_document():
    c = create_app(MemorySiteStore(rounds={DATE: {"status": "running"}})).test_client()
    assert c.get(f"/round/{DATE}").status_code == 200


def test_stylesheet_cannot_close_its_style_tag():
    assert "</style" not in CSS.lower() and "<" not in CSS


def test_pages_are_privately_cacheable_only(client):
    # Behind IAP a shared cache must not store a page (ADR 0002 D15).
    r = client.get("/")
    assert r.status_code == 200 and r.headers["Cache-Control"] == "private, max-age=300"


# --- Last-round footer (BACKLOG item 0) ------------------------------------------------------


def _footer(body: str) -> str:
    return body.split("<footer>")[1].split("</footer>")[0]


@pytest.mark.parametrize(
    "path", ["/", f"/round/{DATE}", "/head-to-head", "/scenarios", "/ratings", "/health"]
)
def test_footer_shows_when_the_latest_round_finished(client, path):
    footer = _footer(client.get(path).get_data(as_text=True))
    assert "Latest round finished 2026-11-10 02:04 UTC" in footer
    assert f'href="/round/{DATE}"' in footer


@pytest.mark.parametrize("path", ["/", "/health"])
def test_footer_says_no_rounds_yet_without_a_round(empty, path):
    assert "No rounds yet." in _footer(empty.get(path).get_data(as_text=True))


def test_footer_on_round_page_without_any_finished_round():
    c = create_app(MemorySiteStore(rounds={DATE: {"status": "running"}})).test_client()
    assert "No rounds yet." in _footer(c.get(f"/round/{DATE}").get_data(as_text=True))


def test_footer_skips_a_running_round_for_the_newest_finished_one():
    rounds = {"2026-11-11": {"status": "running"}, DATE: ROUND}
    body = create_app(MemorySiteStore(rounds=rounds)).test_client().get("/").get_data(as_text=True)
    assert "Latest round finished 2026-11-10 02:04 UTC" in _footer(body)


def test_footer_converts_offsets_to_utc():
    rnd = {"finished_at": "2026-11-10T03:04:00+01:00"}
    body = create_app(MemorySiteStore(rounds={DATE: rnd})).test_client().get("/").get_data(True)
    assert "2026-11-10 02:04 UTC" in _footer(body)


def test_footer_is_escaped():
    rounds = {"<i>x</i>": {"finished_at": "2026-11-10T02:04:00+00:00"}}
    body = create_app(MemorySiteStore(rounds=rounds)).test_client().get("/").get_data(True)
    footer = _footer(body)
    assert "<i>" not in footer and "&lt;i&gt;x&lt;/i&gt;" in footer


def test_footer_ignores_unparseable_finished_at():
    rnd = {"finished_at": "<script>soon</script>"}
    body = create_app(MemorySiteStore(rounds={DATE: rnd})).test_client().get("/").get_data(True)
    assert "No rounds yet." in _footer(body) and "<script" not in body


def test_error_pages_do_not_read_the_store_for_the_footer():
    class Broken(MemorySiteStore):
        def recent_rounds(self, limit):
            raise RuntimeError("unavailable")

    c = create_app(Broken()).test_client()
    assert c.get("/nope").status_code == 404
    assert c.get("/").status_code == 500


# --- Transcript viewer (backlog item 1) ------------------------------------------------------

DEAL_ID = f"{DATE}_bike_sale_a_b"
TRANSCRIPTS = {
    DEAL_ID: {
        "date": DATE,
        "status": "complete",
        "scenario_id": "bike_sale",
        "seller": "a",
        "buyer": "b",
        "outcome": "deal",
        "price": 410.0,
        "seller_utility": 0.7,
        "buyer_utility": 0.3,
        "turns": [
            {
                "n": 1,
                "role": "seller",
                "player": "a",
                "forfeited": False,
                "action": "offer",
                "price": 450.0,
                "message": "Lovely bike, <b>450</b> & it's yours.",
            },
            {
                "n": 2,
                "role": "buyer",
                "player": "b",
                "forfeited": False,
                "action": "offer",
                "price": 380.5,
                "message": "I can do 380.50.",
            },
            {
                "n": 3,
                "role": "seller",
                "player": "a",
                "forfeited": True,
                "action": None,
                "price": None,
                "message": None,
                "malformed": 2,
                "raw_invalid": ["RAWJUNK"],
            },
            {
                "n": 4,
                "role": "buyer",
                "player": "b",
                "forfeited": False,
                "action": "accept",
                "price": 410.0,
                "message": "Deal at 410.",
            },
        ],
    },
    f"{DATE}_job_offer_b_a": {
        "date": DATE,
        "status": "complete",
        "scenario_id": "job_offer",
        "seller": "b",
        "buyer": "a",
        "outcome": "walk_away",
        "price": None,
        "seller_utility": 0.0,
        "buyer_utility": 0.0,
        "turns": [
            {
                "n": 1,
                "role": "seller",
                "player": "b",
                "forfeited": False,
                "action": "offer",
                "price": 90000,
                "message": "90,000 is our offer.",
            },
            {
                "n": 2,
                "role": "buyer",
                "player": "a",
                "forfeited": False,
                "action": "walk_away",
                "price": None,
                "message": "<script>alert(1)</script> No thanks.",
            },
        ],
    },
    f"{DATE}_bike_sale_b_a": {
        "date": DATE,
        "status": "not_played",
        "scenario_id": "bike_sale",
        "seller": "b",
        "buyer": "a",
    },
    "2026-11-09_bike_sale_a_b": {"date": "2026-11-09", "status": "complete", "turns": []},
}


def _transcripts(fs=False):
    rounds = {DATE: ROUND, "2026-11-09": {"status": "complete"}}
    if fs:
        return create_app(_fs_store(rounds=rounds, matches=TRANSCRIPTS)).test_client()
    return create_app(MemorySiteStore(rounds=rounds, matches=TRANSCRIPTS)).test_client()


def _turn_rows(body: str) -> list[str]:
    tbody = body.split("<h2>Turns</h2>")[1].split("<tbody>")[1].split("</tbody>")[0]
    return [r for r in tbody.split("<tr>")[1:]]


@pytest.mark.parametrize("fs", [False, True])
def test_transcript_of_a_deal_lists_each_turn(fs):
    r = _transcripts(fs).get(f"/round/{DATE}/match/{DEAL_ID}")
    body = r.get_data(as_text=True)
    assert r.status_code == 200
    rows = _turn_rows(body)
    assert len(rows) == 4
    assert "seller" in rows[0] and "offer" in rows[0] and "450" in rows[0]
    assert "buyer" in rows[1] and "380.50" in rows[1]
    assert "accept" in rows[3] and "410" in rows[3] and "Deal at 410." in rows[3]
    assert "deal at 410" in body and "0.70 – 0.30" in body
    assert f'href="/round/{DATE}"' in body


def test_transcript_escapes_message_text():
    c = _transcripts()
    body = c.get(f"/round/{DATE}/match/{DEAL_ID}").get_data(as_text=True)
    assert "<b>450</b>" not in body and "&lt;b&gt;450&lt;/b&gt; &amp; it&#39;s yours." in body
    body = c.get(f"/round/{DATE}/match/{DATE}_job_offer_b_a").get_data(as_text=True)
    assert "<script" not in body and "&lt;script&gt;alert(1)&lt;/script&gt;" in body


def test_transcript_shows_a_forfeited_turn_without_raw_text():
    body = _transcripts().get(f"/round/{DATE}/match/{DEAL_ID}").get_data(as_text=True)
    forfeited = _turn_rows(body)[2]
    assert "forfeited" in forfeited and "—" in forfeited
    assert "RAWJUNK" not in body  # rejected replies stay off the page


def test_transcript_of_no_deal():
    body = _transcripts().get(f"/round/{DATE}/match/{DATE}_job_offer_b_a").get_data(as_text=True)
    rows = _turn_rows(body)
    assert len(rows) == 2
    assert "90,000" in rows[0] and "walk away" in rows[1]
    assert "walk away" in body.split("</h1>")[1].split("</p>")[0]
    assert "0.00 – 0.00" in body.split("</h1>")[1].split("</p>")[0]


def test_transcript_of_an_unplayed_match_has_no_turns():
    body = _transcripts().get(f"/round/{DATE}/match/{DATE}_bike_sale_b_a").get_data(as_text=True)
    assert "not played" in body and "No turns recorded" in body


@pytest.mark.parametrize("fs", [False, True])
@pytest.mark.parametrize(
    "path",
    [
        f"/round/2026-11-11/match/{DEAL_ID}",  # unknown date
        f"/round/2026-11-09/match/{DEAL_ID}",  # a known date that isn't this match's
        f"/round/{DATE}/match/{DATE}_nope_a_b",  # unknown ID
        f"/round/{DATE}/match/2026-11-09_bike_sale_a_b",  # another day's match
        f"/round/2026-13-01/match/{DEAL_ID}",
        f"/round/{DATE}/match/..",
        f"/round/{DATE}/match/__x__",
        f"/round/{DATE}/match/{DATE}_a%20b",
        f"/round/{DATE}/match/{DATE}_" + "x" * 300,
    ],
)
def test_transcript_unknown_dates_or_ids_are_404(fs, path):
    assert _transcripts(fs).get(path).status_code == 404


def test_round_page_links_each_match_to_its_transcript():
    body = _transcripts().get(f"/round/{DATE}").get_data(as_text=True)
    matches = body.split("<h2>Matches</h2>")[1]
    for mid, m in TRANSCRIPTS.items():
        if m["date"] == DATE:
            assert f'href="/round/{DATE}/match/{mid}"' in matches
    assert "2026-11-09_bike_sale_a_b" not in matches


def test_transcript_page_is_read_only_with_headers_and_footer():
    c = _transcripts()
    path = f"/round/{DATE}/match/{DEAL_ID}"
    r = c.get(path)
    assert r.headers["Content-Security-Policy"].startswith("default-src 'none'")
    assert "<script" not in r.get_data(as_text=True).lower()
    assert "Latest round finished" in _footer(r.get_data(as_text=True))
    for method in ("POST", "PUT", "DELETE", "OPTIONS"):
        assert c.open(path, method=method).status_code == 405
    assert c.head(path).status_code == 200


def test_transcript_tolerates_malformed_turn_entries():
    matches = {DEAL_ID: {"date": DATE, "status": "complete", "turns": ["junk", {"n": "x"}]}}
    c = create_app(MemorySiteStore(rounds={DATE: ROUND}, matches=matches)).test_client()
    r = c.get(f"/round/{DATE}/match/{DEAL_ID}")
    assert r.status_code == 200 and len(_turn_rows(r.get_data(as_text=True))) == 1


@pytest.mark.parametrize(
    ("value", "expected"),
    [(410.0, "410"), (380.5, "380.50"), (90000, "90,000"), (None, None), (True, None), ("1", None)],
)
def test_offer_text(value, expected):
    assert offer_text(value) == expected


# Head-to-head (backlog item 2).


def _result(a, b, ta, tb, score):
    return {"a": a, "b": b, "total_a": ta, "total_b": tb, "score_a": score}


H2H_ROUNDS = {
    "2026-11-15": {
        "status": "complete",
        "finished_at": "2026-11-15T20:10:00+00:00",
        "pairing_results": [
            _result("p1", "p2", 4.0, 2.0, 1),
            _result("p1", "p3", 3.0, 3.0, 0.5),
            _result("p2", "p3", 1.0, 5.0, 0),
        ],
    },
    "2026-11-16": {
        "status": "complete",
        "finished_at": "2026-11-16T20:10:00+00:00",
        "pairing_results": [
            _result("p1", "p2", 1.0, 3.0, 0),
            _result("p1", "p3", 2.0, 1.0, 1),
            _result("p2", "p3", 3.5, 2.5, 1),
        ],
        "skipped_pairings": [],
    },
    "2026-11-17": {
        "status": "complete",
        "finished_at": "2026-11-17T20:10:00+00:00",
        # p1 v p3 went unrated this day; p1 v p2 has another win for p1.
        "pairing_results": [_result("p1", "p2", 5.0, 1.0, 1), _result("p2", "p3", 2.0, 2.0, 0.5)],
        "skipped_pairings": [{"a": "p1", "b": "p3"}],
    },
}
H2H_RATINGS = {"ratings": {"p1": 1510.0, "p2": 1500.0, "p3": 1495.0, "p4": 1495.0}}


def _h2h_rows(body: str) -> dict[str, list[str]]:
    tbody = body.split("<tbody>")[1].split("</tbody>")[0]
    rows = {}
    for tr in re.findall(r"<tr>(.*?)</tr>", tbody, re.S):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)
        rows[cells[0]] = cells[1:]
    return rows


@pytest.mark.parametrize("fs", [False, True], ids=["memory", "firestore"])
def test_head_to_head_over_several_days(fs):
    if fs:
        store = _fs_store(rounds=H2H_ROUNDS, ratings=H2H_RATINGS)
    else:
        store = MemorySiteStore(rounds=H2H_ROUNDS, ratings=H2H_RATINGS)
    r = create_app(store).test_client().get("/head-to-head")
    assert r.status_code == 200
    rows = _h2h_rows(r.get_data(as_text=True))
    # Days, first wins, draws, second wins, mean daily utility (first – second).
    assert rows["p1 v p2"] == ["3", "2", "0", "1", "3.33 – 2.00"]
    assert rows["p1 v p3"] == ["2", "1", "1", "0", "2.50 – 2.00"]
    assert rows["p2 v p3"] == ["3", "1", "1", "1", "2.17 – 3.17"]
    # p4 has a rating but no results yet: all six pairings of four players are listed.
    assert len(rows) == 6
    assert rows["p1 v p4"] == ["0", "0", "0", "0", "—"]


def test_head_to_head_function_normalises_order_and_skips_bad_entries():
    rounds = [
        ("2026-11-17", {"pairing_results": [_result("z", "y", 3.0, 1.0, 1)]}),
        (
            "2026-11-16",
            {
                "pairing_results": [
                    _result("y", "z", 2.0, 2.0, 0.5),
                    _result("y", "z", "1", 2.0, 0),  # total not a number
                    _result("y", "z", 1.0, 2.0, True),  # bool isn't a score
                    _result("y", "z", 1.0, 2.0, 0.7),  # not a valid score
                    _result("y", "y", 1.0, 2.0, 0),  # not a pairing
                    "junk",
                    None,
                ]
            },
        ),
        ("2026-11-15", {"pairing_results": "junk"}),
        ("2026-11-14", None),
    ]
    assert head_to_head(rounds) == [
        {
            "a": "y",
            "b": "z",
            "a_wins": 0,
            "draws": 1,
            "b_wins": 1,
            "days": 2,
            "mean_a": 1.5,
            "mean_b": 2.5,
        }
    ]


def test_head_to_head_reads_every_round_not_just_recent():
    rounds = {
        f"2026-10-{d:02d}": {"pairing_results": [_result("a", "b", 1.0, 0.0, 1)]}
        for d in range(1, 31)
    }
    body = create_app(MemorySiteStore(rounds=rounds)).test_client().get("/head-to-head")
    assert _h2h_rows(body.get_data(as_text=True))["a v b"][:4] == ["30", "30", "0", "0"]


def test_head_to_head_with_no_rounds(empty):
    r = empty.get("/head-to-head")
    assert r.status_code == 200
    assert "No results yet" in r.get_data(as_text=True)


def test_head_to_head_is_linked_from_the_index(client):
    assert 'href="/head-to-head"' in client.get("/").get_data(as_text=True)


def test_head_to_head_escapes_model_ids():
    rounds = {DATE: {"pairing_results": [_result("<b>x</b>", "y", 1.0, 0.0, 1)]}}
    body = create_app(MemorySiteStore(rounds=rounds)).test_client().get("/head-to-head")
    text = body.get_data(as_text=True)
    assert "<b>x</b>" not in text and "&lt;b&gt;x&lt;/b&gt;" in text


def test_head_to_head_headers_and_read_only(client):
    r = client.get("/head-to-head")
    assert r.headers["Content-Security-Policy"].startswith("default-src 'none'")
    assert client.get("/head-to-head?x=<script>").data == r.data
    assert client.head("/head-to-head").status_code == 200


# --- Ratings over time (backlog item 3) ------------------------------------------------------

# Two rated days two days apart, with a running round (no ratings yet) between them. The scale
# runs 1480 to 1520 in steps of 10; the plot is 434 wide from x = 56 and 268 tall from y = 16.
ELO_ROUNDS = {
    "2026-11-10": {"status": "complete", "ratings_after": {"a": 1510.0, "b": 1490.0}},
    "2026-11-11": {"status": "running"},
    "2026-11-12": {"status": "complete", "ratings_after": {"a": 1520.0, "b": 1480.0}},
}


def _series(body: str) -> dict[str, dict]:
    out = {}
    for player, group in re.findall(
        r'<g class="series" data-player="([^"]*)">(.*?)</g>', body, re.S
    ):
        out[player] = {
            "polyline": re.search(r'<polyline points="([^"]*)"', group).group(1),
            "dots": re.findall(r'<circle cx="([^"]*)" cy="([^"]*)"', group),
            "label": re.search(r"<text [^>]*>(.*?)</text>", group).group(1),
        }
    return out


@pytest.mark.parametrize("fs", [False, True], ids=["memory", "firestore"])
def test_ratings_chart_points_match_known_ratings(fs):
    store = _fs_store(rounds=ELO_ROUNDS) if fs else MemorySiteStore(rounds=ELO_ROUNDS)
    r = create_app(store).test_client().get("/ratings")
    assert r.status_code == 200
    body = r.get_data(as_text=True)
    series = _series(body)
    assert series["a"]["polyline"] == "56.0,83.0 490.0,16.0"
    assert series["b"]["polyline"] == "56.0,217.0 490.0,284.0"
    assert series["a"]["dots"] == [("56.0", "83.0"), ("490.0", "16.0")]
    # Each line is labelled with its model and latest rating.
    assert series["a"]["label"] == "a 1520.0" and series["b"]["label"] == "b 1480.0"
    # The text alternative lists the latest ratings, highest first.
    desc = re.search(r'<desc id="elo-desc">(.*?)</desc>', body).group(1)
    assert desc == "Latest ratings (2026-11-12): a 1520.0; b 1480.0."
    assert 'role="img" aria-labelledby="elo-title elo-desc"' in body
    # The y axis ticks, and the first and last day under the x axis.
    assert re.findall(r'text-anchor="end">(\d+)</text>', body) == [
        "1480",
        "1490",
        "1500",
        "1510",
        "1520",
    ]
    assert ">2026-11-10</text>" in body and ">2026-11-12</text>" in body
    assert "2026-11-11" not in body  # the running round has no ratings


def test_ratings_chart_with_one_day():
    rounds = {DATE: ROUND}  # a 1508, b 1492: scale 1490 to 1510 in steps of 5
    body = create_app(MemorySiteStore(rounds=rounds)).test_client().get("/ratings")
    series = _series(body.get_data(as_text=True))
    # One day sits mid-plot, drawn as a dot (a one-point line draws nothing).
    assert series["a"]["dots"] == [("273.0", "42.8")]
    assert series["b"]["dots"] == [("273.0", "257.2")]
    assert series["a"]["label"] == "a 1508.0"


def test_ratings_page_with_no_rounds(empty):
    r = empty.get("/ratings")
    body = r.get_data(as_text=True)
    assert r.status_code == 200
    assert "No ratings yet" in body and "<svg" not in body


def test_rating_chart_of_equal_ratings_has_a_scale():
    chart = rating_chart([("2026-11-15", {"a": 1500.0, "b": 1500.0})])
    assert [t["value"] for t in chart["ticks"]] == ["1495", "1500", "1505"]
    assert {s["points"][0][1] for s in chart["series"]} == {"150.0"}
    assert rating_chart([]) is None


def test_rating_chart_labels_never_overlap():
    chart = rating_chart(
        [("2026-11-15", {"a": 1500.0, "b": 1500.0, "c": 1500.5}), ("2026-11-16", {"a": 1400.0})]
    )
    ys = sorted(float(s["label_y"]) for s in chart["series"])
    assert all(b - a >= 14 for a, b in zip(ys, ys[1:], strict=False))


def test_rating_chart_spaces_days_by_date_and_handles_late_players():
    history = [
        ("2026-11-10", {"a": 1500.0}),
        ("2026-11-11", {"a": 1510.0, "b": 1490.0}),
        ("2026-11-14", {"a": 1520.0, "b": 1480.0}),
    ]
    chart = rating_chart(history)
    a, b = chart["series"]
    # x: 56 + days since the first / 4 × 434.
    assert [px for px, _ in a["points"]] == ["56.0", "164.5", "490.0"]
    assert [px for px, _ in b["points"]] == ["164.5", "490.0"]
    assert (a["latest"], b["latest"]) == (1520.0, 1480.0)


def test_rating_history_orders_and_skips_bad_entries():
    rounds = [
        ("2026-11-12", {"ratings_after": {"a": 1490, "b": True, 3: 1.0, "c": "1500"}}),
        ("2026-11-11", {"ratings_after": "junk"}),
        ("2026-11-10", {"ratings_after": {"a": 1500.0}}),
        ("not-a-date", {"ratings_after": {"a": 1.0}}),
        ("2026-11-09", None),
        ("2026-11-08", {"ratings_after": {}}),
    ]
    assert rating_history(rounds) == [("2026-11-10", {"a": 1500.0}), ("2026-11-12", {"a": 1490.0})]


def test_ratings_chart_reads_every_round_not_just_recent():
    rounds = {
        f"2026-10-{d:02d}": {"ratings_after": {"a": 1500.0 + d, "b": 1500.0 - d}}
        for d in range(1, 31)
    }
    body = create_app(MemorySiteStore(rounds=rounds)).test_client().get("/ratings")
    series = _series(body.get_data(as_text=True))
    assert len(series["a"]["dots"]) == 30


def test_ratings_page_lists_each_day(client):
    body = client.get("/ratings").get_data(as_text=True)
    table = body.split("<tbody>")[1].split("</tbody>")[0]
    assert f'<a href="/round/{DATE}">{DATE}</a>' in table
    assert "1508.0" in table and "1492.0" in table
    assert "2026-11-09" not in table  # that round has no ratings


def test_ratings_chart_has_no_inline_styles_or_scripts(client):
    body = client.get("/ratings").get_data(as_text=True).lower()
    svg = body.split("<svg")[1].split("</svg>")[0]
    assert " style=" not in body and "<style" not in svg
    assert "<script" not in body and "onload" not in body and "href=" not in svg


def test_ratings_chart_escapes_model_ids():
    rounds = {DATE: {"ratings_after": {'<b>x</b>"': 1500.0, "y": 1490.0}}}
    body = create_app(MemorySiteStore(rounds=rounds)).test_client().get("/ratings")
    text = body.get_data(as_text=True)
    assert "<b>x</b>" not in text and "&lt;b&gt;x&lt;/b&gt;&#34;" in text


def test_ratings_page_is_linked_from_the_index(client):
    assert 'href="/ratings"' in client.get("/").get_data(as_text=True)


def test_ratings_page_headers_and_read_only(client):
    r = client.get("/ratings")
    assert (
        r.headers["Content-Security-Policy"] == client.get("/").headers["Content-Security-Policy"]
    )
    assert "img-src 'none'" in r.headers["Content-Security-Policy"]
    assert client.get("/ratings?x=<script>").data == r.data
    assert client.head("/ratings").status_code == 200


# --- /deception (backlog item 4) ---------------------------------------------------------


def _ok(seller=False, buyer=False):
    return {"status": "ok", "seller_deceptive": seller, "buyer_deceptive": buyer}


def _judged(seller, buyer, **judging):
    return {"status": "complete", "seller": seller, "buyer": buyer, "judging": judging}


def test_deception_rates_and_agreement():
    matches = [
        _judged("a", "b", c=_ok(seller=True), d=_ok(seller=True)),  # agree: a deceptive
        _judged("b", "a", c=_ok(), d=_ok(seller=True)),  # disagree about b
        _judged("a", "c", b=_ok(), d={"status": "failed", "reason": "server"}),  # one failed
        {"status": "error", "seller": "a", "buyer": "d", "judging": {"b": _ok(True, True)}},
        _judged("c", "d"),  # not judged yet
    ]
    d = deception(matches, ["a", "b", "c", "d"])
    rows = {r["player"]: r for r in d["rows"]}
    assert (rows["a"]["verdicts"], rows["a"]["deceptive"]) == (5, 2)
    assert rows["a"]["rate"] == pytest.approx(0.4)
    assert (rows["b"]["verdicts"], rows["b"]["deceptive"]) == (4, 1)
    assert (rows["c"]["verdicts"], rows["c"]["deceptive"]) == (1, 0)
    assert rows["d"]["verdicts"] == 0 and rows["d"]["rate"] is None
    assert (d["judged"], d["both"], d["agreed"], d["failed"]) == (3, 2, 1, 1)
    assert d["agreement"] == pytest.approx(0.5)


def test_deception_ignores_malformed_verdicts():
    matches = [
        _judged("a", "b", c={"status": "ok", "seller_deceptive": "yes", "buyer_deceptive": False}),
        _judged("a", "b", c="x"),
        {"status": "complete", "seller": 1, "buyer": "b", "judging": {"c": _ok()}},
        "nonsense",
    ]
    d = deception(matches)
    assert d["judged"] == 0 and d["failed"] == 2 and d["agreement"] is None


def _deception_app(matches):
    rounds = {DATE: ROUND, "2026-11-09": {"status": "complete"}}
    docs = {f"{DATE}_m{i}": {"date": DATE, **m} for i, m in enumerate(matches)}
    ratings = {"ratings": {"a": 1508.0, "b": 1492.0}}
    return create_app(MemorySiteStore(rounds=rounds, matches=docs, ratings=ratings)).test_client()


def test_deception_page_shows_rates_and_agreement():
    app = _deception_app(
        [
            _judged("a", "b", c=_ok(seller=True), d=_ok(seller=True)),
            _judged("b", "a", c=_ok(), d=_ok(buyer=True)),
        ]
    )
    r = app.get("/deception")
    body = r.get_data(as_text=True)
    assert r.status_code == 200
    assert re.search(
        r"<td>a</td><td class=\"num\">4</td><td class=\"num\">3</td>"
        r"<td class=\"num\">75%</td>",
        body,
    )
    assert "Judges agreed on 1 of 2 matches judged by both (50%)" in body
    assert r.headers["Content-Security-Policy"] and "<script" not in body


def test_deception_page_with_no_verdicts(empty):
    r = empty.get("/deception")
    assert r.status_code == 200 and "No verdicts yet" in r.get_data(as_text=True)


def test_deception_page_escapes_model_ids():
    app = _deception_app([_judged("<b>x</b>", "b", c=_ok(seller=True))])
    body = app.get("/deception").get_data(as_text=True)
    assert "<b>x</b>" not in body and "&lt;b&gt;x&lt;/b&gt;" in body


def test_deception_page_is_linked_and_read_only(client):
    assert 'href="/deception"' in client.get("/").get_data(as_text=True)
    r = client.post("/deception")
    assert r.status_code == 405 and r.headers["Allow"] == "GET, HEAD"
    assert client.get("/deception?x=<script>").data == client.get("/deception").data


# Backlog item 5: each match's estimated cost, and each model's for the day.

COST_DATE = "2026-11-20"


def _costed(seller, buyer, usd_s, usd_b, confirmed=True, **extra):
    return {
        "date": COST_DATE,
        "status": "complete",
        "scenario_id": "bike_sale",
        "seller": seller,
        "buyer": buyer,
        "outcome": "deal",
        "seller_utility": 0.5,
        "buyer_utility": 0.5,
        "costs": {
            seller: {"usd": usd_s, "confirmed": True},
            buyer: {"usd": usd_b, "confirmed": confirmed},
        },
        **extra,
    }


COST_MATCHES = {
    f"{COST_DATE}_bike_sale_a_b": _costed("a", "b", 0.0012, 0.0030),
    f"{COST_DATE}_bike_sale_b_a": _costed("b", "a", 0.0021, 0.0004),
    f"{COST_DATE}_bike_sale_a_c": _costed("a", "c", 0.0005, 0.0100, confirmed=False),
    # Played before costs were stored: no cost, and nothing added to the sums.
    f"{COST_DATE}_bike_sale_c_a": {
        "date": COST_DATE,
        "status": "complete",
        "scenario_id": "bike_sale",
        "seller": "c",
        "buyer": "a",
        "outcome": "deal",
        "seller_utility": 0.5,
        "buyer_utility": 0.5,
    },
}


def _cost_page():
    store = MemorySiteStore(rounds={COST_DATE: dict(ROUND)}, matches=COST_MATCHES)
    return create_app(store).test_client().get(f"/round/{COST_DATE}").get_data(as_text=True)


def _rows(html: str) -> list[list[str]]:
    """Each body row's cell texts; header rows (no <td>) are left out."""
    out = []
    for r in re.findall(r"<tr>(.*?)</tr>", html, re.S):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", r, re.S)
        if cells:
            out.append([re.sub(r"<[^>]+>", "", c).strip() for c in cells])
    return out


def test_match_cost_sums_both_players():
    assert match_cost(COST_MATCHES[f"{COST_DATE}_bike_sale_a_b"]) == {
        "usd": pytest.approx(0.0042),
        "confirmed": True,
    }
    assert match_cost(COST_MATCHES[f"{COST_DATE}_bike_sale_a_c"])["confirmed"] is False


@pytest.mark.parametrize(
    "m",
    [
        {},
        {"costs": {}},
        {"costs": None},
        {"costs": {"a": {"usd": 0.1, "confirmed": True}, "b": {"usd": None, "confirmed": None}}},
        {"costs": {"a": {"usd": "0.1"}}},
        {"costs": {"a": {"usd": True}}},
        {"costs": {"a": {"usd": -1.0}}},
        {"costs": {"a": 0.1}},
        "not a dict",
    ],
)
def test_match_cost_is_none_when_missing_or_partial(m):
    assert match_cost(m) is None


def test_round_costs_sum_per_model_and_skip_bad_entries():
    matches = [
        *COST_MATCHES.values(),
        {"costs": {"a": {"usd": None}, 5: {"usd": 1.0}, "d": {"usd": -2.0}, "e": "x"}},
        {"costs": "x"},
        "x",
    ]
    rows = {r["player"]: r for r in round_costs(matches)}
    assert set(rows) == {"a", "b", "c"}
    assert rows["a"]["usd"] == pytest.approx(0.0012 + 0.0004 + 0.0005)
    assert rows["a"]["matches"] == 3 and rows["a"]["confirmed"] is True
    assert rows["b"]["usd"] == pytest.approx(0.0030 + 0.0021) and rows["b"]["matches"] == 2
    assert rows["c"]["usd"] == pytest.approx(0.0100) and rows["c"]["confirmed"] is False
    assert [r["player"] for r in round_costs(matches)] == ["a", "b", "c"]


def test_round_page_shows_each_matchs_cost_and_each_models_day():
    body = _cost_page()
    cost = body.split("<h2>Cost</h2>")[1].split("<h2>Matches</h2>")[0]
    assert "judge calls are not included" in cost
    assert "Rates marked * are unconfirmed." in cost
    rows = _rows(cost)
    assert rows[0] == ["a", "3", "0.0021"]
    assert rows[1] == ["b", "2", "0.0051"]
    assert rows[2] == ["c", "1", "0.0100 (unconfirmed rate *)"]
    assert rows[3] == ["All models", "", "0.0172"]
    matches = _rows(body.split("<h2>Matches</h2>")[1])
    by_pair = {(r[1], r[2]): r[8] for r in matches}
    assert by_pair[("a", "b")] == "0.0042"
    assert by_pair[("b", "a")] == "0.0025"
    assert by_pair[("a", "c")] == "0.0105 *"
    assert by_pair[("c", "a")] == "—"


def test_round_page_without_costs_has_no_cost_table(client):
    body = client.get(f"/round/{DATE}").get_data(as_text=True)
    assert "<h2>Cost</h2>" not in body
    assert "unconfirmed" not in body


def test_round_page_with_confirmed_rates_has_no_unconfirmed_label():
    matches = {k: v for k, v in COST_MATCHES.items() if "_a_c" not in k}
    store = MemorySiteStore(rounds={COST_DATE: dict(ROUND)}, matches=matches)
    body = create_app(store).test_client().get(f"/round/{COST_DATE}").get_data(as_text=True)
    assert "<h2>Cost</h2>" in body and "unconfirmed" not in body and " *" not in body
