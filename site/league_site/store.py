"""Read-only access to the league's Firestore data (setup §3.4, ADR 0001 "Firestore data").

league-site runs as `site-runtime`, which has `roles/datastore.viewer` on `(default)` only, so
it can't write even if this code tried. MemorySiteStore stands in for Firestore in tests.
"""

from typing import Any, Protocol


class SiteStore(Protocol):
    """What the site reads. `recent_rounds` is newest first, as (date, document) pairs."""

    def ratings(self) -> dict | None: ...
    def recent_rounds(self, limit: int) -> list[tuple[str, dict]]: ...
    def round(self, date: str) -> dict | None: ...
    def matches(self, date: str) -> list[dict]: ...
    def match(self, match_id: str) -> dict | None: ...


class MemorySiteStore:
    """In-memory stand-in: `rounds` by date, `matches` by ID (each with a `date`), and `ratings`."""

    def __init__(
        self,
        rounds: dict[str, dict] | None = None,
        matches: dict[str, dict] | None = None,
        ratings: dict | None = None,
    ) -> None:
        self._rounds = rounds or {}
        self._matches = matches or {}
        self._ratings = ratings

    def ratings(self):
        return self._ratings

    def recent_rounds(self, limit):
        return sorted(self._rounds.items(), reverse=True)[:limit]

    def round(self, date):
        return self._rounds.get(date)

    def matches(self, date):
        return [{"id": k, **m} for k, m in sorted(self._matches.items()) if m.get("date") == date]

    def match(self, match_id):
        m = self._matches.get(match_id)
        return None if m is None else {"id": match_id, **m}


class FirestoreSiteStore:
    """rounds/{date}, matches/{id} (one, or filtered by their `date` field) and ratings/current."""

    def __init__(self, client: Any) -> None:
        self._db = client

    def ratings(self):
        snap = self._db.collection("ratings").document("current").get()
        return snap.to_dict() if snap.exists else None

    def recent_rounds(self, limit):
        # Ascending, newest picked here: a descending document-ID query needs an index that
        # `(default)` doesn't have (FailedPrecondition). A league has about 30 rounds, so this
        # reads at most a few dozen small documents.
        from google.cloud.firestore_v1.field_path import FieldPath  # not re-exported

        query = self._db.collection("rounds").order_by(FieldPath.document_id())
        rounds = [(snap.id, snap.to_dict()) for snap in query.stream()]
        return rounds[::-1][:limit]

    def round(self, date):
        snap = self._db.collection("rounds").document(date).get()
        return snap.to_dict() if snap.exists else None

    def matches(self, date):
        from google.cloud.firestore import FieldFilter

        query = self._db.collection("matches").where(filter=FieldFilter("date", "==", date))
        return sorted(({"id": s.id, **s.to_dict()} for s in query.stream()), key=_match_order)

    def match(self, match_id):
        snap = self._db.collection("matches").document(match_id).get()
        return {"id": snap.id, **snap.to_dict()} if snap.exists else None


def _match_order(m: dict) -> tuple:
    return (m.get("scenario_id") or "", m.get("seller") or "", m.get("buyer") or "", m["id"])
