"""Load and validate the pinned league config, arena/config/models.yaml."""

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

DEFAULT_PATH = Path(__file__).parent / "config" / "models.yaml"

Provider = Literal["anthropic", "google", "openai-compat", "mistral-rawpredict"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Limits(_Strict):
    max_turns: int = Field(gt=0)
    max_output_tokens: int = Field(gt=0)
    daily_token_ceiling: int = Field(gt=0)
    input_estimate: int = Field(gt=0)
    reasoning_allowance: int = Field(ge=0)

    @property
    def match_reserve(self) -> int:
        """Tokens one match may spend at one call per turn; a match only starts if this fits.
        A malformed retry can add a call per turn, so the per-call ceiling check backs it up."""
        return self.max_turns * (
            self.input_estimate + self.max_output_tokens + self.reasoning_allowance
        )


class Price(_Strict):
    """USD per million tokens, for telemetry's cost estimate (scope §11). Output includes reasoning.
    `confirmed` is true once the rate has been read from the Cloud Billing catalogue (for partner
    models, the billing account's own catalogue)."""

    input_per_mtok: float = Field(ge=0)
    output_per_mtok: float = Field(ge=0)
    confirmed: bool

    def cost_usd(self, input_tokens: int, output_tokens: int) -> float:
        return (input_tokens * self.input_per_mtok + output_tokens * self.output_per_mtok) / 1e6


class Player(_Strict):
    id: str = Field(pattern=r"^[a-z0-9-]+$")
    provider: Provider
    model: str
    location: str
    temperature: float | None = None
    reasoning: dict[str, str] = Field(default_factory=dict)
    price: Price | None = None  # every player in models.yaml has one (tests/arena/test_config.py)


class Config(_Strict):
    players: list[Player] = Field(min_length=2)
    limits: Limits

    @model_validator(mode="after")
    def _unique_ids(self) -> Config:
        ids = [p.id for p in self.players]
        if len(ids) != len(set(ids)):
            raise ValueError(f"duplicate player ids in {ids}")
        return self

    def player(self, player_id: str) -> Player:
        return next(p for p in self.players if p.id == player_id)


def load_config(path: Path = DEFAULT_PATH) -> Config:
    return Config.model_validate(yaml.safe_load(path.read_text()))
