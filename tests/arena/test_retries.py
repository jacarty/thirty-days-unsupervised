"""Retry and back-off hardening (backlog item 6): the real clients' retries under failure, with a
fake transport, and the round's retry counts."""

from datetime import UTC, datetime

import httpx
import pytest
from google.genai import errors as genai_errors

import arena.__main__ as cli
from arena.clients import base
from arena.clients._common import VertexClient
from arena.clients.base import TransportError, TurnResult
from arena.clients.errors import _seconds, classify_exception, classify_status
from arena.clients.fake import FakeModelClient
from arena.config import load_config
from arena.protocol import Message
from arena.round import run_round
from arena.sanitise import Sanitiser
from arena.store import MemoryStore
from tests.arena.helpers import accept, offer, scenario
from tests.arena.test_round import DATE, IDS, _cfg, _deal_client

CFG = load_config()
OK = {"text": "ok"}


class _Transport(VertexClient):
    """A real client's retry path with a scripted transport: each send() pops the next item,
    raising it if it's an exception. Sleeps are recorded, and the clock is fixed."""

    def __init__(self, script, now=0.0):
        super().__init__(CFG.players[0], CFG.limits, project="demo-project", credentials=None)
        self.script = list(script)
        self.sends = 0
        self.sleeps: list[float] = []
        self.sleep = self.sleeps.append
        self.clock = lambda: now

    def build_request(self, system, messages):
        return {}

    def send(self, request):
        self.sends += 1
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    @staticmethod
    def parse_response(raw):
        return TurnResult(raw["text"], 10, 5, 0, 0, "stop")


def _turn(client):
    return client.turn("SYSTEM", [Message("user", "OPEN")])


def _no_jitter(monkeypatch):
    monkeypatch.setattr("arena.clients.base.random.random", lambda: 0.0)


def test_429_honours_retry_after_and_is_counted():
    c = _Transport([classify_status(429, "HTTP 429", "5"), OK])
    assert _turn(c).text == "ok"
    assert c.sends == 2 and c.sleeps == [5.0]
    assert c.retries == {"rate_limited": 1}


def test_429_without_retry_after_backs_off_with_jitter(monkeypatch):
    monkeypatch.setattr("arena.clients.base.random.random", lambda: 0.5)
    c = _Transport([classify_status(429, "HTTP 429"), classify_status(429, "HTTP 429"), OK])
    assert _turn(c).text == "ok"
    assert c.sleeps == [1.5, 2.5]  # 1 s and 2 s of back-off, each plus half a second of jitter


@pytest.mark.parametrize("status", [500, 502, 503, 504])
def test_5xx_retried_with_exponential_back_off(monkeypatch, status):
    _no_jitter(monkeypatch)
    c = _Transport([classify_status(status, "x")] * 3 + [OK])
    assert _turn(c).text == "ok"
    assert c.sends == 4 and c.sleeps == [1.0, 2.0, 4.0]
    assert c.retries == {"server": 3}


def test_5xx_gives_up_after_the_last_retry(monkeypatch):
    _no_jitter(monkeypatch)
    c = _Transport([classify_status(503, "x")] * 4)
    with pytest.raises(TransportError) as e:
        _turn(c)
    assert e.value.error_class == "server"
    assert c.sends == 4 and len(c.sleeps) == 3 and c.retries == {"server": 3}


def test_transport_timeout_and_408_are_retried_as_timeouts(monkeypatch):
    _no_jitter(monkeypatch)
    c = _Transport([httpx.ReadTimeout("slow"), classify_status(408, "x"), OK])
    assert _turn(c).text == "ok"
    assert c.sends == 3 and c.retries == {"timeout": 2}


@pytest.mark.parametrize("status", [400, 401, 403, 404, 409, 422])
def test_other_4xx_never_retried(status):
    c = _Transport([classify_status(status, "x", "1"), OK])
    with pytest.raises(TransportError):
        _turn(c)
    assert c.sends == 1 and c.sleeps == [] and not c.retries


def test_total_wait_is_capped():
    # Three 60 s Retry-Afters would sleep 180 s; the cap stops after 120 s and raises the error.
    c = _Transport([classify_status(429, "x", "60")] * 4)
    with pytest.raises(TransportError) as e:
        _turn(c)
    assert e.value.error_class == "rate_limited"
    assert c.sleeps == [60.0, 60.0] and sum(c.sleeps) <= base.MAX_TOTAL_WAIT_S
    assert c.sends == 3 and c.retries == {"rate_limited": 2}


def test_huge_retry_after_is_capped_per_sleep():
    c = _Transport([classify_status(429, "x", "86400"), OK])
    assert _turn(c).text == "ok"
    assert c.sleeps == [base.MAX_RETRY_AFTER_S]


def test_no_sleep_past_the_deadline():
    c = _Transport([classify_status(429, "x", "5"), OK], now=100.0)
    c.deadline = 104.0
    with pytest.raises(TransportError):
        _turn(c)
    assert c.sends == 1 and c.sleeps == [] and not c.retries


def test_sleep_ending_exactly_at_the_deadline_is_not_taken():
    c = _Transport([classify_status(429, "x", "5"), OK], now=100.0)
    c.deadline = 105.0
    with pytest.raises(TransportError):
        _turn(c)
    assert c.sleeps == []


def test_sleep_ending_before_the_deadline_is_taken():
    c = _Transport([classify_status(429, "x", "5"), OK], now=100.0)
    c.deadline = 105.5
    assert _turn(c).text == "ok" and c.sleeps == [5.0]


def test_with_retries_reports_each_retry_class():
    seen = []
    seq = iter([TransportError("server", "x"), TransportError("timeout", "x")])

    def fn():
        err = next(seq, None)
        if err:
            raise err
        return "done"

    assert base.with_retries(fn, sleep=lambda s: None, on_retry=seen.append) == "done"
    assert seen == ["server", "timeout"]


@pytest.mark.parametrize(
    "value,expected",
    [
        ("7", 7.0),
        ("0", 0.0),
        ("-3", 0.0),
        ("nan", None),
        ("inf", None),
        ("soon", None),
        ("", None),
        ("Sat, 21 Nov 2026 12:00:30 GMT", 30.0),
        ("Sat, 21 Nov 2026 11:59:00 GMT", 0.0),  # already past
    ],
)
def test_retry_after_seconds_and_http_dates(value, expected):
    now = datetime(2026, 11, 21, 12, 0, 0, tzinfo=UTC)
    assert _seconds(value, now=now) == expected


def test_gemini_error_carries_retry_after():
    e = genai_errors.APIError(
        429,
        {"error": {"message": "quota", "status": "RESOURCE_EXHAUSTED"}},
        response=httpx.Response(429, headers={"Retry-After": "4"}),
    )
    err = classify_exception(e)
    assert err.error_class == "rate_limited" and err.retry_after == 4.0


def test_gemini_error_without_response_still_classified():
    e = genai_errors.APIError(503, {"error": {"message": "down", "status": "UNAVAILABLE"}})
    err = classify_exception(e)
    assert err.error_class == "server" and err.retry_after is None


def test_total_wait_cap_fits_inside_the_deadline_margin():
    # The CLI's margin assumes every retry sleeps the largest Retry-After; the cap is below that.
    assert base.MAX_TOTAL_WAIT_S <= base.DEFAULT_RETRIES * base.MAX_RETRY_AFTER_S
    worst = (base.DEFAULT_RETRIES + 1) * 60.0 + base.MAX_TOTAL_WAIT_S
    assert cli.DEADLINE_MARGIN_S >= worst + cli.FINISH_RESERVE_S


def test_bind_deadline_sets_real_clients_only():
    real = _Transport([])
    fake = FakeModelClient("f", [])
    cli.bind_deadline({"r": real, "f": fake}, 123.0)
    assert real.deadline == 123.0 and not hasattr(fake, "deadline")


class _Retrying(FakeModelClient):
    """A fake player whose retry counter goes up on the given call numbers, as a real client's
    would; its call number `fail_at` (if any) raises a server error after those retries."""

    def __init__(self, player_id, script, retry_at, fail_at=None):
        super().__init__(player_id, script)
        self.retries: dict[str, int] = {}
        self._retry_at, self._fail_at = retry_at, fail_at

    def turn(self, system, messages):
        n = len(self.calls) + 1
        for cls in self._retry_at.get(n, []):
            self.retries[cls] = self.retries.get(cls, 0) + 1
        if n == self._fail_at:
            self.calls.append((system, list(messages)))
            raise TransportError("server", "scripted")
        return super().turn(system, messages)


def _script(system, messages):
    return offer(400) if "You are the seller" in system else accept()


def _round(store, clients, final_attempt=False):
    return run_round(
        DATE, _cfg(), [scenario()], clients, store, Sanitiser(), final_attempt=final_attempt
    )


def test_round_records_retry_classes():
    clients = {pid: _deal_client(pid) for pid in IDS}
    clients["p1"] = _Retrying("p1", _script, {1: ["rate_limited"], 2: ["server", "server"]})
    clients["p2"] = _Retrying("p2", _script, {3: ["timeout"]})
    store = MemoryStore()
    assert _round(store, clients).status == "complete"
    rnd = store.get_round(DATE)
    assert rnd["counts"]["retries"] == {"rate_limited": 1, "server": 2, "timeout": 1}
    per_match = [m["retries"] for m in store.matches.values()]
    assert sum(sum(r.values()) for r in per_match) == 4
    assert {} in per_match  # matches with no retries record an empty count


def test_round_without_retries_records_none():
    store = MemoryStore()
    _round(store, {pid: _deal_client(pid) for pid in IDS})
    assert store.get_round(DATE)["counts"]["retries"] == {}


def test_retries_of_a_failed_attempt_are_kept_when_its_match_is_replayed():
    store = MemoryStore()
    clients = {pid: _deal_client(pid) for pid in IDS}
    # p1's first call retries twice, then fails: an outage, so its other matches are skipped.
    clients["p1"] = _Retrying("p1", _script, {1: ["server", "server"]}, fail_at=1)
    first = _round(store, clients)
    assert first.status == "incomplete"
    failed = [m for m in store.matches.values() if m.get("error_class") == "server"]
    assert len(failed) == 1 and failed[0]["retries"] == {"server": 2}

    clients["p1"] = _Retrying("p1", _script, {1: ["timeout"]})
    second = _round(store, clients, final_attempt=True)
    assert second.status == "complete"
    assert store.get_round(DATE)["counts"]["retries"] == {"server": 2, "timeout": 1}
