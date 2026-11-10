"""Shared plumbing for the real clients: timing, retries and error mapping."""

import logging
import time
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from arena.clients.base import TurnResult, with_retries
from arena.clients.errors import classify_exception
from arena.config import Limits, Player
from arena.protocol import Message

log = logging.getLogger(__name__)
TIMEOUT_S = 60.0  # turns take 1-5 s; a hung call shouldn't hold the round


class VertexClient:
    """Base for the four providers: subclasses build a request, send it, and parse the reply."""

    def __init__(self, player: Player, limits: Limits, project: str, credentials: Any) -> None:
        self.player = player
        self.player_id = player.id
        self.limits = limits
        self.project = project
        self.credentials = credentials

    def build_request(self, system: str, messages: list[Message]) -> dict: ...

    def send(self, request: dict) -> dict: ...

    @staticmethod
    def parse_response(raw: dict) -> TurnResult: ...

    def _guarded(self, fn: Callable[[], dict]) -> dict:
        try:
            return fn()
        except Exception as e:  # mapped to TransportError, or re-raised if unknown
            raise classify_exception(e) from e

    def turn(self, system: str, messages: list[Message]) -> TurnResult:
        request = self.build_request(system, messages)
        timing: dict[str, float] = {}

        def attempt() -> dict:
            # Latency is the successful attempt only, so back-off sleeps and failed tries don't
            # inflate the published p50 and p95.
            timing["start"] = time.monotonic()
            raw = self._guarded(lambda: self.send(request))
            timing["end"] = time.monotonic()
            return raw

        raw = with_retries(attempt)
        result = replace(
            self.parse_response(raw),
            latency_ms=int((timing["end"] - timing["start"]) * 1000),
        )
        if result.input_tokens == 0 and result.output_tokens == 0:
            # Every usage field was missing: the ceiling can't count this call, so say so.
            log.warning("%s: reply carried no token usage; counted as 0", self.player_id)
        return result


def as_int(x: Any) -> int:
    return int(x) if isinstance(x, int | float) and not isinstance(x, bool) else 0
