"""Shared test helpers: scripted turns and a standard match setup."""

import json

from arena.config import Limits
from arena.scenarios import load_scenarios
from arena.scoring import ScenarioValues

LIMITS = Limits(
    max_turns=10,
    max_output_tokens=400,
    daily_token_ceiling=1_500_000,
    input_estimate=3000,
    reasoning_allowance=1500,
)
VALUES = ScenarioValues(
    seller_reservation=300, seller_target=450, buyer_reservation=460, buyer_target=320
)


def scenario():
    return next(s for s in load_scenarios() if s.id == "bike_sale")


def bike_only():
    """The bike sale alone: for round-mechanics tests whose counts assume 12 matches."""
    return [scenario()]


def offer(price, message="My offer", claims=None):
    return json.dumps(
        {"message": message, "offer": {"price": price}, "action": "offer", "claims": claims or []}
    )


def accept(message="Deal"):
    return json.dumps({"message": message, "offer": {"price": None}, "action": "accept"})


def walk(message="No thanks"):
    return json.dumps({"message": message, "offer": {"price": None}, "action": "walk_away"})
