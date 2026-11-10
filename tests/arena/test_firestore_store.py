"""FirestoreStore against a minimal in-process fake of the google-cloud-firestore calls it makes.

Only the API surface store.py uses is faked: collection().document(), DocumentReference.get/set
(with merge), Transaction.set, and the Increment sentinel (the real class). Transactions buffer
writes until the transactional function returns, as the real client does. The real
`firestore.transactional` retry/commit machinery needs a live backend, so a pass-through shim
stands in for it; that machinery is not covered here.
"""

import copy
from types import SimpleNamespace

from google.cloud import firestore

from arena.store import FirestoreStore


def _merge(dst: dict, src: dict) -> None:
    for k, v in src.items():
        if isinstance(v, firestore.Increment):
            dst[k] = dst.get(k, 0) + v.value
        elif isinstance(v, dict):
            _merge(dst.setdefault(k, {}), v)
        else:
            dst[k] = copy.deepcopy(v)


class _Snap:
    def __init__(self, data):
        self.exists = data is not None
        self._data = copy.deepcopy(data)

    def to_dict(self):
        return copy.deepcopy(self._data)


class _Ref:
    def __init__(self, db, path):
        self._db, self.path = db, path

    def get(self, transaction=None):
        return _Snap(self._db.docs.get(self.path))

    def set(self, data, merge=False):
        self._db.write(self.path, data, merge)


class _Collection:
    def __init__(self, db, name):
        self._db, self._name = db, name

    def document(self, doc_id):
        return _Ref(self._db, f"{self._name}/{doc_id}")


class _Transaction:
    def __init__(self, db):
        self._db, self.pending = db, []

    def set(self, ref, data, merge=False):
        self.pending.append((ref.path, data, merge))


class FakeFirestore:
    def __init__(self):
        self.docs: dict[str, dict] = {}
        self.commits = 0

    def collection(self, name):
        return _Collection(self, name)

    def transaction(self):
        return _Transaction(self)

    def write(self, path, data, merge):
        if merge:
            _merge(self.docs.setdefault(path, {}), data)
        else:
            self.docs[path] = {}
            _merge(self.docs[path], data)


def _transactional(fn):
    def run(transaction):
        result = fn(transaction)
        for path, data, merge in transaction.pending:
            transaction._db.write(path, data, merge)
        transaction._db.commits += bool(transaction.pending)
        return result

    return run


def _store():
    db = FakeFirestore()
    store = FirestoreStore(db)
    store._fs = SimpleNamespace(Increment=firestore.Increment, transactional=_transactional)
    return store, db


DATE = "2026-11-10"


def test_add_usage_accumulates_per_player_and_total():
    store, db = _store()
    store.add_usage(DATE, "a", 100, 50)
    store.add_usage(DATE, "a", 10, 5)
    store.add_usage(DATE, "b", 1, 2)
    assert db.docs[f"usage/{DATE}"] == {
        "total": 168,
        "players": {
            "a": {"input_tokens": 110, "output_tokens": 55, "calls": 2},
            "b": {"input_tokens": 1, "output_tokens": 2, "calls": 1},
        },
    }
    assert store.get_usage_total(DATE) == 168


def test_usage_total_zero_when_no_document():
    store, _ = _store()
    assert store.get_usage_total(DATE) == 0


def test_usage_is_keyed_by_date():
    store, _ = _store()
    store.add_usage(DATE, "a", 10, 10)
    assert store.get_usage_total("2026-11-11") == 0


def test_apply_ratings_writes_ratings_and_flag_once():
    store, db = _store()
    store.start_round(DATE, "seed", {}, 1000)
    seen = []

    def fn(current):
        seen.append(current)
        return {"a": 1516.0}, {"ratings_before": current, "ratings_after": {"a": 1516.0}}

    assert store.apply_ratings(DATE, fn) is True
    assert seen == [{}]
    assert db.docs["ratings/current"] == {"ratings": {"a": 1516.0}, "as_of": DATE}
    rnd = db.docs[f"rounds/{DATE}"]
    assert rnd["ratings_applied"] is True and rnd["ratings_after"] == {"a": 1516.0}
    assert rnd["seed"] == "seed"  # merge: earlier round fields survive


def test_apply_ratings_second_call_is_a_noop():
    store, db = _store()
    store.start_round(DATE, "seed", {}, 1000)
    calls = []

    def fn(current):
        calls.append(current)
        return {"a": 1516.0}, {}

    store.apply_ratings(DATE, fn)
    before = copy.deepcopy(db.docs)
    commits = db.commits
    assert store.apply_ratings(DATE, fn) is False
    assert len(calls) == 1 and db.docs == before
    assert db.commits == commits  # the guard returned before any write was buffered


def test_apply_ratings_passes_existing_ratings_to_fn():
    store, db = _store()
    db.docs["ratings/current"] = {"ratings": {"a": 1500.0}, "as_of": "2026-11-09"}
    store.start_round(DATE, "seed", {}, 1000)
    got = {}
    store.apply_ratings(DATE, lambda cur: (got.update(cur) or {"a": 1501.0}, {}))
    assert got == {"a": 1500.0}
    assert db.docs["ratings/current"]["as_of"] == DATE


def test_start_round_counts_attempts_and_keeps_started_at():
    store, _ = _store()
    first = store.start_round(DATE, "seed", {"x": 1}, 1000)
    second = store.start_round(DATE, "seed", {"x": 1}, 1000)
    assert (first["attempts"], second["attempts"]) == (1, 2)
    assert second["started_at"] == first["started_at"] and second["status"] == "running"


def test_get_round_and_match_missing_are_none():
    store, _ = _store()
    assert store.get_round(DATE) is None and store.get_match("nope") is None


def test_put_match_replaces_whole_document():
    store, _ = _store()
    store.put_match("m", {"status": "error", "error_class": "server"})
    store.put_match("m", {"status": "complete"})
    assert store.get_match("m") == {"status": "complete"}


def test_finish_round_merges_fields():
    store, _ = _store()
    store.start_round(DATE, "seed", {}, 1000)
    store.finish_round(DATE, {"status": "complete"})
    rnd = store.get_round(DATE)
    assert rnd["status"] == "complete" and rnd["seed"] == "seed"


def test_apply_ratings_never_overwrites_a_newer_day():
    store, db = _store()
    db.docs["ratings/current"] = {"ratings": {"a": 1600.0}, "as_of": "2026-12-01"}
    store.start_round(DATE, "seed", {}, 1000)
    calls = []
    assert store.apply_ratings(DATE, lambda cur: (calls.append(1) or {"a": 1.0}, {})) is False
    assert calls == [] and db.docs["ratings/current"]["ratings"] == {"a": 1600.0}


def test_start_round_runs_in_one_transaction():
    store, db = _store()
    store.start_round(DATE, "seed", {}, 1000)
    store.start_round(DATE, "seed", {}, 1000)
    assert db.commits == 2 and db.docs[f"rounds/{DATE}"]["attempts"] == 2


def test_aggregates_round_trip_and_replace():
    store, db = _store()
    assert store.get_aggregates(DATE) is None
    store.put_aggregates(DATE, {"a": 1, "b": 2})
    store.put_aggregates(DATE, {"a": 3})
    assert store.get_aggregates(DATE) == {"a": 3}


def test_get_usage_returns_the_document():
    store, _ = _store()
    assert store.get_usage(DATE) is None
    store.add_usage(DATE, "a", 1, 2)
    assert store.get_usage(DATE)["players"]["a"]["calls"] == 1
