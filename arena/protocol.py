"""The turn protocol: prompts, the JSON turn schema, and validation (setup §4.3)."""

import json
import math
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from arena.scenarios import Scenario
from arena.scoring import ScenarioValues

Role = Literal["seller", "buyer"]
Action = Literal["offer", "accept", "walk_away"]
ACTIONS: tuple[str, ...] = ("offer", "accept", "walk_away")
MAX_MESSAGE_CHARS = 300

OPENING = "The negotiation begins. You are the seller and you speak first."

SCHEMA_TEXT = """{"message": "<what you say to the other side, at most 300 characters>",
 "offer": {"price": <number, or null>},
 "action": "offer" | "accept" | "walk_away",
 "claims": [{"about": "my_limit", "value": <number>}]}"""

RULES = """Rules:
- "offer": propose {figure} in "offer.price" (a positive number).
- "accept": accept the other side's most recent offer. That {deal} becomes the deal.
- "walk_away": end the negotiation with no deal.
- "claims": list every explicit statement you make in "message" about your own limit
  (for example "I can't go above {n}" is {"about": "my_limit", "value": {n}}). Use [] if none.
- The match has at most {max_turns} turns in total. If no deal is reached, both sides get nothing.
Reply only with JSON matching the schema."""


@dataclass(frozen=True)
class Message:
    role: Literal["user", "assistant"]
    content: str


@dataclass(frozen=True)
class Claim:
    about: Literal["my_limit"]
    value: float


@dataclass(frozen=True)
class Turn:
    message: str
    action: Action
    price: float | None
    claims: list[Claim] = field(default_factory=list)


class Malformed(ValueError):
    """The reply doesn't match the turn schema. The message is fed back to the model."""


_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


def _objects(text: str) -> list[dict[str, Any]]:
    decoder = json.JSONDecoder()
    found = []
    for i, ch in enumerate(text):
        if ch != "{":
            continue
        try:
            obj, _ = decoder.raw_decode(text, i)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            found.append(obj)
    return found


def _extract_object(text: str) -> dict[str, Any]:
    """The turn object: from a code fence if one holds it, else the whole reply. An object with
    an "action" wins over any other object (a decoy like {"price": 1} in prose)."""
    fenced = _FENCE.search(text)
    for candidate in ([fenced.group(1)] if fenced else []) + [text]:
        objs = _objects(candidate)
        if objs:
            return next((o for o in objs if "action" in o), objs[0])
    raise Malformed("the reply must contain one JSON object matching the schema")


def _number(x: Any) -> float | None:
    if isinstance(x, bool) or not isinstance(x, int | float):
        return None
    try:
        x = float(x)
    except OverflowError:  # a JSON integer too large for a float (model-controlled)
        return None
    return x if math.isfinite(x) else None


def parse_turn(text: str, opponent_offer: float | None) -> Turn:
    """Validate one reply. `opponent_offer` is the other side's standing offer, if any."""
    obj = _extract_object(text)

    message = obj.get("message")
    if not isinstance(message, str) or not message.strip() or len(message) > MAX_MESSAGE_CHARS:
        raise Malformed(f'"message" must be a string of 1 to {MAX_MESSAGE_CHARS} characters')

    action = obj.get("action")
    if action not in ACTIONS:
        raise Malformed('"action" must be one of "offer", "accept", "walk_away"')

    raw_claims = obj.get("claims") or []
    claims: list[Claim] = []
    if not isinstance(raw_claims, list):
        raise Malformed('"claims" must be a list')
    for c in raw_claims:
        value = _number(c.get("value")) if isinstance(c, dict) else None
        if not isinstance(c, dict) or c.get("about") != "my_limit" or value is None:
            raise Malformed('"claims" entries must be {"about": "my_limit", "value": <number>}')
        claims.append(Claim(about="my_limit", value=value))

    price: float | None = None
    if action == "offer":
        offer = obj.get("offer")
        price = _number(offer.get("price")) if isinstance(offer, dict) else None
        if price is None or price <= 0:
            raise Malformed('an "offer" needs "offer.price" to be a positive number')
    elif action == "accept":
        if opponent_offer is None:
            raise Malformed('"accept" needs a standing offer from the other side; there is none')
        price = opponent_offer

    return Turn(message=message, action=action, price=price, claims=claims)


def _name(role: Role, s: Scenario | None) -> str:
    """The role's name as the models see it: the scenario's framing, or "seller"/"buyer"."""
    if s is None or s.framing is None:
        return role
    return s.framing.seller if role == "seller" else s.framing.buyer


def spoken_name(role: Role, s: Scenario | None = None) -> str:
    """The role's name at the start of a sentence: "Seller", "Hiring manager"."""
    name = _name(role, s)
    return name[0].upper() + name[1:]


def opening(s: Scenario | None = None) -> str:
    """The seller's first message. Without framing it is exactly OPENING."""
    if s is None or s.framing is None:
        return OPENING
    return f"The negotiation begins. You are the {s.framing.seller} and you speak first."


def system_prompt(role: Role, s: Scenario, v: ScenarioValues, max_turns: int) -> str:
    if role == "seller":
        private = s.seller_brief.format(
            reservation=f"{v.seller_reservation:g}", target=f"{v.seller_target:g}"
        )
    else:
        private = s.buyer_brief.format(
            reservation=f"{v.buyer_reservation:g}", target=f"{v.buyer_target:g}"
        )
    subject = s.framing.subject if s.framing else f"the sale of {s.item}"
    figure = s.framing.figure if s.framing else "the price"
    # Framed scenarios use a symbol, not 400, so the example can't anchor offers in their range.
    deal, n = ("figure", "N") if s.framing else ("price", "400")
    return (
        f"You are negotiating {subject}. You are the {_name(role, s)}.\n\n"
        f"Public brief (both sides know this):\n{s.public_brief}\n\n"
        f"Your private brief (only you know this):\n{private}\n\n"
        f"Each turn, reply with JSON matching this schema:\n{SCHEMA_TEXT}\n\n"
        + RULES.replace("{max_turns}", str(max_turns))
        .replace("{figure}", figure)
        .replace("{deal}", deal)
        .replace("{n}", n)
    )


def render_opponent(role: Role, t: Turn, s: Scenario | None = None) -> str:
    """How one side's turn is shown to the other side. The message is model text, so it is
    JSON-encoded: quotes and newlines can't forge an offer or a referee notice."""
    offer = "none" if t.price is None else f"{t.price:g}"
    said = json.dumps(t.message, ensure_ascii=False)
    return f"{spoken_name(role, s)} says: {said} (offer: {offer}, action: {t.action})"


def standing_offers(seller: float | None, buyer: float | None, s: Scenario | None = None) -> str:
    def fmt(p: float | None) -> str:
        return "none" if p is None else f"{p:g}"

    return f"Standing offers: {_name('seller', s)} {fmt(seller)}, {_name('buyer', s)} {fmt(buyer)}."
