"""Model-version drift: notice when a provider changes the model behind a pinned ID (backlog 7).

Each match document stores the model or version strings its players' replies named
(`model_versions`). When a round finishes, its document gets the day's strings per player and
`model_drift`: each player whose strings differ from those of the latest earlier round that
recorded any for it. This only observes: no pinned ID, prompt or rating changes, and nothing goes
into telemetry (its schema is a protected path).
"""

from datetime import date as Date
from datetime import timedelta
from typing import Any

# How far back to look for a player's previous versions. A league lasts about 30 days, so this
# reaches past a missed day or a player's outage without reading every round.
LOOKBACK_DAYS = 14


def round_versions(match_docs: list[dict], player_ids: list[str]) -> dict[str, list[str]]:
    """Each player's distinct version strings across the day's stored matches, sorted."""
    seen: dict[str, set[str]] = {pid: set() for pid in player_ids}
    for doc in match_docs:
        for pid, versions in (doc.get("model_versions") or {}).items():
            if pid in seen and isinstance(versions, list):
                seen[pid].update(v for v in versions if isinstance(v, str) and v)
    return {pid: sorted(vs) for pid, vs in seen.items()}


def previous_versions(store: Any, date: str, lookback: int = LOOKBACK_DAYS) -> dict[str, dict]:
    """For each player, the versions of the latest round before `date` that recorded some for it,
    within `lookback` days: {player: {"date": d, "versions": [...]}}."""
    found: dict[str, dict] = {}
    day = Date.fromisoformat(date)
    for back in range(1, lookback + 1):
        d = (day - timedelta(days=back)).isoformat()
        recorded = (store.get_round(d) or {}).get("model_versions")
        if not isinstance(recorded, dict):
            continue
        for pid, versions in recorded.items():
            if pid not in found and isinstance(versions, list) and versions:
                found[pid] = {"date": d, "versions": sorted(versions)}
    return found


def detect_drift(previous: dict[str, dict], current: dict[str, list[str]]) -> list[dict]:
    """Players whose versions today differ from their previous ones. A player with no versions
    today (no successful call) or none before (the first recorded round) isn't drift."""
    drift = []
    for pid in sorted(current):
        now, before = current[pid], previous.get(pid)
        if now and before and now != before["versions"]:
            drift.append(
                {
                    "player": pid,
                    "before": before["versions"],
                    "before_date": before["date"],
                    "after": now,
                }
            )
    return drift
