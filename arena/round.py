"""The daily round: idempotent, ceiling-bounded, ratings applied once (ADR 0001 D5, D9)."""

import logging
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass
from itertools import combinations

from arena.aggregates import build_aggregates, match_costs
from arena.clients.base import ModelClient, TurnResult
from arena.config import Config
from arena.drift import detect_drift, previous_versions, round_versions
from arena.elo import apply_day
from arena.engine import play_match
from arena.sanitise import Sanitiser
from arena.scenarios import Scenario, roll, round_seed
from arena.scoring import MatchOutcome, pairing_results
from arena.store import Store, now_iso

log = logging.getLogger(__name__)

# Transport errors that mean a provider is down, so its other matches this attempt are skipped
# (the circuit breaker). A bad_request is about one request (a content filter, say): that match
# fails, and the player's other matches still run (backlog item 10).
OUTAGE_CLASSES = frozenset({"server", "timeout", "rate_limited", "auth"})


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


def _client_retries(*clients: ModelClient) -> Counter[str]:
    """Retries taken so far, by error class, by clients that count them (the real ones do)."""
    total: Counter[str] = Counter()
    for c in clients:
        total.update(getattr(c, "retries", None) or {})
    return total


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
    deadline: float | None = None,
    clock: Callable[[], float] = time.monotonic,
    site_5xx: Callable[[], int | None] = lambda: None,
) -> RoundSummary:
    """Play the round for `date`. Safe to run again: completed work is never redone.

    Unexpected exceptions propagate, so the job exits non-zero and retries. A transport error
    leaves the round `running` and returns `incomplete` (the caller exits non-zero) unless this
    is the final attempt, in which case pairings with an unfinished match get no ELO that day.

    Two guards keep an outage from eating the job's timeout, so an attempt always reaches the
    ratings step: once a player's call fails with an outage error (`OUTAGE_CLASSES`; a
    `bad_request` fails only its own match), its remaining matches this attempt are marked
    `provider_down` without calling it; and once `clock()` passes `deadline`,
    no more calls are made and the remaining matches are marked `deadline`.

    Every path that leaves the round complete also writes `aggregates/{date}` (telemetry's
    source); `site_5xx` supplies its site 5xx count. A rerun of a complete round writes it only
    if it's missing, for example after a crash between the two writes.
    """
    existing = store.get_round(date)
    if existing and existing.get("status") == "complete":
        if store.get_aggregates(date) is None:
            log.info("round %s complete but has no aggregates; writing them", date)
            _write_aggregates(date, cfg, scenarios, store, site_5xx)
        log.info("round %s already complete; nothing to do", date)
        return RoundSummary(date=date, status="already_complete")
    if existing and existing.get("ratings_applied"):
        # The day's ratings are committed but the round wasn't marked complete (a crash in
        # between). Replaying matches now would make them disagree with those ratings, so only
        # finish the round.
        log.info("round %s ratings already applied; finishing without replaying", date)
        ids = [p.id for p in cfg.players]
        store.finish_round(
            date,
            {
                "status": "complete",
                "finished_at": now_iso(),
                "redactions": _redactions(date, ids, scenarios, store),
                **_drift(date, ids, scenarios, store),
            },
        )
        _write_aggregates(date, cfg, scenarios, store, site_5xx)
        return RoundSummary(date=date, status="complete")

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

    def past_deadline() -> bool:
        return deadline is not None and clock() >= deadline

    def should_stop() -> str | None:
        if used >= limits.daily_token_ceiling:
            return "ceiling"
        return "deadline" if past_deadline() else None

    def put_unplayed(
        mid: str, s: Scenario, seller: str, buyer: str, carried: Counter[str], **fields
    ) -> None:
        # Who and what, so the site and telemetry can attribute a match that never ran.
        who = {"date": date, "scenario_id": s.id, "seller": seller, "buyer": buyer}
        store.put_match(mid, {**who, **fields, "retries": dict(carried)})

    played = skipped = not_played = errors = 0
    ceiling_hit = False
    down: set[str] = set()
    ids = [p.id for p in cfg.players]
    for mid, s, seller, buyer in schedule(date, ids, scenarios):
        prior = store.get_match(mid)
        if prior and prior.get("status") == "complete":
            skipped += 1
            continue
        # A failed match's retries are kept when it's replayed or marked unplayed, so the
        # round's retry counts include every attempt's.
        carried = Counter((prior or {}).get("retries") or {})
        if ceiling_hit or used + limits.match_reserve > limits.daily_token_ceiling:
            ceiling_hit = True
            put_unplayed(mid, s, seller, buyer, carried, status="not_played", reason="ceiling")
            not_played += 1
            continue
        if seller in down or buyer in down:
            put_unplayed(
                mid, s, seller, buyer, carried, status="error", error_class="provider_down"
            )
            errors += 1
            continue
        if past_deadline():
            put_unplayed(mid, s, seller, buyer, carried, status="error", error_class="deadline")
            errors += 1
            continue
        before = Counter(sanitiser.counts)
        retries_before = _client_retries(clients[seller], clients[buyer])
        rec = play_match(
            clients[seller],
            clients[buyer],
            s,
            values[s.id],
            limits,
            on_usage=on_usage,
            sanitiser=sanitiser,
            should_stop=should_stop,
        )
        doc = {**rec.to_doc(), "date": date, "seed": seed, "values": asdict(values[s.id])}
        doc["redactions"] = dict(Counter(sanitiser.counts) - before)
        doc["costs"] = match_costs(cfg, rec.tokens)
        taken = _client_retries(clients[seller], clients[buyer]) - retries_before
        doc["retries"] = dict(carried + taken)
        if rec.error_class == "ceiling":
            ceiling_hit = True
            doc.update(status="not_played", reason="ceiling")
            not_played += 1
        elif rec.status == "error":
            errors += 1
            if rec.error_player and rec.error_class in OUTAGE_CLASSES:
                down.add(rec.error_player)
            log.warning("match %s failed: %s (%s)", mid, rec.error_class, rec.error_player)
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
            "redactions": _redactions(date, ids, scenarios, store),
            "counts": {
                "played": played,
                "skipped": skipped,
                "not_played": not_played,
                "errors": errors,
                "retries": _retries(date, ids, scenarios, store),
            },
            **_drift(date, ids, scenarios, store),
        },
    )
    _write_aggregates(date, cfg, scenarios, store, site_5xx)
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
            skipped_pairs.append({"a": pair[0], "b": pair[1]})  # Firestore: no arrays in arrays
    results = pairing_results(outcomes)
    new = apply_day(current, results)
    extra = {
        "ratings_before": current,
        "ratings_after": new,
        "pairing_results": [asdict(r) for r in results],
        "skipped_pairings": skipped_pairs,
    }
    return new, extra


def _redactions(date, ids, scenarios, store) -> dict[str, int]:
    """Redactions summed over the day's stored matches, so a retry neither loses nor repeats any."""
    total: Counter[str] = Counter()
    for mid, _s, _seller, _buyer in schedule(date, ids, scenarios):
        total.update((store.get_match(mid) or {}).get("redactions") or {})
    return dict(total)


def _retries(date, ids, scenarios, store) -> dict[str, int]:
    """Client retries by error class, summed over the day's stored matches and every attempt."""
    total: Counter[str] = Counter()
    for mid, _s, _seller, _buyer in schedule(date, ids, scenarios):
        total.update((store.get_match(mid) or {}).get("retries") or {})
    return dict(sorted(total.items()))


def _drift(date, ids, scenarios, store) -> dict:
    """The day's model versions per player, and any drift from the previous round's (backlog 7)."""
    docs = [store.get_match(mid) or {} for mid, *_ in schedule(date, ids, scenarios)]
    versions = round_versions(docs, ids)
    return {
        "model_versions": versions,
        "model_drift": detect_drift(previous_versions(store, date), versions),
    }


def _write_aggregates(date, cfg, scenarios, store, site_5xx) -> None:
    """Build aggregates/{date} from what's stored, after the round is marked complete."""
    ids = [p.id for p in cfg.players]
    mids = [mid for mid, *_ in schedule(date, ids, scenarios)]
    docs = [d for d in (store.get_match(mid) for mid in mids) if d]
    store.put_aggregates(
        date,
        build_aggregates(
            date,
            cfg,
            store.get_round(date) or {},
            len(mids),
            docs,
            store.get_usage(date),
            site_5xx(),
            now_iso(),
        ),
    )
