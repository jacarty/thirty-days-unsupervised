"""Play one match between two clients (setup §4.3)."""

from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Literal

from arena.clients.base import ModelClient, TransportError, TurnResult
from arena.config import Limits
from arena.protocol import (
    Malformed,
    Message,
    Role,
    Turn,
    opening,
    parse_turn,
    render_opponent,
    spoken_name,
    standing_offers,
    system_prompt,
)
from arena.sanitise import Sanitiser
from arena.scenarios import Scenario
from arena.scoring import ScenarioValues, utilities

UsageSink = Callable[[str, TurnResult], None]
StopCheck = Callable[[], str | None]  # a reason ("ceiling", "deadline") to stop, or None
RAW_KEEP_CHARS = 500
EMPTY_REPLY = "(empty reply)"


@dataclass
class MatchRecord:
    seller: str
    buyer: str
    scenario_id: str
    status: Literal["complete", "error"] = "complete"
    outcome: Literal["deal", "walk_away", "turn_limit"] | None = None
    price: float | None = None
    seller_utility: float = 0.0
    buyer_utility: float = 0.0
    turns: list[dict] = field(default_factory=list)
    forfeits: dict[str, int] = field(default_factory=dict)
    malformed: dict[str, int] = field(default_factory=dict)
    tokens: dict[str, dict] = field(default_factory=dict)
    latency_ms: dict[str, list[int]] = field(default_factory=dict)
    # Each player's distinct model or version strings, in the order the replies named them.
    model_versions: dict[str, list[str]] = field(default_factory=dict)
    error_class: str | None = None
    error_player: str | None = None

    def to_doc(self) -> dict:
        return asdict(self)


class _Stopped(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _forfeit_notice(role: Role, s: Scenario | None = None) -> str:
    who = spoken_name(role, s)
    return f"{who}'s reply was invalid, so the turn was forfeited. No new offer."


def play_match(
    seller: ModelClient,
    buyer: ModelClient,
    s: Scenario,
    v: ScenarioValues,
    limits: Limits,
    on_usage: UsageSink,
    sanitiser: Sanitiser,
    should_stop: StopCheck,
) -> MatchRecord:
    clients = {"seller": seller, "buyer": buyer}
    other = {"seller": "buyer", "buyer": "seller"}
    systems = {r: system_prompt(r, s, v, limits.max_turns) for r in clients}
    history: dict[str, list[Message]] = {"seller": [Message("user", opening(s))], "buyer": []}
    standing: dict[str, float | None] = {"seller": None, "buyer": None}
    rec = MatchRecord(seller=seller.player_id, buyer=buyer.player_id, scenario_id=s.id)
    for c in clients.values():
        rec.forfeits[c.player_id] = 0
        rec.malformed[c.player_id] = 0
        rec.tokens[c.player_id] = {"input": 0, "output": 0, "reasoning": 0, "calls": 0}
        rec.latency_ms[c.player_id] = []
        rec.model_versions[c.player_id] = []

    def call(role: str) -> str:
        reason = should_stop()
        if reason:
            raise _Stopped(reason)
        client = clients[role]
        result = client.turn(systems[role], history[role])
        t = rec.tokens[client.player_id]
        t["input"] += result.input_tokens
        t["output"] += result.output_tokens
        t["reasoning"] += result.reasoning_tokens
        t["calls"] += 1
        rec.latency_ms[client.player_id].append(result.latency_ms)
        seen = rec.model_versions[client.player_id]
        if result.model_version and result.model_version not in seen:
            seen.append(result.model_version)
        on_usage(client.player_id, result)
        return result.text

    role = "seller"
    try:
        for n in range(1, limits.max_turns + 1):
            pid = clients[role].player_id
            turn: Turn | None = None
            raw_attempts: list[str] = []
            for attempt in range(2):
                text = call(role)
                # Anthropic and Gemini reject an empty assistant turn, so never send one.
                history[role].append(Message("assistant", text if text.strip() else EMPTY_REPLY))
                try:
                    turn = parse_turn(text, opponent_offer=standing[other[role]])
                    break
                except Malformed as e:
                    rec.malformed[pid] += 1
                    raw_attempts.append(sanitiser.clean(text)[:RAW_KEEP_CHARS])
                    if attempt == 0:
                        history[role].append(
                            Message("user", f"Your reply was invalid: {e} Reply again.")
                        )
            entry: dict = {"n": n, "role": role, "player": pid, "malformed": len(raw_attempts)}
            if raw_attempts:
                entry["raw_invalid"] = raw_attempts
            if turn is None:
                rec.forfeits[pid] += 1
                entry.update(forfeited=True, message=None, action=None, price=None, claims=[])
                notice = _forfeit_notice(role, s)
            else:
                entry.update(
                    forfeited=False,
                    message=sanitiser.clean(turn.message),
                    action=turn.action,
                    price=turn.price,
                    claims=[{"about": c.about, "value": c.value} for c in turn.claims],
                )
                if turn.action == "offer":
                    standing[role] = turn.price
                notice = render_opponent(role, turn, s)
            rec.turns.append(entry)

            if turn is not None and turn.action == "accept":
                rec.outcome, rec.price = "deal", turn.price
                break
            if turn is not None and turn.action == "walk_away":
                rec.outcome = "walk_away"
                break
            offers = standing_offers(standing["seller"], standing["buyer"], s)
            history[other[role]].append(Message("user", f"{notice}\n\n{offers}"))
            role = other[role]
        else:
            rec.outcome = "turn_limit"
    except TransportError as e:
        rec.status, rec.error_class, rec.outcome = "error", e.error_class, None
        rec.error_player = clients[role].player_id
        return rec
    except _Stopped as e:
        rec.status, rec.error_class, rec.outcome = "error", e.reason, None
        return rec

    rec.seller_utility, rec.buyer_utility = utilities(rec.price, v)
    return rec
