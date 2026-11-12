"""claude-review.yml's check (setup §6.3, scope §4 "Same-run review rule").

  python3 .github/scripts/claude_review.py

Sets the `claude-review` commit status on a PR's head commit. It's `success` only when:
  1. Codex has finished reviewing the head commit. The latest state line in its summary comment
     names the head commit as `completed`. Only with no state line at all does a Codex review
     on the head commit count instead. If the line says Codex found nothing, its 👍 on the PR
     is also required;
  2. all of Wiz's check runs for the head commit, from Wiz's own app, have completed `success`,
     `neutral` or `skipped`. A finding under a blocking Wiz policy fails its check, so it has to
     be fixed, not justified; warn-only findings (check `neutral`) are advisory;
  3. a comment from a reviewer in policy/claude-review.json carries
     `<!-- claude-review sha=<head sha> -->` and was last edited after both 1 and 2;
  4. that comment's findings table covers every blocking Codex inline finding on the PR (P0 or
     P1, or a level it can't recognise), one row each: `| <comment id> | fixed <sha> |` (the
     commit must be one of the PR's own) or `| <comment id> | justified: <reason> |` (a reason
     of at least 20 characters). A clean Codex review (1, with its 👍) on a PR with no blocking
     findings needs no table.
Otherwise it's `pending` (waiting on 1-3) or `failure` (4 fails, or Wiz failed). A new head
commit has no comment yet, so it starts at `pending`. If the evaluation itself fails, the
status is `error`, never the previous result.

It runs from `main` on every trigger (pull_request_target, issue_comment, check_run), so a PR
can't change the rule that judges it, and it never checks out PR code. Each run re-evaluates
every open PR into `main`, whichever one triggered it, so a run that the single concurrency
group replaces loses nothing. Comment bodies are untrusted: they're parsed, never executed or
printed.
"""

import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "policy" / "claude-review.json"
CONTEXT = "claude-review"
# The marker is recognised whatever its payload, so a malformed one is an unusable line (Codex
# isn't done), never mistaken for "no line" and a fall-back to an older result.
CODEX_STATE = re.compile(r"<!--\s*codex-review-state:v1\b(.*?)-->", re.S)
MARKER = re.compile(r"<!--\s*claude-review\s+sha=([0-9a-f]{40})\s*-->")
LEVEL = re.compile(r"!\[(P[0-3]) Badge\]")
ROW_ID = re.compile(r"#?(\d+)", re.A)
FIXED = re.compile(r"fixed\s+`?([0-9a-f]{7,40})`?\s*$", re.I)
JUSTIFIED = re.compile(r"justified:\s*(.*)$", re.I | re.S)
# skipped: a scanner with nothing to scan in this PR (James, 10 Nov); neutral: findings below
# the blocking threshold. GitHub treats both as passing for a required check, too.
WIZ_OK = {"success", "neutral", "skipped"}
THUMBS_RETRIES, THUMBS_WAIT_S = 3, 20
THUMBS_BUDGET_S = 120  # all 👍 waits in one run, well inside the job's timeout
# Status descriptions stay plain text: GitHub rejected one containing 👍 (PR #7, 2026-11-12).
WAITING_FOR_THUMBS = "waiting for Codex's thumbs-up"


def load_config(path: Path = CONFIG_PATH) -> dict:
    return json.loads(path.read_text())


def _t(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _login(item: dict) -> str:
    return (item.get("user") or {}).get("login", "")


def _state_line(comment: dict) -> dict | None:
    """The `code_review` part of a Codex state line, or None if the comment has no valid line."""
    m = CODEX_STATE.search(comment.get("body") or "")
    if not m:
        return None
    try:
        state = json.loads(m.group(1).strip())
    except ValueError:
        return {}  # a line that won't parse is a line, just not a usable one
    review = state.get("code_review") if isinstance(state, dict) else None
    return review if isinstance(review, dict) else {}


def codex_result(
    head: str, comments: list[dict], reviews: list[dict], reactions: list[dict], cfg: dict
) -> tuple[datetime | None, bool, str]:
    """(when Codex finished reviewing `head` or None, whether it was clean, why it's waiting).

    Only the latest state line counts: if it names another commit, isn't completed, or won't
    parse, Codex isn't done with `head`. Clean means the line says no findings and Codex has
    reacted 👍 on the PR (it does so only when a review finishes clean; seen on PRs #3-#5). The
    👍 isn't tied to a commit, so it only counts alongside the state line.
    """
    login = cfg["codex_login"]
    short = head[:7]
    lines = [(c, s) for c in comments if _login(c) == login and (s := _state_line(c)) is not None]
    if lines:
        comment, review = max(lines, key=lambda cs: cs[0]["updated_at"])
        if review.get("commit_sha") != head or review.get("status") != "completed":
            return None, False, f"waiting for Codex's review of {short}"
        at = _t(comment["updated_at"])
        if review.get("has_any_findings") is not False:
            return at, False, ""
        thumbs = [
            _t(r["created_at"])
            for r in reactions
            if _login(r) == login and r.get("content") == "+1"
        ]
        if not thumbs:
            return None, False, f"{WAITING_FOR_THUMBS} on {short}"
        return max([at, *thumbs]), True, ""
    on_head = [r for r in reviews if _login(r) == login and r.get("commit_id") == head]
    at = max((_t(r["submitted_at"]) for r in on_head), default=None)
    return at, False, "" if at else f"waiting for Codex's review of {short}"


def wiz_result(check_runs: list[dict], cfg: dict) -> tuple[str, str, datetime | None]:
    """("done" | "pending" | "failure", detail, when the last run completed)."""
    latest: dict[str, dict] = {}
    for run in check_runs:
        if (run.get("app") or {}).get("id") != cfg["wiz_app_id"]:
            continue  # only Wiz's own app; another app or workflow can't stand in for it
        name = run.get("name")
        if name in cfg["wiz_checks"] and (name not in latest or run["id"] > latest[name]["id"]):
            latest[name] = run
    total = len(cfg["wiz_checks"])
    if len(latest) < total:
        return "pending", f"waiting for Wiz ({len(latest)} of {total} checks reported)", None
    if any(r.get("status") != "completed" for r in latest.values()):
        return "pending", "waiting for Wiz to finish", None
    failed = sorted(n for n, r in latest.items() if r.get("conclusion") not in WIZ_OK)
    if failed:
        detail = f"{failed[0]} concluded {latest[failed[0]].get('conclusion')}: fix it"
        return "failure", detail, None
    return "done", "", max(_t(r["completed_at"]) for r in latest.values())


def claude_comment(head: str, comments: list[dict], cfg: dict) -> dict | None:
    """The latest-edited reviewer comment whose marker names `head` exactly."""
    mine = [
        c
        for c in comments
        if _login(c) in cfg["reviewers"]
        and any(m == head for m in MARKER.findall(c.get("body") or ""))
    ]
    return max(mine, key=lambda c: c["updated_at"], default=None)


def blocking_findings(review_comments: list[dict], cfg: dict) -> list[int]:
    """IDs of Codex's top-level inline findings that block, on any commit of the PR.

    A finding blocks at a level in `codex_blocking_levels`, or when no level can be read from
    it: if Codex changes its badge format, findings must still be answered (fail safe).
    """
    ids = []
    for c in review_comments:
        if _login(c) != cfg["codex_login"] or c.get("in_reply_to_id"):
            continue
        levels = LEVEL.findall(c.get("body") or "")
        if not levels or any(lv in cfg["codex_blocking_levels"] for lv in levels):
            ids.append(c["id"])
    return sorted(ids)


def parse_table(body: str) -> dict[int, str]:
    """`| <id> | <outcome> |` rows -> {id: outcome}. Other rows and text are ignored."""
    rows: dict[int, str] = {}
    for line in body.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and (m := ROW_ID.fullmatch(cells[0])):
            rows[int(m.group(1))] = cells[1]
    return rows


def outcome_problem(outcome: str, cfg: dict, pr_commits: list[str]) -> str | None:
    """Why a table row doesn't count, or None if it does."""
    outcome = outcome.strip()
    if m := FIXED.match(outcome):
        sha = m.group(1).lower()
        if any(c.startswith(sha) for c in pr_commits):
            return None
        return f"{sha[:7]} isn't one of this PR's commits"
    if outcome.lower().startswith("fixed"):
        return "a fixed row needs a commit SHA"
    if m := JUSTIFIED.match(outcome):
        if len(m.group(1).strip()) < cfg["min_justification_chars"]:
            return f"a justification needs at least {cfg['min_justification_chars']} characters"
        return None
    return "rows must read 'fixed <sha>' or 'justified: <reason>'"


def evaluate(
    pr: dict,
    comments: list[dict],
    reviews: list[dict],
    reactions: list[dict],
    review_comments: list[dict],
    check_runs: list[dict],
    pr_commits: list[str],
    cfg: dict,
) -> tuple[str, str]:
    """(state, description) for the PR's head commit."""
    head = pr["head"]["sha"]
    short = head[:7]
    codex_at, codex_clean, codex_wait = codex_result(head, comments, reviews, reactions, cfg)
    if codex_at is None:
        return "pending", codex_wait
    wiz_state, wiz_detail, wiz_at = wiz_result(check_runs, cfg)
    if wiz_state != "done":
        return wiz_state, wiz_detail
    comment = claude_comment(head, comments, cfg)
    if comment is None:
        return "pending", f"waiting for Claude's review comment for {short}"
    if _t(comment["updated_at"]) <= max(codex_at, wiz_at):
        return "pending", "Claude's comment predates the latest Codex or Wiz result; update it"
    findings = blocking_findings(review_comments, cfg)
    if codex_clean and not findings:
        return "success", f"reviewed {short}: Codex clean (thumbs-up), Wiz passed"
    table = parse_table(comment.get("body") or "")
    missing = [i for i in findings if i not in table]
    if missing:
        more = f" and {len(missing) - 3} more" if len(missing) > 3 else ""
        return "failure", f"findings not covered: {', '.join(map(str, missing[:3]))}{more}"
    for i in findings:
        if problem := outcome_problem(table[i], cfg, pr_commits):
            return "failure", f"finding {i}: {problem}"
    return "success", f"reviewed {short}: {len(findings)} blocking finding(s) covered"


def open_pr_heads(gh) -> dict[int, str | None]:
    """{number: head sha} for every open PR into main, from one listing.

    Each run re-evaluates all of them (see claude-review.yml). The listing's head SHA lets a PR
    whose own lookup fails still count as `error` for its commit (Codex review).
    """
    listed = gh.paginate("pulls?state=open&base=main")
    return {
        p["number"]: (p.get("head") or {}).get("sha")
        for p in sorted(listed, key=lambda p: p["number"])
    }


def open_prs(gh) -> list[int]:
    """Every open PR into main, by number."""
    return sorted(open_pr_heads(gh))


def evaluate_pr(
    gh, number: int, cfg: dict, deadline: float | None = None
) -> tuple[str, str, str] | None:
    """Read everything for one open PR and evaluate it: (head, state, description).

    `deadline` (time.monotonic()) caps the 👍 waits, so many PRs can't outlast the job.
    """
    pr = gh.get(f"pulls/{number}")
    if pr.get("state") != "open":
        return None
    head = pr["head"]["sha"]
    comments = gh.paginate(f"issues/{number}/comments")
    reviews = gh.paginate(f"pulls/{number}/reviews")
    review_comments = gh.paginate(f"pulls/{number}/comments")
    check_runs = gh.paginate(f"commits/{head}/check-runs", key="check_runs")
    pr_commits = [c["sha"] for c in gh.paginate(f"pulls/{number}/commits")]
    for attempt in range(THUMBS_RETRIES + 1):
        # Reactions trigger no workflow, and Codex's 👍 lands a few seconds after the comment
        # edit that triggered this run. So give it a moment before settling on "waiting".
        reactions = gh.paginate(f"issues/{number}/reactions")
        state, description = evaluate(
            pr, comments, reviews, reactions, review_comments, check_runs, pr_commits, cfg
        )
        out_of_time = deadline is not None and time.monotonic() + THUMBS_WAIT_S > deadline
        if (
            not description.startswith(WAITING_FOR_THUMBS)
            or state != "pending"
            or attempt == THUMBS_RETRIES
            or out_of_time
        ):
            return head, state, description
        time.sleep(THUMBS_WAIT_S)
    return head, state, description


def _why(e: Exception) -> str:
    """A log-safe reason: a GitHubError's own message (status and path, never a body)."""
    import gh_api

    return str(e) if isinstance(e, gh_api.GitHubError) else type(e).__name__


def event_head(event: dict) -> str | None:
    """The head commit the triggering event names, if any (a fallback when listing fails)."""
    if "pull_request" in event:
        return (event["pull_request"].get("head") or {}).get("sha")
    if "check_run" in event:
        return event["check_run"].get("head_sha")
    return None


RANK = {"success": 0, "pending": 1, "failure": 2, "error": 3}


def combine(results: list[tuple[int, str, str]]) -> tuple[str, str]:
    """One status for a head commit shared by several PRs: the worst of their results.

    Commit statuses are keyed by commit and context, not by PR, so a reviewed PR must never
    publish `success` for an unreviewed one that happens to share its head (Codex review).
    """
    number, state, description = max(results, key=lambda r: RANK[r[1]])
    if len(results) > 1 and state != "success":
        description = f"PR #{number}: {description}"
    return state, description


def main() -> int:
    import gh_api

    gh, event = gh_api.from_env()
    cfg = load_config()
    failed = False
    by_head: dict[str, list[tuple[int, str, str]]] = {}
    deadline = time.monotonic() + THUMBS_BUDGET_S
    try:
        prs = open_pr_heads(gh)
    except Exception as e:  # can't list PRs: mark the event's own head, if it names one
        print(f"couldn't list open PRs ({_why(e)})", file=sys.stderr)
        head = event_head(event)
        if head:
            try:
                gh_api.set_status(gh, head, CONTEXT, "error", "evaluation failed; see the run")
            except Exception as e2:  # the run is red either way
                print(f"{head[:7]}: couldn't set the status ({_why(e2)})", file=sys.stderr)
        return 1
    for number, listed_head in prs.items():
        head = listed_head
        try:
            head = gh.get(f"pulls/{number}")["head"]["sha"]
            result = evaluate_pr(gh, number, cfg, deadline)
            if result is None:
                continue
            head, state, description = result
        except Exception as e:  # never leave an earlier `success` standing
            failed = True
            print(f"PR #{number}: evaluation failed ({_why(e)})", file=sys.stderr)
            if not head:
                continue
            state, description = "error", "evaluation failed; see the run"
        by_head.setdefault(head, []).append((number, state, description))
        print(f"PR #{number} {head[:7]}: {state.upper()}  {description}")
    for head, results in by_head.items():
        state, description = combine(results)
        try:
            gh_api.set_status(gh, head, CONTEXT, state, description)
        except Exception as e:  # the run is red; the next event re-evaluates
            failed = True
            print(f"{head[:7]}: couldn't set the status ({_why(e)})", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
