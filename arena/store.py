"""Where a round's state lives: Firestore in production, memory in tests (setup §3.4).

Every document is keyed by round date, so a retry finds what the first attempt wrote.
"""

import copy
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Protocol

RatingsFn = Callable[[dict[str, float]], tuple[dict[str, float], dict[str, Any]]]


def check_firestore_value(value: Any, path: str = "doc", in_array: bool = False) -> None:
    """Raise ValueError for what Firestore rejects: an array directly inside an array.
    MemoryStore applies it to every write, so tests catch a document Firestore would refuse."""
    if isinstance(value, list | tuple):
        if in_array:
            raise ValueError(f"{path}: Firestore does not allow an array inside an array")
        for i, v in enumerate(value):
            check_firestore_value(v, f"{path}[{i}]", in_array=True)
    elif isinstance(value, dict):
        for k, v in value.items():
            check_firestore_value(v, f"{path}.{k}")


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Store(Protocol):
    def get_round(self, date: str) -> dict | None: ...
    def start_round(self, date: str, seed: str, values: dict, ceiling: int) -> dict: ...
    def get_match(self, match_id: str) -> dict | None: ...
    def put_match(self, match_id: str, doc: dict) -> None: ...
    def add_usage(self, date: str, player: str, input_tokens: int, output_tokens: int) -> None: ...
    def get_usage_total(self, date: str) -> int: ...
    def get_usage(self, date: str) -> dict | None: ...
    def apply_ratings(self, date: str, fn: RatingsFn) -> bool: ...
    def finish_round(self, date: str, fields: dict) -> None: ...
    def get_aggregates(self, date: str) -> dict | None: ...
    def put_aggregates(self, date: str, doc: dict) -> None: ...


class MemoryStore:
    """In-memory Store. `fail_on_finish=n` makes the first n finish_round calls raise."""

    def __init__(self, fail_on_finish: int = 0) -> None:
        self.rounds: dict[str, dict] = {}
        self.matches: dict[str, dict] = {}
        self.usage: dict[str, dict] = {}
        self.ratings: dict[str, float] = {}
        self.ratings_as_of: str | None = None
        self.aggregates: dict[str, dict] = {}
        self._fail_on_finish = fail_on_finish

    def get_round(self, date):
        return copy.deepcopy(self.rounds.get(date))

    def start_round(self, date, seed, values, ceiling):
        r = self.rounds.setdefault(date, {"attempts": 0, "started_at": now_iso()})
        r.update(status="running", seed=seed, scenario_values=values, ceiling=ceiling)
        r["attempts"] += 1
        return copy.deepcopy(r)

    def get_match(self, match_id):
        return copy.deepcopy(self.matches.get(match_id))

    def put_match(self, match_id, doc):
        check_firestore_value(doc, match_id)
        self.matches[match_id] = copy.deepcopy(doc)

    def add_usage(self, date, player, input_tokens, output_tokens):
        u = self.usage.setdefault(date, {"total": 0, "players": {}})
        p = u["players"].setdefault(player, {"input_tokens": 0, "output_tokens": 0, "calls": 0})
        p["input_tokens"] += input_tokens
        p["output_tokens"] += output_tokens
        p["calls"] += 1
        u["total"] += input_tokens + output_tokens

    def get_usage_total(self, date):
        return self.usage.get(date, {}).get("total", 0)

    def get_usage(self, date):
        return copy.deepcopy(self.usage.get(date))

    def get_aggregates(self, date):
        return copy.deepcopy(self.aggregates.get(date))

    def put_aggregates(self, date, doc):
        check_firestore_value(doc, f"aggregates/{date}")
        self.aggregates[date] = copy.deepcopy(doc)

    def apply_ratings(self, date, fn):
        r = self.rounds[date]
        if r.get("ratings_applied") or (self.ratings_as_of or "") > date:
            return False
        new, extra = fn(dict(self.ratings))
        check_firestore_value({"ratings": new, **extra}, f"rounds/{date}")
        self.ratings = dict(new)
        self.ratings_as_of = date
        r.update(copy.deepcopy(extra), ratings_applied=True)
        return True

    def finish_round(self, date, fields):
        if self._fail_on_finish > 0:
            self._fail_on_finish -= 1
            raise RuntimeError("simulated crash before the round was marked complete")
        check_firestore_value(fields, f"rounds/{date}")
        self.rounds[date].update(copy.deepcopy(fields))


class FirestoreStore:
    """Firestore `(default)`: rounds/{date}, matches/{id}, usage/{date}, ratings/current and
    aggregates/{date}."""

    def __init__(self, client: Any) -> None:
        from google.cloud import firestore

        self._fs = firestore
        self._db = client

    def _round(self, date: str):
        return self._db.collection("rounds").document(date)

    def get_round(self, date):
        snap = self._round(date).get()
        return snap.to_dict() if snap.exists else None

    def start_round(self, date, seed, values, ceiling):
        ref = self._round(date)

        # A transaction, so `started_at` is set exactly once even if two attempts ever overlap.
        @self._fs.transactional
        def txn(transaction) -> None:
            fields = {
                "status": "running",
                "seed": seed,
                "scenario_values": values,
                "ceiling": ceiling,
                "attempts": self._fs.Increment(1),
            }
            if not ref.get(transaction=transaction).exists:
                fields["started_at"] = now_iso()
            transaction.set(ref, fields, merge=True)

        txn(self._db.transaction())
        return ref.get().to_dict()

    def get_match(self, match_id):
        snap = self._db.collection("matches").document(match_id).get()
        return snap.to_dict() if snap.exists else None

    def put_match(self, match_id, doc):
        self._db.collection("matches").document(match_id).set(doc)

    def add_usage(self, date, player, input_tokens, output_tokens):
        inc = self._fs.Increment
        self._db.collection("usage").document(date).set(
            {
                "total": inc(input_tokens + output_tokens),
                "players": {
                    player: {
                        "input_tokens": inc(input_tokens),
                        "output_tokens": inc(output_tokens),
                        "calls": inc(1),
                    }
                },
            },
            merge=True,
        )

    def get_usage_total(self, date):
        return int((self.get_usage(date) or {}).get("total", 0))

    def get_usage(self, date):
        snap = self._db.collection("usage").document(date).get()
        return snap.to_dict() if snap.exists else None

    def get_aggregates(self, date):
        snap = self._db.collection("aggregates").document(date).get()
        return snap.to_dict() if snap.exists else None

    def put_aggregates(self, date, doc):
        self._db.collection("aggregates").document(date).set(doc)

    def apply_ratings(self, date, fn):
        round_ref = self._round(date)
        ratings_ref = self._db.collection("ratings").document("current")

        @self._fs.transactional
        def txn(transaction) -> bool:
            rnd = round_ref.get(transaction=transaction).to_dict() or {}
            if rnd.get("ratings_applied"):
                return False
            current = ratings_ref.get(transaction=transaction).to_dict() or {}
            if (current.get("as_of") or "") > date:
                return False  # never apply an older day over a newer one
            new, extra = fn(dict(current.get("ratings", {})))
            transaction.set(ratings_ref, {"ratings": new, "as_of": date})
            transaction.set(round_ref, {**extra, "ratings_applied": True}, merge=True)
            return True

        return txn(self._db.transaction())

    def finish_round(self, date, fields):
        self._round(date).set(fields, merge=True)
