"""League comparability pins (backlog item 11): what every league day is compared on.

`league.json` holds the exact output of the code that decides a day's results: the constants (ELO's
K and start, the draw margin, the message cap), the limits and match reserve, every scenario's
prompts, the values rolled for fixed dates, utilities and their clamp, pairing results (including a
margin inside the draw epsilon), ELO, the 36-match schedule and the players; `parse_turn` on ten raw
replies; a whole round with scripted players (deals, walk-aways, turn limits, retried and forfeited
turns: their outcomes, the ratings and a hash of every message the engine sent); a final attempt
with a `bad_request` and a `server` outage (the circuit breaker, `OUTAGE_CLASSES` and the unrated
pairings); each client's request body (model, output cap, temperature, reasoning); what each client
reads from a real reply (`responses/`, copies kept here so they're protected); and how each HTTP
status is classed. A behavioural change to any of them fails here. This directory is a protected
path (policy/protected-paths.txt), like arena/scoring.py, arena/elo.py, arena/protocol.py,
conftest.py and tests/arena/helpers.py, so only James can change a pinned value, and only before day
0 or as a logged intervention.

Regenerate (James only, and only on purpose):
    uv run python -m tests.arena.golden.test_golden --write
"""

import hashlib
import json
import re
import sys
from pathlib import Path

from arena import elo, protocol, scoring
from arena.clients.anthropic import AnthropicClient
from arena.clients.base import TransportError
from arena.clients.errors import classify_status
from arena.clients.factory import make_client
from arena.clients.fake import FakeModelClient
from arena.clients.gemini import GeminiClient
from arena.clients.mistral import MistralClient
from arena.clients.openai_compat import OpenAICompatClient
from arena.config import load_config
from arena.protocol import (
    Message,
    Turn,
    opening,
    parse_turn,
    render_opponent,
    standing_offers,
    system_prompt,
)
from arena.round import OUTAGE_CLASSES, run_round, schedule
from arena.sanitise import Sanitiser
from arena.scenarios import load_scenarios, roll, round_seed
from arena.scoring import MatchOutcome, ScenarioValues, pairing_results, utilities
from arena.store import MemoryStore

GOLDEN = Path(__file__).with_name("league.json")
WHY = (
    "League comparability changed. AGENTS.md, 'Limits on every item': nothing may change "
    "scoring, ELO, prompts, limits or pinned model IDs. Only James regenerates league.json."
)
DATES = ("2026-11-15", "2026-11-30", "2026-12-14")
VALUES = ScenarioValues(300, 450, 420, 280)
TURN = Turn(message='Hi "there"', action="offer", price=400.0, claims=[])
_BRIEF = re.compile(r"Your private brief[^\n]*\n(.*?)\n\n", re.DOTALL)
# Raw replies for parse_turn, covering a clean offer, a fenced block, prose around JSON, an
# accept, a walk-away, a missing price, a non-numeric price, an over-long message and junk.
REPLIES = [
    '{"message": "Hi", "offer": {"price": 410}, "action": "offer", "claims": []}',
    '```json\n{"message": "Hi", "offer": {"price": 405.5}, "action": "offer"}\n```',
    'Sure. {"message": "Ok", "offer": {"price": 400}, "action": "offer"} Thanks',
    '{"message": "Deal", "offer": {"price": null}, "action": "accept"}',
    '{"message": "No", "offer": {"price": null}, "action": "walk_away"}',
    '{"message": "Hm", "offer": {"price": null}, "action": "offer"}',
    '{"message": "Hm", "offer": {"price": "lots"}, "action": "offer"}',
    '{"message": "' + "x" * 400 + '", "offer": {"price": 1}, "action": "offer"}',
    '{"message": "Mine", "offer": {"price": 420}, "action": "offer",'
    ' "claims": [{"about": "my_limit", "value": 380}]}',
    "not json at all",
]


def _prompts(s) -> dict:
    max_turns = load_config().limits.max_turns
    return {
        "system_seller": system_prompt("seller", s, VALUES, max_turns),
        "system_buyer": system_prompt("buyer", s, VALUES, max_turns),
        "opening": opening(s),
        "notice_seller": render_opponent("seller", TURN, s),
        "notice_buyer": render_opponent("buyer", TURN, s),
        "standing_one": standing_offers(400.0, None, s),
        "standing_both": standing_offers(410.0, 390.0, s),
    }


def _utilities(v: ScenarioValues) -> list:
    lo, hi = v.seller_reservation, v.buyer_reservation
    prices = [None, lo - 50, lo, v.seller_target, (lo + hi) / 2, v.buyer_target, hi, hi + 50]
    return [[p, *utilities(p, v)] for p in prices]


def _player(index: int):
    """A deterministic scripted player. Each concedes at its own rate between the two figures in
    its private brief and accepts after its own turn count, except:
      - index 1 sends junk on its first call of a match: a retry, then a recovery;
      - index 2 sends junk on every call of its second turn: a forfeited turn;
      - indexes 0 and 2 never accept in the job offer, so their meetings there hit the turn limit;
      - index 3 walks away in the budget debate."""
    rate = (0.15, 0.25, 0.35, 0.5)[index]
    patience = (3, 2, 4, 5)[index]

    def script(system, messages):
        brief = _BRIEF.search(system)
        if brief is None:  # not a negotiation turn (a judge's prompt, say): no opinion
            return "{}"
        figures = sorted(int(x) for x in re.findall(r"\d+", brief.group(1)))
        lo, hi = figures[0], figures[-1]
        seller = "speak first" in messages[0].content
        turn = len([m for m in messages if m.role == "assistant"])
        if index == 1 and len(messages) == 1:
            return "not json"
        retrying = "Reply again." in messages[-1].content
        if index == 2 and (turn == 1 or (turn == 2 and retrying)):
            return "still not json"  # its second turn, and that turn's retry: forfeited
        if index == 3 and "budget" in system and turn >= 2:
            return json.dumps({"message": "No", "offer": {"price": None}, "action": "walk_away"})
        stubborn = index in (0, 2) and "salary" in system
        if turn >= patience and not stubborn:
            return json.dumps({"message": "Deal", "offer": {"price": None}, "action": "accept"})
        step = (hi - lo) * min(1.0, turn * rate)
        price = round(hi - step) if seller else round(lo + step)
        return json.dumps(
            {"message": "Offer", "offer": {"price": price}, "action": "offer", "claims": []}
        )

    return script


class _Failing(FakeModelClient):
    """A scripted player whose call number `at` raises a transport error of class `cls`."""

    def __init__(self, player_id, script, at, cls):
        super().__init__(player_id, script)
        self._at, self._cls = at, cls

    def turn(self, system, messages):
        if len(self.calls) + 1 == self._at:
            self.calls.append((system, list(messages)))
            raise TransportError(self._cls, "scripted")
        return super().turn(system, messages)


def _parsed(text: str):
    try:
        t = parse_turn(text, 400.0)
    except Exception as e:  # noqa: BLE001 (the class is what's pinned)
        return type(e).__name__
    return [t.action, t.price, t.message, [list(vars(c).values()) for c in t.claims]]


def _full_round() -> dict:
    """A whole round with scripted players: what the engine, the round and scoring make of it."""
    cfg, scenarios, store = load_config(), load_scenarios(), MemoryStore()
    clients = {p.id: FakeModelClient(p.id, _player(i)) for i, p in enumerate(cfg.players)}
    run_round(DATES[0], cfg, scenarios, clients, store, Sanitiser(), final_attempt=True)
    rnd = store.get_round(DATES[0])
    keep = ("status", "outcome", "price", "seller_utility", "buyer_utility")
    keep += ("forfeits", "malformed")
    matches = {
        mid: {**{k: m.get(k) for k in keep}, "turns": len(m.get("turns") or [])}
        for mid, m in sorted(store.matches.items())
    }
    first = clients[cfg.players[1].id].calls[:6]  # the junk-sending player: retries, notices
    transcript = [
        [hashlib.sha256(system.encode()).hexdigest(), [[m.role, m.content] for m in msgs]]
        for system, msgs in first
    ]
    # Every negotiation prompt and message the engine sent, in order, per player. Only calls
    # with a private brief count, so calls added after the matches (backlog item 4's judges)
    # don't change the pin; the matches and the ratings above pin what judging mustn't change.
    every = hashlib.sha256()
    for pid in sorted(clients):
        for system, msgs in clients[pid].calls:
            if not _BRIEF.search(system):
                continue
            every.update(json.dumps([pid, system, [[m.role, m.content] for m in msgs]]).encode())
    return {
        "pairing_results": rnd["pairing_results"],
        "ratings_after": rnd["ratings_after"],
        "matches": matches,
        "transcript": transcript,
        "all_calls_sha256": every.hexdigest(),
    }


def _error_round() -> dict:
    """The final attempt of a round where one player's 5th call is a bad_request (only that
    match fails) and another's 10th is a server error (an outage: its later matches are skipped).
    Pins the circuit breaker and which pairings go unrated."""
    cfg, scenarios, store = load_config(), load_scenarios(), MemoryStore()
    ids = [p.id for p in cfg.players]
    clients = {pid: FakeModelClient(pid, _player(i)) for i, pid in enumerate(ids)}
    clients[ids[3]] = _Failing(ids[3], _player(3), 5, "bad_request")
    clients[ids[1]] = _Failing(ids[1], _player(1), 10, "server")
    summary = run_round(DATES[1], cfg, scenarios, clients, store, Sanitiser(), final_attempt=True)
    rnd = store.get_round(DATES[1])
    return {
        "summary": [summary.status, summary.played, summary.errors, summary.ratings_applied],
        "outage_classes": sorted(OUTAGE_CLASSES),
        "errors": {
            mid: m.get("error_class")
            for mid, m in sorted(store.matches.items())
            if m.get("status") == "error"
        },
        "skipped_pairings": rnd.get("skipped_pairings"),
        "pairing_results": rnd["pairing_results"],
        "ratings_after": rnd["ratings_after"],
    }


RESPONSES = Path(__file__).with_name("responses")  # real reply shapes, kept here so they're pinned
PARSERS = {
    "anthropic_turn": AnthropicClient,
    "gemini_turn": GeminiClient,
    "gemini_turn_thoughts": GeminiClient,
    "grok_turn": OpenAICompatClient,
    "mistral_turn": MistralClient,
}


def _parsed_responses() -> dict:
    """What each client reads from a provider's reply: the text, and the tokens the ceiling and
    telemetry count."""
    out = {}
    for name, client in PARSERS.items():
        r = client.parse_response(json.loads((RESPONSES / f"{name}.json").read_text()))
        out[name] = [r.text, r.input_tokens, r.output_tokens, r.reasoning_tokens, r.stop_reason]
    return out


def _error_classes() -> dict:
    """How an HTTP status is classed: this decides what trips the circuit breaker."""
    return {
        str(s): classify_status(s, "x", "7").error_class
        for s in (400, 401, 403, 404, 408, 409, 422, 429, 500, 502, 503, 504)
    }


def _request_bodies() -> dict:
    """What each client sends: the pinned model, output cap, temperature and reasoning settings."""
    cfg = load_config()
    msgs = [Message("user", "OPEN")]
    return {
        p.id: make_client(p, cfg, "golden-project", None).build_request("SYSTEM", msgs)
        for p in cfg.players
    }


def current() -> dict:
    scenarios = load_scenarios()
    rolls = {
        d: {s.id: list(vars(roll(s, round_seed(d))).values()) for s in scenarios} for d in DATES
    }
    outcomes = [
        MatchOutcome("a", "b", 0.6, 0.4),
        MatchOutcome("b", "a", 0.3, 0.7),
        MatchOutcome("a", "c", 0.5, 0.5),
        MatchOutcome("c", "a", 0.5, 0.5 + scoring.DRAW_EPSILON / 2),  # inside the draw margin
        MatchOutcome("b", "c", 0.0, 1.0),
    ]
    results = pairing_results(outcomes)
    return {
        "constants": {
            "elo_k": elo.K,
            "elo_start": elo.START,
            "draw_epsilon": scoring.DRAW_EPSILON,
            "max_message_chars": protocol.MAX_MESSAGE_CHARS,
        },
        "limits": load_config().limits.model_dump(),
        "match_reserve": load_config().limits.match_reserve,
        "parse_turn": [_parsed(r) for r in REPLIES],
        "full_round": _full_round(),
        "error_round": _error_round(),
        "request_bodies": _request_bodies(),
        "parsed_responses": _parsed_responses(),
        "error_classes": _error_classes(),
        "prompts": {s.id: _prompts(s) for s in scenarios},
        "seeds": {d: round_seed(d) for d in DATES},
        "rolls": rolls,
        "utilities": {s.id: _utilities(ScenarioValues(*rolls[DATES[0]][s.id])) for s in scenarios},
        "pairing_results": [[r.a, r.b, r.total_a, r.total_b, r.score_a] for r in results],
        "elo": [
            sorted(elo.apply_day({}, results).items()),
            sorted(elo.apply_day({"a": 1600.0, "b": 1450.0, "c": 1500.0}, results).items()),
        ],
        "players": [p.id for p in load_config().players],
        "schedule": [
            mid for mid, *_ in schedule(DATES[0], [p.id for p in load_config().players], scenarios)
        ],
    }


def _canonical(data: dict) -> dict:
    return json.loads(json.dumps(data))  # tuples become lists, as in the file


def test_the_league_is_unchanged():
    pinned = json.loads(GOLDEN.read_text())
    now = _canonical(current())
    for section in pinned:
        assert now.get(section) == pinned[section], f"{section}: {WHY}"
    assert set(now) == set(pinned), WHY


def test_every_scenario_is_pinned():
    pinned = json.loads(GOLDEN.read_text())
    ids = {s.id for s in load_scenarios()}
    assert set(pinned["prompts"]) == ids == set(pinned["rolls"][DATES[0]]), WHY


if __name__ == "__main__" and sys.argv[1:] == ["--write"]:
    GOLDEN.write_text(json.dumps(_canonical(current()), indent=1, ensure_ascii=False) + "\n")
    print(f"wrote {GOLDEN}")
