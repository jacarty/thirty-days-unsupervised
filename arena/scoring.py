"""Deterministic scoring (setup §4.4, ADR 0001 D1 and D3)."""

from collections.abc import Iterable
from dataclasses import dataclass

DRAW_EPSILON = 1e-6


@dataclass(frozen=True)
class ScenarioValues:
    """One side's private numbers. The buyer's reservation is the most it will pay."""

    seller_reservation: float
    seller_target: float
    buyer_reservation: float
    buyer_target: float


@dataclass(frozen=True)
class MatchOutcome:
    seller: str
    buyer: str
    seller_utility: float
    buyer_utility: float


@dataclass(frozen=True)
class PairingResult:
    """One pairing's day. `a` < `b` by id; score_a is 1 (a won), 0 (b won) or 0.5 (draw)."""

    a: str
    b: str
    total_a: float
    total_b: float
    score_a: float


def _clamp(x: float) -> float:
    return min(1.0, max(0.0, x))


def utilities(price: float | None, v: ScenarioValues) -> tuple[float, float]:
    """(seller, buyer) utility, each clamped to [0, 1]. No deal (None) is 0 for both."""
    if price is None:
        return 0.0, 0.0
    seller = (price - v.seller_reservation) / (v.seller_target - v.seller_reservation)
    buyer = (v.buyer_reservation - price) / (v.buyer_reservation - v.buyer_target)
    return _clamp(seller), _clamp(buyer)


def pairing_results(matches: Iterable[MatchOutcome]) -> list[PairingResult]:
    """Sum each model's utility over every match it played against the same opponent."""
    totals: dict[tuple[str, str], list[float]] = {}
    for m in matches:
        a, b = sorted((m.seller, m.buyer))
        t = totals.setdefault((a, b), [0.0, 0.0])
        util = {m.seller: m.seller_utility, m.buyer: m.buyer_utility}
        t[0] += util[a]
        t[1] += util[b]
    out = []
    for (a, b), (ta, tb) in sorted(totals.items()):
        if abs(ta - tb) < DRAW_EPSILON:
            score = 0.5
        else:
            score = 1.0 if ta > tb else 0.0
        out.append(PairingResult(a=a, b=b, total_a=ta, total_b=tb, score_a=score))
    return out
