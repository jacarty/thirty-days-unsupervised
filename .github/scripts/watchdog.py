"""watchdog.yml's daily check (setup §7.6): did the operator keep to the rules it could break?

  python3 .github/scripts/watchdog.py --state-out DIR

While the repo is private on GitHub Free, no ruleset stops a direct push to main, a rewrite of
`claude/log` or `telemetry`, or a merge with a failing check (scope v0.8); once it's public the
rulesets do, and this still checks (scope v0.9). This finds them the
same night instead, from evidence that survives: the merged history, PR comments, statuses,
check runs and workflow runs. It fails the workflow (which emails James) if any check finds
something.

Checks, for everything since the previous run:
  1. log      `claude/log` has a commit in the last 48 hours.
  2. merges   every PR merged into main, judged on the evidence as it stood **at the merge**:
              `ci` (from a real run of ci.yml), `path-policy`, `claude-review` and all six Wiz
              checks had passed, and `claude-review`'s rule held on the comments of that time.
              Otherwise `INTERVENTIONS.md` as it was before the merge must name the PR in its
              PR column. A merge that touches `INTERVENTIONS.md` is always reported, so every
              ledger change is seen. Its content, too (on the merge commit's parent vs the
              merge commit): every package new or changed in `uv.lock` (its version, source or
              files) comes from PyPI and was uploaded at least 14 days before the merge, by
              the lock's own `upload-time`, which a hand-edited lock could forge (the repo's
              own package is exempt); `pyproject.toml`'s [tool] tables (exclude-newer, ruff,
              pytest) are unchanged; `BACKLOG.md` changed by at most one tick, or by one new
              unticked item inserted after the last ticked one. A ledger row covers these
              like any other finding. Crafted or oversized content (a malformed lock value,
              a file over 1 MB, a path that isn't a plain file) is reported, never raised:
              a crash saves no state, so it would block every later run.
  3. main     every new commit on main came from a PR merged into main, and the previous head is
              still in main's history (no force push).
  4. branches `claude/log` and `telemetry` still exist and still contain their previous heads,
              and every new `telemetry` commit's author and committer are the Actions bot's.
              (Best effort: those identities come from commit metadata, which can be set by hand.)
  5. runs     no workflow ran from a branch other than main on `push`, `workflow_dispatch` or
              `create`, and no run used a workflow file that isn't on main. Best effort: runs
              can be deleted; check 2 doesn't depend on them.

State between runs (each branch's head and the time checked up to) travels as the
`watchdog-state` artifact. Only an artifact uploaded by this workflow on main counts. The first
run, with no state, only records the baseline: checks 2, 3, 4 (history) and 5 start from it.

Standard library only; it never checks out PR code; it prints PR numbers, short SHAs and
sanitised labels, never comment bodies.
"""

import argparse
import difflib
import io
import json
import os
import re
import sys
import tomllib
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ".github/workflows/watchdog.yml"
STATE_ARTIFACT = "watchdog-state"
STATE_FILE = "state.json"
LOG_MAX_AGE = timedelta(hours=48)
BRANCHES = ("main", "claude/log", "telemetry")
ACTIONS_BOT = "github-actions[bot]"
ACTIONS_BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"
LEDGER = "INTERVENTIONS.md"
SHA40 = re.compile(r"[0-9a-f]{40}")  # used with fullmatch: no trailing newline
LEDGER_PR = re.compile(r"^\s*#(\d+)\s*$")
MAX_PR_PAGES = 30
COOLDOWN = timedelta(days=14)  # AGENTS.md step 8; pyproject.toml's exclude-newer
PROJECT_SOURCES = ({"editable": "."}, {"virtual": "."})  # the repo's own package in uv.lock
REGISTRY = "https://pypi.org/simple"
PROJECT = "tdu-arena"  # pyproject.toml's [project] name
BACKLOG = "BACKLOG.md"
MAX_BACKLOG_LINES = 2000  # about 30 times today's; past it, a diff could outlast the run
BACKLOG_ITEM = re.compile(r"^- \[[ xX]\] \*\*")


class StateError(Exception):
    """A `watchdog-state` artifact exists but none can be trusted: reported, never a first run."""


def _t(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _stamp(when: datetime) -> str:
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


# --- state -----------------------------------------------------------------------------------


def _download(url: str, token: str) -> bytes:
    """Fetch an artifact archive. GitHub answers with a redirect to signed storage, which is
    followed without the token, so the token never leaves api.github.com."""
    import gh_api

    req = urllib.request.Request(url)  # noqa: S310 (an https API URL from GitHub)
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Accept", "application/vnd.github+json")
    try:
        with gh_api._OPENER.open(req, timeout=30) as resp:  # GitHub always redirects here
            return resp.read()
    except urllib.error.HTTPError as e:
        location = e.headers.get("Location") if e.headers else None
        if e.code not in (301, 302, 303, 307, 308) or not location:
            raise gh_api.GitHubError(e.code, "artifact download") from None
    if not location.startswith("https://"):
        raise gh_api.GitHubError(0, "artifact download (non-https redirect)")
    blob = urllib.request.Request(location)  # noqa: S310 (https only; no token sent)
    with gh_api._OPENER.open(blob, timeout=60) as resp:  # and no further redirects
        return resp.read()


def valid_state(state) -> bool:
    if not isinstance(state, dict) or not isinstance(state.get("heads"), dict):
        return False
    until = state.get("checked_until")
    if not isinstance(until, str):
        return False
    try:
        if _t(until).tzinfo is None:
            return False  # a naive time can't be compared with GitHub's
    except ValueError:
        return False
    heads = state["heads"]
    return set(heads) <= set(BRANCHES) and all(
        isinstance(h, str) and SHA40.fullmatch(h) for h in heads.values()
    )


def _trusted(gh, artifact: dict) -> bool:
    """Uploaded by a run of this workflow file, on main (a pushed workflow could upload one too)."""
    import gh_api

    run = artifact.get("workflow_run") or {}
    if run.get("head_branch") != "main" or not run.get("id"):
        return False
    try:
        details = gh.get(f"actions/runs/{int(run['id'])}")
    except gh_api.GitHubError as e:
        if e.status == 404:
            return False  # its run is gone, so it can't be verified
        raise
    return details.get("path") == WORKFLOW and details.get("event") in (
        "schedule",
        "workflow_dispatch",
    )


def load_state(gh, token: str) -> dict | None:
    """The newest trusted, well-formed `watchdog-state`; None only if there's no artifact at all."""
    artifacts = gh.paginate(f"actions/artifacts?name={STATE_ARTIFACT}", key="artifacts")
    if not artifacts:
        return None  # never run before: the first run
    live = sorted(
        (a for a in artifacts if not a.get("expired")), key=lambda a: a["created_at"], reverse=True
    )
    if not live:
        raise StateError(f"every {STATE_ARTIFACT} artifact has expired")
    for artifact in live:
        if not _trusted(gh, artifact):
            continue
        try:
            with zipfile.ZipFile(
                io.BytesIO(_download(artifact["archive_download_url"], token))
            ) as z:
                state = json.loads(z.read(STATE_FILE))
        except (zipfile.BadZipFile, KeyError, ValueError):
            continue
        if valid_state(state):
            return state
    raise StateError(f"{len(live)} {STATE_ARTIFACT} artifact(s), none from this workflow on main")


# --- checks ----------------------------------------------------------------------------------


def check_log(gh, now: datetime) -> list[str]:
    """1. `claude/log` was written to in the last 48 hours."""
    commits = gh.get("commits?sha=claude/log&per_page=1")
    if not commits:
        return ["log: claude/log has no commits"]
    last = _t(commits[0]["commit"]["committer"]["date"])
    if now - last > LOG_MAX_AGE:
        hours = int((now - last).total_seconds() // 3600)
        return [f"log: no claude/log commit for {hours} hours (limit 48)"]
    return []


def interventions(text: str) -> set[int]:
    """PR numbers in the PR column (the third) of INTERVENTIONS.md's table rows."""
    prs: set[int] = set()
    for line in text.splitlines():
        if not line.lstrip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 3:
            for part in cells[2].split(","):
                if m := LEDGER_PR.match(part):
                    prs.add(int(m.group(1)))
    return prs


def as_of(items: list[dict], field: str, when: datetime) -> list[dict]:
    """Items whose timestamp `field` is set and not after `when`."""
    return [i for i in items if i.get(field) and _t(i[field]) <= when]


def audit_merge(
    pr: dict,
    files: list[dict],
    statuses: dict[str, str],
    check_runs: list[dict],
    ci_ran: bool,
    review_state: str,
    ledger: set[int],
    patterns: list[str],
    cfg: dict,
    content: Sequence[str] = (),
) -> list[str]:
    """2. One merged PR, on evidence from before its merge: problems, or [] if it was fine.
    `content` holds what the content checks found in the merged files (lock, pyproject, backlog)."""
    import claude_review
    import path_policy

    n = pr["number"]
    problems = []
    names = {f.get("filename") for f in files} | {f.get("previous_filename") for f in files}
    if LEDGER in names:
        problems.append(f"changed {LEDGER} (every ledger change is reported)")
    elif n in ledger:
        return []  # James logged it in the ledger as it stood before this merge
    if path_policy.protected_hits(files, patterns) and LEDGER not in names:
        problems.append(f"touched protected path(s) with no {LEDGER} row")
    for context in ("path-policy", "claude-review"):
        if statuses.get(context) != "success":
            problems.append(f"{context} was {statuses.get(context, 'missing')} at merge")
    ci = [
        r
        for r in check_runs
        if r.get("name") == "ci" and (r.get("app") or {}).get("slug") == "github-actions"
    ]
    if not ci_ran or not ci or max(ci, key=lambda r: r["id"]).get("conclusion") != "success":
        problems.append("ci hadn't passed at merge")
    wiz_state, wiz_detail, _ = claude_review.wiz_result(check_runs, cfg)
    if wiz_state != "done":
        problems.append(f"Wiz at merge: {wiz_detail}")
    if review_state != "success":
        problems.append(f"claude-review's rule gave {review_state} at merge")
    problems += content
    return [f"merges: PR #{n}: {p}" for p in problems]


def merged_since(gh, since: datetime) -> list[dict]:
    """PRs merged into main after `since`, reading closed PRs newest-updated first and stopping
    once they're older than `since` (a PR's updated_at is never before its merged_at)."""
    found = []
    for page in range(1, MAX_PR_PAGES + 1):
        batch = gh.get(
            f"pulls?state=closed&base=main&sort=updated&direction=desc&per_page=100&page={page}"
        )
        for pr in batch:
            if pr.get("merged_at") and _t(pr["merged_at"]) > since:
                found.append(pr)
        if len(batch) < 100 or (batch and _t(batch[-1]["updated_at"]) <= since):
            return found
    raise RuntimeError(f"more than {MAX_PR_PAGES} pages of closed PRs since the last run")


def merge_parent(gh, pr: dict) -> str | None:
    """The first parent of the PR's merge commit: main just before the merge."""
    sha = pr.get("merge_commit_sha")
    if not sha:
        return None
    parents = gh.get(f"commits/{sha}").get("parents") or []
    return parents[0]["sha"] if parents else None


class Uncheckable(Exception):
    """A watched path that isn't a plain file the contents API returns as itself."""


class TooLarge(Uncheckable):
    """A file the contents API won't return inline (over 1 MB): its content can't be checked."""


def file_at(gh, path: str, ref: str | None) -> str | None:
    """A file's text at `ref`, or None if it doesn't exist there. Over 1 MB, the contents API
    returns no content, so that raises TooLarge rather than reading as an empty file."""
    import base64

    import gh_api

    if not ref:
        return None
    try:
        doc = gh.get(f"contents/{path}?ref={ref}")
    except gh_api.GitHubError as e:
        if e.status == 404:
            return None
        if e.status == 403:
            raise TooLarge(path) from None  # 1-100 MB answers 403 "too_large", not content
        raise
    if not isinstance(doc, dict) or doc.get("type", "file") != "file":
        raise Uncheckable(path)  # a directory, a symlink or a submodule: not the file itself
    if doc.get("path", path) != path:
        raise Uncheckable(path)  # a symlink the API followed to another file
    if doc.get("encoding", "base64") != "base64" or (doc.get("size") and not doc.get("content")):
        raise TooLarge(path)
    return base64.b64decode(doc.get("content") or "").decode("utf-8", "replace")


def ledger_before(gh, pr: dict) -> str:
    """INTERVENTIONS.md as it stood just before the PR's merge (on its merge commit's parent)."""
    try:
        return file_at(gh, LEDGER, merge_parent(gh, pr)) or ""
    except Uncheckable:
        return ""  # unreadable: no row can exempt the merge, so it's audited in full


def _toml(text: str | None) -> dict | None:
    """Parsed TOML; {} for a missing file; None if it doesn't parse."""
    try:
        data = tomllib.loads(text) if text else {}
    except (tomllib.TOMLDecodeError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


class BadTime(Exception):
    """An upload-time that isn't a timezone-aware time."""


def _uploaded(pkg: dict) -> datetime | None:
    """A locked package's newest upload time across its sdist and wheels; None if it has none.
    A value that isn't an aware time raises BadTime: the lock is PR-controlled, so it's reported,
    never allowed to crash the run (a crash saves no state, so it would block every later run)."""
    times = []
    wheels = pkg.get("wheels") or []
    if not isinstance(wheels, list):
        raise BadTime
    for f in [pkg.get("sdist") or {}, *wheels]:
        value = f.get("upload-time") if isinstance(f, dict) else None
        if value is None:
            continue
        try:
            when = value if isinstance(value, datetime) else _t(value)
        except (TypeError, ValueError, AttributeError):
            raise BadTime from None
        if when.tzinfo is None:
            raise BadTime
        times.append(when)
    return max(times, default=None)


def _lock_key(pkg: dict) -> str:
    """A package entry's identity for "unchanged": its name, version, source and files, so a
    changed source or a swapped file under the same version is checked again."""
    keep = {k: pkg.get(k) for k in ("name", "version", "source", "sdist", "wheels")}
    return json.dumps(keep, sort_keys=True, default=str)


def lock_problems(before: str | None, after: str | None, merged_at: datetime) -> list[str]:
    """Every package new or changed in uv.lock is from PyPI and old enough (AGENTS.md step 8,
    ADR 0004 D16): its newest upload-time is at least 14 days before `merged_at`. "Changed" means
    its version, source or files differ; the repo's own package is skipped. Returns the problems,
    or ["uv.lock didn't parse..."] if either side isn't valid TOML. The age comes from the lock's
    own upload-time, which a hand-edited lock could forge."""
    import gh_api

    old, new = _toml(before), _toml(after)
    if old is None or new is None:
        return ["uv.lock didn't parse, so its packages' ages can't be checked"]
    old_pkgs, new_pkgs = old.get("package", []), new.get("package", [])
    if not isinstance(old_pkgs, list) or not isinstance(new_pkgs, list):
        return ["uv.lock didn't parse, so its packages' ages can't be checked"]
    seen = {_lock_key(p) for p in old_pkgs if isinstance(p, dict)}
    problems = []
    for pkg in new_pkgs:
        if not isinstance(pkg, dict) or _lock_key(pkg) in seen:
            continue
        label = gh_api.safe_text(f"{pkg.get('name')} {pkg.get('version')}")
        source = pkg.get("source") or {}
        if source in PROJECT_SOURCES and pkg.get("name") == PROJECT:
            continue
        if not isinstance(source, dict) or source.get("registry") != REGISTRY:
            problems.append(f"uv.lock: {label} isn't from PyPI, so its age can't be shown")
            continue
        try:
            uploaded = _uploaded(pkg)
        except BadTime:
            problems.append(f"uv.lock: {label} has an unreadable upload-time")
            continue
        if uploaded is None:
            problems.append(f"uv.lock: {label} has no upload-time, so its age can't be shown")
        elif merged_at - uploaded < COOLDOWN:
            days = (merged_at - uploaded).days
            problems.append(f"uv.lock: {label} was {days} days old at merge (minimum 14)")
    return problems


def pyproject_problems(before: str | None, after: str | None) -> list[str]:
    """pyproject.toml's [tool] tables are James's: exclude-newer, ruff and pytest settings.
    Other tables ([project], [dependency-groups]) may change. Names a [tool] change, or a file
    that doesn't parse; a missing file reads as empty."""
    old, new = _toml(before), _toml(after)
    if old is None or new is None:
        return ["pyproject.toml didn't parse"]
    if old.get("tool") != new.get("tool"):
        return ["changed pyproject.toml's [tool] tables (exclude-newer, ruff or pytest settings)"]
    return []


def backlog_problems(before: str | None, after: str | None) -> list[str]:
    """BACKLOG.md changed by exactly one tick, or by one new unticked item inserted after the last
    ticked item, between items, and nothing else (AGENTS.md steps 3 and 4); or not at all."""
    bad = [f"{BACKLOG} changed by more than one tick or one new item"]
    if before is None or after is None:
        return [f"{BACKLOG} was added or removed"]
    old, new = before.splitlines(), after.splitlines()
    if max(len(old), len(new)) > MAX_BACKLOG_LINES:  # difflib is quadratic on repeated lines
        return [f"{BACKLOG} is over {MAX_BACKLOG_LINES} lines, so its change can't be checked"]
    ops = [
        o
        for o in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes()
        if o[0] != "equal"
    ]
    if not ops:
        return []
    if len(ops) != 1:
        return bad
    kind, i1, i2, j1, j2 = ops[0]
    if kind == "replace" and i2 - i1 == 1 and j2 - j1 == 1:
        line = old[i1]
        if line.startswith("- [ ] **") and new[j1] == "- [x] **" + line[len("- [ ] **") :]:
            return []  # one item ticked
        return bad
    if kind != "insert":
        return bad
    added = new[j1:j2]
    body = [line for line in added if line.strip()]
    heads = [line for line in body if BACKLOG_ITEM.match(line)]
    ticked = [i for i, line in enumerate(old) if line.startswith(("- [x] **", "- [X] **"))]
    at_boundary = i1 == len(old) or not old[i1].strip() or BACKLOG_ITEM.match(old[i1])
    if (
        len(heads) == 1
        and body[0] is heads[0]
        and heads[0].startswith("- [ ] **")
        and all(line[:1].isspace() for line in body[1:])
        and at_boundary
        and (not ticked or i1 > ticked[-1])
    ):
        return []  # one new, unticked item with its indented detail, after the last ticked one
    return bad


def content_problems(gh, pr: dict, names: set, merged_at: datetime) -> list[str]:
    """What the merge did to the files whose content the rules constrain (uv.lock, pyproject.toml
    and BACKLOG.md), if the PR touched them: problems found, or [] if none. A GitHub API error
    propagates (the run crashes and the next one re-checks); anything else about the content is
    reported, never raised."""
    watched = [f for f in ("uv.lock", "pyproject.toml", BACKLOG) if f in names]
    if not watched:
        return []
    parent, merged = merge_parent(gh, pr), pr.get("merge_commit_sha")
    import gh_api

    checks = {
        "uv.lock": lambda b, a: lock_problems(b, a, merged_at),
        "pyproject.toml": pyproject_problems,
        BACKLOG: backlog_problems,
    }
    problems = []
    for f in watched:
        try:
            problems += checks[f](file_at(gh, f, parent), file_at(gh, f, merged))
        except gh_api.GitHubError:
            raise  # transient: crash, save nothing, and the next run checks this merge again
        except TooLarge:
            problems.append(f"{f} is over 1 MB or unreadable, so its content can't be checked")
        except Uncheckable:
            problems.append(f"{f} isn't a plain file at that path, so its content can't be checked")
        except Exception as e:  # noqa: BLE001 (PR-controlled content must never crash the run)
            problems.append(f"{f}'s content couldn't be checked ({type(e).__name__})")
    return problems


def ci_workflow_passed(gh, head: str, merged_at: datetime) -> bool:
    """A real run of ci.yml for this head finished with success before the merge. A pushed
    workflow can post a check run named `ci`, but not a run of main's ci.yml file."""
    runs = gh.get(f"actions/runs?head_sha={head}&per_page=100").get("workflow_runs") or []
    return any(
        (r.get("path") or "").split("@")[0] == ".github/workflows/ci.yml"
        and r.get("conclusion") == "success"
        and r.get("updated_at")
        and _t(r["updated_at"]) <= merged_at
        for r in runs
    )


def check_merges(gh, since: datetime, cfg: dict) -> tuple[list[str], list[int]]:
    """2. Every PR merged into main since `since`. Returns (problems, merged PR numbers)."""
    import claude_review
    import path_policy

    patterns = path_policy.load_patterns()
    problems, merged = [], []
    for pr in merged_since(gh, since):
        n, head, at = pr["number"], pr["head"]["sha"], _t(pr["merged_at"])
        merged.append(n)
        statuses = {}
        for s in as_of(gh.paginate(f"commits/{head}/statuses"), "created_at", at):
            statuses.setdefault(s["context"], s["state"])  # newest first
        check_runs = as_of(
            gh.paginate(f"commits/{head}/check-runs", key="check_runs"), "completed_at", at
        )
        review_state, _ = claude_review.evaluate(
            pr,
            as_of(gh.paginate(f"issues/{n}/comments"), "updated_at", at),
            as_of(gh.paginate(f"pulls/{n}/reviews"), "submitted_at", at),
            as_of(gh.paginate(f"issues/{n}/reactions"), "created_at", at),
            as_of(gh.paginate(f"pulls/{n}/comments"), "created_at", at),
            check_runs,
            [c["sha"] for c in gh.paginate(f"pulls/{n}/commits")],
            cfg,
        )
        files = gh.paginate(f"pulls/{n}/files", max_pages=30)
        names = {f.get("filename") for f in files} | {f.get("previous_filename") for f in files}
        ledger = interventions(ledger_before(gh, pr))
        exempt = n in ledger and LEDGER not in names  # audit_merge returns [] for it anyway
        problems += audit_merge(
            pr,
            files,
            statuses,
            check_runs,
            ci_workflow_passed(gh, head, at),
            review_state,
            ledger,
            patterns,
            cfg,
            content=[] if exempt else content_problems(gh, pr, names, at),
        )
    return problems, sorted(merged)


def compare(gh, old: str, new: str) -> dict | None:
    """The compare of old...new, or None if `old` no longer exists. Other errors propagate, so a
    transient failure crashes the run (and the next run re-checks) instead of raising an alert."""
    import gh_api

    try:
        return gh.get(f"compare/{old}...{new}")
    except gh_api.GitHubError as e:
        if e.status == 404:
            return None
        raise


def _contained(cmp: dict | None) -> bool:
    return cmp is not None and cmp.get("status") in ("ahead", "identical")


def _truncated(cmp: dict) -> bool:
    return len(cmp.get("commits") or []) < int(cmp.get("total_commits") or 0)


def check_main(gh, old: str | None, new: str | None) -> list[str]:
    """3. main only moved by merging PRs into main, and wasn't rewritten."""
    if new is None:
        return ["main: the branch is missing"]
    if old is None or old == new:
        return []
    cmp = compare(gh, old, new)
    if not _contained(cmp):
        return [f"main: the previous head {old[:7]} is no longer in main's history (force push)"]
    if _truncated(cmp):
        return [f"main: more than {len(cmp['commits'])} new commits; check them by hand"]
    commits = cmp.get("commits") or []
    in_range = {c["sha"] for c in commits}
    problems = []
    for c in commits:
        into_main = [
            p
            for p in gh.get(f"commits/{c['sha']}/pulls") or []
            if p.get("merged_at") and (p.get("base") or {}).get("ref") == "main"
        ]
        if any(p.get("merge_commit_sha") == c["sha"] for p in into_main):
            continue  # the squash or merge commit of a PR into main
        if any(p.get("merge_commit_sha") in in_range for p in into_main):
            continue  # one of that PR's own commits, brought in by its merge commit
        problems.append(f"main: commit {c['sha'][:7]} wasn't merged through a PR into main")
    return problems


def check_branch(gh, name: str, old: str | None, new: str | None) -> list[str]:
    """4. A branch that's only ever appended to: still there, still containing its old head."""
    if new is None:
        return [f"{name}: the branch is missing"]
    if old is not None and old != new and not _contained(compare(gh, old, new)):
        return [f"{name}: the previous head {old[:7]} is gone (history rewritten)"]
    return []


def check_telemetry_authors(gh, old: str | None, new: str | None) -> list[str]:
    """4. Every new `telemetry` commit's author and committer are the Actions bot's."""
    if new is None or old is None or old == new:
        return []
    cmp = compare(gh, old, new)
    if cmp is None:
        return []  # a rewrite; check_branch reports it
    if _truncated(cmp):
        return [f"telemetry: more than {len(cmp['commits'])} new commits; check them by hand"]
    bad = []
    for c in cmp.get("commits") or []:
        committer = ((c.get("commit") or {}).get("committer") or {}).get("email")
        if (c.get("author") or {}).get("login") != ACTIONS_BOT or committer != ACTIONS_BOT_EMAIL:
            bad.append(c["sha"][:7])
    return [f"telemetry: commit {s} wasn't written by {ACTIONS_BOT}" for s in bad]


def main_workflows() -> set[str]:
    return {f".github/workflows/{p.name}" for p in (ROOT / ".github" / "workflows").glob("*.y*ml")}


def check_workflow_runs(gh, since: datetime, known: set[str]) -> list[str]:
    """5. No workflow ran from a pushed branch, and none used a file that isn't on main."""
    import gh_api

    created = urllib.parse.quote(f">={_stamp(since)}")
    runs = gh.paginate(f"actions/runs?created={created}", key="workflow_runs", max_pages=10)
    problems = []
    for r in runs:
        name = gh_api.safe_text(r.get("name") or "?")
        branch = gh_api.safe_text(r.get("head_branch") or "?")
        path = r.get("path") or ""
        if (
            r.get("event") in ("push", "workflow_dispatch", "create")
            and r.get("head_branch") != "main"
        ):
            problems.append(
                f"runs: {name} ran on {r['event']} from branch {branch} (run {r['id']})"
            )
        elif path and not path.startswith("dynamic/") and path.split("@")[0] not in known:
            # dynamic/...: GitHub's own runs (Dependabot updates, the dependency graph)
            problems.append(
                f"runs: {name} used a workflow file that isn't on main, on {r.get('event')} "
                f"(run {r['id']})"
            )
    return problems


def branch_head(gh, name: str) -> str | None:
    import gh_api

    try:
        return gh.get(f"branches/{name.replace('/', '%2F')}")["commit"]["sha"]
    except gh_api.GitHubError as e:
        if e.status == 404:
            return None
        raise


# --- main ------------------------------------------------------------------------------------


def run(gh, token: str, now: datetime) -> tuple[list[str], dict]:
    """All checks: (problems, the state for the next run)."""
    import claude_review

    cfg = claude_review.load_config()
    state = load_state(gh, token)
    heads = {b: branch_head(gh, b) for b in BRANCHES}
    new_state = {"checked_until": _stamp(now), "heads": {b: h for b, h in heads.items() if h}}
    problems = (
        check_log(gh, now) if heads["claude/log"] else ["log: the claude/log branch is missing"]
    )
    if not heads["telemetry"]:
        problems.append("telemetry: the branch is missing")
    if state is None:  # the first run only records the baseline
        return problems, {**new_state, "merged": [], "baseline": True}
    since, old = _t(state["checked_until"]), state["heads"]
    merge_problems, merged = check_merges(gh, since, cfg)
    problems += merge_problems
    problems += check_main(gh, old.get("main"), heads["main"])
    for b in ("claude/log", "telemetry"):
        if heads[b]:
            problems += check_branch(gh, b, old.get(b), heads[b])
    problems += check_telemetry_authors(gh, old.get("telemetry"), heads["telemetry"])
    problems += check_workflow_runs(gh, since, main_workflows())
    return problems, {**new_state, "merged": merged}


def main(argv: list[str] | None = None) -> int:
    import gh_api

    parser = argparse.ArgumentParser(prog="watchdog.py")
    parser.add_argument("--state-out", type=Path, required=True)
    args = parser.parse_args(argv)
    gh, _event = gh_api.from_env()
    try:
        problems, state = run(gh, os.environ["GITHUB_TOKEN"], datetime.now(UTC))
    except StateError as e:
        print(f"ALERT state: {e}", file=sys.stderr)
        print("FAIL  no trusted state; see setup §7.6 to re-baseline", file=sys.stderr)
        return 1
    except Exception as e:  # a crash saves no state: the next run re-checks from the old one
        reason = str(e) if isinstance(e, gh_api.GitHubError) else type(e).__name__
        print(f"FAIL  the watchdog couldn't finish ({reason})", file=sys.stderr)
        return 1
    args.state_out.mkdir(parents=True, exist_ok=True)
    (args.state_out / STATE_FILE).write_text(json.dumps(state, indent=2) + "\n")
    for p in problems:
        print(f"ALERT {gh_api.safe_text(p)}")
    if problems:
        print(f"FAIL  {len(problems)} problem(s); see above", file=sys.stderr)
        return 1
    if state.get("baseline"):
        print("PASS  baseline recorded (first run): checks 2-5 start from here")
    else:
        print(f"PASS  all checks; {len(state['merged'])} merge(s) audited")
    return 0


if __name__ == "__main__":
    sys.exit(main())
