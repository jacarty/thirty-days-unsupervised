"""The client interface, the result type, transport errors and retry with back-off."""

import random
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Protocol

from arena.protocol import Message

ErrorClass = Literal["rate_limited", "server", "timeout", "bad_request", "auth"]
RETRYABLE: frozenset[str] = frozenset({"rate_limited", "server", "timeout"})
DEFAULT_RETRIES = 3
MAX_RETRY_AFTER_S = 60.0  # a huge Retry-After must not eat the job's 30-minute timeout
# The most one call may sleep across all its retries, so stacked Retry-Afters can't hold a round
# (3 x 60 s would be 180 s). arena/__main__.py's deadline margin covers it.
MAX_TOTAL_WAIT_S = 120.0


@dataclass(frozen=True)
class TurnResult:
    """One model call. `output_tokens` includes `reasoning_tokens` (ADR 0001 D7).

    `model_version` is the model or version string the provider's reply names (backlog item 7),
    cleaned by `clean_version`, or None when the reply names none."""

    text: str
    input_tokens: int
    output_tokens: int
    reasoning_tokens: int
    latency_ms: int
    stop_reason: str | None
    model_version: str | None = None


MAX_VERSION_CHARS = 80
_VERSION_UNSAFE = re.compile(r"[^A-Za-z0-9._:@/+-]")


def clean_version(value: object) -> str | None:
    """A provider's model or version string, safe to store and show: only letters, digits and
    `._:@/+-` are kept, capped at `MAX_VERSION_CHARS`. Anything else (missing, not a string,
    nothing left after cleaning) is None."""
    if not isinstance(value, str):
        return None
    cleaned = _VERSION_UNSAFE.sub("", value)[:MAX_VERSION_CHARS]
    return cleaned or None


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
    max_wait: float = MAX_TOTAL_WAIT_S,
    deadline: float | None = None,
    clock: Callable[[], float] = time.monotonic,
    on_retry: Callable[[str], None] | None = None,
) -> T:
    """Call fn; retry rate limits, server errors and timeouts up to `attempts` more times.

    A 4xx other than 408 and 429 (`bad_request`, `auth`) is never retried. The wait is the
    server's Retry-After when it sends one (capped at `MAX_RETRY_AFTER_S`), otherwise exponential
    back-off plus up to one `base` of jitter. The last error is raised instead of sleeping when
    the sleep would take the call's total wait past `max_wait`, or end at or after `deadline`
    (on `clock`), so retries can't make a round outlast its deadline. `on_retry` gets the error
    class of each retry actually taken.
    """
    waited = 0.0
    for i in range(attempts + 1):
        try:
            return fn()
        except TransportError as e:
            if e.error_class not in RETRYABLE or i == attempts:
                raise
            if e.retry_after is not None:
                delay = min(max(e.retry_after, 0.0), MAX_RETRY_AFTER_S)
            else:
                delay = base * 2**i + random.random() * base  # noqa: S311
            if waited + delay > max_wait:
                raise
            if deadline is not None and clock() + delay >= deadline:
                raise
            if on_retry is not None:
                on_retry(e.error_class)
            sleep(delay)
            waited += delay
    raise AssertionError("unreachable")
