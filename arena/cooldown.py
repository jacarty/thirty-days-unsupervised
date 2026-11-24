"""The dependency cool-down check (backlog item 9, AGENTS.md step 8), as one command:

  uv run python -m arena cooldown --base <ref> --head <ref>

It reads both refs' `uv.lock` with tomllib and, for every package that's new on the head or
whose version, source or files changed, prints its name, version and newest `upload-time`
across its sdist and wheels. It fails when any of them is under 14 days old, has no
`upload-time` or isn't from PyPI: the same rule as the watchdog's, before the merge instead of
after it. It prints names, versions and dates only, never URLs or hashes. The age comes from the
lock's own `upload-time`, which a hand-edited lock could forge.
"""

import json
import shutil
import subprocess
import tomllib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

COOLDOWN = timedelta(days=14)  # pyproject.toml's exclude-newer; the watchdog's COOLDOWN
REGISTRY = "https://pypi.org/simple"
PROJECT = "tdu-arena"  # pyproject.toml's [project] name: the repo's own package is exempt
PROJECT_SOURCES = ({"editable": "."}, {"virtual": "."})
LOCK = "uv.lock"

OK = "ok"
TOO_NEW = "too new"
NO_TIME = "no upload-time"
BAD_TIME = "unreadable upload-time"
NOT_PYPI = "not from PyPI"


class LockError(Exception):
    """A ref's uv.lock couldn't be read or parsed."""


@dataclass(frozen=True)
class Row:
    name: str
    version: str
    uploaded: datetime | None
    status: str

    @property
    def ok(self) -> bool:
        return self.status == OK


def _clean(value) -> str:
    """Lock text is PR-controlled: keep printable characters only, so it can't drive the
    terminal, and cap it."""
    text = "" if value is None else str(value)
    return "".join(c for c in text if c.isprintable())[:100] or "?"


def _time(value) -> datetime:
    when = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    if when.tzinfo is None:
        raise ValueError("naive time")
    return when


def newest_upload(pkg: dict) -> datetime | None:
    """The newest upload-time across a package's sdist and wheels; None if it has none.
    Raises ValueError for a value that isn't a timezone-aware time."""
    wheels = pkg.get("wheels") or []
    if not isinstance(wheels, list):
        raise ValueError("wheels isn't a list")
    times = []
    for f in [pkg.get("sdist") or {}, *wheels]:
        value = f.get("upload-time") if isinstance(f, dict) else None
        if value is None:
            continue
        try:
            times.append(_time(value))
        except TypeError, ValueError, AttributeError:
            raise ValueError("unreadable upload-time") from None
    return max(times, default=None)


def _key(pkg: dict) -> str:
    """A package's identity for "unchanged": name, version, source and files, so a changed
    source or a new wheel under the same version is checked again (as the watchdog does)."""
    keep = {k: pkg.get(k) for k in ("name", "version", "source", "sdist", "wheels")}
    return json.dumps(keep, sort_keys=True, default=str)


def _packages(text: str | None, ref: str) -> list:
    if not text:
        return []  # no lock on that ref: everything on the other side is new
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError, RecursionError:
        raise LockError(f"{ref}'s uv.lock didn't parse") from None
    pkgs = data.get("package", [])
    if not isinstance(pkgs, list):
        raise LockError(f"{ref}'s uv.lock has no package list")
    return [p for p in pkgs if isinstance(p, dict)]


def check(base: str | None, head: str | None, now: datetime) -> list[Row]:
    """One row per package new or changed on `head` against `base`, sorted by name."""
    seen = {_key(p) for p in _packages(base, "base")}
    rows = []
    for pkg in _packages(head, "head"):
        if _key(pkg) in seen:
            continue
        source = pkg.get("source") or {}
        if pkg.get("name") == PROJECT and source in PROJECT_SOURCES:
            continue
        name, version = _clean(pkg.get("name")), _clean(pkg.get("version"))
        try:
            uploaded = newest_upload(pkg)
        except ValueError:
            rows.append(Row(name, version, None, BAD_TIME))
            continue
        if not isinstance(source, dict) or source.get("registry") != REGISTRY:
            status = NOT_PYPI
        elif uploaded is None:
            status = NO_TIME
        elif now - uploaded < COOLDOWN:
            status = TOO_NEW
        else:
            status = OK
        rows.append(Row(name, version, uploaded, status))
    return sorted(rows, key=lambda r: (r.name, r.version))


def read_lock(ref: str) -> str | None:
    """`uv.lock` at a git ref; None if the ref has none. The ref is one argv item, never shell
    text, and a ref that looks like an option is refused."""
    if not ref or ref.startswith("-"):
        raise LockError(f"not a git ref: {_clean(ref)!r}")
    git = shutil.which("git")
    if git is None:
        raise LockError("git isn't on PATH")
    # An argv list with no shell; the ref can't be an option (checked above).
    found = subprocess.run(  # noqa: S603
        [git, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"],
        capture_output=True,
        text=True,
    )
    if found.returncode != 0:
        raise LockError(f"not a git ref: {_clean(ref)!r}")
    sha = found.stdout.strip()
    shown = subprocess.run([git, "show", f"{sha}:{LOCK}"], capture_output=True, text=True)  # noqa: S603
    return shown.stdout if shown.returncode == 0 else None


def render(rows: list[Row], now: datetime) -> list[str]:
    if not rows:
        return ["no new or changed packages in uv.lock"]
    lines = []
    for r in rows:
        when = r.uploaded.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC") if r.uploaded else "-"
        age = f"{(now - r.uploaded).days}d" if r.uploaded else "-"
        lines.append(
            f"{'PASS' if r.ok else 'FAIL'}  {r.name} {r.version}  {when}  {age}  {r.status}"
        )
    bad = sum(not r.ok for r in rows)
    lines.append(
        f"{bad} of {len(rows)} packages fail the 14-day cool-down"
        if bad
        else f"all {len(rows)} packages pass the 14-day cool-down"
    )
    return lines


def main(base: str, head: str, now: datetime | None = None) -> int:
    """0 when every new or changed package passes; 1 when any fails; 2 when a lock can't be
    read."""
    now = now or datetime.now(UTC)
    try:
        rows = check(read_lock(base), read_lock(head), now)
    except LockError as e:
        print(f"cooldown: {e}")
        return 2
    for line in render(rows, now):
        print(line)
    return 0 if all(r.ok for r in rows) else 1
