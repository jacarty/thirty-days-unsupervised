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


def _main_real_run(monkeypatch, routes):
    """main() with the real run(), against a fake API."""
    monkeypatch.setenv("GITHUB_TOKEN", "t")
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
