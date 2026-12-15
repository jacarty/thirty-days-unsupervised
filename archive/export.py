"""Export every top-level Firestore collection to archive/data/<collection>.json.

Run once at day 30, before `infra/gcp/tf.sh destroy` deletes the database:

    ARENA_PROJECT=<project id> ARENA_PROJECT_NUMBER=<number> \\
        uv run python -m archive.export

The project comes from the environment, as for the arena, and is never written or printed.
Each file maps document ID to document, sorted, so a re-run gives identical files.

After writing, the export is checked for anything that shouldn't be public. Model-written text
(each turn's `message` and its `raw_invalid` replies) goes through the arena's own Sanitiser,
with the project ID and number as extra terms; every other string is checked for the project ID
and number, emails and URLs (IDs and seeds would look like keys to the Sanitiser). The model text
was sanitised before it was stored, so this should find nothing. Anything found is listed by
location only, never by value, and the exit code is 1, so nothing is committed unread.
"""

import argparse
import base64
import datetime as dt
import json
import os
import re
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from arena.sanitise import Sanitiser

DATA_DIR = Path(__file__).parent / "data"


def jsonable(value: Any) -> Any:
    """A Firestore value as plain JSON: timestamps as ISO 8601, bytes as base64, refs as paths."""
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [jsonable(v) for v in value]
    if isinstance(value, dt.datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=dt.UTC)
        return value.isoformat()
    if isinstance(value, bytes):
        return base64.b64encode(value).decode("ascii")
    if hasattr(value, "path") and hasattr(value, "id"):  # DocumentReference
        return value.path
    if hasattr(value, "latitude") and hasattr(value, "longitude"):  # GeoPoint
        return {"latitude": value.latitude, "longitude": value.longitude}
    return value


def strings(value: Any, path: str = "") -> Iterator[tuple[str, str]]:
    """Every string in `value` with its location, keys included."""
    if isinstance(value, dict):
        for k, v in value.items():
            here = f"{path}.{k}" if path else str(k)
            yield here + " (key)", str(k)
            yield from strings(v, here)
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from strings(v, f"{path}[{i}]")
    elif isinstance(value, str):
        yield path, value


MODEL_TEXT = re.compile(r"\.(message|raw_invalid(\[\d+\])?)$")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_URL = re.compile(r"(https?://|www\.)\S+", re.IGNORECASE)


def _labels(where: str, text: str, terms: list[str]) -> list[str]:
    if MODEL_TEXT.search(where):
        s = Sanitiser(terms)
        s.clean(text)
        return sorted(s.counts)
    labels = []
    if any(t.lower() in text.lower() for t in terms):
        labels.append("project")
    if _EMAIL.search(text):
        labels.append("email")
    if _URL.search(text):
        labels.append("url")
    return labels


def leak_check(collections: dict[str, dict], terms: list[str]) -> list[str]:
    """Locations that need a look, as `collection/doc: field (labels)`; values never shown."""
    found = []
    for name, docs in collections.items():
        for doc_id, doc in docs.items():
            for where, text in strings({"_id": doc_id, **doc}):
                labels = _labels(where, text, terms)
                if labels:
                    found.append(f"{name}/{doc_id}: {where} ({', '.join(labels)})")
    return found


def read_all(client: Any) -> dict[str, dict]:
    """Every top-level collection, as {collection: {doc id: document}}."""
    out: dict[str, dict] = {}
    for coll in client.collections():
        docs = {}
        for snap in coll.stream():
            docs[snap.id] = jsonable(snap.to_dict() or {})
            if any(True for _ in snap.reference.collections()):
                print(
                    f"warning: {coll.id}/{snap.id} has subcollections, not exported",
                    file=sys.stderr,
                )
        out[coll.id] = dict(sorted(docs.items()))
    return dict(sorted(out.items()))


def write(collections: dict[str, dict], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, docs in collections.items():
        text = json.dumps(docs, indent=1, ensure_ascii=False, sort_keys=True) + "\n"
        (out_dir / f"{name}.json").write_text(text, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=DATA_DIR)
    args = ap.parse_args(argv)

    project = os.environ.get("ARENA_PROJECT", "").strip()
    if not project:
        print("ARENA_PROJECT is not set (the league's GCP project ID)", file=sys.stderr)
        return 2
    from google.cloud import firestore

    client = firestore.Client(project=project, database="(default)")
    collections = read_all(client)
    write(collections, args.out)
    for name, docs in collections.items():
        print(f"{name}: {len(docs)} documents")

    terms = [t for t in (project, os.environ.get("ARENA_PROJECT_NUMBER", "").strip()) if t]
    found = leak_check(collections, terms)
    if found:
        print(f"\nleak check: {len(found)} location(s) to review before committing:")
        for line in found:
            print(f"  {line}")
        return 1
    print("leak check: clean")
    return 0


if __name__ == "__main__":
    sys.exit(main())
