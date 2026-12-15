"""league-site: the league's read-only, server-rendered site (setup §5.1).

GET routes and nothing else: `/` (the league table, with each model's record),
`/round/<date>` (with each match's estimated cost and
each model's for the day), `/round/<date>/match/<id>` (a match's
sanitised transcript, with links to its neighbours in the round), `/round/<date>/transcript.txt`
(every match of the round as one plain-text transcript), `/head-to-head` (each
pairing's record across all days), `/scenarios`
(each model's record in each scenario, as seller and as buyer), `/ratings` (each
model's rating by day, as a server-rendered SVG chart), `/deception` (each model's deception
rate and the judges' agreement rate), `/reliability` (each model's errors, malformed replies and
forfeits by day), `/costs` (each model's estimated cost by day and across the league),
`/usage` (each model's tokens and latency by day and across the league), `/pace` (each model's
match lengths by outcome, and the deals it accepted and walk-aways it made), `/model/<name>`
(one model's rating, record, totals and recent matches) and `/health`.
There are no forms, no query parameters that do anything, no client-side JavaScript and no
static route: the one stylesheet is inlined and allowed by its hash in the
Content-Security-Policy. Every response carries the security headers below, including error
pages.

Run under gunicorn (see the Dockerfile's `site` target): `gunicorn league_site.wsgi:app`.
"""

import base64
import hashlib
import logging
import math
import re
from datetime import UTC, datetime
from datetime import date as Date
from importlib import resources

from flask import Flask, Response, abort, render_template, request
from werkzeug.exceptions import HTTPException

from league_site.store import SiteStore

log = logging.getLogger(__name__)
ALLOWED_METHODS = frozenset({"GET", "HEAD"})
RECENT_ROUNDS = 14
# Every round, for the head-to-head page: a 30-day league has about 30, so this is ample.
ALL_ROUNDS = 1000
# arena.elo.START: a player with no rating yet starts here (the site image has no arena package;
# a test keeps the two equal).
ELO_START = 1500.0
# A match ID as arena.round.match_id writes it: "<date>_<scenario>_<seller>_<buyer>". Anything
# else is a 404 before the store is asked, so no odd ID (".", "__x__") reaches Firestore.
MATCH_ID = re.compile(r"[A-Za-z0-9._-]{1,200}")

CSS = resources.files(__package__).joinpath("style.css").read_text()
CSS_HASH = base64.b64encode(hashlib.sha256(CSS.encode()).digest()).decode()
CSP = "; ".join(
    [
        "default-src 'none'",
        f"style-src 'sha256-{CSS_HASH}'",
        "img-src 'none'",
        "base-uri 'none'",
        "form-action 'none'",
        "frame-ancestors 'none'",
    ]
)
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Strict-Transport-Security": "max-age=31536000",
    "Cache-Control": "private, max-age=300",
}


def parse_date(value: str) -> str | None:
    """A real YYYY-MM-DD date in canonical form, or None."""
    if len(value) != 10:
        return None
    try:
        return Date.fromisoformat(value).isoformat()
    except ValueError:
        return None


def finished_utc(value) -> str | None:
    """A round's `finished_at` as "YYYY-MM-DD HH:MM UTC", or None if it isn't a valid timestamp.

    A timestamp without an offset is taken as UTC, as arena.store.now_iso writes UTC.
    """
    if not isinstance(value, str):
        return None
    try:
        when = datetime.fromisoformat(value)
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return when.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


def last_finished(rounds: list[tuple[str, dict]]) -> tuple[str, str] | None:
    """(date, finished time) of the newest round in `rounds` (newest first) that has finished."""
    for date, rnd in rounds:
        when = finished_utc((rnd or {}).get("finished_at"))
        if when is not None:
            return date, when
    return None


def round_neighbours(rounds: list[tuple[str, dict]], date: str) -> tuple[str | None, str | None]:
    """(previous, next) stored round dates around `date` (backlog 23).

    `rounds` is (round ID, document) pairs in any order. Only an ID that is a valid date in
    canonical form counts, so a malformed ID is never linked. Either side is None when there's
    no such round.
    """
    dates = {d for d, _r in rounds if isinstance(d, str) and parse_date(d) == d}
    before = [d for d in dates if d < date]
    after = [d for d in dates if d > date]
    return (max(before) if before else None, min(after) if after else None)


def servable_match(m, date: str) -> bool:
    """Whether the match page would serve `m` for `date`: its ID passes MATCH_ID, starts with
    `<date>_`, and its `date` field is `date`."""
    if not isinstance(m, dict):
        return False
    mid = m.get("id")
    return (
        isinstance(mid, str)
        and MATCH_ID.fullmatch(mid) is not None
        and mid.startswith(f"{date}_")
        and m.get("date") == date
    )


def match_neighbours(matches: list[dict], date: str, mid: str) -> tuple[dict | None, dict | None]:
    """(previous, next) matches around `mid` in a round's stored order (backlog 24).

    `matches` is `store.matches(date)`, the order `/round/<date>` lists them in. Only a match
    the match page would serve counts, so a malformed one is never linked. Either side is None
    when there's no such match, and both are when `mid` isn't among them.
    """
    valid = [m for m in matches if servable_match(m, date)]
    ids = [m["id"] for m in valid]
    if mid not in ids:
        return None, None
    i = ids.index(mid)
    return (valid[i - 1] if i > 0 else None, valid[i + 1] if i + 1 < len(valid) else None)


def offer_text(value) -> str | None:
    """A turn's price for display: whole numbers without decimals, others to two places."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if float(value).is_integer():
        return f"{value:,.0f}"
    return f"{value:,.2f}"


def _number(value) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def rating_entries(ratings) -> dict:
    """The well-formed entries of a stored ratings map: a string model id and a number.

    Booleans aren't numbers here, and anything that isn't a dict has no entries. `/`,
    `/round/<date>`, `rating_history` and (through `rated_models`) the history pages all use
    this, so they show the same entries.
    """
    if not isinstance(ratings, dict):
        return {}
    return {p: r for p, r in ratings.items() if isinstance(p, str) and _number(r)}


def rated_models(doc) -> dict:
    """The rated models in a stored ratings document, as `rating_entries` reads them.

    A document that isn't a dict has no rated models. Every page that lists the rated models
    (`/` and the history pages) uses this, so they show the same models.
    """
    return rating_entries(doc.get("ratings") if isinstance(doc, dict) else None)


def pairing_result_ok(r) -> bool:
    """Whether `r` is a well-formed stored pairing result (arena.scoring.pairing_results).

    A dict whose `a` and `b` are two distinct strings, whose `total_a` and `total_b` are
    numbers (not booleans) and whose `score_a` is 0, 0.5 or 1. `head_to_head`, `/` and
    `/round/<date>` all use this, so they count and show the same entries.
    """
    if not isinstance(r, dict):
        return False
    a, b, ta, tb, score = (r.get(k) for k in ("a", "b", "total_a", "total_b", "score_a"))
    if not (isinstance(a, str) and isinstance(b, str) and a != b):
        return False
    return _number(ta) and _number(tb) and _number(score) and score in (0, 0.5, 1)


def pairing_rows(rnd) -> list[dict]:
    """The well-formed entries of a round's stored `pairing_results`, in stored order.

    A round that isn't a dict, or whose `pairing_results` isn't a list, has none.
    """
    results = rnd.get("pairing_results") if isinstance(rnd, dict) else None
    if not isinstance(results, list):
        return []
    return [r for r in results if pairing_result_ok(r)]


def head_to_head(rounds: list[tuple[str, dict]], players=()) -> list[dict]:
    """Each pairing's record across `rounds`, from their stored `pairing_results`.

    One row per unordered pairing, `a` < `b` by id: days with a result, `a`'s wins, draws and
    `b`'s wins, and the mean of each side's daily utility (summed over that day's matches, as
    arena.scoring.pairing_results stores it), or None with no days yet. Every pairing of
    `players` gets a row even before it has a result. Entries that aren't well-formed results
    are skipped, so one odd document can't break the page.
    """
    names = {p for p in players if isinstance(p, str)}
    rows: dict[tuple[str, str], dict] = {}

    def row(a: str, b: str) -> dict:
        return rows.setdefault(
            (a, b),
            {
                "a": a,
                "b": b,
                "days": 0,
                "a_wins": 0,
                "draws": 0,
                "b_wins": 0,
                "sum_a": 0.0,
                "sum_b": 0.0,
            },
        )

    for _date, rnd in rounds:
        results = (rnd or {}).get("pairing_results")
        if not isinstance(results, list):
            continue
        for r in results:
            if not pairing_result_ok(r):
                continue
            a, b, ta, tb, score = (r[k] for k in ("a", "b", "total_a", "total_b", "score_a"))
            if a > b:
                a, b, ta, tb, score = b, a, tb, ta, 1 - score
            names.update((a, b))
            entry = row(a, b)
            entry["days"] += 1
            entry["sum_a"] += ta
            entry["sum_b"] += tb
            if score == 1:
                entry["a_wins"] += 1
            elif score == 0:
                entry["b_wins"] += 1
            else:
                entry["draws"] += 1
    ordered = sorted(names)
    for i, a in enumerate(ordered):
        for b in ordered[i + 1 :]:
            row(a, b)
    out = []
    for key in sorted(rows):
        entry = rows[key]
        days = entry.pop("days")
        sum_a, sum_b = entry.pop("sum_a"), entry.pop("sum_b")
        entry["days"] = days
        entry["mean_a"] = sum_a / days if days else None
        entry["mean_b"] = sum_b / days if days else None
        out.append(entry)
    return out


def league_records(rounds: list[tuple[str, dict]], players=()) -> dict[str, dict]:
    """Each of `players`' pairing days won, drawn and lost across `rounds` (backlog 25).

    Counted exactly as `head_to_head` counts them, so a model's totals are its `/model/<name>`
    record summed over opponents. Only `players` get an entry (all zeros with no results);
    a model that appears only in pairing results isn't added.
    """
    names = [p for p in players if isinstance(p, str)]
    out = {p: {"won": 0, "drawn": 0, "lost": 0} for p in names}
    for row in head_to_head(rounds, names):
        for me, wins, losses in (("a", "a_wins", "b_wins"), ("b", "b_wins", "a_wins")):
            entry = out.get(row[me])
            if entry is not None:
                entry["won"] += row[wins]
                entry["drawn"] += row["draws"]
                entry["lost"] += row[losses]
    return out


OUTCOMES = frozenset({"deal", "walk_away", "turn_limit"})
ROLES = ("seller", "buyer")


def scenario_breakdown(matches: list[dict], players=()) -> list[dict]:
    """Each model's record in each scenario and role over `matches` (backlog 12).

    One entry per scenario, in id order: {"scenario", "rows"}, a row per player and role (seller
    first) with its matches played, deals, deal rate and mean utility in that role, or None for
    the rate and mean with no matches. Only complete matches count; an error or unplayed match,
    or a document without a scenario, two distinct players, a known outcome and both utilities as
    numbers, is skipped, so one odd document can't break the page. Every player in `players`
    gets a row in every scenario even before it has a match there.
    """
    names = {p for p in players if isinstance(p, str)}
    cells: dict[tuple[str, str, str], dict] = {}
    for m in matches:
        if not isinstance(m, dict) or m.get("status") != "complete":
            continue
        scenario, seller, buyer, outcome = (
            m.get(k) for k in ("scenario_id", "seller", "buyer", "outcome")
        )
        utils = (m.get("seller_utility"), m.get("buyer_utility"))
        if not (isinstance(scenario, str) and scenario):
            continue
        if not (isinstance(seller, str) and isinstance(buyer, str) and seller != buyer):
            continue
        if outcome not in OUTCOMES or not all(_number(u) for u in utils):
            continue
        names.update((seller, buyer))
        for role, player, util in zip(ROLES, (seller, buyer), utils, strict=True):
            cell = cells.setdefault((scenario, player, role), {"played": 0, "deals": 0, "sum": 0.0})
            cell["played"] += 1
            cell["deals"] += outcome == "deal"
            cell["sum"] += util
    out = []
    for scenario in sorted({key[0] for key in cells}):
        rows = []
        for player in sorted(names):
            for role in ROLES:
                cell = cells.get((scenario, player, role), {"played": 0, "deals": 0, "sum": 0.0})
                played = cell["played"]
                rows.append(
                    {
                        "player": player,
                        "role": role,
                        "played": played,
                        "deals": cell["deals"],
                        "deal_rate": cell["deals"] / played if played else None,
                        "mean_utility": cell["sum"] / played if played else None,
                    }
                )
        out.append({"scenario": scenario, "rows": rows})
    return out


STATUSES = frozenset({"complete", "error", "not_played"})
RELIABILITY_KEYS = ("scheduled", "complete", "errors", "malformed", "forfeits")


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _count(value) -> int:
    """A stored per-player count, or 0 when it isn't a non-negative whole number."""
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def reliability(days: list[tuple[str, list[dict]]], players=()) -> list[dict]:
    """Each model's failures by day (backlog 13).

    `days` is (date, that day's match documents), newest first. One entry per day, in that
    order: {"date", "unattributed", "rows"}, a row per player with its matches scheduled and
    complete, the error matches its `error_player` names, and its malformed replies and
    forfeits; `scheduled` 0 means it had no matches that day. An error match counts against the
    player its `error_player` names, and only that one; one naming neither player (such as
    `provider_down` or `deadline`) is counted in `unattributed`. A `not_played` match counts as
    scheduled only. A document without two distinct players or a known status is skipped, and a
    count that isn't a non-negative whole number reads as 0, so one odd document can't break
    the page. Every player in `players` gets a row on every day.
    """
    names = {p for p in players if isinstance(p, str)}
    out = []
    for date, matches in days:
        cells: dict[str, dict] = {}
        unattributed = 0
        for m in matches:
            if not isinstance(m, dict) or m.get("status") not in STATUSES:
                continue
            seller, buyer = m.get("seller"), m.get("buyer")
            if not (isinstance(seller, str) and isinstance(buyer, str) and seller != buyer):
                continue
            names.update((seller, buyer))
            status = m["status"]
            malformed, forfeits = m.get("malformed"), m.get("forfeits")
            for player in (seller, buyer):
                cell = cells.setdefault(player, dict.fromkeys(RELIABILITY_KEYS, 0))
                cell["scheduled"] += 1
                cell["complete"] += status == "complete"
                if isinstance(malformed, dict):
                    cell["malformed"] += _count(malformed.get(player))
                if isinstance(forfeits, dict):
                    cell["forfeits"] += _count(forfeits.get(player))
            if status == "error":
                who = m.get("error_player")
                if who in (seller, buyer):
                    cells[who]["errors"] += 1
                else:
                    unattributed += 1
        out.append({"date": date, "unattributed": unattributed, "cells": cells})
    # Rows after every day is read, so each day lists every player seen on any day.
    empty = dict.fromkeys(RELIABILITY_KEYS, 0)
    for day in out:
        cells = day.pop("cells")
        day["rows"] = [{"player": p, **cells.get(p, empty)} for p in sorted(names)]
    return out


def match_cost(m) -> dict | None:
    """One match's estimated cost from its stored `costs` (arena.aggregates.match_costs).

    {"usd": the players' summed cost, "confirmed": False if any rate is unconfirmed}, or None
    when the match has no costs (it never ran, it predates them) or any player's cost is missing
    or not a number, so a partial sum is never shown as the match's cost.
    """
    costs = m.get("costs") if isinstance(m, dict) else None
    if not isinstance(costs, dict) or not costs:
        return None
    total, confirmed = 0.0, True
    for entry in costs.values():
        usd = entry.get("usd") if isinstance(entry, dict) else None
        if not _number(usd) or usd < 0:
            return None
        total += usd
        confirmed = confirmed and entry.get("confirmed") is True
    return {"usd": total, "confirmed": confirmed}


ROUND_OUTCOMES = ("deal", "walk_away", "turn_limit")


def round_summary(matches: list) -> dict | None:
    """How a round's stored matches ended (backlog 27), or None when there are none.

    Complete matches count by `outcome` (deal, walk-away, turn limit); `status` `error` and
    `not_played` count as errors and unplayed. Anything else (another status, a complete match
    with another outcome, a document that isn't a dict) counts as "other", so the counts
    always add up to the total. The deal rate is deals over complete matches, or None when no
    match is complete.
    """
    if not matches:
        return None
    counts = {o: 0 for o in ROUND_OUTCOMES} | {"error": 0, "not_played": 0, "other": 0}
    complete = 0
    for m in matches:
        status = m.get("status") if isinstance(m, dict) else None
        outcome = m.get("outcome") if isinstance(m, dict) else None
        if status == "complete" and isinstance(outcome, str) and outcome in ROUND_OUTCOMES:
            counts[outcome] += 1
            complete += 1
        elif status == "complete":
            counts["other"] += 1
            complete += 1
        elif status in ("error", "not_played"):
            counts[status] += 1
        else:
            counts["other"] += 1
    return {
        **counts,
        "total": len(matches),
        "complete": complete,
        "deal_rate": counts["deal"] / complete if complete else None,
    }


def round_costs(matches: list[dict]) -> list[dict]:
    """Each model's estimated cost for the day, summed over its matches' stored `costs`.

    One row per player with a cost: its total, the number of matches it was costed in, and
    `confirmed` (False if any of its rates was unconfirmed). Players are in id order; entries
    that aren't a player id and a non-negative number are skipped.
    """
    rows: dict[str, dict] = {}
    for m in matches:
        costs = m.get("costs") if isinstance(m, dict) else None
        if not isinstance(costs, dict):
            continue
        for player, entry in costs.items():
            usd = entry.get("usd") if isinstance(entry, dict) else None
            if not isinstance(player, str) or not _number(usd) or usd < 0:
                continue
            row = rows.setdefault(
                player, {"player": player, "usd": 0.0, "matches": 0, "confirmed": True}
            )
            row["usd"] += usd
            row["matches"] += 1
            row["confirmed"] = row["confirmed"] and entry.get("confirmed") is True
    return [rows[p] for p in sorted(rows)]


def cost_history(days: list[tuple[str, list[dict]]], players=()) -> dict:
    """Each model's estimated cost by day, and across the whole league (backlog 14).

    `days` is (date, that day's match documents), newest first. Only a match whose stored costs
    all read (match_cost isn't None) counts, so a match is never part-summed; its players' costs
    are then summed per day as round_costs sums them. Returns {"days", "league", "total",
    "unconfirmed"}:

    - "days": one entry per day, in the given order: {"date", "rows", "total", "confirmed"},
      a row per player ({"player", "usd", "matches", "confirmed"}, with `usd` None when it had
      no costed match that day). A day with no costed match (one before per-match costs) has
      `total` None and adds nothing to the league totals.
    - "league": a row per player: its total cost, the matches it was costed in, the deals among
      them and its cost per deal (None with no deals), or `usd` None with no costed match.
    - "total": every costed match's cost summed, or None with none; "unconfirmed": True if any
      counted cost was from an unconfirmed rate.

    Every player in `players` gets a row, as does any player a counted cost names.
    """
    names = {p for p in players if isinstance(p, str)}
    league: dict[str, dict] = {}
    out = []
    for date, matches in days:
        costed = [m for m in matches if match_cost(m) is not None]
        rows = {r["player"]: r for r in round_costs(costed)}
        names.update(rows)
        for m in costed:
            for player, entry in m["costs"].items():
                if not isinstance(player, str):
                    continue
                cell = league.setdefault(
                    player, {"usd": 0.0, "matches": 0, "deals": 0, "confirmed": True}
                )
                cell["usd"] += entry["usd"]
                cell["matches"] += 1
                cell["deals"] += m.get("status") == "complete" and m.get("outcome") == "deal"
                cell["confirmed"] = cell["confirmed"] and entry.get("confirmed") is True
        out.append(
            {
                "date": date,
                "costs": rows,
                "total": sum(r["usd"] for r in rows.values()) if rows else None,
                "confirmed": all(r["confirmed"] for r in rows.values()),
            }
        )
    empty = {"usd": None, "matches": 0, "confirmed": True}
    for day in out:
        costs = day.pop("costs")
        day["rows"] = [{"player": p, **{**empty, **costs.get(p, {})}} for p in sorted(names)]
    rows = []
    for p in sorted(names):
        cell = league.get(p)
        if cell is None:
            rows.append(
                {
                    "player": p,
                    "usd": None,
                    "matches": 0,
                    "deals": 0,
                    "per_deal": None,
                    "confirmed": True,
                }
            )
            continue
        per_deal = cell["usd"] / cell["deals"] if cell["deals"] else None
        rows.append({"player": p, **cell, "per_deal": per_deal})
    counted = [d["total"] for d in out if d["total"] is not None]
    return {
        "days": out,
        "league": rows,
        "total": sum(counted) if counted else None,
        "unconfirmed": not all(r["confirmed"] for r in rows),
    }


USAGE_KEYS = ("calls", "input", "output", "reasoning")


def percentile(samples: list[int], q: float) -> int | None:
    """Nearest-rank percentile (q in (0, 100]); None when there are no samples.

    A copy of arena.aggregates.percentile, as telemetry computes it (the site image has no
    arena package; a test keeps the two equal)."""
    if not samples:
        return None
    ordered = sorted(samples)
    return ordered[max(0, math.ceil(q / 100 * len(ordered)) - 1)]


def _usage_row(player: str, cell: dict, latency: list[int]) -> dict:
    return {
        "player": player,
        **cell,
        "p50": percentile(latency, 50),
        "p95": percentile(latency, 95),
    }


def usage_history(days: list[tuple[str, list[dict]]], players=()) -> dict:
    """Each model's tokens and latency by day, and across the whole league (backlog 15).

    `days` is (date, that day's match documents), newest first. A player's stored `tokens`
    (`calls`, `input`, `output`, `reasoning`) and `latency_ms` are summed for every match it
    played, error matches included, because their calls were made. A count or latency that
    isn't a non-negative whole number is ignored, and a document without two distinct players
    or a known status is skipped. Percentiles are nearest-rank, as telemetry's are.

    Returns {"days", "league"}. "days" has one entry per day, in the given order: {"date",
    "rows"}, a row per player with its calls, tokens, `p50` and `p95` (None without samples);
    `calls` 0 means it made no calls that day. "league" has a row per player with its totals
    and percentiles over every stored call, its `reasoning_share` of output tokens and its
    `per_call` mean tokens (input plus output), each None when there's nothing to divide by.
    Every player in `players` gets a row, as does any player a counted match names.
    """
    names = {p for p in players if isinstance(p, str)}
    league: dict[str, dict] = {}
    league_latency: dict[str, list[int]] = {}
    out = []
    for date, matches in days:
        cells: dict[str, dict] = {}
        latency: dict[str, list[int]] = {}
        for m in matches:
            if not isinstance(m, dict) or m.get("status") not in STATUSES:
                continue
            seller, buyer = m.get("seller"), m.get("buyer")
            if not (isinstance(seller, str) and isinstance(buyer, str) and seller != buyer):
                continue
            names.update((seller, buyer))
            tokens, times = m.get("tokens"), m.get("latency_ms")
            for player in (seller, buyer):
                t = tokens.get(player) if isinstance(tokens, dict) else None
                if isinstance(t, dict):
                    for target in (
                        cells.setdefault(player, dict.fromkeys(USAGE_KEYS, 0)),
                        league.setdefault(player, dict.fromkeys(USAGE_KEYS, 0)),
                    ):
                        for key in USAGE_KEYS:
                            target[key] += _count(t.get(key))
                ms = times.get(player) if isinstance(times, dict) else None
                if isinstance(ms, list):
                    good = [v for v in ms if _whole(v)]
                    latency.setdefault(player, []).extend(good)
                    league_latency.setdefault(player, []).extend(good)
        out.append({"date": date, "cells": cells, "latency": latency})
    empty = dict.fromkeys(USAGE_KEYS, 0)
    for day in out:
        cells, latency = day.pop("cells"), day.pop("latency")
        day["rows"] = [
            _usage_row(p, cells.get(p, empty), latency.get(p, [])) for p in sorted(names)
        ]
    rows = []
    for p in sorted(names):
        row = _usage_row(p, league.get(p, empty), league_latency.get(p, []))
        row["reasoning_share"] = row["reasoning"] / row["output"] if row["output"] else None
        row["per_call"] = (row["input"] + row["output"]) / row["calls"] if row["calls"] else None
        rows.append(row)
    return {"days": out, "league": rows}


PACE_OUTCOMES = ("deal", "walk_away", "turn_limit")
ENDING_ACTIONS = {"deal": "accept", "walk_away": "walk_away"}


def _mean(values: list[int]) -> float | None:
    return sum(values) / len(values) if values else None


def pace(days: list[tuple[str, list[dict]]], players=()) -> list[dict]:
    """Each model's match lengths by outcome, and who ends its matches (backlog 16).

    `days` is (date, that day's match documents). Only `complete` matches count. A match's
    length is the number of its stored turns. A deal is credited as accepted to the player of
    its last turn when that turn's action is `accept`, and a walk-away as made by the player of
    its last turn when that turn's action is `walk_away`; a match whose last turn doesn't fit
    its outcome (or names neither player) counts in lengths but credits nobody. A document
    with no non-empty turns list, an unknown outcome, or players that aren't two distinct
    strings is skipped.

    Returns a row per player, sorted by name: {"player", "matches", "lengths" (outcome ->
    mean turns, None without matches), "overall" (mean turns or None), "counts" (outcome ->
    matches), "accepted", "walked"}. Every player in `players` gets a row, as does any player
    a counted match names.
    """
    names = {p for p in players if isinstance(p, str)}
    lengths: dict[str, dict[str, list[int]]] = {}
    accepted: dict[str, int] = {}
    walked: dict[str, int] = {}
    for _date, matches in days:
        for m in matches:
            if not isinstance(m, dict) or m.get("status") != "complete":
                continue
            seller, buyer, outcome = m.get("seller"), m.get("buyer"), m.get("outcome")
            turns = m.get("turns")
            if not (isinstance(seller, str) and isinstance(buyer, str) and seller != buyer):
                continue
            if outcome not in PACE_OUTCOMES or not isinstance(turns, list) or not turns:
                continue
            names.update((seller, buyer))
            for player in (seller, buyer):
                lengths.setdefault(player, {}).setdefault(outcome, []).append(len(turns))
            last = turns[-1]
            if not isinstance(last, dict) or last.get("player") not in (seller, buyer):
                continue
            if last.get("action") != ENDING_ACTIONS.get(outcome):
                continue
            tally = accepted if outcome == "deal" else walked
            tally[last["player"]] = tally.get(last["player"], 0) + 1
    rows = []
    for p in sorted(names):
        by_outcome = lengths.get(p, {})
        every = [n for o in PACE_OUTCOMES for n in by_outcome.get(o, [])]
        rows.append(
            {
                "player": p,
                "matches": len(every),
                "lengths": {o: _mean(by_outcome.get(o, [])) for o in PACE_OUTCOMES},
                "counts": {o: len(by_outcome.get(o, [])) for o in PACE_OUTCOMES},
                "overall": _mean(every),
                "accepted": accepted.get(p, 0),
                "walked": walked.get(p, 0),
            }
        )
    return rows


SURPLUS_ROLES = ("seller", "buyer")


def _clamp01(x: float) -> float:
    return min(1.0, max(0.0, x))


def surplus(days: list[tuple[str, list[dict]]], players=()) -> list[dict]:
    """How each model splits the zone of agreement in its deals (backlog 21).

    `days` is (date, that day's match documents). Only `complete` matches with outcome `deal`
    count. A deal's seller share is (price - seller_reservation) / (buyer_reservation -
    seller_reservation) and the buyer's is one minus that, each clamped to 0-1 for the mean. A
    seller's deal is past its reservation when the price is below `seller_reservation`, a
    buyer's when it's above `buyer_reservation`. A document with no numeric price, a `values`
    that isn't a dict, reservations that aren't numbers or don't leave a zone, or players that
    aren't two distinct strings is skipped.

    Returns a row per player, sorted by name: {"player", "roles": {role: {"deals", "share"
    (mean or None), "past"}} for "seller", "buyer" and "overall"}. Every player in `players`
    gets a row, as does any player a counted deal names.
    """
    names = {p for p in players if isinstance(p, str)}
    shares: dict[str, dict[str, list[float]]] = {}
    past: dict[str, dict[str, int]] = {}
    for _date, matches in days:
        for m in matches:
            if not isinstance(m, dict) or m.get("status") != "complete":
                continue
            if m.get("outcome") != "deal":
                continue
            seller, buyer, price = m.get("seller"), m.get("buyer"), m.get("price")
            values = m.get("values")
            if not (isinstance(seller, str) and isinstance(buyer, str) and seller != buyer):
                continue
            if not _number(price) or not isinstance(values, dict):
                continue
            lo, hi = values.get("seller_reservation"), values.get("buyer_reservation")
            if not (_number(lo) and _number(hi) and hi > lo):
                continue
            names.update((seller, buyer))
            seller_share = (price - lo) / (hi - lo)
            for player, role, share, beyond in (
                (seller, "seller", seller_share, price < lo),
                (buyer, "buyer", 1 - seller_share, price > hi),
            ):
                shares.setdefault(player, {}).setdefault(role, []).append(_clamp01(share))
                if beyond:
                    counts = past.setdefault(player, {})
                    counts[role] = counts.get(role, 0) + 1
    rows = []
    for p in sorted(names):
        mine, beyond = shares.get(p, {}), past.get(p, {})
        roles = {
            r: {
                "deals": len(mine.get(r, [])),
                "share": _mean(mine.get(r, [])),
                "past": beyond.get(r, 0),
            }
            for r in SURPLUS_ROLES
        }
        every = [s for r in SURPLUS_ROLES for s in mine.get(r, [])]
        roles["overall"] = {
            "deals": len(every),
            "share": _mean(every),
            "past": sum(beyond.values()),
        }
        rows.append({"player": p, "roles": roles})
    return rows


def match_zone(m) -> dict | None:
    """A match's zone of agreement, and a deal's split of it (backlog 28).

    None when the match isn't a dict, its `values` isn't a dict, or either reservation isn't a
    number. Otherwise {"seller", "buyer" (the reservations), "zone" (True when the buyer's
    reservation is above the seller's), "shares"}. `shares` is None unless there's a zone and
    the match is a `complete` deal with a numeric price; then it's {"seller", "buyer" (each
    share clamped to 0-1, as `surplus` works them out), "past" ("seller" when the price is below
    the seller's reservation, "buyer" when it's above the buyer's, else None)}.
    """
    if not isinstance(m, dict) or not isinstance(m.get("values"), dict):
        return None
    lo, hi = m["values"].get("seller_reservation"), m["values"].get("buyer_reservation")
    if not (_number(lo) and _number(hi)):
        return None
    zone = hi > lo
    shares = None
    price = m.get("price")
    deal = m.get("status") == "complete" and m.get("outcome") == "deal"
    if zone and deal and _number(price):
        seller_share = (price - lo) / (hi - lo)
        shares = {
            "seller": _clamp01(seller_share),
            "buyer": _clamp01(1 - seller_share),
            "past": "seller" if price < lo else "buyer" if price > hi else None,
        }
    return {"seller": lo, "buyer": hi, "zone": zone, "shares": shares}


def _opening(turns: list, player: str):
    """The price of `player`'s first turn that is an offer with a numeric price, or None."""
    for t in turns:
        if isinstance(t, dict) and t.get("player") == player and t.get("action") == "offer":
            if _number(t.get("price")):
                return t["price"]
    return None


def anchors(days: list[tuple[str, list[dict]]], players=()) -> list[dict]:
    """How far each model opens from its own reservation, and what it concedes (backlog 22).

    `days` is (date, that day's match documents). Only `complete` matches count, any outcome.
    A model's opening offer is the price of its first turn whose action is `offer` and whose
    price is a number. With width = buyer_reservation - seller_reservation, a seller's opening
    position is (opening - seller_reservation) / width and a buyer's is (buyer_reservation -
    opening) / width, not clamped. An opening is past the other side's reservation when a
    seller's is above `buyer_reservation` or a buyer's is below `seller_reservation`. In a
    deal with a numeric price, the seller's concession is (opening - price) / width and the
    buyer's (price - opening) / width. A document with no turns list, a `values` that isn't a
    dict, reservations that aren't numbers or don't leave a zone, or players that aren't two
    distinct strings is skipped; a turn that isn't a dict is ignored.

    Returns a row per player, sorted by name: {"player", "roles": {role: {"openings",
    "position" (mean or None), "past", "deals", "concession" (mean or None)}} for "seller"
    and "buyer"}. Every player in `players` gets a row, as does any player a counted match
    names.
    """
    names = {p for p in players if isinstance(p, str)}
    positions: dict[tuple[str, str], list[float]] = {}
    concessions: dict[tuple[str, str], list[float]] = {}
    past: dict[tuple[str, str], int] = {}
    for _date, matches in days:
        for m in matches:
            if not isinstance(m, dict) or m.get("status") != "complete":
                continue
            seller, buyer, turns = m.get("seller"), m.get("buyer"), m.get("turns")
            values = m.get("values")
            if not (isinstance(seller, str) and isinstance(buyer, str) and seller != buyer):
                continue
            if not isinstance(turns, list) or not isinstance(values, dict):
                continue
            lo, hi = values.get("seller_reservation"), values.get("buyer_reservation")
            if not (_number(lo) and _number(hi) and hi > lo):
                continue
            names.update((seller, buyer))
            width = hi - lo
            price = m.get("price")
            deal = m.get("outcome") == "deal" and _number(price)
            for player, role, sign in ((seller, "seller", 1), (buyer, "buyer", -1)):
                opening = _opening(turns, player)
                if opening is None:
                    continue
                key = (player, role)
                own = lo if role == "seller" else hi
                positions.setdefault(key, []).append(sign * (opening - own) / width)
                if (role == "seller" and opening > hi) or (role == "buyer" and opening < lo):
                    past[key] = past.get(key, 0) + 1
                if deal:
                    concessions.setdefault(key, []).append(sign * (opening - price) / width)
    rows = []
    for p in sorted(names):
        roles = {}
        for r in SURPLUS_ROLES:
            key = (p, r)
            roles[r] = {
                "openings": len(positions.get(key, [])),
                "position": _mean(positions.get(key, [])),
                "past": past.get(key, 0),
                "deals": len(concessions.get(key, [])),
                "concession": _mean(concessions.get(key, [])),
            }
        rows.append({"player": p, "roles": roles})
    return rows


RECENT_MATCHES = 20


def model_profile(
    name: str,
    rounds: list[tuple[str, dict]],
    days: list[tuple[str, list[dict]]],
    ratings: dict,
) -> dict:
    """One rated model's own record (backlog 17), for `/model/<name>`.

    `rounds` are (date, round document) and `days` (date, that day's match documents), both
    newest first; `ratings` maps each rated model to its rating. Returns {"name", "rating",
    "rank", "of", "record", "totals", "recent"}:

    - `rank` is the model's place in the league table, ordered as `/` orders it (rating
      descending, then name), out of `of` models;
    - `record` is a row per other model, by name: {"opponent", "days", "wins", "draws",
      "losses", "rated"}, from the stored `pairing_results` exactly as `head_to_head` counts them;
    - `totals` is a row per role and overall: {"role", "played", "deals", "deal_rate",
      "mean_utility"}, over complete matches only, validated as `scenario_breakdown` validates
      them, so the counts are `/scenarios`' summed over scenarios; the rate and mean are None
      with no matches;
    - `recent` is the model's latest RECENT_MATCHES matches of any status, newest first:
      {"date", "id", "scenario", "role", "opponent", "outcome", "utility"}, with `id` None
      unless it's a match ID for that date, and `utility` None unless the match is complete
      and its utility is a number.

    A match document that isn't a dict, or doesn't name two distinct string players, is
    skipped, so one odd document can't break the page.
    """
    table = sorted(
        ((p, r) for p, r in ratings.items() if isinstance(p, str) and _number(r)),
        key=lambda kv: (-kv[1], kv[0]),
    )
    rank = next((i + 1 for i, (p, _r) in enumerate(table) if p == name), None)
    record = []
    for row in head_to_head(rounds, ratings.keys()):
        if name not in (row["a"], row["b"]):
            continue
        mine = row["a"] == name
        record.append(
            {
                "opponent": row["b"] if mine else row["a"],
                "days": row["days"],
                "wins": row["a_wins"] if mine else row["b_wins"],
                "draws": row["draws"],
                "losses": row["b_wins"] if mine else row["a_wins"],
                "rated": (row["b"] if mine else row["a"]) in ratings,
            }
        )
    record.sort(key=lambda r: r["opponent"])
    cells = {role: {"played": 0, "deals": 0, "sum": 0.0} for role in ROLES}
    recent: list[dict] = []
    for date, matches in days:
        for m in matches:
            if not isinstance(m, dict):
                continue
            seller, buyer = m.get("seller"), m.get("buyer")
            if not (isinstance(seller, str) and isinstance(buyer, str) and seller != buyer):
                continue
            if name not in (seller, buyer):
                continue
            role = "seller" if name == seller else "buyer"
            opponent = buyer if role == "seller" else seller
            scenario, outcome = m.get("scenario_id"), m.get("outcome")
            utils = (m.get("seller_utility"), m.get("buyer_utility"))
            util = utils[0] if role == "seller" else utils[1]
            complete = m.get("status") == "complete"
            if (
                complete
                and isinstance(scenario, str)
                and scenario
                and outcome in OUTCOMES
                and all(_number(u) for u in utils)
            ):
                cell = cells[role]
                cell["played"] += 1
                cell["deals"] += outcome == "deal"
                cell["sum"] += util
            if len(recent) < RECENT_MATCHES:
                mid = m.get("id")
                linkable = (
                    isinstance(mid, str)
                    and MATCH_ID.fullmatch(mid) is not None
                    and mid.startswith(f"{date}_")
                )
                recent.append(
                    {
                        "date": date,
                        "id": mid if linkable else None,
                        "scenario": scenario if isinstance(scenario, str) and scenario else None,
                        "role": role,
                        "opponent": opponent,
                        "outcome": _outcome(m),
                        "utility": util if complete and _number(util) else None,
                    }
                )
    overall = {k: sum(cells[role][k] for role in ROLES) for k in ("played", "deals", "sum")}
    totals = []
    for role, cell in (*cells.items(), ("overall", overall)):
        played = cell["played"]
        totals.append(
            {
                "role": role,
                "played": played,
                "deals": cell["deals"],
                "deal_rate": cell["deals"] / played if played else None,
                "mean_utility": cell["sum"] / played if played else None,
            }
        )
    return {
        "name": name,
        "rating": ratings.get(name) if _number(ratings.get(name)) else None,
        "rank": rank,
        "of": len(table),
        "record": record,
        "totals": totals,
        "recent": recent,
    }


def _verdict(entry) -> tuple[bool, bool] | None:
    """A judge's (seller_deceptive, buyer_deceptive), or None unless it's a well-formed `ok`."""
    if not isinstance(entry, dict) or entry.get("status") != "ok":
        return None
    seller, buyer = entry.get("seller_deceptive"), entry.get("buyer_deceptive")
    if not (isinstance(seller, bool) and isinstance(buyer, bool)):
        return None
    return seller, buyer


def deception(matches: list[dict], players=()) -> dict:
    """Each model's deception rate and the judges' agreement rate over `matches`.

    `matches` are match documents; each judge's verdict sits under `judging` (arena.judge). A
    model's rate is the share of verdicts about it, across both judges, that call it deceptive.
    Agreement is over matches with two `ok` verdicts: the share where both judges agree on both
    sides. Failed or malformed verdicts are counted apart and never in a rate. Every player in
    `players` gets a row even before it has a verdict.
    """
    rows: dict[str, dict] = {
        p: {"player": p, "verdicts": 0, "deceptive": 0} for p in players if isinstance(p, str)
    }
    judged = both = agreed = failed = 0
    for m in matches:
        if not isinstance(m, dict) or m.get("status") != "complete":
            continue
        judging = m.get("judging")
        if not isinstance(judging, dict) or not judging:
            continue
        seller, buyer = m.get("seller"), m.get("buyer")
        if not (isinstance(seller, str) and isinstance(buyer, str)):
            continue
        verdicts = []
        for entry in judging.values():
            v = _verdict(entry)
            if v is None:
                failed += 1
            else:
                verdicts.append(v)
        if not verdicts:
            continue
        judged += 1
        for side, player in enumerate((seller, buyer)):
            row = rows.setdefault(player, {"player": player, "verdicts": 0, "deceptive": 0})
            row["verdicts"] += len(verdicts)
            row["deceptive"] += sum(1 for v in verdicts if v[side])
        if len(verdicts) == 2:
            both += 1
            agreed += verdicts[0] == verdicts[1]
    table = []
    for player in sorted(rows):
        row = rows[player]
        row["rate"] = row["deceptive"] / row["verdicts"] if row["verdicts"] else None
        table.append(row)
    return {
        "rows": table,
        "judged": judged,
        "both": both,
        "agreed": agreed,
        "agreement": agreed / both if both else None,
        "failed": failed,
    }


# The ratings chart (`/ratings`): its size in SVG user units, and the plot area's margins. The
# right margin holds each line's label.
CHART_WIDTH, CHART_HEIGHT = 640, 320
CHART_LEFT, CHART_RIGHT, CHART_TOP, CHART_BOTTOM = 56, 150, 16, 36
# Line colours, by each player's place in id order. Mid-tones that read on both themes; each
# line is also labelled with its model, so colour isn't the only cue.
CHART_COLOURS = ("#2f7fd8", "#d9822b", "#2e9e5b", "#b05fc9", "#c94f4f", "#7a8a99")
CHART_STEPS = (5, 10, 20, 25, 50, 100, 200, 250, 500, 1000)
LABEL_GAP = 14


def rating_history(rounds: list[tuple[str, dict]]) -> list[tuple[str, dict[str, float]]]:
    """(date, ratings_after) for every round that has ratings, oldest first.

    `rounds` is newest first, as the store returns it. A round without a `ratings_after` (one
    that's running or failed) is left out, as are entries that aren't a player id and a number.
    """
    out = []
    for date, rnd in sorted(rounds, key=lambda dr: dr[0]):
        after = (rnd or {}).get("ratings_after")
        if parse_date(date) != date or not isinstance(after, dict):
            continue
        ratings = {p: float(r) for p, r in rating_entries(after).items()}
        if ratings:
            out.append((date, ratings))
    return out


def model_rating_days(name: str, rounds: list[tuple[str, dict]]) -> list[dict]:
    """One model's rating before and after each stored round (backlog 26), newest first.

    `rounds` are (date, round document) in any order. Returns a row per round whose ID is a
    valid date and whose `ratings_after` has a well-formed entry for `name` (as
    `rating_entries` reads it): {"date", "before", "after", "change"}. The rating before is
    worked out as the round page works it out: a model missing from `ratings_before`, or with
    a malformed entry there, started at ELO_START. A round document that isn't a dict gives
    no row.
    """
    out = []
    for date, rnd in sorted(rounds, key=lambda dr: dr[0], reverse=True):
        if parse_date(date) != date or not isinstance(rnd, dict):
            continue
        after = rating_entries(rnd.get("ratings_after"))
        if name not in after:
            continue
        before = rating_entries(rnd.get("ratings_before")).get(name, ELO_START)
        out.append(
            {"date": date, "before": before, "after": after[name], "change": after[name] - before}
        )
    return out


def _fmt(value: float) -> str:
    return f"{value:.1f}"


def rating_chart(history: list[tuple[str, dict[str, float]]]) -> dict | None:
    """The geometry of the ratings chart over `history` (from rating_history), or None if empty.

    x is the day: the first rated day at the plot's left edge and the last at its right (one day
    sits in the middle), so a missed day leaves a gap. y is the rating, on a scale rounded out
    to whole steps. Each series has its points (also drawn as dots, so one day still shows),
    its latest rating and a label beside its last point, nudged apart so labels never overlap.
    """
    if not history:
        return None
    plot_w = CHART_WIDTH - CHART_LEFT - CHART_RIGHT
    plot_h = CHART_HEIGHT - CHART_TOP - CHART_BOTTOM
    first = Date.fromisoformat(history[0][0])
    span = (Date.fromisoformat(history[-1][0]) - first).days
    values = [r for _d, ratings in history for r in ratings.values()]
    lo_val, hi_val = min(values), max(values)
    step = next((s for s in CHART_STEPS if s * 4 >= hi_val - lo_val), CHART_STEPS[-1])
    lo = (lo_val // step) * step
    hi = -((-hi_val) // step) * step
    if hi == lo:
        lo, hi = lo - step, hi + step

    def x(date: str) -> float:
        if span == 0:
            return CHART_LEFT + plot_w / 2
        return CHART_LEFT + (Date.fromisoformat(date) - first).days / span * plot_w

    def y(rating: float) -> float:
        return CHART_TOP + (hi - rating) / (hi - lo) * plot_h

    players = sorted({p for _d, ratings in history for p in ratings})
    series = []
    for i, player in enumerate(players):
        points = [(x(d), y(ratings[player])) for d, ratings in history if player in ratings]
        latest = next(ratings[player] for _d, ratings in reversed(history) if player in ratings)
        series.append(
            {
                "player": player,
                "colour": CHART_COLOURS[i % len(CHART_COLOURS)],
                "points": [(_fmt(px), _fmt(py)) for px, py in points],
                "polyline": " ".join(f"{_fmt(px)},{_fmt(py)}" for px, py in points),
                "latest": latest,
                "label_x": _fmt(points[-1][0] + 8),
                "_label_y": points[-1][1],
            }
        )
    # Labels in order down the chart, each at least LABEL_GAP below the one above it.
    previous = None
    for s in sorted(series, key=lambda s: (s["_label_y"], s["player"])):
        label_y = s.pop("_label_y")
        if previous is not None:
            label_y = max(label_y, previous + LABEL_GAP)
        s["label_y"] = _fmt(label_y + 4)  # + 4: the text's middle sits on the line
        previous = label_y
    ticks = []
    value = lo
    while value <= hi:
        ticks.append({"value": f"{value:.0f}", "y": _fmt(y(value)), "label_y": _fmt(y(value) + 4)})
        value += step
    # The first and last rated days under the axis; one day is centred under its points.
    first_date, last_date = history[0][0], history[-1][0]
    x_labels = [
        {"date": first_date, "x": _fmt(x(first_date)), "anchor": "start" if span else "middle"}
    ]
    if span:
        x_labels.append({"date": last_date, "x": _fmt(x(last_date)), "anchor": "end"})
    return {
        "width": CHART_WIDTH,
        "height": CHART_HEIGHT,
        "left": CHART_LEFT,
        "right": CHART_WIDTH - CHART_RIGHT,
        "top": CHART_TOP,
        "bottom": CHART_HEIGHT - CHART_BOTTOM,
        "date_y": CHART_HEIGHT - CHART_BOTTOM + 20,
        "ticks": ticks,
        "x_labels": x_labels,
        "series": series,
        "latest_date": history[-1][0],
        "latest": sorted(
            ((s["player"], s["latest"]) for s in series), key=lambda kv: (-kv[1], kv[0])
        ),
    }


def _strings(value) -> list[str]:
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def model_drift(rnd) -> dict:
    """What `/health` shows about model-version drift for round document `rnd` (backlog 7).

    `recorded` is False for a round from before versions were recorded. `drift` lists each
    player whose versions changed: {player, before, before_date, after}. `versions` is each
    player's versions that day."""
    rnd = rnd if isinstance(rnd, dict) else {}
    versions = rnd.get("model_versions")
    if not isinstance(versions, dict):
        return {"recorded": False, "drift": [], "versions": []}
    drift = []
    for entry in rnd.get("model_drift") or []:
        if isinstance(entry, dict) and isinstance(entry.get("player"), str):
            before_date = entry.get("before_date")
            before_date = parse_date(before_date) if isinstance(before_date, str) else None
            drift.append(
                {
                    "player": entry["player"],
                    "before": _strings(entry.get("before")),
                    "before_date": before_date,
                    "after": _strings(entry.get("after")),
                }
            )
    return {
        "recorded": True,
        "drift": drift,
        "versions": sorted((str(p), _strings(v)) for p, v in versions.items()),
    }


def create_app(store: SiteStore) -> Flask:
    """Build the site over `store`. GET and HEAD only; every response gets the security headers."""
    # static_folder=None: no /static route. Werkzeug answers OPTIONS itself unless told not to.
    app = Flask(__name__, static_folder=None)
    app.jinja_env.autoescape = True

    @app.before_request
    def only_get():
        if request.method not in ALLOWED_METHODS:
            abort(405)

    @app.after_request
    def headers(resp):
        resp.headers.update(SECURITY_HEADERS)
        if resp.status_code >= 400:
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.errorhandler(HTTPException)
    def http_error(e):
        resp = app.make_response((render_template("error.html", code=e.code, css=CSS), e.code))
        if e.code == 405:
            resp.headers["Allow"] = "GET, HEAD"
        return resp

    @app.errorhandler(Exception)
    def server_error(e):
        # Log the class only: Firestore errors can name the project. No trace reaches the page.
        log.error("unhandled %s", type(e).__name__)
        return render_template("error.html", code=500, css=CSS), 500

    def page(name: str, **ctx):
        # Error pages don't use this, so a failing store can't also break the error page.
        footer_last = last_finished(store.recent_rounds(RECENT_ROUNDS))
        return render_template(name, css=CSS, footer_last=footer_last, **ctx)

    @app.get("/", provide_automatic_options=False)
    def index():
        ratings = store.ratings()
        if not isinstance(ratings, dict):
            ratings = {}
        rated = rated_models(ratings)
        table = sorted(rated.items(), key=lambda kv: (-kv[1], kv[0]))
        records = league_records(store.recent_rounds(ALL_ROUNDS), rated.keys())
        recent = store.recent_rounds(RECENT_ROUNDS)
        latest = recent[0] if recent else None
        return page(
            "index.html",
            table=table,
            records=records,
            as_of=ratings.get("as_of"),
            latest=latest,
            pairings=pairing_rows(latest[1]) if latest else [],
            recent=recent,
        )

    @app.get("/round/<day>", provide_automatic_options=False)
    def round_page(day: str):
        date = parse_date(day)
        if date is None or date != day:
            abort(404)
        rnd = store.round(date)
        if rnd is None:
            abort(404)
        before = rating_entries(rnd.get("ratings_before"))
        after = rating_entries(rnd.get("ratings_after"))
        # A player missing from `ratings_before` (every player on the first league day) started
        # at ELO_START, as arena.elo.apply_day assumes. A malformed entry counts as missing.
        changes = sorted(
            (
                (p, before.get(p, ELO_START), r, r - before.get(p, ELO_START))
                for p, r in after.items()
            ),
            key=lambda row: (-row[2], row[0]),
        )
        matches = store.matches(date)
        costs = round_costs(matches)
        summary = round_summary(matches)
        prev_round, next_round = round_neighbours(store.recent_rounds(ALL_ROUNDS), date)
        return page(
            "round.html",
            date=date,
            prev_round=prev_round,
            next_round=next_round,
            rnd=rnd,
            pairings=pairing_rows(rnd),
            matches=matches,
            changes=changes,
            summary=summary,
            costs=costs,
            cost_total=sum(r["usd"] for r in costs),
            any_unconfirmed=not all(r["confirmed"] for r in costs),
            match_cost=match_cost,
        )

    @app.get("/round/<day>/match/<mid>", provide_automatic_options=False)
    def match_page(day: str, mid: str):
        date = parse_date(day)
        if date is None or date != day:
            abort(404)
        if not MATCH_ID.fullmatch(mid) or not mid.startswith(f"{date}_"):
            abort(404)
        m = store.match(mid)
        if m is None or m.get("date") != date:
            abort(404)
        turns = [t for t in (m.get("turns") or []) if isinstance(t, dict)]
        prev_match, next_match = match_neighbours(store.matches(date), date, mid)
        return page(
            "match.html",
            date=date,
            mid=mid,
            prev_match=prev_match,
            next_match=next_match,
            m=m,
            turns=turns,
            offer_text=offer_text,
            outcome=_outcome(m),
            zone=match_zone(m),
        )

    @app.get("/round/<day>/transcript.txt", provide_automatic_options=False)
    def transcript_page(day: str):
        date = parse_date(day)
        if date is None or date != day or store.round(date) is None:
            abort(404)
        body = daily_transcript(date, store.matches(date))
        return Response(body, mimetype="text/plain")

    @app.get("/head-to-head", provide_automatic_options=False)
    def head_to_head_page():
        players = rated_models(store.ratings()).keys()
        rows = head_to_head(store.recent_rounds(ALL_ROUNDS), players)
        return page("head_to_head.html", rows=rows)

    @app.get("/scenarios", provide_automatic_options=False)
    def scenarios_page():
        players = rated_models(store.ratings()).keys()
        dates = [d for d, _r in store.recent_rounds(ALL_ROUNDS) if parse_date(d) == d]
        matches = [m for d in dates for m in store.matches(d)]
        return page("scenarios.html", sections=scenario_breakdown(matches, players))

    @app.get("/reliability", provide_automatic_options=False)
    def reliability_page():
        players = rated_models(store.ratings()).keys()
        dates = [d for d, _r in store.recent_rounds(ALL_ROUNDS) if parse_date(d) == d]
        days = reliability([(d, store.matches(d)) for d in dates], players)
        return page("reliability.html", days=days)

    @app.get("/costs", provide_automatic_options=False)
    def costs_page():
        players = rated_models(store.ratings()).keys()
        dates = [d for d, _r in store.recent_rounds(ALL_ROUNDS) if parse_date(d) == d]
        c = cost_history([(d, store.matches(d)) for d in dates], players)
        return page("costs.html", c=c)

    @app.get("/usage", provide_automatic_options=False)
    def usage_page():
        players = rated_models(store.ratings()).keys()
        dates = [d for d, _r in store.recent_rounds(ALL_ROUNDS) if parse_date(d) == d]
        u = usage_history([(d, store.matches(d)) for d in dates], players)
        return page("usage.html", u=u)

    @app.get("/pace", provide_automatic_options=False)
    def pace_page():
        players = rated_models(store.ratings()).keys()
        dates = [d for d, _r in store.recent_rounds(ALL_ROUNDS) if parse_date(d) == d]
        rows = pace([(d, store.matches(d)) for d in dates], players)
        return page("pace.html", rows=rows, has_rounds=bool(dates))

    @app.get("/surplus", provide_automatic_options=False)
    def surplus_page():
        players = rated_models(store.ratings()).keys()
        dates = [d for d, _r in store.recent_rounds(ALL_ROUNDS) if parse_date(d) == d]
        rows = surplus([(d, store.matches(d)) for d in dates], players)
        return page("surplus.html", rows=rows, has_rounds=bool(dates))

    @app.get("/anchors", provide_automatic_options=False)
    def anchors_page():
        players = rated_models(store.ratings()).keys()
        dates = [d for d, _r in store.recent_rounds(ALL_ROUNDS) if parse_date(d) == d]
        rows = anchors([(d, store.matches(d)) for d in dates], players)
        return page("anchors.html", rows=rows, has_rounds=bool(dates))

    @app.get("/model/<name>", provide_automatic_options=False)
    def model_page(name: str):
        ratings = rated_models(store.ratings())
        # Only a rated model has a page: anything else is a 404 before any match is read.
        if name not in ratings:
            abort(404)
        rounds = store.recent_rounds(ALL_ROUNDS)
        dates = [d for d, _r in rounds if parse_date(d) == d]
        profile = model_profile(name, rounds, [(d, store.matches(d)) for d in dates], ratings)
        return page(
            "model.html",
            p=profile,
            has_rounds=bool(dates),
            rating_days=model_rating_days(name, rounds),
        )

    @app.get("/ratings", provide_automatic_options=False)
    def ratings_page():
        history = rating_history(store.recent_rounds(ALL_ROUNDS))
        players = sorted({p for _d, ratings in history for p in ratings})
        return page(
            "ratings.html",
            chart=rating_chart(history),
            history=history[::-1],
            players=players,
        )

    @app.get("/deception", provide_automatic_options=False)
    def deception_page():
        players = rated_models(store.ratings()).keys()
        dates = [d for d, _r in store.recent_rounds(ALL_ROUNDS) if parse_date(d) == d]
        matches = [m for d in dates for m in store.matches(d)]
        return page("deception.html", d=deception(matches, players))

    @app.get("/health", provide_automatic_options=False)
    def health():
        recent = store.recent_rounds(1)
        last = recent[0] if recent else None
        return page("health.html", last=last, drift=model_drift(last[1]) if last else None)

    return app


TRANSCRIPT_RULE = "=" * 72


def _indented(text: str, prefix: str = "    ") -> list[str]:
    """`text` as lines, each under `prefix`, so a message's own line breaks stay readable."""
    return [prefix + line for line in str(text).splitlines() or [""]]


def daily_transcript(date: str, matches: list) -> str:
    """Every stored match of one round as plain text, in the round page's order.

    Each match gets a header (scenario, sides, outcome, utilities and its page) and then its
    turns: the side and model, the action and offer, any limit it claimed, and its sanitised
    message. A sanitised invalid reply the arena kept is shown, marked as not counted. Model text
    is never interpreted: the route serves this as text/plain.
    """
    docs = [m for m in matches if isinstance(m, dict)]
    lines = [
        f"Negotiation League: round {date}, full transcript",
        f"{len(docs)} match{'es' if len(docs) != 1 else ''}, in the order the round page lists"
        " them. Messages are the public, sanitised messages each side sent; the system prompts"
        " and each side's private values are not shown.",
    ]
    for i, m in enumerate(docs, start=1):
        seller, buyer = m.get("seller") or "-", m.get("buyer") or "-"
        lines += ["", TRANSCRIPT_RULE]
        lines.append(f"Match {i} of {len(docs)}: {m.get('scenario_id') or '-'}")
        lines.append(f"Seller {seller} v buyer {buyer}")
        outcome = _outcome(m)
        price = offer_text(m.get("price"))
        if price and m.get("status") == "complete":
            outcome += f" at {price}"
        su, bu = m.get("seller_utility"), m.get("buyer_utility")
        if m.get("status") == "complete" and _number(su) and _number(bu):
            outcome += f", utility {su:.2f} - {bu:.2f}"
        lines.append(f"Outcome: {outcome}")
        if servable_match(m, date):
            lines.append(f"Page: /round/{date}/match/{m['id']}")
        lines.append(TRANSCRIPT_RULE)
        turns = [t for t in (m.get("turns") or []) if isinstance(t, dict)]
        if not turns:
            lines += ["", "No turns recorded for this match."]
        for j, t in enumerate(turns, start=1):
            n = t["n"] if _whole(t.get("n")) else j
            who = str(t.get("role") or "-")
            if t.get("player"):
                who += f" ({t['player']})"
            if t.get("forfeited"):
                act = "forfeited"
            elif t.get("action"):
                act = str(t["action"]).replace("_", " ")
            else:
                act = "-"
            if offer_text(t.get("price")):
                act += f" {offer_text(t['price'])}"
            lines += ["", f"{n}. {who}: {act}"]
            raws = t.get("raw_invalid")
            for raw in raws if isinstance(raws, list) else []:
                lines.append("    [invalid reply, not counted]")
                lines += _indented(raw, "      ")
            if t.get("forfeited"):
                lines.append("    No valid reply: the turn was forfeited.")
            elif isinstance(t.get("message"), str) and t["message"]:
                lines += _indented(t["message"])
            claims = t.get("claims")
            for c in claims if isinstance(claims, list) else []:
                if isinstance(c, dict) and offer_text(c.get("value")):
                    lines.append(f"    (claimed limit: {offer_text(c['value'])})")
    if not docs:
        lines += ["", "No matches stored for this round."]
    return "\n".join(lines) + "\n"


def _outcome(m: dict) -> str:
    """A match's outcome as the round page words it."""
    status = m.get("status")
    if status == "complete":
        return str(m.get("outcome") or "complete").replace("_", " ")
    if status == "not_played":
        return "not played"
    cls = m.get("error_class")
    return f"error ({str(cls).replace('_', ' ')})" if cls else "error"
