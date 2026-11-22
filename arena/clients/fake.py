"""FakeModelClient: replays scripted replies, so tests and CI never call a real model."""

import json
import re
from collections.abc import Callable

from arena.clients.base import TurnResult
from arena.protocol import Message

Script = list[str | Exception] | Callable[[str, list[Message]], str]


class FakeModelClient:
    def __init__(
        self,
        player_id: str,
        script: Script,
        tokens: tuple[int, int] = (100, 50),
        version: str | Callable[[], str | None] | None = None,
    ):
        """`version` is the model version each reply names: a string, a callable asked on every
        call (to change it between calls), or None for none."""
        self.player_id = player_id
        self._script = script
        self._tokens = tokens
        self._version = version
        self.calls: list[tuple[str, list[Message]]] = []

    def turn(self, system: str, messages: list[Message]) -> TurnResult:
        self.calls.append((system, list(messages)))
        if callable(self._script):
            item: str | Exception = self._script(system, messages)
        else:
            item = self._script[len(self.calls) - 1]
        if isinstance(item, Exception):
            raise item
        return TurnResult(
            text=item,
            input_tokens=self._tokens[0],
            output_tokens=self._tokens[1],
            reasoning_tokens=0,
            latency_ms=1,
            stop_reason="end_turn",
            model_version=self._version() if callable(self._version) else self._version,
        )


_OPENING = re.compile(r"The negotiation begins\. You are the [^.\n]+ and you speak first\.")


def _is_seller(messages: list[Message]) -> bool:
    """The seller's history starts with the opening line, whatever the scenario calls the role;
    the buyer's starts with a notice that merely quotes text, so it must match in full."""
    return bool(messages) and _OPENING.fullmatch(messages[0].content) is not None


def league_script(price: float = 400) -> Callable[[str, list[Message]], str]:
    """A fake player that sells at `price` and, as buyer, accepts the standing offer."""

    def script(system: str, messages: list[Message]) -> str:
        if _is_seller(messages):
            msg, action, offer = "Fixed price.", "offer", price
        else:
            msg, action, offer = "Deal.", "accept", None
        return json.dumps({"message": msg, "offer": {"price": offer}, "action": action})

    return script
