"""Shared plumbing for the real clients: timing, retries and error mapping."""

import time
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from arena.clients.base import TurnResult, with_retries
from arena.clients.errors import classify_exception
from arena.config import Limits, Player
from arena.protocol import Message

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
        start = time.monotonic()
        raw = with_retries(lambda: self._guarded(lambda: self.send(request)))
        latency = int((time.monotonic() - start) * 1000)
        return replace(self.parse_response(raw), latency_ms=latency)


def as_int(x: Any) -> int:
    return int(x) if isinstance(x, int | float) and not isinstance(x, bool) else 0
