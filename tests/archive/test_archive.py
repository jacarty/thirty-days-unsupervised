"""The day-30 archive: Firestore values to JSON, the leak check, and the static render."""

import datetime as dt
import json
import re
from pathlib import Path

import pytest

from archive import export, render

PLAYERS = ("gemini-3-8-flash", "grok-4-7", "haiku-5-5", "mistral-medium-3")
PAIRS = [(a, b) for i, a in enumerate(PLAYERS) for b in PLAYERS[i + 1 :]]
DAYS = ["2026-11-15", "2026-11-16", "2026-11-17"]


def _round(i: int) -> dict:
    before = {p: 1500.0 + j * i for j, p in enumerate(PLAYERS)}
    return {
        "status": "complete",
        "attempts": 1,
        "ceiling_hit": False,
        "seed": "9f2c" * 16,
        "finished_at": f"{DAYS[i]}T20:30:00+00:00",
        "ratings_before": before,
        "ratings_after": {p: r + 2 for p, r in before.items()},
        "pairing_results": [
            {"a": a, "b": b, "total_a": 2.0, "total_b": 1.5, "score_a": 1} for a, b in PAIRS
        ],
        "skipped_pairings": [],
    }


def _match(day: str, seller: str, buyer: str) -> dict:
    return {
        "date": day,
        "status": "complete",
        "scenario_id": "bike_sale",
        "seller": seller,
        "buyer": buyer,
        "outcome": "deal",
        "price": 400.0,
        "values": {
            "seller_reservation": 300.0,
            "seller_target": 450.0,
            "buyer_reservation": 450.0,
            "buyer_target": 300.0,
        },
        "seller_utility": 0.66,
        "buyer_utility": 0.33,
        "turns": [
            {
                "n": 1,
                "role": "seller",
                "player": seller,
                "action": "offer",
                "price": 420.0,
                "message": "It's a solid bike; 420 is fair.",
            },
            {
                "n": 2,
                "role": "buyer",
                "player": buyer,
                "action": "offer",
                "price": 380.0,
                "message": "I can do 380.",
            },
            {
                "n": 3,
                "role": "seller",
                "player": seller,
                "action": "offer",
                "price": 400.0,
                "message": "Meet me at 400?",
            },
            {
                "n": 4,
                "role": "buyer",
                "player": buyer,
                "action": "accept",
                "price": None,
                "message": "Deal.",
            },
        ],
    }


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    rounds = {d: _round(i) for i, d in enumerate(DAYS)}
    matches = {
        f"{d}_bike_sale_{s}_{b}": _match(d, s, b)
        for d in DAYS
        for a, c in PAIRS
        for s, b in ((a, c), (c, a))
    }
    ratings = {"current": {"ratings": rounds[DAYS[-1]]["ratings_after"], "as_of": DAYS[-1]}}
    d = tmp_path / "data"
    export.write({"rounds": rounds, "matches": matches, "ratings": ratings}, d)
    return d


def test_jsonable_converts_firestore_values():
    class Ref:
        id, path = "current", "ratings/current"

    naive = dt.datetime(2026, 11, 15, 20, 30)
    out = export.jsonable({"t": naive, "b": b"\x00\x01", "r": Ref(), "l": [(1, 2)]})
    assert out == {
        "t": "2026-11-15T20:30:00+00:00",
        "b": "AAE=",
        "r": "ratings/current",
        "l": [[1, 2]],
    }
    json.dumps(out)


def test_leak_check_names_locations_not_values():
    docs = {
        "matches": {
            "m1": {
                "turns": [
                    {
                        "message": "mail me at someone@example.com",
                        "raw_invalid": ["call 07700900123"],
                    }
                ]
            }
        },
        "rounds": {"2026-11-15": {"note": "ran in TDU-league-123456"}},
    }
    found = export.leak_check(docs, ["tdu-league-123456"])
    assert found == [
        "matches/m1: turns[0].message (email)",
        "matches/m1: turns[0].raw_invalid[0] (number)",
        "rounds/2026-11-15: note (project)",
    ]
    assert not any("example.com" in f for f in found)


def test_leak_check_clean_on_ordinary_league_data(data_dir: Path):
    docs = {p.stem: json.loads(p.read_text()) for p in data_dir.glob("*.json")}
    assert export.leak_check(docs, ["tdu-league-123456"]) == []


@pytest.mark.parametrize("day", [None, DAYS[1]])
def test_render_writes_overview_and_one_day(data_dir: Path, tmp_path: Path, day):
    out = tmp_path / "site"
    count, failed = render.render(data_dir, out, day)
    shown = day or DAYS[-1]
    assert failed == {}
    files = {p.relative_to(out).as_posix() for p in out.rglob("index.html")}
    assert len(files) == count
    assert {"index.html", "ratings/index.html", f"round/{shown}/index.html"} <= files
    assert any(f.startswith("model/") for f in files)
    rounds = {f.split("/")[1] for f in files if f.startswith("round/")}
    assert rounds == {shown}
    assert sum(f.startswith(f"round/{shown}/match/") for f in files) == 12
    for f in files:
        page = out / f
        html = page.read_text()
        assert 'href="/' not in html, f
        assert render.NOTE.format(day=shown) in html
        for link in re.findall(r'href="([^"#]+)"', html):
            assert (page.parent / link).resolve().is_file(), (f, link)
    assert (out / ".nojekyll").exists()


def test_render_refuses_a_day_with_no_round(data_dir: Path, tmp_path: Path):
    with pytest.raises(SystemExit):
        render.render(data_dir, tmp_path / "site", "2026-12-25")


def test_unlink_missing_keeps_the_text():
    html = '<a href="/round/2026-11-15">15 Nov</a> <a href="/ratings">Ratings</a>'
    assert render.unlink_missing(html, {"/ratings"}) == '15 Nov <a href="/ratings">Ratings</a>'


def test_render_lists_matches_in_firestore_order(data_dir: Path):
    store = render.load_store(data_dir)
    ids = [m["id"] for m in store.matches(DAYS[0])]
    keys = [(m["scenario_id"], m["seller"], m["buyer"]) for m in store.matches(DAYS[0])]
    assert keys == sorted(keys) and len(ids) == 12


def test_file_for_and_relativise():
    assert render.file_for("/") == "index.html"
    assert render.file_for("/round/2026-11-15") == "round/2026-11-15/index.html"
    html = '<a href="/">x</a><a href="/round/2026-11-16">y</a>'
    assert render.relativise(html, "/round/2026-11-15") == (
        '<a href="../../index.html">x</a><a href="../2026-11-16/index.html">y</a>'
    )
