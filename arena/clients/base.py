"""The client interface, the result type, transport errors and retry with back-off."""

import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Protocol

from arena.protocol import Message

ErrorClass = Literal["rate_limited", "server", "timeout", "bad_request", "auth"]
RETRYABLE: frozenset[str] = frozenset({"rate_limited", "server", "timeout"})
DEFAULT_RETRIES = 3
MAX_RETRY_AFTER_S = 60.0  # a huge Retry-After must not eat the job's 30-minute timeout


@dataclass(frozen=True)
class TurnResult:
    """One model call. `output_tokens` includes `reasoning_tokens` (ADR 0001 D7)."""

    text: str
    input_tokens: int
    output_tokens: int
    reasoning_tokens: int
    latency_ms: int
    stop_reason: str | None


class TransportError(Exception):
    """The call failed for a reason that isn't the model's reply (network, quota, server)."""

    def __init__(
        self, error_class: ErrorClass, message: str, retry_after: float | None = None
    ) -> None:
        super().__init__(f"{error_class}: {message}")
        self.error_class = error_class
        self.retry_after = retry_after


class ModelClient(Protocol):
    player_id: str

    def turn(self, system: str, messages: list[Message]) -> TurnResult: ...


def with_retries[T](
    fn: Callable[[], T],
    *,
    attempts: int = DEFAULT_RETRIES,
    base: float = 1.0,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """Call fn; retry rate limits, server errors and timeouts up to `attempts` more times."""
    for i in range(attempts + 1):
        try:
            return fn()
        except TransportError as e:
            if e.error_class not in RETRYABLE or i == attempts:
                raise
            if e.retry_after is not None:
                delay = min(e.retry_after, MAX_RETRY_AFTER_S)
            else:
                delay = base * 2**i
            sleep(delay + (0 if e.retry_after is not None else random.random() * base))  # noqa: S311
    raise AssertionError("unreachable")
