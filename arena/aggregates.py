"""aggregates/{date}: the round's telemetry source (setup §5.2).

telemetry.yml reads this document, validates it against policy/telemetry-schema.json (an
allowlist: any field not in the schema fails the export) and publishes it on the `telemetry`
branch. So it holds counts, percentiles, enumerated error classes, costs and ratings only: no
free text, no model output, and no identifiers beyond the pinned player IDs.
"""

import math
from collections import Counter

from arena.config import Config

SCHEMA_VERSION = 2  # v2: each model's rating after the round
# Every error class a match document can carry: the clients' transport classes plus the round's
# own guards. Anything else is published as "other", so a new class can't break the export.
ERROR_CLASSES = (
    "rate_limited",
    "server",
    "timeout",
    "bad_request",
    "auth",
    "provider_down",
    "deadline",
)


def percentile(samples: list[int], q: float) -> int | None:
    """Nearest-rank percentile (q in (0, 100]); None when there are no samples."""
    if not samples:
        return None
    ordered = sorted(samples)
    return ordered[max(0, math.ceil(q / 100 * len(ordered)) - 1)]


def match_costs(cfg: Config, tokens: dict) -> dict[str, dict]:
    """Each player's estimated cost of one match (backlog item 5), for its match document.

    `tokens` is the match record's per-player counts; output includes reasoning, as the pinned
    prices assume (arena.config.Price). Only the match's own calls count, not the judge calls
    made about it later. A player without a price gets None, and `confirmed` carries the rate's
    flag so the site can label an unconfirmed one.
    """
    out: dict[str, dict] = {}
    for pid, t in sorted(tokens.items()):
        price = next((p.price for p in cfg.players if p.id == pid), None)
        tokens_in, tokens_out = int(t.get("input", 0)), int(t.get("output", 0))
        out[pid] = {
            "usd": round(price.cost_usd(tokens_in, tokens_out), 6) if price else None,
            "confirmed": price.confirmed if price else None,
        }
    return out


def build_aggregates(
    date: str,
    cfg: Config,
    round_doc: dict,
    scheduled: int,
    match_docs: list[dict],
    usage_doc: dict | None,
    site_5xx_24h: int | None,
    generated_at: str,
) -> dict:
    """Summarise a finished round from what's stored, so a retried round counts each match once.

    `match_docs` are the stored documents of the day's `scheduled` matches (missing ones left
    out). Tokens come from `usage/{date}`, which counts every call across attempts, so they're
    what was actually spent. Latency, forfeits and malformed turns come from the match documents.
    Ratings are the round's `ratings_after`. A player with no rating yet publishes null, as does
    every player when the day's ratings weren't applied (an older day replayed after a newer one).
    """
    usage_players = (usage_doc or {}).get("players") or {}
    ratings = round_doc.get("ratings_after") or {}
    statuses = Counter(d.get("status") for d in match_docs)
    errors: Counter[str] = Counter()
    for d in match_docs:
        if d.get("status") == "error":
            cls = d.get("error_class")
            errors[cls if cls in ERROR_CLASSES else "other"] += 1

    models: dict[str, dict] = {}
    for p in cfg.players:
        mine = [d for d in match_docs if p.id in (d.get("seller"), d.get("buyer"))]
        latency = [ms for d in mine for ms in (d.get("latency_ms") or {}).get(p.id) or []]
        u = usage_players.get(p.id) or {}
        tokens_in, tokens_out = int(u.get("input_tokens", 0)), int(u.get("output_tokens", 0))
        models[p.id] = {
            "matches_played": sum(1 for d in mine if d.get("status") == "complete"),
            "forfeits": sum((d.get("forfeits") or {}).get(p.id, 0) for d in mine),
            "malformed": sum((d.get("malformed") or {}).get(p.id, 0) for d in mine),
            "calls": int(u.get("calls", 0)),
            "input_tokens": tokens_in,
            "output_tokens": tokens_out,
            "latency_ms_p50": percentile(latency, 50),
            "latency_ms_p95": percentile(latency, 95),
            "estimated_cost_usd": (
                round(p.price.cost_usd(tokens_in, tokens_out), 6) if p.price else None
            ),
            "rate_confirmed": p.price.confirmed if p.price else None,
            "rating": round(float(ratings[p.id]), 2) if p.id in ratings else None,
        }

    costs = [m["estimated_cost_usd"] for m in models.values()]
    return {
        "schema_version": SCHEMA_VERSION,
        "date": date,
        "attempts": int(round_doc.get("attempts", 0)),
        "matches": {
            "scheduled": scheduled,
            "complete": statuses["complete"],
            "error": statuses["error"],
            "not_played": statuses["not_played"],
            "deals": sum(1 for d in match_docs if d.get("outcome") == "deal"),
        },
        # Also from the matches: the ratings-committed path finishes a round without the flag.
        "ceiling_hit": bool(round_doc.get("ceiling_hit"))
        or any(d.get("reason") == "ceiling" for d in match_docs),
        "daily_token_ceiling": cfg.limits.daily_token_ceiling,
        "tokens_total": int((usage_doc or {}).get("total", 0)),
        "malformed_total": sum(m["malformed"] for m in models.values()),
        "forfeits_total": sum(m["forfeits"] for m in models.values()),
        "error_classes": dict(sorted(errors.items())),
        "estimated_cost_usd": (round(sum(costs), 6) if all(c is not None for c in costs) else None),
        "site_5xx_24h": site_5xx_24h,
        "models": models,
        "generated_at": generated_at,
    }
