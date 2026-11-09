"""The daily round: idempotent, ceiling-bounded, ratings applied once (ADR 0001 D5, D9)."""

import logging
from dataclasses import asdict, dataclass
from itertools import combinations

from arena.clients.base import ModelClient, TurnResult
from arena.config import Config
from arena.elo import apply_day
from arena.engine import play_match
from arena.sanitise import Sanitiser
from arena.scenarios import Scenario, roll, round_seed
from arena.scoring import MatchOutcome, pairing_results
from arena.store import Store, now_iso

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class RoundSummary:
    date: str
    status: str  # complete | already_complete | incomplete
    played: int = 0
    skipped: int = 0
    not_played: int = 0
    errors: int = 0
    ceiling_hit: bool = False
    ratings_applied: bool = False
    total_tokens: int = 0


def match_id(date: str, scenario_id: str, seller: str, buyer: str) -> str:
    return f"{date}_{scenario_id}_{seller}_{buyer}"


def schedule(date: str, player_ids: list[str], scenarios: list[Scenario]):
    """Every scenario x unordered pairing x both role orders, in a stable order."""
    for s in scenarios:
        for a, b in combinations(player_ids, 2):
            for seller, buyer in ((a, b), (b, a)):
                yield match_id(date, s.id, seller, buyer), s, seller, buyer


def run_round(
    date: str,
    cfg: Config,
    scenarios: list[Scenario],
    clients: dict[str, ModelClient],
    store: Store,
    sanitiser: Sanitiser,
    final_attempt: bool = False,
) -> RoundSummary:
    """Play the round for `date`. Safe to run again: completed work is never redone.

    Unexpected exceptions propagate, so the job exits non-zero and retries. A transport error
    leaves the round `running` and returns `incomplete` (the caller exits non-zero) unless this
    is the final attempt, in which case pairings with an unfinished match get no ELO that day.
    """
    existing = store.get_round(date)
    if existing and existing.get("status") == "complete":
        log.info("round %s already complete; nothing to do", date)
        return RoundSummary(date=date, status="already_complete")

    limits = cfg.limits
    seed = round_seed(date)
    values = {s.id: roll(s, seed) for s in scenarios}
    store.start_round(
        date, seed, {k: asdict(v) for k, v in values.items()}, limits.daily_token_ceiling
    )

    used = store.get_usage_total(date)

    def on_usage(player_id: str, r: TurnResult) -> None:
        nonlocal used
        used += r.input_tokens + r.output_tokens
        store.add_usage(date, player_id, r.input_tokens, r.output_tokens)

    played = skipped = not_played = errors = 0
    ceiling_hit = False
    ids = [p.id for p in cfg.players]
    for mid, s, seller, buyer in schedule(date, ids, scenarios):
        prior = store.get_match(mid)
        if prior and prior.get("status") == "complete":
            skipped += 1
            continue
        if ceiling_hit or used + limits.match_reserve > limits.daily_token_ceiling:
            ceiling_hit = True
            store.put_match(mid, {"status": "not_played", "reason": "ceiling", "date": date})
            not_played += 1
            continue
        rec = play_match(
            clients[seller],
            clients[buyer],
            s,
            values[s.id],
            limits,
            on_usage=on_usage,
            sanitiser=sanitiser,
            budget_ok=lambda: used < limits.daily_token_ceiling,
        )
        doc = {**rec.to_doc(), "date": date, "seed": seed, "values": asdict(values[s.id])}
        if rec.error_class == "ceiling":
            ceiling_hit = True
            doc.update(status="not_played", reason="ceiling")
            not_played += 1
        elif rec.status == "error":
            errors += 1
            log.warning("match %s failed: %s", mid, rec.error_class)
        else:
            played += 1
        store.put_match(mid, doc)

    if errors and not final_attempt:
        return RoundSummary(
            date, "incomplete", played, skipped, not_played, errors, ceiling_hit, False, used
        )

    applied = store.apply_ratings(
        date, lambda current: _ratings_update(date, ids, scenarios, store, current)
    )
    store.finish_round(
        date,
        {
            "status": "complete",
            "ceiling_hit": ceiling_hit,
            "finished_at": now_iso(),
            "counts": {
                "played": played,
                "skipped": skipped,
                "not_played": not_played,
                "errors": errors,
            },
        },
    )
    return RoundSummary(
        date, "complete", played, skipped, not_played, errors, ceiling_hit, applied, used
    )


def _ratings_update(date, ids, scenarios, store, current):
    """Pairings count only if every one of their matches that day is complete (ADR 0001 D1)."""
    by_pair: dict[tuple[str, str], list[dict | None]] = {}
    for mid, _s, seller, buyer in schedule(date, ids, scenarios):
        by_pair.setdefault(tuple(sorted((seller, buyer))), []).append(store.get_match(mid))
    outcomes, skipped_pairs = [], []
    for pair, docs in by_pair.items():
        if all(d and d.get("status") == "complete" for d in docs):
            outcomes += [
                MatchOutcome(d["seller"], d["buyer"], d["seller_utility"], d["buyer_utility"])
                for d in docs
            ]
        else:
            skipped_pairs.append(list(pair))
    results = pairing_results(outcomes)
    new = apply_day(current, results)
    extra = {
        "ratings_before": current,
        "ratings_after": new,
        "pairing_results": [asdict(r) for r in results],
        "skipped_pairings": skipped_pairs,
    }
    return new, extra
