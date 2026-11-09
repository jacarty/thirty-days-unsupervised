"""ELO, applied once per pairing per day from start-of-day ratings (ADR 0001 D2)."""

from arena.scoring import PairingResult

K = 16.0
START = 1500.0


def expected(ra: float, rb: float) -> float:
    return 1.0 / (1.0 + 10 ** ((rb - ra) / 400.0))


def apply_day(
    ratings: dict[str, float],
    results: list[PairingResult],
    k: float = K,
    start: float = START,
) -> dict[str, float]:
    """New ratings. Every delta comes from `ratings`, so result order doesn't matter."""
    before = dict(ratings)
    deltas: dict[str, float] = {}
    for r in results:
        ra, rb = before.get(r.a, start), before.get(r.b, start)
        d = k * (r.score_a - expected(ra, rb))
        deltas[r.a] = deltas.get(r.a, 0.0) + d
        deltas[r.b] = deltas.get(r.b, 0.0) - d
    after = dict(before)
    for player, d in deltas.items():
        after[player] = before.get(player, start) + d
    return after
