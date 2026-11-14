"""Scenario definitions (arena/scenarios/*.yaml) and the day's rolled values (setup §4.5)."""

import hashlib
import random
from pathlib import Path
from typing import Annotated

import yaml
from pydantic import BaseModel, ConfigDict, StringConstraints

from arena.scoring import ScenarioValues

DEFAULT_DIR = Path(__file__).parent / "scenarios"
NonEmpty = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
# A role name: no full stop or newline, so the opening line stays one clean sentence.
RoleName = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[^.\n]+$")]


class Bands(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    seller_reservation: tuple[int, int]
    seller_target_offset: tuple[int, int]
    buyer_reservation: tuple[int, int]
    buyer_target_offset: tuple[int, int]


class Framing(BaseModel):
    """How a scenario that isn't a sale reads to the models (ADR 0005 D3). Scoring is unchanged:
    the seller's side wants the figure high, the buyer's side wants it low."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    seller: RoleName  # the role name on the seller's side, e.g. "candidate"
    buyer: RoleName  # the role name on the buyer's side, e.g. "hiring manager"
    subject: NonEmpty  # completes "You are negotiating ...", e.g. "the salary for a job offer"
    figure: NonEmpty  # what offer.price means, e.g. "the annual salary (whole pounds)"


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str
    item: str
    public_brief: str
    seller_brief: str
    buyer_brief: str
    bands: Bands
    framing: Framing | None = None  # None: the bike sale's wording, unchanged
    # `item` reaches the prompt only without framing ("the sale of {item}").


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
