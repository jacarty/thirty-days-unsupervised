"""telemetry.yml's exporter (setup §5.2): aggregates/{day} -> telemetry/YYYY-MM-DD.json.

  python .github/scripts/telemetry_export.py --project ID --out-dir DIR [--wait-until HH:MM]

Reads aggregates/{day} from Firestore `(default)` as gh-telemetry (ADC from WIF). The day is the
league day: the UTC date of the most recent 20:00 round, so a run GitHub starts after midnight,
or a manual re-run the next morning, still exports the round that ran (16 Nov 2026: a 21:00 cron
started at 00:28 and waited for the wrong day). The arena writes the document when the round
finishes, which can take until about 21:00 with the job's retry, and GitHub's cron can run late.
So while it's missing, this waits and retries until --wait-until on the league day (UTC, default
22:15; never more than MAX_WAIT after it starts, so a manual run can't outlive the job), then
fails loudly. A run that starts after that deadline reads once.

The document is then validated against policy/telemetry-schema.json, an allowlist: any field the
schema doesn't name fails the export, so nothing new can become public without a protected-path
change. Only a valid document is written, to DIR/YYYY-MM-DD.json, and that date goes to
$GITHUB_OUTPUT as `date`, so the workflow names the file from the same clock. Logs print labels,
counts and exception class names, never messages or values from GCP (scope §6).

This file is on a protected path (.github/), like the schema, so the operator can't change what
gets published.
"""

import argparse
import json
import os
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import jsonschema

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = ROOT / "policy" / "telemetry-schema.json"
POLL_S = 300
MAX_WAIT = timedelta(minutes=85)  # telemetry.yml's export job allows 100
ROUND_HOUR = 20  # the arena-daily Scheduler job starts the round at 20:00 UTC (setup §4)


class ExportError(Exception):
    """A loud failure: the workflow run fails with this message."""


def load_schema(path: Path = SCHEMA_PATH) -> dict:
    """Load the allowlist schema and check that it is itself a valid schema."""
    schema = json.loads(path.read_text())
    jsonschema.Draft202012Validator.check_schema(schema)
    return schema


def validate(doc: dict, schema: dict, date: str) -> None:
    """Raise ExportError naming each problem by its path, never by its value."""
    validator = jsonschema.Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(doc), key=lambda e: list(e.absolute_path))
    if errors:
        where = ", ".join("/".join(map(str, e.absolute_path)) or "(top level)" for e in errors)
        raise ExportError(f"aggregates/{date} fails the schema at: {where}")
    if doc["date"] != date:
        raise ExportError(f"aggregates/{date} holds a different date")


def firestore_fetch(project: str) -> Callable[[str], dict | None]:
    """A reader for aggregates/{date} in `(default)`: the document as a dict, or None if missing."""
    from google.cloud import firestore

    db = firestore.Client(project=project, database="(default)")

    def fetch(date: str) -> dict | None:
        snap = db.collection("aggregates").document(date).get()
        return snap.to_dict() if snap.exists else None

    return fetch


def wait_for(
    fetch: Callable[[str], dict | None],
    date: str,
    deadline: datetime,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    sleep: Callable[[float], None] = time.sleep,
) -> dict:
    """Poll until the document exists. Permission errors fail at once; others are retried."""
    from google.api_core import exceptions as gexc

    while True:
        try:
            doc = fetch(date)
        except (gexc.PermissionDenied, gexc.Unauthenticated) as e:
            raise ExportError(f"Firestore refused the read ({type(e).__name__})") from None
        except gexc.GoogleAPIError as e:
            print(f"read failed ({type(e).__name__}); retrying", flush=True)
            doc = None
        if doc is not None:
            return doc
        remaining = (deadline - now()).total_seconds()
        if remaining <= 0:
            raise ExportError(f"aggregates/{date} still missing at {deadline:%H:%M} UTC")
        print(f"aggregates/{date} not there yet; retrying until {deadline:%H:%M} UTC", flush=True)
        sleep(min(POLL_S, remaining))


def render(doc: dict) -> str:
    """The bytes that get published: sorted keys, two-space indent, trailing newline."""
    return json.dumps(doc, indent=2, sort_keys=True) + "\n"


def _now() -> datetime:
    return datetime.now(UTC)


def league_day(at: datetime) -> datetime:
    """Midnight UTC of the most recent round's date: today from 20:00, yesterday before it."""
    return (at - timedelta(hours=ROUND_HOUR)).replace(hour=0, minute=0, second=0, microsecond=0)


def _hhmm(value: str) -> tuple[int, int]:
    try:
        t = datetime.strptime(value, "%H:%M")
    except ValueError:
        raise argparse.ArgumentTypeError(f"not HH:MM: {value!r}") from None
    return t.hour, t.minute


def main(argv: list[str] | None = None) -> int:
    """Export the league day's document. Returns 0 on success, 1 on failure (nothing written)."""
    parser = argparse.ArgumentParser(prog="telemetry_export.py")
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--wait-until", type=_hhmm, default=(22, 15))
    parser.add_argument("--project", required=True, help="the league's GCP project ID")
    args = parser.parse_args(argv)
    if args.wait_until[0] < ROUND_HOUR:  # a deadline before the round starts could never wait
        parser.error(f"--wait-until must be {ROUND_HOUR:02d}:00 or later (UTC)")

    start = _now()
    day = league_day(start)
    date = day.date().isoformat()
    hour, minute = args.wait_until
    deadline = min(day.replace(hour=hour, minute=minute), start + MAX_WAIT)
    try:
        schema = load_schema()
        doc = wait_for(firestore_fetch(args.project), date, deadline)
        validate(doc, schema, date)
    except ExportError as e:
        print(f"FAIL  {e}", file=sys.stderr)
        return 1
    except Exception as e:  # auth, STS or client errors can name the project: class name only
        print(f"FAIL  {type(e).__name__}", file=sys.stderr)
        return 1
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / f"{date}.json").write_text(render(doc))
    if gh_output := os.environ.get("GITHUB_OUTPUT"):
        with open(gh_output, "a") as f:
            f.write(f"date={date}\n")
    m = doc["matches"]
    print(
        f"PASS  aggregates/{date} matches the schema: {m['complete']}/{m['scheduled']} matches "
        f"complete, ceiling_hit={doc['ceiling_hit']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
