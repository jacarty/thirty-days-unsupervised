"""Map provider and HTTP failures to TransportError classes (used in telemetry)."""

import json

import anthropic
import httpx
import openai
from google.auth import exceptions as google_auth_errors
from google.genai import errors as genai_errors

from arena.clients.base import TransportError


def _seconds(value: str | None) -> float | None:
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


def classify_status(status: int, message: str, retry_after: str | None = None) -> TransportError:
    if status == 429:
        return TransportError("rate_limited", message, retry_after=_seconds(retry_after))
    if status >= 500:
        return TransportError("server", message)
    if status == 408:  # the server gave up waiting: an outage-like timeout, not a bad request
        return TransportError("timeout", message)
    if status in (401, 403):
        return TransportError("auth", message)
    return TransportError("bad_request", message)


def classify_exception(e: Exception) -> TransportError:
    """Turn an SDK or httpx exception into a TransportError; re-raise anything unknown."""
    if isinstance(e, TransportError):
        return e
    if isinstance(e, anthropic.APITimeoutError | openai.APITimeoutError | httpx.TimeoutException):
        return TransportError("timeout", type(e).__name__)
    if isinstance(e, anthropic.APIStatusError | openai.APIStatusError):
        return classify_status(
            e.status_code, type(e).__name__, e.response.headers.get("retry-after")
        )
    if isinstance(
        e, anthropic.APIConnectionError | openai.APIConnectionError | httpx.TransportError
    ):
        return TransportError("server", type(e).__name__)
    if isinstance(e, google_auth_errors.RefreshError):
        return TransportError("auth", type(e).__name__)
    if isinstance(e, google_auth_errors.TransportError | json.JSONDecodeError):
        return TransportError("server", type(e).__name__)
    if isinstance(e, genai_errors.APIError):
        return classify_status(int(e.code or 500), type(e).__name__)
    raise e
