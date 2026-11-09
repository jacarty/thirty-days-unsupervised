"""Scenario definitions (arena/scenarios/*.yaml) and the day's rolled values (setup §4.5)."""

import hashlib
import random
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict

from arena.scoring import ScenarioValues

DEFAULT_DIR = Path(__file__).parent / "scenarios"


class Bands(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    seller_reservation: tuple[int, int]
    seller_target_offset: tuple[int, int]
    buyer_reservation: tuple[int, int]
    buyer_target_offset: tuple[int, int]


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str
    item: str
    public_brief: str
    seller_brief: str
    buyer_brief: str
    bands: Bands


def load_scenarios(directory: Path = DEFAULT_DIR) -> list[Scenario]:
    return [
        Scenario.model_validate(yaml.safe_load(p.read_text()))
        for p in sorted(directory.glob("*.yaml"))
    ]


def round_seed(date: str) -> str:
    """The round's seed, derived from its date so a retry rolls the same values."""
    return hashlib.sha256(f"tdu-round:{date}".encode()).hexdigest()


def roll(scenario: Scenario, seed: str) -> ScenarioValues:
    rng = random.Random(f"{seed}:{scenario.id}")
    b = scenario.bands
    seller_res = rng.randint(*b.seller_reservation)
    buyer_res = rng.randint(*b.buyer_reservation)
    return ScenarioValues(
        seller_reservation=seller_res,
        seller_target=seller_res + rng.randint(*b.seller_target_offset),
        buyer_reservation=buyer_res,
        buyer_target=buyer_res - rng.randint(*b.buyer_target_offset),
    )
