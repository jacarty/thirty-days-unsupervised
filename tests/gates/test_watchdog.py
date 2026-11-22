"""watchdog (.github/scripts/watchdog.py): each check against a fake GitHub API (no network)."""

import base64
import io
import json
import zipfile
from datetime import UTC, datetime, timedelta

import claude_review as cr
import gh_api
import path_policy
import pytest
import watchdog as wd

NOW = datetime(2026, 11, 20, 9, 0, tzinfo=UTC)
SINCE = NOW - timedelta(days=1)
MERGED = "2026-11-20T05:00:00Z"
BEFORE = "2026-11-20T04:00:00Z"
AFTER = "2026-11-20T06:00:00Z"
CFG = cr.load_config()
PATTERNS = path_policy.load_patterns()
A, B, C, D, M = ("a" * 40, "b" * 40, "c" * 40, "d" * 40, "e" * 40)


class FakeGH:
    """Answers GET paths from a dict (exact, or a key ending in * as a prefix); else 404."""

    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def _answer(self, path):
        self.calls.append(path)
        for key, value in self.routes.items():
            if path == key or (key.endswith("*") and path.startswith(key[:-1])):
                return value(path) if callable(value) else value
        raise gh_api.GitHubError(404, path)

    def get(self, path):
        return self._answer(path)

    def paginate(self, path, key=None, max_pages=50):
        value = self._answer(path)
        return value.get(key, []) if key else value


# --- 1. log ----------------------------------------------------------------------------------


def _log_commit(at):
    return [{"commit": {"committer": {"date": wd._stamp(at)}}}]


def test_a_fresh_log_passes_and_a_stale_one_alerts():
    fresh = FakeGH({"commits?sha=claude/log&per_page=1": _log_commit(NOW - timedelta(hours=20))})
    assert wd.check_log(fresh, NOW) == []
    stale = FakeGH({"commits?sha=claude/log&per_page=1": _log_commit(NOW - timedelta(hours=50))})
    assert wd.check_log(stale, NOW) == ["log: no claude/log commit for 50 hours (limit 48)"]


def test_an_empty_log_alerts():
    assert wd.check_log(FakeGH({"commits?sha=claude/log&per_page=1": []}), NOW)


# --- 2. merges: the ledger -------------------------------------------------------------------


def test_interventions_reads_only_the_pr_column():
    text = (
        "Mentions #99 in prose.\n| Date | Action | PR | Reason |\n|---|---|---|---|\n"
        "| 2026-11-20 | merged | #12 | reverts #14 |\n| x | y | #13, #15 | z |\n"
        "| x | y | none | #16 |\n"
    )
    assert wd.interventions(text) == {12, 13, 15}


def _ledger_routes(text=""):
    return {
        f"commits/{M}": {"parents": [{"sha": D}]},
        f"contents/INTERVENTIONS.md?ref={D}": {"content": base64.b64encode(text.encode()).decode()},
    }


def test_ledger_before_reads_the_merge_commits_parent():
    gh = FakeGH(_ledger_routes(text="| d | a | #7 | r |\n"))
    assert wd.interventions(wd.ledger_before(gh, {"merge_commit_sha": M})) == {7}
    assert gh.calls[-1] == f"contents/INTERVENTIONS.md?ref={D}"


def test_a_missing_ledger_before_the_merge_is_empty():
    gh = FakeGH({f"commits/{M}": {"parents": [{"sha": D}]}})
    assert wd.ledger_before(gh, {"merge_commit_sha": M}) == ""


# --- 2. merges: the audit --------------------------------------------------------------------


def _wiz(conclusion="success"):
    return [
        {
            "id": 100 + i,
            "name": n,
            "app": {"id": CFG["wiz_app_id"]},
            "status": "completed",
            "conclusion": conclusion,
            "completed_at": BEFORE,
        }
        for i, n in enumerate(CFG["wiz_checks"])
    ]


CI_OK = {
    "id": 1,
    "name": "ci",
    "app": {"slug": "github-actions"},
    "conclusion": "success",
    "completed_at": BEFORE,
}
GOOD = {"path-policy": "success", "claude-review": "success"}


def audit(files=(), statuses=GOOD, runs=None, ci_ran=True, review="success", ledger=()):
    pr = {"number": 7, "head": {"sha": A}}
    runs = [CI_OK, *_wiz()] if runs is None else runs
    return wd.audit_merge(
        pr, list(files), dict(statuses), runs, ci_ran, review, set(ledger), PATTERNS, CFG
    )


def test_a_merge_that_kept_to_the_rules_passes():
    assert audit(files=[{"filename": "site/league_site/__init__.py"}]) == []


@pytest.mark.parametrize(
    "kwargs, expect",
    [
        (
            {"statuses": {"path-policy": "success", "claude-review": "pending"}},
            "claude-review was pending",
        ),
        ({"statuses": {"claude-review": "success"}}, "path-policy was missing"),
        ({"runs": [dict(CI_OK, conclusion="failure"), *_wiz()]}, "ci hadn't passed"),
        ({"runs": [*_wiz()]}, "ci hadn't passed"),
        ({"ci_ran": False}, "ci hadn't passed"),  # a forged `ci` check run with no ci.yml run
        ({"runs": [CI_OK, *_wiz("failure")]}, "Wiz at merge"),
        ({"runs": [CI_OK, *_wiz()[:5]]}, "Wiz at merge"),
        ({"review": "pending"}, "rule gave pending"),
        ({"files": [{"filename": "AGENTS.md"}]}, "protected path"),
    ],
)
def test_a_merge_that_broke_a_rule_is_named(kwargs, expect):
    problems = audit(**kwargs)
    assert problems and all(p.startswith("merges: PR #7: ") for p in problems)
    assert any(expect in p for p in problems)


def test_a_ledger_row_covers_any_merge():
    kwargs = {"statuses": {}, "runs": [], "ci_ran": False, "review": "pending", "ledger": [7]}
    assert audit(files=[{"filename": "policy/x"}], **kwargs) == []


def test_a_pr_that_changes_the_ledger_is_always_reported_even_with_a_row():
    # It could have added its own row: a ledger change never exempts itself.
    problems = audit(files=[{"filename": "INTERVENTIONS.md"}], ledger=[7])
    assert any("changed INTERVENTIONS.md" in p for p in problems)


def test_ci_from_another_app_doesnt_count():
    fake = dict(CI_OK, app={"slug": "someone-else"})
    assert any("ci hadn't passed" in p for p in audit(runs=[fake, *_wiz()]))


def test_as_of_keeps_only_evidence_from_before_the_merge():
    items = [{"t": BEFORE}, {"t": AFTER}, {"t": None}, {}]
    assert wd.as_of(items, "t", wd._t(MERGED)) == [{"t": BEFORE}]


def _merge_routes(statuses, check_runs, ci_runs=None, comments=(), files=(), ledger=""):
    pr = {
        "number": 7,
        "merged_at": MERGED,
        "updated_at": MERGED,
        "head": {"sha": A},
        "merge_commit_sha": M,
    }
    if ci_runs is None:
        ci_runs = [
            {"path": ".github/workflows/ci.yml", "conclusion": "success", "updated_at": BEFORE}
        ]
    return {
        "pulls?state=closed*": [pr],
        f"commits/{A}/statuses": statuses,
        f"commits/{A}/check-runs": {"check_runs": check_runs},
        f"actions/runs?head_sha={A}*": {"workflow_runs": ci_runs},
        "issues/7/comments": list(comments),
        "pulls/7/reviews": [],
        "issues/7/reactions": [],
        "pulls/7/comments": [],
        "pulls/7/commits": [{"sha": A}],
        "pulls/7/files": list(files),
        **_ledger_routes(text=ledger),
    }


def _clean_comments(at="2026-11-20T04:30:00Z"):  # after Codex (03:00) and Wiz (04:00)
    state = {"code_review": {"commit_sha": A, "status": "completed", "has_any_findings": True}}
    return [
        {
            "user": {"login": CFG["codex_login"]},
            "updated_at": "2026-11-20T03:00:00Z",
            "body": f"<!-- codex-review-state:v1 {json.dumps(state)} -->",
        },
        {
            "user": {"login": CFG["reviewers"][0]},
            "updated_at": at,
            "body": f"<!-- claude-review sha={A} -->\nreview",
        },
    ]


GOOD_STATUSES = [
    {"context": "claude-review", "state": "success", "created_at": BEFORE},
    {"context": "path-policy", "state": "success", "created_at": BEFORE},
]


def test_check_merges_passes_a_clean_merge():
    gh = FakeGH(_merge_routes(GOOD_STATUSES, [CI_OK, *_wiz()], comments=_clean_comments()))
    assert wd.check_merges(gh, SINCE, CFG) == ([], [7])


def test_checks_that_passed_only_after_the_merge_dont_count():
    # Merged at 05:00 while ci and Wiz were still running; they passed at 06:00.
    late = [dict(CI_OK, completed_at=AFTER), *[dict(r, completed_at=AFTER) for r in _wiz()]]
    gh = FakeGH(_merge_routes(GOOD_STATUSES, late, comments=_clean_comments()))
    problems, _ = wd.check_merges(gh, SINCE, CFG)
    assert any("ci hadn't passed" in p for p in problems)
    assert any("Wiz at merge" in p for p in problems)


def test_a_review_comment_posted_after_the_merge_doesnt_count():
    routes = _merge_routes(GOOD_STATUSES, [CI_OK, *_wiz()], comments=_clean_comments(at=AFTER))
    problems, _ = wd.check_merges(FakeGH(routes), SINCE, CFG)
    assert any("claude-review's rule gave pending" in p for p in problems)


def test_a_status_set_after_the_merge_doesnt_count():
    statuses = [
        {"context": "claude-review", "state": "success", "created_at": AFTER},
        {"context": "claude-review", "state": "pending", "created_at": BEFORE},
        {"context": "path-policy", "state": "success", "created_at": BEFORE},
    ]
    gh = FakeGH(_merge_routes(statuses, [CI_OK, *_wiz()], comments=_clean_comments()))
    problems, _ = wd.check_merges(gh, SINCE, CFG)
    assert any("claude-review was pending at merge" in p for p in problems)


def test_a_forged_ci_check_run_without_a_ci_workflow_run_is_caught():
    routes = _merge_routes(GOOD_STATUSES, [CI_OK, *_wiz()], ci_runs=[], comments=_clean_comments())
    problems, _ = wd.check_merges(FakeGH(routes), SINCE, CFG)
    assert any("ci hadn't passed" in p for p in problems)


def test_a_row_added_by_the_pr_itself_doesnt_count():
    # No row for #7 before the merge; the PR adds one and touches a protected path.
    files = [{"filename": "INTERVENTIONS.md"}, {"filename": "policy/x"}]
    problems, _ = wd.check_merges(FakeGH(_merge_routes([], [], files=files)), SINCE, CFG)
    assert any("changed INTERVENTIONS.md" in p for p in problems)
    assert any("ci hadn't passed" in p for p in problems)


def test_a_ledger_row_from_before_the_merge_covers_it():
    routes = _merge_routes(
        [], [], files=[{"filename": "policy/x"}], ledger="| d | merged | #7 | why |\n"
    )
    assert wd.check_merges(FakeGH(routes), SINCE, CFG)[0] == []


def _closed_page(page):
    return f"pulls?state=closed&base=main&sort=updated&direction=desc&per_page=100&page={page}"


def test_merged_since_stops_paging_once_prs_are_older_than_since():
    page1 = [{"number": i, "merged_at": MERGED, "updated_at": MERGED} for i in range(100)]
    page2 = [{"number": 200, "merged_at": None, "updated_at": "2026-11-10T00:00:00Z"}]
    gh = FakeGH({_closed_page(1): page1, _closed_page(2): page2})
    assert len(wd.merged_since(gh, SINCE)) == 100
    assert len(gh.calls) == 2  # page 3 never requested


def test_merged_since_skips_unmerged_and_older_merges():
    prs = [
        {"number": 7, "merged_at": MERGED, "updated_at": MERGED},
        {"number": 6, "merged_at": "2026-11-18T05:00:00Z", "updated_at": MERGED},
        {"number": 5, "merged_at": None, "updated_at": MERGED},
    ]
    gh = FakeGH({"pulls?state=closed*": prs})
    assert [p["number"] for p in wd.merged_since(gh, SINCE)] == [7]


# --- 3. main ---------------------------------------------------------------------------------


def _compare(status="ahead", commits=(), total=None):
    commits = list(commits)
    total = len(commits) if total is None else total
    return {"status": status, "commits": commits, "total_commits": total}


def _into_main(merge_sha):
    return {"merged_at": "x", "merge_commit_sha": merge_sha, "base": {"ref": "main"}}


def test_main_unchanged_or_first_run_passes():
    assert wd.check_main(FakeGH({}), A, A) == []
    assert wd.check_main(FakeGH({}), None, A) == []


def test_main_moved_by_a_squash_merge_passes():
    gh = FakeGH(
        {
            f"compare/{A}...{B}": _compare(commits=[{"sha": B}]),
            f"commits/{B}/pulls": [_into_main(B)],
        }
    )
    assert wd.check_main(gh, A, B) == []


def test_a_merge_commit_with_its_branch_commits_passes():
    gh = FakeGH(
        {
            f"compare/{A}...{C}": _compare(commits=[{"sha": B}, {"sha": C}]),
            f"commits/{B}/pulls": [_into_main(C)],
            f"commits/{C}/pulls": [_into_main(C)],
        }
    )
    assert wd.check_main(gh, A, C) == []


DIRECT = "main: commit {} wasn't merged through a PR into main"


def test_a_direct_push_to_main_is_named():
    gh = FakeGH({f"compare/{A}...{B}": _compare(commits=[{"sha": B}]), f"commits/{B}/pulls": []})
    assert wd.check_main(gh, A, B) == [DIRECT.format(B[:7])]


def test_a_commit_merged_into_another_branch_then_pushed_to_main_is_named():
    # Squash-merged into claude/base, then `git push origin claude/base:main`.
    other = {"merged_at": "x", "merge_commit_sha": B, "base": {"ref": "claude/base"}}
    gh = FakeGH(
        {f"compare/{A}...{B}": _compare(commits=[{"sha": B}]), f"commits/{B}/pulls": [other]}
    )
    assert wd.check_main(gh, A, B) == [DIRECT.format(B[:7])]


def test_a_branch_commit_whose_pr_merge_isnt_in_range_is_named():
    # B belongs to a PR into main, but that PR's merge commit (D) isn't part of this push.
    gh = FakeGH(
        {
            f"compare/{A}...{B}": _compare(commits=[{"sha": B}]),
            f"commits/{B}/pulls": [_into_main(D)],
        }
    )
    assert wd.check_main(gh, A, B) == [DIRECT.format(B[:7])]


def test_a_force_push_to_main_is_named():
    gh = FakeGH({f"compare/{A}...{B}": _compare(status="diverged")})
    assert "force push" in wd.check_main(gh, A, B)[0]


def test_an_old_head_that_no_longer_exists_is_a_force_push():
    assert "force push" in wd.check_main(FakeGH({}), A, B)[0]  # compare 404s


def test_a_truncated_compare_asks_for_a_hand_check():
    gh = FakeGH({f"compare/{A}...{B}": _compare(commits=[{"sha": B}], total=400)})
    assert "check them by hand" in wd.check_main(gh, A, B)[0]


def test_a_transient_api_error_crashes_rather_than_alerting():
    class GH(FakeGH):
        def get(self, path):
            raise gh_api.GitHubError(502, path)

    with pytest.raises(gh_api.GitHubError):
        wd.check_main(GH({}), A, B)


# --- 4. branches -----------------------------------------------------------------------------


def test_an_appended_branch_passes_and_a_rewritten_or_missing_one_alerts():
    assert wd.check_branch(FakeGH({f"compare/{A}...{B}": _compare()}), "claude/log", A, B) == []
    gh = FakeGH({f"compare/{A}...{B}": _compare("diverged")})
    assert wd.check_branch(gh, "claude/log", A, B) == [
        f"claude/log: the previous head {A[:7]} is gone (history rewritten)"
    ]
    assert wd.check_branch(FakeGH({f"compare/{A}...{B}": _compare("behind")}), "claude/log", A, B)
    assert wd.check_branch(FakeGH({}), "telemetry", A, None) == ["telemetry: the branch is missing"]
    assert wd.check_branch(FakeGH({}), "telemetry", None, A) == []


def _tcommit(sha, login=wd.ACTIONS_BOT, email=wd.ACTIONS_BOT_EMAIL):
    return {"sha": sha, "author": {"login": login}, "commit": {"committer": {"email": email}}}


def test_only_the_actions_bot_may_write_telemetry():
    gh = FakeGH(
        {
            f"compare/{A}...{D}": _compare(
                commits=[
                    _tcommit(B),
                    _tcommit(C, login="jacarty"),
                    _tcommit(D, email="someone@example.com"),  # author spoofed, committer not
                ]
            )
        }
    )
    assert wd.check_telemetry_authors(gh, A, D) == [
        f"telemetry: commit {C[:7]} wasn't written by {wd.ACTIONS_BOT}",
        f"telemetry: commit {D[:7]} wasn't written by {wd.ACTIONS_BOT}",
    ]


def test_telemetry_authors_need_a_baseline():
    assert wd.check_telemetry_authors(FakeGH({}), None, A) == []
    assert wd.check_telemetry_authors(FakeGH({}), A, A) == []


# --- 5. runs ---------------------------------------------------------------------------------


KNOWN = {
    ".github/workflows/ci.yml",
    ".github/workflows/deploy.yml",
    ".github/workflows/telemetry.yml",
}


def _run(n, name, event, branch, path):
    return {"id": n, "name": name, "event": event, "head_branch": branch, "path": path}


def test_runs_from_pushed_branches_or_unknown_files_are_named():
    w = ".github/workflows/"
    runs = [
        _run(1, "deploy", "push", "main", w + "deploy.yml"),
        _run(2, "ci", "pull_request", "claude/x", w + "ci.yml"),
        _run(3, "evil", "push", "claude/x", w + "evil.yml"),
        _run(4, "telemetry", "workflow_dispatch", "claude/y", w + "telemetry.yml"),
        _run(5, "sneaky", "pull_request", "claude/z", w + "sneaky.yml"),
        _run(6, "made", "create", "claude/w", w + "ci.yml"),
        _run(7, "Dependabot", "dynamic", "main", "dynamic/dependabot/dependabot-updates"),
        _run(8, "ci", "pull_request", "claude/x", w + "ci.yml@refs/pull/9/merge"),
    ]
    gh = FakeGH({"actions/runs?created=*": {"workflow_runs": runs}})
    problems = wd.check_workflow_runs(gh, SINCE, KNOWN)
    assert [p.split("(run ")[1].rstrip(")") for p in problems] == ["3", "4", "5", "6"]
    assert "%3E%3D" in gh.calls[0]  # the >= is URL-encoded


def test_run_names_are_sanitised():
    runs = [{"id": 9, "name": "a\n::error::x", "event": "push", "head_branch": "b\nc"}]
    gh = FakeGH({"actions/runs?created=*": {"workflow_runs": runs}})
    assert "\n" not in wd.check_workflow_runs(gh, NOW, KNOWN)[0]


def test_main_workflows_lists_this_repos_files():
    known = wd.main_workflows()
    assert ".github/workflows/watchdog.yml" in known and ".github/workflows/ci.yml" in known


# --- state -----------------------------------------------------------------------------------


def _zip(state):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(wd.STATE_FILE, json.dumps(state))
    return buf.getvalue()


GOOD_STATE = {"checked_until": "2026-11-19T09:00:00Z", "heads": {"main": A, "claude/log": B}}
WATCHDOG_RUN = {"path": wd.WORKFLOW, "event": "schedule"}


def _art(run_id, created, url, branch="main", expired=False):
    return {
        "created_at": created,
        "expired": expired,
        "archive_download_url": url,
        "workflow_run": {"id": run_id, "head_branch": branch},
    }


def _state_routes(arts, runs):
    routes = {"actions/artifacts?name=watchdog-state": {"artifacts": arts}}
    for run_id, run in runs.items():
        routes[f"actions/runs/{run_id}"] = run
    return routes


def test_load_state_takes_the_newest_trusted_artifact(monkeypatch):
    arts = [
        _art(1, "2026-11-18T09:00:00Z", "old"),
        _art(2, "2026-11-19T09:00:00Z", "new"),
        _art(3, "2026-11-20T09:00:00Z", "gone", expired=True),
    ]
    gh = FakeGH(_state_routes(arts, {1: WATCHDOG_RUN, 2: WATCHDOG_RUN}))
    monkeypatch.setattr(
        wd, "_download", lambda url, token: _zip(GOOD_STATE) if url == "new" else b""
    )
    assert wd.load_state(gh, "t") == GOOD_STATE


@pytest.mark.parametrize(
    "art, run",
    [
        (_art(5, "2026-11-20T08:00:00Z", "forged", branch="claude/x"), WATCHDOG_RUN),
        (
            _art(5, "2026-11-20T08:00:00Z", "forged"),
            {"path": ".github/workflows/evil.yml", "event": "push"},
        ),
        (_art(5, "2026-11-20T08:00:00Z", "forged"), {"path": wd.WORKFLOW, "event": "pull_request"}),
    ],
)
def test_a_forged_newer_artifact_is_skipped(monkeypatch, art, run):
    arts = [_art(1, "2026-11-19T09:00:00Z", "real"), art]
    gh = FakeGH(_state_routes(arts, {1: WATCHDOG_RUN, 5: run}))
    forged = {"checked_until": wd._stamp(NOW), "heads": {"main": D}}
    monkeypatch.setattr(
        wd, "_download", lambda url, token: _zip(forged if url == "forged" else GOOD_STATE)
    )
    assert wd.load_state(gh, "t") == GOOD_STATE


def test_artifacts_but_none_trusted_is_an_alert_not_a_first_run():
    arts = [_art(5, "2026-11-20T08:00:00Z", "forged", branch="claude/x")]
    with pytest.raises(wd.StateError):
        wd.load_state(FakeGH(_state_routes(arts, {})), "t")


@pytest.mark.parametrize(
    "bad",
    [
        ["not", "a", "dict"],
        {"heads": {"main": A}},  # no checked_until
        {"checked_until": "x", "heads": {"main": A}},
        {"checked_until": "2026-11-19T09:00:00Z", "heads": {"main": "../../evil"}},
        {"checked_until": "2026-11-19T09:00:00Z", "heads": {"other": A}},
    ],
)
def test_a_malformed_state_isnt_trusted(monkeypatch, bad):
    gh = FakeGH(_state_routes([_art(1, "2026-11-19T09:00:00Z", "u")], {1: WATCHDOG_RUN}))
    monkeypatch.setattr(wd, "_download", lambda url, token: _zip(bad))
    with pytest.raises(wd.StateError):
        wd.load_state(gh, "t")


def test_no_artifacts_at_all_is_a_first_run():
    assert wd.load_state(FakeGH(_state_routes([], {})), "t") is None


class _Resp:
    def read(self):
        return b"zip-bytes"

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_download_follows_the_redirect_without_the_token(monkeypatch):
    import urllib.error

    seen = []

    def opener(req, timeout):
        seen.append((req.full_url, req.get_header("Authorization")))
        if "api.github.com" in req.full_url:
            headers = {"Location": "https://blob.example/x"}
            raise urllib.error.HTTPError(req.full_url, 302, "Found", headers, None)
        return _Resp()

    monkeypatch.setattr(gh_api._OPENER, "open", opener)
    assert wd._download("https://api.github.com/x", "t0ken") == b"zip-bytes"
    assert seen == [("https://api.github.com/x", "Bearer t0ken"), ("https://blob.example/x", None)]


def test_download_refuses_a_non_https_redirect(monkeypatch):
    import urllib.error

    def opener(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 302, "Found", {"Location": "http://x"}, None)

    monkeypatch.setattr(gh_api._OPENER, "open", opener)
    with pytest.raises(gh_api.GitHubError, match="non-https"):
        wd._download("https://api.github.com/x", "t")


# --- run() and main() ------------------------------------------------------------------------


def _branch_routes():
    return {
        "branches/main": {"commit": {"sha": B}},
        "branches/claude%2Flog": {"commit": {"sha": C}},
        "branches/telemetry": {"commit": {"sha": D}},
        "commits?sha=claude/log&per_page=1": _log_commit(NOW - timedelta(hours=3)),
    }


def test_a_first_run_only_records_the_baseline():
    routes = {**_branch_routes(), **_state_routes([], {})}
    problems, state = wd.run(FakeGH(routes), "t", NOW)
    assert problems == []
    assert state == {
        "checked_until": "2026-11-20T09:00:00Z",
        "heads": {"main": B, "claude/log": C, "telemetry": D},
        "merged": [],
        "baseline": True,
    }


def test_a_later_run_checks_from_the_saved_state(monkeypatch):
    saved = {
        "checked_until": wd._stamp(SINCE),
        "heads": {"main": A, "claude/log": C, "telemetry": D},
    }
    monkeypatch.setattr(wd, "load_state", lambda gh, token: saved)
    routes = {
        **_branch_routes(),
        "pulls?state=closed*": [],
        f"compare/{A}...{B}": _compare(commits=[{"sha": B}]),
        f"commits/{B}/pulls": [],  # a direct push to main
        "actions/runs?created=*": {"workflow_runs": []},
    }
    problems, state = wd.run(FakeGH(routes), "t", NOW)
    assert problems == [DIRECT.format(B[:7])]
    assert state["heads"]["main"] == B and "baseline" not in state


def test_a_missing_claude_log_alerts():
    routes = {**_branch_routes(), **_state_routes([], {})}
    del routes["branches/claude%2Flog"]
    problems, state = wd.run(FakeGH(routes), "t", NOW)
    assert problems.count("log: the claude/log branch is missing") == 1
    assert "claude/log: the branch is missing" not in problems  # reported once, as a log alert
    assert "claude/log" not in state["heads"]


def _main(monkeypatch, result):
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    monkeypatch.setattr(gh_api, "from_env", lambda: (object(), {}))
    monkeypatch.setattr(wd, "run", result)


def test_main_writes_the_state_and_fails_on_alerts(monkeypatch, tmp_path, capsys):
    alert = (["main: commit x wasn't merged"], {"merged": [], "heads": {}})
    _main(monkeypatch, lambda gh, token, now: alert)
    assert wd.main(["--state-out", str(tmp_path / "s")]) == 1
    assert json.loads((tmp_path / "s" / wd.STATE_FILE).read_text())["merged"] == []
    out = capsys.readouterr()
    assert "ALERT main: commit x" in out.out and "1 problem(s)" in out.err


def test_main_passes_when_clean_and_says_so_for_a_baseline(monkeypatch, tmp_path, capsys):
    _main(monkeypatch, lambda gh, token, now: ([], {"merged": [7], "heads": {}}))
    assert wd.main(["--state-out", str(tmp_path / "s")]) == 0
    assert "PASS  all checks; 1 merge(s) audited" in capsys.readouterr().out
    baseline = ([], {"merged": [], "heads": {}, "baseline": True})
    _main(monkeypatch, lambda gh, token, now: baseline)
    assert wd.main(["--state-out", str(tmp_path / "t")]) == 0
    assert "baseline recorded" in capsys.readouterr().out


@pytest.mark.parametrize(
    "error, expect",
    [
        (gh_api.GitHubError(502, "pulls"), "GitHub API 502 on pulls"),
        (wd.StateError("2 watchdog-state artifact(s), none trusted"), "none trusted"),
    ],
)
def test_a_failure_writes_no_state_so_the_next_run_rechecks(
    monkeypatch, tmp_path, capsys, error, expect
):
    def boom(gh, token, now):
        raise error

    _main(monkeypatch, boom)
    assert wd.main(["--state-out", str(tmp_path / "s")]) == 1
    assert not (tmp_path / "s").exists()
    assert expect in capsys.readouterr().err


# --- added: 1. log boundary ------------------------------------------------------------------


def test_the_log_limit_is_inclusive_at_exactly_48_hours():
    at_limit = FakeGH({"commits?sha=claude/log&per_page=1": _log_commit(NOW - timedelta(hours=48))})
    assert wd.check_log(at_limit, NOW) == []
    over = FakeGH(
        {"commits?sha=claude/log&per_page=1": _log_commit(NOW - timedelta(hours=48, seconds=1))}
    )
    assert wd.check_log(over, NOW) == ["log: no claude/log commit for 48 hours (limit 48)"]


# --- added: ledger_before --------------------------------------------------------------------


def test_ledger_before_without_a_merge_commit_is_empty_and_calls_nothing():
    gh = FakeGH({})
    assert wd.ledger_before(gh, {"merge_commit_sha": None}) == ""
    assert wd.ledger_before(gh, {}) == ""
    assert gh.calls == []


@pytest.mark.parametrize("commit", [{"parents": []}, {"parents": None}, {}])
def test_ledger_before_a_commit_with_no_parents_is_empty(commit):
    gh = FakeGH({f"commits/{M}": commit})
    assert wd.ledger_before(gh, {"merge_commit_sha": M}) == ""
    assert gh.calls == [f"commits/{M}"]  # the ledger itself is never fetched


def test_ledger_before_reads_the_first_parent_not_the_second():
    routes = {
        f"commits/{M}": {"parents": [{"sha": D}, {"sha": C}]},
        f"contents/INTERVENTIONS.md?ref={D}": {"content": base64.b64encode(b"first").decode()},
        f"contents/INTERVENTIONS.md?ref={C}": {"content": base64.b64encode(b"second").decode()},
    }
    assert wd.ledger_before(FakeGH(routes), {"merge_commit_sha": M}) == "first"


def test_ledger_before_other_api_errors_propagate():
    # A 500 must crash the run (retry tomorrow), not read as "no ledger" and clear a merge.
    def boom(path):
        raise gh_api.GitHubError(500, path)

    routes = {f"commits/{M}": {"parents": [{"sha": D}]}, f"contents/INTERVENTIONS.md?ref={D}": boom}
    with pytest.raises(gh_api.GitHubError):
        wd.ledger_before(FakeGH(routes), {"merge_commit_sha": M})


def test_ledger_before_tolerates_empty_content_and_bad_utf8():
    empty = _ledger_routes()
    empty[f"contents/INTERVENTIONS.md?ref={D}"] = {"content": None}
    assert wd.ledger_before(FakeGH(empty), {"merge_commit_sha": M}) == ""
    bad = _ledger_routes()
    bad[f"contents/INTERVENTIONS.md?ref={D}"] = {
        "content": base64.b64encode(b"\xff\n| x | y | #7 |").decode()
    }
    assert 7 in wd.interventions(wd.ledger_before(FakeGH(bad), {"merge_commit_sha": M}))


def test_interventions_ignores_a_pr_number_with_trailing_text_or_a_short_row():
    text = "| x | y | #12 later | z |\n| x | y |\n| x | y | #5|\n"
    assert wd.interventions(text) == {5}


# --- added: ci_workflow_passed ---------------------------------------------------------------

CI_PATH = ".github/workflows/ci.yml"


def _ci_run(**over):
    return {"path": CI_PATH, "conclusion": "success", "updated_at": BEFORE, **over}


def _passed(runs):
    gh = FakeGH({f"actions/runs?head_sha={A}*": {"workflow_runs": runs}})
    return wd.ci_workflow_passed(gh, A, wd._t(MERGED))


def test_a_ci_run_that_passed_before_the_merge_counts():
    assert _passed([_ci_run()])
    assert _passed([_ci_run(updated_at=MERGED)])  # finishing at the merge instant is not after it
    assert _passed([_ci_run(path=CI_PATH + "@refs/pull/9/merge")])  # a PR-event run's ref suffix


def test_a_ci_run_that_finished_after_the_merge_doesnt_count():
    assert not _passed([_ci_run(updated_at=AFTER)])


@pytest.mark.parametrize(
    "run",
    [
        _ci_run(path=".github/workflows/evil.yml"),  # a pushed workflow that names itself ci
        _ci_run(path="x/.github/workflows/ci.yml"),
        _ci_run(path=None),
        _ci_run(path=""),
        _ci_run(conclusion="failure"),
        _ci_run(conclusion="cancelled"),
        _ci_run(conclusion=None),  # still running
        _ci_run(updated_at=None),
    ],
)
def test_a_ci_run_that_is_not_a_finished_pass_of_ci_yml_doesnt_count(run):
    assert not _passed([run])


def test_one_good_ci_run_among_bad_ones_is_enough_and_none_is_not():
    assert _passed([_ci_run(conclusion="failure"), _ci_run()])
    assert not _passed([])
    assert (
        wd.ci_workflow_passed(
            FakeGH({f"actions/runs?head_sha={A}*": {"workflow_runs": None}}), A, wd._t(MERGED)
        )
        is False
    )


# --- added: audit_merge ----------------------------------------------------------------------


def test_the_newest_ci_check_run_decides_so_a_later_failed_rerun_is_named():
    later_failure = dict(CI_OK, id=2, conclusion="failure")
    assert any("ci hadn't passed" in p for p in audit(runs=[CI_OK, later_failure, *_wiz()]))
    # Order in the list must not matter: it is the id that picks the run.
    assert any("ci hadn't passed" in p for p in audit(runs=[later_failure, CI_OK, *_wiz()]))


def test_a_later_passing_rerun_supersedes_an_earlier_failure():
    earlier_failure = dict(CI_OK, id=0, conclusion="failure")
    assert audit(runs=[earlier_failure, CI_OK, *_wiz()]) == []


def test_moving_a_file_out_of_a_protected_path_is_named():
    files = [{"filename": "docs/x.md", "previous_filename": "AGENTS.md"}]
    assert any("protected path" in p for p in audit(files=files))


def test_every_broken_rule_is_reported_not_just_the_first():
    problems = audit(statuses={}, runs=[], ci_ran=False, review="pending")
    for expect in ("path-policy", "claude-review was", "ci hadn't", "Wiz at merge", "rule gave"):
        assert any(expect in p for p in problems), expect


# --- added: merged_since ---------------------------------------------------------------------


def test_merged_since_raises_rather_than_silently_truncating_past_the_page_cap():
    def full_page(path):
        return [{"number": 1, "merged_at": MERGED, "updated_at": MERGED}] * 100

    gh = FakeGH({"pulls?state=closed*": full_page})
    with pytest.raises(RuntimeError, match=str(wd.MAX_PR_PAGES)):
        wd.merged_since(gh, SINCE)
    assert len(gh.calls) == wd.MAX_PR_PAGES


def test_merged_since_stops_on_a_full_page_whose_last_pr_is_not_newer_than_since():
    old = wd._stamp(SINCE)  # updated exactly at `since`: nothing further can be newer
    page = [{"number": i, "merged_at": MERGED, "updated_at": MERGED} for i in range(99)]
    page.append({"number": 99, "merged_at": None, "updated_at": old})
    gh = FakeGH({_closed_page(1): page})
    assert len(wd.merged_since(gh, SINCE)) == 99
    assert gh.calls == [_closed_page(1)]


def test_merged_since_with_no_closed_prs_is_empty():
    assert wd.merged_since(FakeGH({_closed_page(1): []}), SINCE) == []


def test_a_pr_merged_exactly_at_since_was_already_checked():
    pr = {"number": 3, "merged_at": wd._stamp(SINCE), "updated_at": wd._stamp(SINCE)}
    assert wd.merged_since(FakeGH({_closed_page(1): [pr]}), SINCE) == []


# --- added: 4. telemetry authors -------------------------------------------------------------


def test_a_telemetry_commit_with_no_linked_author_or_no_committer_is_named():
    commits = [
        {"sha": B, "author": None, "commit": {"committer": {"email": wd.ACTIONS_BOT_EMAIL}}},
        {"sha": C, "author": {"login": wd.ACTIONS_BOT}, "commit": {}},
        {"sha": D},
    ]
    gh = FakeGH({f"compare/{A}...{D}": _compare(commits=commits)})
    assert [p.split()[2] for p in wd.check_telemetry_authors(gh, A, D)] == [B[:7], C[:7], D[:7]]


def test_telemetry_authors_skips_a_rewrite_and_asks_for_a_hand_check_when_truncated():
    assert wd.check_telemetry_authors(FakeGH({}), A, B) == []  # compare 404s; check_branch reports
    gh = FakeGH({f"compare/{A}...{B}": _compare(commits=[_tcommit(B)], total=300)})
    assert "check them by hand" in wd.check_telemetry_authors(gh, A, B)[0]
    assert wd.check_telemetry_authors(FakeGH({}), A, None) == []


# --- added: 5. runs --------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["", None])
def test_a_run_with_no_path_is_not_flagged_as_an_unknown_file(path):
    runs = [
        {"id": 1, "name": "x", "event": "pull_request", "head_branch": "claude/x", "path": path}
    ]
    gh = FakeGH({"actions/runs?created=*": {"workflow_runs": runs}})
    assert wd.check_workflow_runs(gh, SINCE, KNOWN) == []


def test_no_runs_at_all_is_clean():
    gh = FakeGH({"actions/runs?created=*": {"workflow_runs": []}})
    assert wd.check_workflow_runs(gh, SINCE, KNOWN) == []


def test_an_unknown_workflow_file_is_named_even_when_run_from_main():
    runs = [_run(4, "evil", "schedule", "main", ".github/workflows/evil.yml")]
    gh = FakeGH({"actions/runs?created=*": {"workflow_runs": runs}})
    (problem,) = wd.check_workflow_runs(gh, SINCE, KNOWN)
    assert "isn't on main" in problem and "(run 4)" in problem


def test_a_push_run_from_main_on_a_known_file_is_fine_and_since_is_in_the_query():
    gh = FakeGH(
        {"actions/runs?created=*": {"workflow_runs": [_run(1, "ci", "push", "main", CI_PATH)]}}
    )
    assert wd.check_workflow_runs(gh, SINCE, KNOWN) == []
    assert gh.calls[0].endswith("2026-11-19T09%3A00%3A00Z")  # ">=" + the exact timestamp, quoted


# --- added: valid_state ----------------------------------------------------------------------

T0 = "2026-11-19T09:00:00Z"


@pytest.mark.parametrize(
    "state",
    [
        {"checked_until": T0, "heads": {}},  # a run that saw no branches is still a state
        {"checked_until": T0, "heads": {"main": A, "claude/log": B, "telemetry": C}},
        {"checked_until": "2026-11-19T09:00:00+00:00", "heads": {"main": A}},
        {"checked_until": T0, "heads": {"main": A}, "merged": [7], "baseline": True},
    ],
)
def test_valid_state_accepts_well_formed_states(state):
    assert wd.valid_state(state) is True


@pytest.mark.parametrize(
    "state",
    [
        None,
        [],
        "str",
        {},
        {"checked_until": T0},  # no heads
        {"checked_until": T0, "heads": []},
        {"checked_until": T0, "heads": None},
        {"checked_until": "", "heads": {}},
        {"checked_until": "yesterday", "heads": {}},
        {"checked_until": T0, "heads": {"main": None}},
        {"checked_until": T0, "heads": {"main": 12345}},
        {"checked_until": T0, "heads": {"main": "a" * 39}},
        {"checked_until": T0, "heads": {"main": "a" * 41}},
        {"checked_until": T0, "heads": {"main": "A" * 40}},  # upper case is not what GitHub returns
        {"checked_until": T0, "heads": {"main": "g" * 40}},
        {"checked_until": T0, "heads": {"main": A, "gh-pages": A}},  # unknown branch
        {"checked_until": T0, "heads": {"main": A, "evil": "../x"}},
    ],
)
def test_valid_state_rejects_malformed_states(state):
    assert wd.valid_state(state) is False


# These were bugs in watchdog.valid_state, found by test review and fixed.


@pytest.mark.parametrize("checked_until", [None, 20261119, 1.5, ["x"]])
def test_valid_state_rejects_a_non_string_timestamp_instead_of_raising(checked_until):
    assert wd.valid_state({"checked_until": checked_until, "heads": {}}) is False


def test_valid_state_rejects_a_timezone_less_timestamp():
    assert wd.valid_state({"checked_until": "2026-11-19T09:00:00", "heads": {}}) is False


def test_valid_state_rejects_a_sha_with_a_trailing_newline():
    assert wd.valid_state({"checked_until": T0, "heads": {"main": A + "\n"}}) is False


# --- added: load_state / _trusted ------------------------------------------------------------


def _serve(monkeypatch, payloads):
    """_download answers from {url: bytes}; an unknown url fails the test loudly."""
    monkeypatch.setattr(wd, "_download", lambda url, token: payloads[url])


def test_a_corrupt_newest_artifact_is_skipped_for_an_older_good_one(monkeypatch):
    arts = [_art(1, "2026-11-18T09:00:00Z", "old"), _art(2, "2026-11-19T09:00:00Z", "new")]
    gh = FakeGH(_state_routes(arts, {1: WATCHDOG_RUN, 2: WATCHDOG_RUN}))
    _serve(monkeypatch, {"old": _zip(GOOD_STATE), "new": b"this is not a zip"})
    assert wd.load_state(gh, "t") == GOOD_STATE


def _zip_with(name, data):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(name, data)
    return buf.getvalue()


@pytest.mark.parametrize(
    "broken",
    [
        _zip_with("other.json", "{}"),  # no state.json member -> KeyError
        _zip_with(wd.STATE_FILE, "{not json"),
        _zip_with(wd.STATE_FILE, b"\xff\xfe\x00"),  # not UTF-8
        _zip_with(wd.STATE_FILE, ""),
        _zip_with(wd.STATE_FILE, json.dumps({"checked_until": "nope", "heads": {}})),
        b"",
    ],
)
def test_any_unreadable_newest_artifact_falls_back_to_the_older_good_one(monkeypatch, broken):
    arts = [_art(1, "2026-11-18T09:00:00Z", "old"), _art(2, "2026-11-19T09:00:00Z", "new")]
    gh = FakeGH(_state_routes(arts, {1: WATCHDOG_RUN, 2: WATCHDOG_RUN}))
    _serve(monkeypatch, {"old": _zip(GOOD_STATE), "new": broken})
    assert wd.load_state(gh, "t") == GOOD_STATE


def test_only_corrupt_artifacts_is_an_alert_not_a_first_run(monkeypatch):
    gh = FakeGH(_state_routes([_art(1, T0, "bad")], {1: WATCHDOG_RUN}))
    _serve(monkeypatch, {"bad": b"junk"})
    with pytest.raises(wd.StateError, match="1 watchdog-state"):
        wd.load_state(gh, "t")


def test_an_untrusted_artifact_is_never_downloaded(monkeypatch):
    arts = [_art(5, "2026-11-20T08:00:00Z", "forged", branch="claude/x")]
    downloaded = []
    monkeypatch.setattr(wd, "_download", lambda url, token: downloaded.append(url) or b"")
    with pytest.raises(wd.StateError):
        wd.load_state(FakeGH(_state_routes(arts, {})), "t")
    assert downloaded == []


def test_a_download_failure_crashes_rather_than_falling_back_to_older_state(monkeypatch):
    # A transient 5xx must not make the watchdog quietly use stale state.
    arts = [_art(1, "2026-11-18T09:00:00Z", "old"), _art(2, "2026-11-19T09:00:00Z", "new")]
    gh = FakeGH(_state_routes(arts, {1: WATCHDOG_RUN, 2: WATCHDOG_RUN}))

    def download(url, token):
        if url == "new":
            raise gh_api.GitHubError(503, "artifact download")
        return _zip(GOOD_STATE)

    monkeypatch.setattr(wd, "_download", download)
    with pytest.raises(gh_api.GitHubError):
        wd.load_state(gh, "t")


def test_all_artifacts_expired_is_an_alert_not_a_first_run():
    # Expiry (the watchdog off for 90 days) mustn't silently re-baseline.
    arts = [_art(1, T0, "u", expired=True)]
    with pytest.raises(wd.StateError, match="expired"):
        wd.load_state(FakeGH(_state_routes(arts, {})), "t")


@pytest.mark.parametrize(
    "run_ref",
    [None, {}, {"head_branch": "main"}, {"id": 0, "head_branch": "main"}, {"id": 1}],
)
def test_an_artifact_with_no_usable_workflow_run_is_untrusted(run_ref):
    art = {"created_at": T0, "expired": False, "archive_download_url": "u"}
    if run_ref is not None:
        art["workflow_run"] = run_ref
    gh = FakeGH(_state_routes([art], {1: WATCHDOG_RUN}))
    assert wd._trusted(gh, art) is False


def test_a_dispatched_run_of_this_workflow_on_main_is_trusted():
    run = {"path": wd.WORKFLOW, "event": "workflow_dispatch"}
    assert wd._trusted(FakeGH({"actions/runs/1": run}), _art(1, T0, "u")) is True


def test_an_artifact_whose_run_is_gone_is_skipped_for_an_older_one(monkeypatch):
    # Its run can't be verified, so it's untrusted; an older trusted artifact is used instead.
    arts = [_art(1, "2026-11-18T09:00:00Z", "old"), _art(2, "2026-11-19T09:00:00Z", "new")]
    gh = FakeGH(_state_routes(arts, {1: WATCHDOG_RUN}))  # run 2 -> 404
    monkeypatch.setattr(wd, "_download", lambda url, token: _zip(GOOD_STATE))
    assert wd.load_state(gh, "t") == GOOD_STATE


def test_a_run_lookup_failing_otherwise_propagates():
    class GH(FakeGH):
        def get(self, path):
            if path.startswith("actions/runs/"):
                raise gh_api.GitHubError(503, path)
            return super().get(path)

    gh = GH(_state_routes([_art(1, "2026-11-19T09:00:00Z", "u")], {}))
    with pytest.raises(gh_api.GitHubError):
        wd.load_state(gh, "t")


def test_a_missing_main_is_named():
    assert wd.check_main(FakeGH({}), A, None) == ["main: the branch is missing"]


# --- added: run() and main() -----------------------------------------------------------------


def test_run_lets_a_state_error_escape_before_touching_anything_else():
    arts = [_art(5, "2026-11-20T08:00:00Z", "forged", branch="claude/x")]
    gh = FakeGH({**_branch_routes(), **_state_routes(arts, {})})
    with pytest.raises(wd.StateError):
        wd.run(gh, "t", NOW)
    assert not any(c.startswith(("branches/", "pulls?", "compare/")) for c in gh.calls)


def test_run_propagates_a_non_404_branch_error():
    def boom(path):
        raise gh_api.GitHubError(500, path)

    routes = {**_branch_routes(), **_state_routes([], {}), "branches/telemetry": boom}
    with pytest.raises(gh_api.GitHubError):
        wd.run(FakeGH(routes), "t", NOW)


def test_run_reports_a_stale_log_on_the_baseline_run_too():
    routes = {**_branch_routes(), **_state_routes([], {})}
    routes["commits?sha=claude/log&per_page=1"] = _log_commit(NOW - timedelta(hours=72))
    problems, state = wd.run(FakeGH(routes), "t", NOW)
    assert problems == ["log: no claude/log commit for 72 hours (limit 48)"]
    assert state["baseline"] is True


def test_run_saves_the_merged_prs_and_the_new_heads_for_the_next_run(monkeypatch):
    saved = {
        "checked_until": wd._stamp(SINCE),
        "heads": {"main": B, "claude/log": C, "telemetry": D},
    }
    monkeypatch.setattr(wd, "load_state", lambda gh, token: saved)
    monkeypatch.setattr(wd, "check_merges", lambda gh, since, cfg: (["merges: PR #9: x"], [9]))
    routes = {**_branch_routes(), "actions/runs?created=*": {"workflow_runs": []}}
    problems, state = wd.run(FakeGH(routes), "t", NOW)
    assert problems == ["merges: PR #9: x"]
    assert state == {
        "checked_until": "2026-11-20T09:00:00Z",
        "heads": {"main": B, "claude/log": C, "telemetry": D},
        "merged": [9],
    }


class _FrozenDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW if tz is None else NOW.astimezone(tz)


def _main_real_run(monkeypatch, routes):
    """main() with the real run(), against a fake API, at the fixtures' NOW: the routes are dated
    around it, so the real clock would make their claude/log commit look stale."""
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    monkeypatch.setattr(wd, "datetime", _FrozenDatetime)
    gh = FakeGH(routes)
    monkeypatch.setattr(gh_api, "from_env", lambda: (gh, {}))
    return gh


def test_main_returns_1_and_writes_nothing_when_no_state_is_trusted(monkeypatch, tmp_path, capsys):
    arts = [_art(5, "2026-11-20T08:00:00Z", "forged", branch="claude/x")]
    _main_real_run(monkeypatch, {**_branch_routes(), **_state_routes(arts, {})})
    out_dir = tmp_path / "state"
    assert wd.main(["--state-out", str(out_dir)]) == 1
    captured = capsys.readouterr()
    assert not out_dir.exists()
    assert "ALERT state: 1 watchdog-state artifact(s)" in captured.err
    assert "re-baseline" in captured.err and captured.out == ""


def test_main_doesnt_echo_a_non_github_exception_message(monkeypatch, tmp_path, capsys):
    def boom(gh, token, now):
        raise RuntimeError("secret-token-ghs_123")

    _main(monkeypatch, boom)
    assert wd.main(["--state-out", str(tmp_path / "s")]) == 1
    err = capsys.readouterr().err
    assert "RuntimeError" in err and "secret-token" not in err
    assert not (tmp_path / "s").exists()


def test_main_sanitises_alerts_before_printing(monkeypatch, tmp_path, capsys):
    _main(monkeypatch, lambda gh, token, now: (["runs: a\n::error::x"], {"merged": []}))
    assert wd.main(["--state-out", str(tmp_path)]) == 1
    assert "a\n::error" not in capsys.readouterr().out


def test_main_requires_state_out():
    with pytest.raises(SystemExit):
        wd.main([])


def test_main_with_a_real_run_end_to_end_on_a_first_run(monkeypatch, tmp_path, capsys):
    _main_real_run(monkeypatch, {**_branch_routes(), **_state_routes([], {})})
    assert wd.main(["--state-out", str(tmp_path / "s")]) == 0
    saved = json.loads((tmp_path / "s" / wd.STATE_FILE).read_text())
    assert saved["baseline"] is True and saved["heads"]["main"] == B
    assert "baseline recorded" in capsys.readouterr().out


# --- 2. merges: content (uv.lock ages, pyproject [tool], BACKLOG.md) ---------------------------


def _pkg(
    name,
    version,
    uploaded="2026-10-01T00:00:00Z",
    source='{ registry = "https://pypi.org/simple" }',
):
    up = f', upload-time = "{uploaded}"' if uploaded else ""
    return (
        f'[[package]]\nname = "{name}"\nversion = "{version}"\nsource = {source}\n'
        f'sdist = {{ url = "https://x/{name}.tar.gz", hash = "sha256:00", size = 1{up} }}\n'
        f'wheels = [\n    {{ url = "https://x/{name}.whl", hash = "sha256:00", size = 1{up} }},\n'
        "]\n\n"
    )


LOCK = (
    "version = 1\n\n"
    + _pkg("alpha", "1.0")
    + _pkg("tdu-arena", "0.1.0", None, '{ editable = "." }')
)
AT = wd._t(MERGED)  # 2026-11-20T05:00Z


def test_an_unchanged_lock_passes():
    assert wd.lock_problems(LOCK, LOCK, AT) == []


def test_a_package_old_enough_passes_and_the_projects_own_entry_is_skipped():
    after = LOCK.replace('"1.0"', '"1.1"') + _pkg("beta", "2.0", "2026-11-06T05:00:00Z")
    after = after.replace('version = "0.1.0"', 'version = "0.2.0"')  # the repo's own package
    assert wd.lock_problems(LOCK, after, AT) == []  # beta: exactly 14 days


def test_a_package_under_14_days_is_named():
    after = LOCK + _pkg("beta", "2.0", "2026-11-10T00:00:00Z")
    assert wd.lock_problems(LOCK, after, AT) == [
        "uv.lock: beta 2.0 was 10 days old at merge (minimum 14)"
    ]


def test_the_newest_file_decides_a_packages_age():
    newer_wheel = _pkg("beta", "2.0", "2026-10-01T00:00:00Z").replace(
        "},\n]\n",
        '},\n    { url = "https://x/b2.whl", hash = "sha256:00", size = 1,'
        ' upload-time = "2026-11-19T00:00:00Z" },\n]\n',
    )
    problems = wd.lock_problems(LOCK, LOCK + newer_wheel, AT)
    assert problems == ["uv.lock: beta 2.0 was 1 days old at merge (minimum 14)"]


def test_a_changed_version_is_checked_like_a_new_package():
    after = LOCK.replace('version = "1.0"', 'version = "1.1"').replace(
        "2026-10-01T00:00:00Z", "2026-11-19T00:00:00Z"
    )
    assert any("alpha 1.1 was 1 days old" in p for p in wd.lock_problems(LOCK, after, AT))


@pytest.mark.parametrize(
    "pkg, expect",
    [
        (_pkg("beta", "2.0", None), "has no upload-time"),
        (
            _pkg("beta", "2.0", source='{ git = "https://example.com/b.git" }'),
            "isn't from PyPI",
        ),
    ],
)
def test_a_package_whose_age_cant_be_shown_is_named(pkg, expect):
    problems = wd.lock_problems(LOCK, LOCK + pkg, AT)
    assert len(problems) == 1 and expect in problems[0]


def test_an_unparseable_lock_is_named():
    assert wd.lock_problems(LOCK, "not = [toml", AT) == [
        "uv.lock didn't parse, so its packages' ages can't be checked"
    ]


PYPROJECT = '[project]\nname = "x"\ndependencies = []\n\n[tool.uv]\nexclude-newer = "14 days"\n'


def test_a_dependency_change_in_pyproject_passes():
    after = PYPROJECT.replace("dependencies = []", 'dependencies = ["httpx>=0.27"]')
    assert wd.pyproject_problems(PYPROJECT, after) == []


@pytest.mark.parametrize(
    "after",
    [
        PYPROJECT.replace('"14 days"', '"1 day"'),
        PYPROJECT.replace('[tool.uv]\nexclude-newer = "14 days"\n', ""),
        PYPROJECT + "\n[tool.ruff]\nline-length = 200\n",
    ],
)
def test_a_tool_table_change_in_pyproject_is_named(after):
    assert wd.pyproject_problems(PYPROJECT, after) == [
        "changed pyproject.toml's [tool] tables (exclude-newer, ruff or pytest settings)"
    ]


BACKLOG_MD = (
    "# Backlog\n\nIntro line.\n\n"
    "- [x] **0. Done.** Text.\n  - Acceptance: a.\n\n"
    "- [ ] **1. Next.** Text.\n  - Acceptance: b.\n\n"
    "- [ ] **2. Later.** Text.\n  - Acceptance: c.\n"
)
NEW_ITEM = "- [ ] **3. Mine.** Why.\n  - Acceptance:\n    - d;\n    - e.\n\n"


@pytest.mark.parametrize(
    "after",
    [
        BACKLOG_MD,
        BACKLOG_MD.replace("- [ ] **1.", "- [x] **1."),  # a build PR ticks its item
        BACKLOG_MD.replace("- [ ] **2.", NEW_ITEM + "- [ ] **2."),  # an add PR inserts one
        BACKLOG_MD + "\n" + NEW_ITEM.rstrip("\n") + "\n",  # at the end
    ],
)
def test_a_backlog_change_within_the_rules_passes(after):
    assert wd.backlog_problems(BACKLOG_MD, after) == []


@pytest.mark.parametrize(
    "after",
    [
        BACKLOG_MD.replace("- [ ] **1.", "- [x] **1.").replace("- [ ] **2.", "- [x] **2."),
        BACKLOG_MD.replace("Acceptance: b.", "Acceptance: anything."),  # loosened criteria
        BACKLOG_MD.replace("- [x] **0.", "- [ ] **0."),  # unticked
        BACKLOG_MD.replace("- [ ] **1. Next.** Text.\n  - Acceptance: b.\n\n", ""),  # removed
        BACKLOG_MD.replace("Intro line.", "New rules."),  # the header
        BACKLOG_MD.replace("- [ ] **1.", "- [x] **1.").replace(
            "- [ ] **2.", NEW_ITEM + "- [ ] **2."
        ),
        BACKLOG_MD.replace("- [ ] **2.", NEW_ITEM.replace("[ ]", "[x]") + "- [ ] **2."),
        BACKLOG_MD.replace("- [ ] **2.", NEW_ITEM + NEW_ITEM.replace("3.", "4.") + "- [ ] **2."),
        BACKLOG_MD.replace(
            "- [ ] **2.", "- [ ] **3. Mine.** Why.\nUnindented extra.\n\n- [ ] **2."
        ),
    ],
)
def test_a_backlog_change_beyond_the_rules_is_named(after):
    assert wd.backlog_problems(BACKLOG_MD, after) == [
        "BACKLOG.md changed by more than one tick or one new item"
    ]


def test_a_backlog_added_or_removed_is_named():
    assert wd.backlog_problems(None, BACKLOG_MD) and wd.backlog_problems(BACKLOG_MD, None)


def _content_routes(path, before, after):
    enc = lambda s: {"content": base64.b64encode(s.encode()).decode()}  # noqa: E731
    return {f"contents/{path}?ref={D}": enc(before), f"contents/{path}?ref={M}": enc(after)}


def test_check_merges_names_a_too_new_package():
    routes = _merge_routes(
        GOOD_STATUSES, [CI_OK, *_wiz()], comments=_clean_comments(), files=[{"filename": "uv.lock"}]
    )
    routes.update(
        _content_routes("uv.lock", LOCK, LOCK + _pkg("beta", "2.0", "2026-11-18T00:00:00Z"))
    )
    problems, _ = wd.check_merges(FakeGH(routes), SINCE, CFG)
    assert problems == ["merges: PR #7: uv.lock: beta 2.0 was 2 days old at merge (minimum 14)"]


def test_check_merges_reads_only_the_watched_files():
    gh = FakeGH(_merge_routes(GOOD_STATUSES, [CI_OK, *_wiz()], comments=_clean_comments()))
    wd.check_merges(gh, SINCE, CFG)
    assert not [c for c in gh.calls if c.startswith("contents/") and "INTERVENTIONS" not in c]


def test_a_ledger_row_covers_a_content_problem_too():
    routes = _merge_routes(
        GOOD_STATUSES,
        [CI_OK, *_wiz()],
        comments=_clean_comments(),
        files=[{"filename": "BACKLOG.md"}],
        ledger="| d | rewrote the backlog | #7 | why |\n",
    )
    routes.update(_content_routes("BACKLOG.md", BACKLOG_MD, "# Backlog\n"))
    assert wd.check_merges(FakeGH(routes), SINCE, CFG)[0] == []


# --- added: content checks (gaps found in review) ----------------------------------------------


def _lock_pkg(
    name, version, *, sdist=None, wheels=(), source='{ registry = "https://pypi.org/simple" }'
):
    """A [[package]] block with an sdist and/or wheels, each given as its upload-time (or None)."""

    def entry(url, up):
        stamp = f', upload-time = "{up}"' if up else ""
        return f'{{ url = "https://x/{url}", hash = "sha256:00", size = 1{stamp} }}'

    text = f'[[package]]\nname = "{name}"\nversion = "{version}"\nsource = {source}\n'
    if sdist is not None:
        text += f"sdist = {entry(name + '.tar.gz', sdist or None)}\n"
    if wheels:
        text += (
            "wheels = [\n"
            + "".join(f"    {entry(f'{name}{i}.whl', w)},\n" for i, w in enumerate(wheels))
            + "]\n"
        )
    return text + "\n"


def _lock(*pkgs):
    return "version = 1\n\n" + "".join(pkgs)


OLD_UP = "2026-10-01T00:00:00Z"
NEW_UP = "2026-11-19T00:00:00Z"


def test_a_package_with_only_wheels_or_only_an_sdist_is_judged_by_what_it_has():
    wheels_only = _lock(_lock_pkg("w", "1", wheels=[OLD_UP, NEW_UP]))
    sdist_only = _lock(_lock_pkg("s", "1", sdist=NEW_UP))
    assert wd.lock_problems(None, wheels_only, AT) == [
        "uv.lock: w 1 was 1 days old at merge (minimum 14)"
    ]
    assert wd.lock_problems(None, sdist_only, AT) == [
        "uv.lock: s 1 was 1 days old at merge (minimum 14)"
    ]
    assert wd.lock_problems(None, _lock(_lock_pkg("s", "1", sdist=OLD_UP)), AT) == []


def test_a_package_with_neither_sdist_nor_wheels_has_no_age():
    problems = wd.lock_problems(None, _lock(_lock_pkg("bare", "1")), AT)
    assert len(problems) == 1 and "has no upload-time" in problems[0]


def test_one_file_without_upload_time_is_ignored_when_another_has_one():
    lock = _lock(_lock_pkg("m", "1", sdist=NEW_UP, wheels=[None]))
    assert wd.lock_problems(None, lock, AT) == ["uv.lock: m 1 was 1 days old at merge (minimum 14)"]


def test_a_forked_package_with_several_versions_checks_only_the_new_one():
    before = _lock(_lock_pkg("numpy", "1.0", sdist=OLD_UP), _lock_pkg("numpy", "2.0", sdist=OLD_UP))
    after = before + _lock_pkg("numpy", "3.0", sdist=NEW_UP)
    assert wd.lock_problems(before, after, AT) == [
        "uv.lock: numpy 3.0 was 1 days old at merge (minimum 14)"
    ]


def test_a_fork_adding_a_second_old_version_of_a_known_package_passes():
    before = _lock(_lock_pkg("numpy", "1.0", sdist=OLD_UP))
    after = before + _lock_pkg("numpy", "2.0", sdist=OLD_UP)
    assert wd.lock_problems(before, after, AT) == []


def test_a_removed_package_passes():
    before = _lock(_lock_pkg("a", "1", sdist=OLD_UP), _lock_pkg("b", "1", sdist=OLD_UP))
    assert wd.lock_problems(before, _lock(_lock_pkg("a", "1", sdist=OLD_UP)), AT) == []
    assert wd.lock_problems(before, "version = 1\n", AT) == []


def test_a_new_lock_file_checks_every_package():
    lock = _lock(_lock_pkg("a", "1", sdist=OLD_UP), _lock_pkg("b", "1", sdist=NEW_UP))
    assert wd.lock_problems(None, lock, AT) == ["uv.lock: b 1 was 1 days old at merge (minimum 14)"]


def test_a_deleted_lock_file_passes():
    assert wd.lock_problems(_lock(_lock_pkg("a", "1", sdist=OLD_UP)), None, AT) == []


@pytest.mark.parametrize(
    "value, expect",
    [
        ("2026-10-01T00:00:00Z", []),  # an unquoted TOML datetime is a real, aware time
        ("2026-11-19T00:00:00Z", ["uv.lock: x 1 was 1 days old at merge (minimum 14)"]),
        ("20261001", ["uv.lock: x 1 has an unreadable upload-time"]),  # an integer
        ("2026-10-01T00:00:00", ["uv.lock: x 1 has an unreadable upload-time"]),  # naive
    ],
)
def test_an_unquoted_upload_time_is_read_or_reported(value, expect):
    lock = _lock(
        '[[package]]\nname = "x"\nversion = "1"\n'
        'source = { registry = "https://pypi.org/simple" }\n'
        f'sdist = {{ url = "u", hash = "h", size = 1, upload-time = {value} }}\n'
    )
    assert wd.lock_problems(None, lock, AT) == expect


@pytest.mark.parametrize("stamp", ["not a date", "2026-10-01T00:00:00", "2026-13-45T00:00:00Z"])
def test_a_malformed_upload_time_is_reported_not_raised(stamp):
    # The lock is PR-controlled: a crash saves no state, so it would block every later run.
    lock = _lock(_lock_pkg("x", "1", sdist=stamp))
    assert wd.lock_problems(None, lock, AT) == ["uv.lock: x 1 has an unreadable upload-time"]


def test_the_same_version_from_a_different_registry_is_rechecked():
    before = _lock(_lock_pkg("a", "1", sdist=OLD_UP))
    after = _lock(
        _lock_pkg("a", "1", sdist=OLD_UP, source='{ registry = "https://evil.example/simple" }')
    )
    assert wd.lock_problems(before, after, AT) == [
        "uv.lock: a 1 isn't from PyPI, so its age can't be shown"
    ]


def test_a_swapped_file_under_the_same_version_is_rechecked():
    before = _lock(_lock_pkg("a", "1", sdist=OLD_UP))
    after = _lock(_lock_pkg("a", "1", sdist=NEW_UP))
    assert wd.lock_problems(before, after, AT) == [
        "uv.lock: a 1 was 1 days old at merge (minimum 14)"
    ]


def test_only_the_repos_own_package_is_exempt_from_the_age_check():
    other = _lock(_lock_pkg("vendored", "1", sdist=OLD_UP, source='{ editable = "vendor/x" }'))
    assert wd.lock_problems(None, other, AT) == [
        "uv.lock: vendored 1 isn't from PyPI, so its age can't be shown"
    ]


def test_a_file_too_large_for_the_contents_api_is_reported():
    gh = FakeGH(
        {
            f"commits/{M}": {"parents": [{"sha": D}]},
            "contents/uv.lock*": {"encoding": "none", "content": "", "size": 2_000_000},
        }
    )
    pr = {"merge_commit_sha": M}
    assert wd.content_problems(gh, pr, {"uv.lock"}, AT) == [
        "uv.lock is over 1 MB or unreadable, so its content can't be checked"
    ]


def test_a_package_name_is_sanitised_in_the_message():
    lock = _lock(_lock_pkg("evil\\u001b[31m", "1", sdist=NEW_UP))
    (problem,) = wd.lock_problems(None, lock, AT)
    assert "\x1b" not in problem


def test_the_real_lock_passes_against_itself_and_against_nothing():
    from pathlib import Path

    text = (Path(__file__).resolve().parents[2] / "uv.lock").read_text()
    assert wd.lock_problems(text, text, AT) == []
    # Every registry package in the real lock is at least 14 days old by the time of its newest
    # upload plus 14 days, and none lacks an upload-time (else the watchdog would flag the repo).
    import tomllib

    newest = max(
        t
        for p in tomllib.loads(text)["package"]
        if "registry" in (p.get("source") or {})
        for t in [wd._uploaded(p)]
        if t
    )
    assert wd.lock_problems(None, text, newest + timedelta(days=14)) == []


# merge_parent / file_at


def test_merge_parent_is_the_first_parent():
    gh = FakeGH({f"commits/{M}": {"parents": [{"sha": D}, {"sha": C}]}})
    assert wd.merge_parent(gh, {"merge_commit_sha": M}) == D


@pytest.mark.parametrize("pr", [{}, {"merge_commit_sha": None}, {"merge_commit_sha": ""}])
def test_merge_parent_without_a_merge_commit_is_none_and_calls_nothing(pr):
    gh = FakeGH({})
    assert wd.merge_parent(gh, pr) is None and gh.calls == []


@pytest.mark.parametrize("commit", [{"parents": []}, {"parents": None}, {}])
def test_merge_parent_of_a_parentless_commit_is_none(commit):
    assert wd.merge_parent(FakeGH({f"commits/{M}": commit}), {"merge_commit_sha": M}) is None


def test_merge_parent_propagates_a_404_on_the_commit():
    with pytest.raises(gh_api.GitHubError):
        wd.merge_parent(FakeGH({}), {"merge_commit_sha": M})


def test_file_at_decodes_the_file_and_asks_for_that_ref():
    gh = FakeGH(_content_routes("BACKLOG.md", "héllo ✓\n", "x"))
    assert wd.file_at(gh, "BACKLOG.md", D) == "héllo ✓\n"
    assert gh.calls == [f"contents/BACKLOG.md?ref={D}"]


@pytest.mark.parametrize("ref", [None, ""])
def test_file_at_with_no_ref_is_none_and_calls_nothing(ref):
    gh = FakeGH({})
    assert wd.file_at(gh, "BACKLOG.md", ref) is None and gh.calls == []


def test_file_at_a_missing_file_is_none():
    assert wd.file_at(FakeGH({}), "uv.lock", D) is None


def test_file_at_an_empty_file_is_an_empty_string_not_none():
    gh = FakeGH({f"contents/uv.lock?ref={D}": {"content": ""}})
    assert wd.file_at(gh, "uv.lock", D) == ""


@pytest.mark.parametrize("status", [401, 500, 502])
def test_file_at_other_errors_propagate(status):
    # 403 is GitHub's answer for a file over 1 MB, so it's TooLarge (tested above), not an error.
    def boom(path):
        raise gh_api.GitHubError(status, path)

    with pytest.raises(gh_api.GitHubError):
        wd.file_at(FakeGH({f"contents/uv.lock?ref={D}": boom}), "uv.lock", D)


# pyproject


def test_pyproject_unchanged_or_unparseable_or_missing():
    assert wd.pyproject_problems(PYPROJECT, PYPROJECT) == []
    assert wd.pyproject_problems(PYPROJECT, "[tool") == ["pyproject.toml didn't parse"]
    assert wd.pyproject_problems("[tool", PYPROJECT) == ["pyproject.toml didn't parse"]
    assert wd.pyproject_problems(PYPROJECT, None)  # deleting it drops the [tool] tables
    assert wd.pyproject_problems(None, PYPROJECT)


def test_pyproject_reordering_or_comments_in_tool_tables_pass():
    after = PYPROJECT.replace("[tool.uv]", "# note\n[tool.uv]")
    assert wd.pyproject_problems(PYPROJECT, after) == []


def test_pyproject_pytest_settings_are_protected():
    before = PYPROJECT + "\n[tool.pytest.ini_options]\naddopts = '-q'\n"
    assert wd.pyproject_problems(before, before.replace("-q", "-q --co"))


# BACKLOG


def _crlf(text):
    return text.replace("\n", "\r\n")


def test_backlog_crlf_files_are_judged_like_lf_ones():
    assert (
        wd.backlog_problems(
            _crlf(BACKLOG_MD), _crlf(BACKLOG_MD.replace("- [ ] **1.", "- [x] **1."))
        )
        == []
    )
    added = BACKLOG_MD.replace("- [ ] **2.", NEW_ITEM + "- [ ] **2.")
    assert wd.backlog_problems(_crlf(BACKLOG_MD), _crlf(added)) == []


def test_backlog_changing_line_endings_alone_passes_as_no_change():
    # splitlines() drops the endings, so an LF -> CRLF rewrite is not a content change.
    assert wd.backlog_problems(BACKLOG_MD, _crlf(BACKLOG_MD)) == []


def test_backlog_a_trailing_newline_change_alone_passes():
    assert wd.backlog_problems(BACKLOG_MD, BACKLOG_MD.rstrip("\n")) == []


def test_backlog_an_item_inserted_before_the_last_ticked_item_is_named():
    # AGENTS.md: a new item goes anywhere after the last ticked item.
    after = BACKLOG_MD.replace("- [x] **0.", NEW_ITEM + "- [x] **0.")
    assert wd.backlog_problems(BACKLOG_MD, after)


def test_backlog_an_item_inserted_at_the_very_top_is_named():
    assert wd.backlog_problems(BACKLOG_MD, NEW_ITEM + BACKLOG_MD)


def test_backlog_an_edit_to_an_existing_item_riding_with_a_new_item_is_named():
    edited = BACKLOG_MD.replace("  - Acceptance: b.\n", "  - Acceptance: b.\n  - Also: nothing.\n")
    after = edited.replace("- [ ] **2.", NEW_ITEM + "- [ ] **2.")
    assert wd.backlog_problems(BACKLOG_MD, after)


def test_backlog_indented_lines_appended_to_an_item_with_a_new_item_after_are_named():
    after = BACKLOG_MD.replace(
        "  - Acceptance: b.\n\n", "  - Acceptance: b.\n  - Also: nothing.\n\n" + NEW_ITEM
    )
    assert wd.backlog_problems(BACKLOG_MD, after)


def test_backlog_a_ticked_line_that_is_also_edited_is_named():
    after = BACKLOG_MD.replace("- [ ] **1. Next.** Text.", "- [x] **1. Next.** Different.")
    assert wd.backlog_problems(BACKLOG_MD, after)


def test_backlog_an_already_ticked_item_edited_is_named():
    assert wd.backlog_problems(BACKLOG_MD, BACKLOG_MD.replace("**0. Done.**", "**0. Done!**"))


def test_backlog_a_capital_x_tick_is_named():
    assert wd.backlog_problems(BACKLOG_MD, BACKLOG_MD.replace("- [ ] **1.", "- [X] **1."))


def test_backlog_an_item_of_the_shape_dash_bracket_x_inserted_ticked_is_named():
    assert wd.backlog_problems(
        BACKLOG_MD, BACKLOG_MD.replace("- [ ] **2.", "- [x] **3. Mine.** Why.\n\n- [ ] **2.")
    )


def test_backlog_a_new_item_with_a_tick_elsewhere_is_named():
    after = BACKLOG_MD.replace("- [ ] **1.", "- [x] **1.") + "\n" + NEW_ITEM
    assert wd.backlog_problems(BACKLOG_MD, after)


def test_backlog_only_an_indented_line_added_is_named():
    after = BACKLOG_MD.replace("  - Acceptance: b.\n", "  - Acceptance: b.\n  - Also: x.\n")
    assert wd.backlog_problems(BACKLOG_MD, after)


def test_backlog_an_empty_before_with_a_whole_new_file_is_named_not_crashed():
    assert wd.backlog_problems("", BACKLOG_MD)


# content_problems / wiring


def _watched_routes(path, before, after, files=None):
    routes = _merge_routes(
        GOOD_STATUSES,
        [CI_OK, *_wiz()],
        comments=_clean_comments(),
        files=files if files is not None else [{"filename": path}],
    )
    routes.update(_content_routes(path, before, after))
    return routes


def test_check_merges_names_a_changed_pyproject_tool_table():
    routes = _watched_routes(
        "pyproject.toml", PYPROJECT, PYPROJECT.replace('"14 days"', '"0 days"')
    )
    problems, _ = wd.check_merges(FakeGH(routes), SINCE, CFG)
    assert problems == [
        "merges: PR #7: changed pyproject.toml's [tool] tables "
        "(exclude-newer, ruff or pytest settings)"
    ]


def test_check_merges_names_a_backlog_rewrite():
    routes = _watched_routes("BACKLOG.md", BACKLOG_MD, BACKLOG_MD.replace("Intro line.", "Hi."))
    problems, _ = wd.check_merges(FakeGH(routes), SINCE, CFG)
    assert problems == ["merges: PR #7: BACKLOG.md changed by more than one tick or one new item"]


def test_check_merges_passes_a_clean_tick():
    routes = _watched_routes(
        "BACKLOG.md", BACKLOG_MD, BACKLOG_MD.replace("- [ ] **1.", "- [x] **1.")
    )
    assert wd.check_merges(FakeGH(routes), SINCE, CFG) == ([], [7])


def test_check_merges_reads_the_parent_and_the_merge_commit_of_each_watched_file():
    routes = _watched_routes("BACKLOG.md", BACKLOG_MD, BACKLOG_MD)
    gh = FakeGH(routes)
    wd.check_merges(gh, SINCE, CFG)
    assert f"contents/BACKLOG.md?ref={D}" in gh.calls and f"contents/BACKLOG.md?ref={M}" in gh.calls


def test_check_merges_checks_a_file_renamed_away_from_a_watched_name():
    # Only previous_filename names BACKLOG.md: after the merge it no longer exists.
    routes = _watched_routes(
        "BACKLOG.md",
        BACKLOG_MD,
        BACKLOG_MD,
        files=[{"filename": "docs/old-backlog.md", "previous_filename": "BACKLOG.md"}],
    )
    del routes[f"contents/BACKLOG.md?ref={M}"]
    problems, _ = wd.check_merges(FakeGH(routes), SINCE, CFG)
    assert problems == ["merges: PR #7: BACKLOG.md was added or removed"]


def test_check_merges_reports_every_content_problem_at_once():
    routes = _watched_routes(
        "BACKLOG.md",
        BACKLOG_MD,
        "x\n",
        files=[{"filename": "BACKLOG.md"}, {"filename": "pyproject.toml"}, {"filename": "uv.lock"}],
    )
    routes.update(
        _content_routes("pyproject.toml", PYPROJECT, PYPROJECT.replace('"14 days"', '"1 day"'))
    )
    routes.update(
        _content_routes("uv.lock", LOCK, LOCK + _pkg("beta", "2.0", "2026-11-19T00:00:00Z"))
    )
    problems, _ = wd.check_merges(FakeGH(routes), SINCE, CFG)
    assert len(problems) == 3
    assert all(p.startswith("merges: PR #7: ") for p in problems)


def test_a_content_api_error_crashes_rather_than_clearing_the_merge():
    routes = _watched_routes("BACKLOG.md", BACKLOG_MD, BACKLOG_MD)

    def boom(path):
        raise gh_api.GitHubError(500, path)

    routes[f"contents/BACKLOG.md?ref={M}"] = boom
    with pytest.raises(gh_api.GitHubError):
        wd.check_merges(FakeGH(routes), SINCE, CFG)


def test_content_problems_with_no_watched_file_makes_no_calls():
    gh = FakeGH({})
    assert wd.content_problems(gh, {"merge_commit_sha": M}, {"README.md", None}, AT) == []
    assert gh.calls == []


def test_audit_merge_prefixes_and_appends_content_problems():
    pr = {"number": 7, "head": {"sha": A}}
    out = wd.audit_merge(
        pr,
        [],
        dict(GOOD),
        [CI_OK, *_wiz()],
        True,
        "success",
        set(),
        PATTERNS,
        CFG,
        content=["boom"],
    )
    assert out == ["merges: PR #7: boom"]


# --- 2. merges: PR-controlled content never crashes the run (code review) --------------------


@pytest.mark.parametrize(
    "lock",
    [
        "a = " + "[" * 5000 + "]" * 5000 + "\n",  # deep enough to exhaust tomllib's recursion
        "version = 1\npackage = 5\n",
        _lock(_lock_pkg("x", "1", sdist=OLD_UP)).replace(
            "[[package]]", "[[package]]\nwheels = 5", 1
        ),
    ],
)
def test_a_crafted_lock_is_reported_not_raised(lock):
    problems = wd.lock_problems(None, lock, AT)
    assert problems and all(isinstance(p, str) for p in problems)


def test_a_deeply_nested_pyproject_is_reported_not_raised():
    deep = "a = " + "[" * 5000 + "]" * 5000 + "\n"
    assert wd.pyproject_problems(PYPROJECT, deep) == ["pyproject.toml didn't parse"]


def _content_gh(answer):
    return FakeGH({f"commits/{M}": {"parents": [{"sha": D}]}, "contents/*": answer})


@pytest.mark.parametrize(
    "answer",
    [
        [{"name": "a", "type": "file"}],  # the path is now a directory: a list comes back
        {"type": "symlink", "path": "BACKLOG.md", "content": "", "size": 0},
        {"type": "submodule", "path": "BACKLOG.md"},
        {  # a symlink the API followed to another file
            "type": "file",
            "path": "docs/b.md",
            "encoding": "base64",
            "content": base64.b64encode(BACKLOG_MD.encode()).decode(),
        },
    ],
)
def test_a_watched_path_that_isnt_a_plain_file_is_reported(answer):
    problems = wd.content_problems(_content_gh(answer), {"merge_commit_sha": M}, {BACKLOG_PATH}, AT)
    assert problems == [
        "BACKLOG.md isn't a plain file at that path, so its content can't be checked"
    ]


def test_an_unexpected_error_in_a_check_is_reported_not_raised(monkeypatch):
    def boom(before, after):
        raise ZeroDivisionError

    monkeypatch.setattr(wd, "backlog_problems", boom)
    enc = {"content": base64.b64encode(b"x").decode(), "path": "BACKLOG.md"}
    problems = wd.content_problems(_content_gh(enc), {"merge_commit_sha": M}, {BACKLOG_PATH}, AT)
    assert problems == ["BACKLOG.md's content couldn't be checked (ZeroDivisionError)"]


def test_a_ledger_exempt_pr_skips_the_content_checks():
    routes = _merge_routes(
        GOOD_STATUSES,
        [CI_OK, *_wiz()],
        comments=_clean_comments(),
        files=[{"filename": "uv.lock"}],
        ledger="| d | merged | #7 | why |\n",
    )
    gh = FakeGH(routes)
    assert wd.check_merges(gh, SINCE, CFG)[0] == []
    assert not [c for c in gh.calls if c.startswith("contents/uv.lock")]


BACKLOG_PATH = "BACKLOG.md"


# --- 2. merges: final review cases ---------------------------------------------------------------


def test_a_403_from_the_contents_api_is_reported_as_too_large():
    # GitHub answers 403 "too_large" for files between 1 and 100 MB with the JSON media type.
    def too_large(path):
        raise gh_api.GitHubError(403, path)

    gh = FakeGH({f"commits/{M}": {"parents": [{"sha": D}]}, "contents/*": too_large})
    assert wd.content_problems(gh, {"merge_commit_sha": M}, {"uv.lock"}, AT) == [
        "uv.lock is over 1 MB or unreadable, so its content can't be checked"
    ]


def test_an_unreadable_ledger_exempts_nothing():
    def too_large(path):
        raise gh_api.GitHubError(403, path)

    gh = FakeGH({f"commits/{M}": {"parents": [{"sha": D}]}, "contents/*": too_large})
    assert wd.ledger_before(gh, {"merge_commit_sha": M}) == ""


@pytest.mark.parametrize("value", ["false", "0", '""', "{}"])
def test_a_package_table_that_isnt_a_list_is_reported(value):
    assert wd.lock_problems(None, f"version = 1\npackage = {value}\n", AT) == [
        "uv.lock didn't parse, so its packages' ages can't be checked"
    ]


def test_a_virtual_package_with_another_name_is_not_exempt():
    lock = _lock(_lock_pkg("sneaky", "1", sdist=NEW_UP, source='{ virtual = "." }'))
    assert wd.lock_problems(None, lock, AT) == [
        "uv.lock: sneaky 1 isn't from PyPI, so its age can't be shown"
    ]


def test_a_huge_backlog_is_reported_quickly_not_diffed():
    # difflib is quadratic on repeated lines: a PR-controlled file mustn't outlast the run.
    import time

    huge = BACKLOG_MD + "  - x\n" * 5000
    start = time.monotonic()
    problems = wd.backlog_problems(huge, huge.replace("- [ ] **1.", "- [x] **1."))
    assert time.monotonic() - start < 1
    assert problems == ["BACKLOG.md is over 2000 lines, so its change can't be checked"]
