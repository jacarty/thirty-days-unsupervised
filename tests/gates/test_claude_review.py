"""claude-review (.github/scripts/claude_review.py) against the real policy/claude-review.json.

Fixtures follow the shapes seen on PRs #4 and #5: Codex's summary comment with its
`codex-review-state:v1` line, its P1/P2 inline comments, and Wiz's six check runs.
"""

import json

import claude_review as cr
import gh_api
import pytest

CFG = cr.load_config()
HEAD = "a" * 40
OLD = "b" * 40
CODEX = CFG["codex_login"]
ME = CFG["reviewers"][0]
WIZ = CFG["wiz_app_id"]


def codex_state(
    sha=HEAD, status="completed", at="2026-11-10T10:05:00Z", login=CODEX, findings=True
):
    review = {"commit_sha": sha, "status": status, "has_any_findings": findings}
    state = {"code_review": review}
    body = f"<!-- codex-review-state:v1 {json.dumps(state)} -->\nCodex Review Summary"
    return {"id": 1, "user": {"login": login}, "body": body, "updated_at": at}


def wiz_runs(sha=HEAD, conclusion="success", status="completed", at="2026-11-10T10:04:00Z"):
    return [
        {
            "id": 100 + i,
            "name": n,
            "app": {"id": WIZ},
            "status": status,
            "conclusion": conclusion if status == "completed" else None,
            "completed_at": at if status == "completed" else None,
            "head_sha": sha,
        }
        for i, n in enumerate(CFG["wiz_checks"])
    ]


def review(table="", sha=HEAD, at="2026-11-10T10:10:00Z", login=ME):
    head = f"<!-- claude-review sha={sha} -->\n## Claude review\n\n"
    body = head + f"| Finding | Outcome |\n|---|---|\n{table}"
    return {"id": 9, "user": {"login": login}, "body": body, "updated_at": at}


def finding(cid, level="P1", reply_to=None, login=CODEX):
    img = f"![{level} Badge](https://img.shields.io/badge/{level}-orange)"
    badge = f"**<sub><sub>{img}</sub></sub>  Fix"
    return {
        "id": cid,
        "user": {"login": login},
        "body": badge + "\nmore",
        "in_reply_to_id": reply_to,
    }


PR = {"head": {"sha": HEAD}, "state": "open"}


THUMBS = {"user": {"login": CODEX}, "content": "+1", "created_at": "2026-11-10T10:05:02Z"}


def run(
    comments,
    review_comments=(),
    check_runs=None,
    reviews=(),
    pr_commits=(HEAD, "c" * 40),
    reactions=(),
):
    return cr.evaluate(
        PR,
        list(comments),
        list(reviews),
        list(reactions),
        list(review_comments),
        wiz_runs() if check_runs is None else check_runs,
        list(pr_commits),
        CFG,
    )


def test_clean_pr_passes():
    state, desc = run([codex_state(), review()])
    assert state == "success" and "0 blocking" in desc


def test_new_head_commit_starts_pending():
    # Codex and Claude both reviewed the previous head; a push moved HEAD on.
    state, desc = run([codex_state(sha=OLD), review(sha=OLD)])
    assert state == "pending" and "Codex" in desc


def test_waits_for_codex():
    assert run([review()])[0] == "pending"
    assert run([codex_state(status="in_progress"), review()])[0] == "pending"


def test_codex_review_on_head_counts_without_a_state_line():
    reviews = [
        {"user": {"login": CODEX}, "commit_id": HEAD, "submitted_at": "2026-11-10T10:05:00Z"}
    ]
    assert run([review()], reviews=reviews)[0] == "success"


def test_only_codex_can_report_codex_done():
    assert run([codex_state(login=ME), review()])[0] == "pending"


def test_latest_codex_state_line_wins():
    # An old line for HEAD, then a newer one for another commit: not done for HEAD.
    old = codex_state(at="2026-11-10T09:00:00Z")
    new = codex_state(sha=OLD, at="2026-11-10T09:30:00Z")
    assert run([old, new, review()])[0] == "pending"


def test_waits_for_every_wiz_check():
    assert run([codex_state(), review()], check_runs=wiz_runs()[:5])[0] == "pending"
    assert run([codex_state(), review()], check_runs=wiz_runs(status="in_progress"))[0] == "pending"


def test_wiz_runs_from_another_app_dont_count():
    fake = [dict(r, app={"id": 15368}) for r in wiz_runs()]
    assert run([codex_state(), review()], check_runs=fake)[0] == "pending"


def test_neutral_wiz_passes_and_failed_wiz_fails():
    assert run([codex_state(), review()], check_runs=wiz_runs(conclusion="neutral"))[0] == "success"
    state, desc = run([codex_state(), review()], check_runs=wiz_runs(conclusion="failure"))
    assert state == "failure" and "concluded failure" in desc


def test_latest_wiz_run_per_check_wins():
    runs = wiz_runs(conclusion="failure") + [dict(r, id=r["id"] + 50) for r in wiz_runs()]
    assert run([codex_state(), review()], check_runs=runs)[0] == "success"


def test_waits_for_claudes_comment():
    state, desc = run([codex_state()])
    assert state == "pending" and "Claude" in desc


def test_comment_must_name_the_head_exactly():
    assert run([codex_state(), review(sha=OLD)])[0] == "pending"
    short = review()
    short["body"] = short["body"].replace(HEAD, HEAD[:7])
    assert run([codex_state(), short])[0] == "pending"


def test_comment_from_someone_else_doesnt_count():
    assert run([codex_state(), review(login="someone-else")])[0] == "pending"
    assert run([codex_state(), review(login=CODEX)])[0] == "pending"


def test_comment_must_come_after_codex_and_wiz():
    early = review(at="2026-11-10T10:00:00Z")  # before Codex (10:05) and Wiz (10:04)
    state, desc = run([codex_state(), early])
    assert state == "pending" and "predates" in desc
    # Editing it afterwards (updated_at moves on) is what counts, not when it was created.
    assert run([codex_state(), review(at="2026-11-10T10:06:00Z")])[0] == "success"


def test_every_blocking_finding_must_be_covered():
    findings = [finding(501), finding(502, level="P0"), finding(503, level="P2")]
    state, desc = run([codex_state(), review("| 501 | fixed cccccccc |\n")], findings)
    assert state == "failure" and "502" in desc and "503" not in desc


def test_fixed_and_justified_rows_pass():
    findings = [finding(501), finding(502, level="P0")]
    table = (
        "| 501 | fixed cccccccc |\n"
        "| 502 | justified: the input is validated upstream by the schema |\n"
    )
    assert run([codex_state(), review(table)], findings)[0] == "success"


def test_fixed_needs_a_commit_in_the_heads_history():
    findings = [finding(501)]
    state, desc = run([codex_state(), review("| 501 | fixed dddddddd |\n")], findings)
    assert state == "failure" and "this PR's commits" in desc
    assert run([codex_state(), review("| 501 | fixed |\n")], findings)[0] == "failure"


def test_justification_needs_twenty_characters():
    findings = [finding(501)]
    state, desc = run([codex_state(), review("| 501 | justified: fine |\n")], findings)
    assert state == "failure" and "20" in desc


def test_other_outcomes_are_rejected():
    findings = [finding(501)]
    assert run([codex_state(), review("| 501 | wontfix |\n")], findings)[0] == "failure"


def test_replies_and_other_authors_arent_findings():
    reply = finding(601, reply_to=501)
    other = finding(602, login=ME)
    assert run([codex_state(), review()], [reply, other])[0] == "success"


def test_latest_edited_review_comment_is_used():
    findings = [finding(501)]
    old = review("| 501 | fixed cccccccc |\n", at="2026-11-10T10:10:00Z")
    new = review("", at="2026-11-10T10:20:00Z")  # a later edit dropped the row
    assert run([codex_state(), old, new], findings)[0] == "failure"


def test_parse_table_ignores_headers_and_prose():
    body = (
        "text | not a row\n| Finding | Outcome |\n|---|---|\n"
        "| #42 | fixed abcdef1 |\n|  7 | justified: x |"
    )
    assert cr.parse_table(body) == {42: "fixed abcdef1", 7: "justified: x"}


def test_config_and_ruleset_agree_on_wiz():
    rs = json.loads((cr.ROOT / "policy" / "rulesets" / "main.json").read_text())
    checks = [
        c
        for r in rs["rules"]
        if r["type"] == "required_status_checks"
        for c in r["parameters"]["required_status_checks"]
    ]
    wiz = {c["context"]: c["integration_id"] for c in checks if c["context"].startswith("Wiz ")}
    assert wiz == {n: CFG["wiz_app_id"] for n in CFG["wiz_checks"]}
    assert {"ci", "path-policy", "claude-review"} <= {c["context"] for c in checks}


def test_clean_codex_needs_its_thumbs_up_and_no_table():
    clean = codex_state(findings=False)
    state, desc = run([clean, review()], reactions=[THUMBS])
    assert state == "success" and "thumbs-up" in desc
    # A clean state line without the 👍 is still waiting.
    state, desc = run([clean, review()])
    assert state == "pending" and "thumbs-up" in desc


def test_clean_head_doesnt_clear_older_findings():
    # A P1 on an earlier commit, then an unrelated push Codex reviews clean: the P1 still needs
    # a row (scope §4), so a trivial push can't wave it through.
    clean = codex_state(findings=False)
    state, desc = run([clean, review()], [finding(501)], reactions=[THUMBS])
    assert state == "failure" and "501" in desc
    table = review("| 501 | fixed cccccccc |\n")
    assert run([clean, table], [finding(501)], reactions=[THUMBS])[0] == "success"


def test_thumbs_up_from_someone_else_or_another_reaction_doesnt_count():
    clean = codex_state(findings=False)
    mine = dict(THUMBS, user={"login": ME})
    eyes = dict(THUMBS, content="eyes")
    assert run([clean, review()], reactions=[mine, eyes])[0] == "pending"


def test_thumbs_up_alone_doesnt_say_which_commit():
    # A 👍 left from an earlier clean commit, with the state line on an older commit.
    assert run([codex_state(sha=OLD, findings=False), review()], reactions=[THUMBS])[0] == "pending"


def test_claudes_comment_must_follow_the_thumbs_up():
    clean = codex_state(findings=False)
    late = dict(THUMBS, created_at="2026-11-10T10:12:00Z")  # after the 10:10 comment
    state, desc = run([clean, review()], reactions=[late])
    assert state == "pending" and "predates" in desc


# --- fail-safe parsing (review B2, B3) --------------------------------------------------------


def test_a_codex_finding_without_a_recognisable_level_blocks():
    odd = {
        "id": 701,
        "user": {"login": CODEX},
        "body": "**Priority one** fix this",
        "in_reply_to_id": None,
    }
    state, desc = run([codex_state(), review()], [odd])
    assert state == "failure" and "701" in desc


def test_a_badge_anywhere_in_the_body_counts():
    late = finding(702, level="P2")
    late["body"] = "Some intro\n" + late["body"]
    assert run([codex_state(), review()], [late])[0] == "success"  # P2 doesn't block


@pytest.mark.parametrize(
    "line", ["not json", '{"x": 1}', '{"code_review": "x"}', '{"code_review": null}']
)
def test_a_malformed_latest_state_line_waits_and_doesnt_crash(line):
    bad = {"id": 2, "user": {"login": CODEX}, "updated_at": "2026-11-10T10:06:00Z"}
    bad["body"] = (
        f"<!-- codex-review-state:v1 {{{line}}} -->"
        if line == "not json"
        else (f"<!-- codex-review-state:v1 {line} -->")
    )
    # An older, valid "completed on HEAD" line must not be used instead.
    state, _ = run([codex_state(), bad, review()])
    assert state == "pending"


def test_unicode_digits_in_a_row_dont_crash():
    assert cr.parse_table("| ² | fixed abcdef1 |\n| 42 | fixed abcdef1 |") == {42: "fixed abcdef1"}


# --- Codex timing (review non-blocking 1, 2) --------------------------------------------------


def test_in_progress_on_head_isnt_done_even_with_an_older_head_review():
    reviews = [
        {"user": {"login": CODEX}, "commit_id": HEAD, "submitted_at": "2026-11-10T09:00:00Z"}
    ]
    assert run([codex_state(status="in_progress"), review()], reviews=reviews)[0] == "pending"


def test_a_state_line_for_another_commit_isnt_overridden_by_a_head_review():
    reviews = [
        {"user": {"login": CODEX}, "commit_id": HEAD, "submitted_at": "2026-11-10T10:05:00Z"}
    ]
    assert run([codex_state(sha=OLD), review()], reviews=reviews)[0] == "pending"


# --- outcomes (review non-blocking 3, 4) ------------------------------------------------------


def test_fixed_must_be_one_of_the_prs_own_commits():
    # "e..." is on main (an ancestor of head) but not a commit of this PR.
    findings = [finding(501)]
    state, desc = run([codex_state(), review("| 501 | fixed eeeeeee |\n")], findings)
    assert state == "failure" and "this PR's commits" in desc


@pytest.mark.parametrize(
    "outcome", ["fixed-ish cccccccc", "fixedcccccccc", "fixed cccccccc and more"]
)
def test_loose_fixed_rows_are_rejected(outcome):
    assert run([codex_state(), review(f"| 501 | {outcome} |\n")], [finding(501)])[0] == "failure"


def test_rows_ignore_case_and_backticks():
    table = (
        "| 501 | Fixed `cccccccc` |\n| 502 | JUSTIFIED: covered by the schema check upstream |\n"
    )
    assert run([codex_state(), review(table)], [finding(501), finding(502)])[0] == "success"


@pytest.mark.parametrize("conclusion", ["failure", "cancelled", "timed_out", "action_required"])
def test_wiz_conclusions_that_dont_pass_fail(conclusion):
    state, desc = run([codex_state(), review()], check_runs=wiz_runs(conclusion=conclusion))
    assert state == "failure" and conclusion in desc


# --- main(): which PRs, and never leaving an old status (review B3) ---------------------------


class FakeGH:
    """Answers the calls claude_review makes; records statuses; can be told to fail a path."""

    def __init__(self, prs, fail_on=None):
        self.prs, self.fail_on, self.statuses = prs, fail_on, []

    def _check(self, path):
        if self.fail_on and self.fail_on in path:
            import gh_api

            raise gh_api.GitHubError(502, path)

    def get(self, path):
        self._check(path)
        number = int(path.split("/")[1])
        return {"number": number, "state": "open", "head": {"sha": HEAD}}

    def paginate(self, path, key=None, max_pages=50):
        self._check(path)
        if path.startswith("pulls?state=open"):
            return [{"number": n, "head": {"sha": HEAD}} for n in self.prs]
        if path.endswith("/commits"):
            return [{"sha": HEAD}]
        if "check-runs" in path:
            return wiz_runs()
        if path.endswith("/comments") and path.startswith("issues/"):
            return [codex_state(), review()]
        return []

    def post(self, path, body):
        self.statuses.append((path, body["state"], body["description"]))


def _run_main(monkeypatch, gh):
    import gh_api

    monkeypatch.setattr(gh_api, "from_env", lambda: (gh, {}))
    return cr.main()


def test_main_evaluates_every_open_pr(monkeypatch):
    gh = FakeGH([3, 7])
    assert _run_main(monkeypatch, gh) == 0
    # Both PRs share HEAD here, so they publish one combined status for it.
    assert [(p, s) for p, s, _ in gh.statuses] == [(f"statuses/{HEAD}", "success")]


def test_a_failed_evaluation_posts_error_not_the_old_status(monkeypatch):
    gh = FakeGH([3], fail_on="/reviews")
    assert _run_main(monkeypatch, gh) == 1
    assert gh.statuses == [(f"statuses/{HEAD}", "error", "evaluation failed; see the run")]


def test_the_thumbs_up_is_given_time_to_arrive(monkeypatch):
    gh = FakeGH([3])
    clean = codex_state(findings=False)
    calls = {"n": 0}
    base = gh.paginate

    def paginate(path, key=None, max_pages=50):
        if path.endswith("/reactions"):
            calls["n"] += 1
            return [THUMBS] if calls["n"] >= 2 else []
        if path.startswith("issues/") and path.endswith("/comments"):
            return [clean, review()]
        return base(path, key, max_pages)

    gh.paginate = paginate
    monkeypatch.setattr(cr.time, "sleep", lambda s: None)
    assert _run_main(monkeypatch, gh) == 0
    assert calls["n"] == 2 and gh.statuses[0][1] == "success"


# --- extra coverage: timing, marker, comment choice, retries, open_prs -------------------------


def test_comment_must_follow_the_latest_wiz_run_not_just_codex():
    # Codex finished at 10:05; Wiz completes later (10:08). A comment at 10:06 predates Wiz.
    late_wiz = wiz_runs(at="2026-11-10T10:08:00Z")
    state, desc = run([codex_state(), review(at="2026-11-10T10:06:00Z")], check_runs=late_wiz)
    assert state == "pending" and "predates" in desc
    assert (
        run([codex_state(), review(at="2026-11-10T10:09:00Z")], check_runs=late_wiz)[0] == "success"
    )


def test_wiz_timing_uses_the_latest_completed_check():
    runs = wiz_runs(at="2026-11-10T10:00:00Z")
    runs[3]["completed_at"] = "2026-11-10T10:08:00Z"  # one slow check
    assert run([codex_state(), review(at="2026-11-10T10:07:00Z")], check_runs=runs)[0] == "pending"


def test_comment_updated_exactly_at_the_result_time_is_not_enough():
    # Strictly after: equal timestamps are ambiguous, so they wait.
    same = review(at="2026-11-10T10:05:00Z")  # equals Codex's updated_at
    assert run([codex_state(), same])[0] == "pending"


@pytest.mark.parametrize(
    "marker_sha",
    [HEAD + "a", HEAD[:39], HEAD.upper(), "g" * 40, ""],
)
def test_marker_needs_the_exact_40_hex_sha(marker_sha):
    c = review()
    c["body"] = c["body"].replace(HEAD, marker_sha)
    assert cr.claude_comment(HEAD, [c], CFG) is None


def test_marker_accepts_whitespace_variations():
    c = review()
    c["body"] = f"<!--   claude-review   sha={HEAD}   -->"
    assert cr.claude_comment(HEAD, [c], CFG) is c


def test_marker_for_head_among_several_markers_counts():
    c = review()
    c["body"] = f"<!-- claude-review sha={OLD} -->\n<!-- claude-review sha={HEAD} -->"
    assert cr.claude_comment(HEAD, [c], CFG) is c


def test_claude_comment_picks_latest_updated_at_across_reviewers():
    cfg = dict(CFG, reviewers=[ME, "second-reviewer"])
    a = review(at="2026-11-10T10:10:00Z")
    b = review(at="2026-11-10T10:30:00Z", login="second-reviewer")
    c = review(at="2026-11-10T10:20:00Z")
    d = review(at="2026-11-10T11:00:00Z", login="stranger")  # latest, but not a reviewer
    e = review(at="2026-11-10T12:00:00Z", sha=OLD)  # latest, but wrong commit
    assert cr.claude_comment(HEAD, [a, b, c, d, e], cfg) is b
    assert cr.claude_comment(HEAD, [b, a, c], cfg) is b  # order doesn't matter
    assert cr.claude_comment(HEAD, [d, e], cfg) is None


def test_comment_with_null_body_or_user_doesnt_crash():
    assert cr.claude_comment(HEAD, [{"user": None, "body": None, "updated_at": "x"}], CFG) is None
    assert run([{"user": None, "body": None, "updated_at": "2026-11-10T10:00:00Z"}])[0] == "pending"


def test_codex_clean_thumbs_time_counts_for_ordering():
    clean = codex_state(findings=False)
    ok = dict(THUMBS, created_at="2026-11-10T10:09:59Z")
    assert run([clean, review()], reactions=[ok])[0] == "success"


def test_codex_review_on_head_timing_uses_submitted_at():
    reviews = [
        {"user": {"login": CODEX}, "commit_id": HEAD, "submitted_at": "2026-11-10T10:12:00Z"}
    ]
    state, desc = run([review()], reviews=reviews)  # comment at 10:10 predates the review
    assert state == "pending" and "predates" in desc


def test_codex_review_on_another_commit_or_by_someone_else_doesnt_count():
    base = {"commit_id": OLD, "submitted_at": "2026-11-10T10:05:00Z"}
    assert run([review()], reviews=[dict(base, user={"login": CODEX})])[0] == "pending"
    assert run([review()], reviews=[dict(base, user={"login": ME}, commit_id=HEAD)])[0] == "pending"


def test_state_line_with_findings_is_not_clean_so_a_table_is_required():
    # has_any_findings missing (not literally False) must not be treated as clean.
    c = codex_state()
    c["body"] = c["body"].replace('"has_any_findings": true', '"x": 1')
    assert cr.codex_result(HEAD, [c], [], [THUMBS], CFG)[1] is False


def test_many_missing_findings_are_summarised():
    findings = [finding(i) for i in range(801, 806)]
    state, desc = run([codex_state(), review()], findings)
    assert state == "failure" and desc == "findings not covered: 801, 802, 803 and 2 more"


def test_wiz_failure_beats_a_missing_claude_comment():
    state, desc = run([codex_state()], check_runs=wiz_runs(conclusion="failure"))
    assert state == "failure" and "Wiz" in desc


def test_blocking_findings_ids_are_sorted_and_use_config_levels():
    cfg = dict(CFG, codex_blocking_levels=["P0", "P1", "P2"])
    rcs = [finding(9, level="P2"), finding(3), finding(5, level="P3")]
    assert cr.blocking_findings(rcs, cfg) == [3, 9]
    assert cr.blocking_findings(rcs, CFG) == [3]


def test_a_comment_with_p2_and_p1_badges_blocks():
    both = finding(10, level="P2")
    both["body"] += "\n![P1 Badge](x)"
    assert cr.blocking_findings([both], CFG) == [10]


class ListGH:
    def __init__(self, items):
        self.items, self.paths = items, []

    def paginate(self, path, key=None, max_pages=50):
        self.paths.append(path)
        return self.items


def test_open_prs_queries_open_prs_into_main_and_sorts():
    gh = ListGH([{"number": 9}, {"number": 2}, {"number": 5}])
    assert cr.open_prs(gh) == [2, 5, 9]
    assert gh.paths == ["pulls?state=open&base=main"]


def test_open_prs_empty():
    assert cr.open_prs(ListGH([])) == []


def _clean_gh(monkeypatch, reactions_seen):
    gh = FakeGH([3])
    clean = codex_state(findings=False)
    base = gh.paginate

    def paginate(path, key=None, max_pages=50):
        if path.endswith("/reactions"):
            reactions_seen.append(path)
            return []
        if path.startswith("issues/") and path.endswith("/comments"):
            return [clean, review()]
        return base(path, key, max_pages)

    gh.paginate = paginate
    return gh


def test_thumbs_retry_stops_after_thumbs_retries(monkeypatch):
    seen, sleeps = [], []
    gh = _clean_gh(monkeypatch, seen)
    monkeypatch.setattr(cr.time, "sleep", sleeps.append)
    head, state, desc = cr.evaluate_pr(gh, 3, CFG)
    assert state == "pending" and "thumbs-up" in desc and head == HEAD
    assert len(seen) == cr.THUMBS_RETRIES + 1
    assert sleeps == [cr.THUMBS_WAIT_S] * cr.THUMBS_RETRIES


def test_no_thumbs_retry_when_not_waiting_on_the_thumbs(monkeypatch):
    sleeps = []
    gh = FakeGH([3])
    base = gh.paginate
    gh.paginate = lambda path, key=None, max_pages=50: (
        [codex_state()] if path.startswith("issues/") and path.endswith("/comments")
        else base(path, key, max_pages)
    )  # fmt: skip
    monkeypatch.setattr(cr.time, "sleep", sleeps.append)
    state = cr.evaluate_pr(gh, 3, CFG)[1]
    assert state == "pending" and sleeps == []  # waiting on Claude's comment, not the 👍


def test_evaluate_pr_skips_a_closed_pr(monkeypatch):
    gh = FakeGH([3])
    gh.get = lambda path: {"number": 3, "state": "closed", "head": {"sha": HEAD}}
    assert cr.evaluate_pr(gh, 3, CFG) is None


def test_main_skips_a_closed_pr_without_a_status(monkeypatch):
    gh = FakeGH([3])
    gh.get = lambda path: {"number": 3, "state": "closed", "head": {"sha": HEAD}}
    assert _run_main(monkeypatch, gh) == 0 and gh.statuses == []


def test_main_one_failing_pr_doesnt_stop_the_others(monkeypatch):
    # Separate heads: PR #3's lookup fails, PR #4 (head OLD) is still evaluated on its own.
    gh = FakeGH([3, 4])
    base_get, base_pag = gh.get, gh.paginate

    def get(path):
        if path == "pulls/3":
            raise gh_api.GitHubError(500, path)
        pr = base_get(path)
        return dict(pr, head={"sha": OLD}) if path == "pulls/4" else pr

    def paginate(path, key=None, max_pages=50):
        if path.startswith("pulls?state=open"):
            return [{"number": 3, "head": {"sha": HEAD}}, {"number": 4, "head": {"sha": OLD}}]
        return base_pag(path, key, max_pages)

    gh.get, gh.paginate = get, paginate
    assert _run_main(monkeypatch, gh) == 1
    states = {p.split("/")[1]: st for p, st, _ in gh.statuses}
    assert states == {HEAD: "error", OLD: "pending"}  # #4 has no review comment for OLD


def test_main_survives_the_error_status_post_failing(monkeypatch, capsys):
    gh = FakeGH([3], fail_on="/reviews")

    def post(path, body):
        raise gh_api.GitHubError(500, path)

    gh.post = post
    assert _run_main(monkeypatch, gh) == 1
    assert "couldn't set the status" in capsys.readouterr().err


def test_main_prints_no_comment_bodies(monkeypatch, capsys):
    gh = FakeGH([3], fail_on="/reviews")
    _run_main(monkeypatch, gh)
    out = capsys.readouterr()
    assert "Claude review" not in out.out + out.err


@pytest.mark.parametrize("conclusion", ["success", "neutral", "skipped"])
def test_wiz_success_neutral_and_skipped_pass(conclusion):
    runs = wiz_runs()
    runs[0] = dict(runs[0], conclusion=conclusion)
    assert run([codex_state(), review()], check_runs=runs)[0] == "success"


# --- Codex review of step 6: shared head SHAs, malformed markers -----------------------------


def test_a_reviewed_pr_cant_publish_success_for_an_unreviewed_one_on_the_same_head(monkeypatch):
    gh = FakeGH([3, 7])
    base = gh.paginate

    def paginate(path, key=None, max_pages=50):
        if path == "issues/3/comments":
            return [codex_state()]  # PR #3 has no Claude review comment
        return base(path, key, max_pages)

    gh.paginate = paginate
    assert _run_main(monkeypatch, gh) == 0
    assert len(gh.statuses) == 1
    _, state, description = gh.statuses[0]
    assert state == "pending" and description.startswith("PR #3: ")


def test_combine_takes_the_worst_result():
    assert cr.combine([(1, "success", "ok")]) == ("success", "ok")
    assert cr.combine([(1, "success", "ok"), (2, "failure", "bad")]) == ("failure", "PR #2: bad")
    assert cr.combine([(1, "error", "x"), (2, "pending", "y")]) == ("error", "PR #1: x")


@pytest.mark.parametrize("payload", ["null", '{"code_review": {"commit_sha"', "", "[1]"])
def test_a_marker_with_any_malformed_payload_blocks_the_older_result(payload):
    bad = {"id": 3, "user": {"login": CODEX}, "updated_at": "2026-11-10T10:06:00Z"}
    bad["body"] = f"<!-- codex-review-state:v1 {payload} -->"
    reviews = [
        {"user": {"login": CODEX}, "commit_id": HEAD, "submitted_at": "2026-11-10T10:05:00Z"}
    ]
    assert run([codex_state(), bad, review()], reviews=reviews)[0] == "pending"


def test_a_pr_whose_lookup_fails_still_blocks_its_shared_head(monkeypatch):
    # PR #3's own lookup fails; PR #7, on the same head, is fully reviewed. The head must not
    # get `success`, because #3 was never evaluated (Codex re-review).
    gh = FakeGH([3, 7])
    base_get = gh.get

    def get(path):
        if path == "pulls/3":
            raise gh_api.GitHubError(500, path)
        return base_get(path)

    gh.get = get
    assert _run_main(monkeypatch, gh) == 1
    assert [(st, d) for _, st, d in gh.statuses] == [
        ("error", "PR #3: evaluation failed; see the run")
    ]


# --- phase-acceptance: listing failures and the 👍 budget -------------------------------------


def test_a_failed_listing_marks_the_events_head_as_error(monkeypatch):
    import gh_api

    class GH(FakeGH):
        def paginate(self, path, key=None, max_pages=50):
            if path.startswith("pulls?state=open"):
                raise gh_api.GitHubError(502, path)
            return super().paginate(path, key, max_pages)

    gh = GH([3])
    monkeypatch.setattr(gh_api, "from_env", lambda: (gh, {"check_run": {"head_sha": HEAD}}))
    assert cr.main() == 1
    assert gh.statuses == [(f"statuses/{HEAD}", "error", "evaluation failed; see the run")]


@pytest.mark.parametrize(
    "event, head",
    [
        ({"pull_request": {"head": {"sha": HEAD}}}, HEAD),
        ({"check_run": {"head_sha": OLD}}, OLD),
        ({"issue": {"number": 3}}, None),
    ],
)
def test_event_head(event, head):
    assert cr.event_head(event) == head


def test_the_thumbs_up_waits_stop_at_the_runs_deadline(monkeypatch):
    gh = FakeGH([3])
    clean = codex_state(findings=False)
    base = gh.paginate
    gh.paginate = lambda p, key=None, max_pages=50: (
        [clean, review()]
        if p == "issues/3/comments"
        else []
        if p.endswith("/reactions")
        else base(p, key, max_pages)
    )
    slept = []
    monkeypatch.setattr(cr.time, "sleep", slept.append)
    # Deadline already reached: one evaluation, no sleeping.
    head, state, desc = cr.evaluate_pr(gh, 3, CFG, deadline=cr.time.monotonic())
    assert state == "pending" and "thumbs-up" in desc and slept == []


# --- PR #7: GitHub rejected a status description containing an emoji --------------------------


def test_status_descriptions_are_plain_text():
    clean = codex_state(findings=False)
    for args in ({"reactions": [THUMBS]}, {}):
        _, desc = run([clean, review()], **args)
        assert all(ord(ch) <= 0xFFFF for ch in desc), desc


def test_a_failed_status_post_logs_the_status_code(monkeypatch, capsys):
    gh = FakeGH([3])

    def post(path, body):
        raise gh_api.GitHubError(422, path)

    gh.post = post
    assert _run_main(monkeypatch, gh) == 1
    assert "GitHub API 422 on statuses/" in capsys.readouterr().err


def test_waiting_description_is_plain_text_and_starts_with_the_retry_key():
    # evaluate_pr retries on startswith(WAITING_FOR_THUMBS), so the real description must match.
    clean = codex_state(findings=False)
    state, desc = run([clean, review()])
    assert state == "pending"
    assert desc.startswith(cr.WAITING_FOR_THUMBS) and desc.isascii()
    assert desc.endswith(HEAD[:7])


def test_clean_success_description_is_exactly_plain_text():
    clean = codex_state(findings=False)
    state, desc = run([clean, review()], reactions=[THUMBS])
    assert state == "success"
    assert desc == f"reviewed {HEAD[:7]}: Codex clean (thumbs-up), Wiz passed"


def test_other_pending_reasons_dont_trigger_the_thumbs_retry(monkeypatch):
    # The success text and other pending texts mention "thumbs-up"/Codex but aren't the wait key.
    sleeps = []
    gh = FakeGH([3])
    monkeypatch.setattr(cr.time, "sleep", sleeps.append)
    monkeypatch.setattr(cr, "evaluate", lambda *a, **k: ("pending", "Codex's thumbs-up arrived"))
    assert cr.evaluate_pr(gh, 3, CFG)[1] == "pending" and sleeps == []


def test_thumbs_retry_doesnt_fire_on_a_stale_emoji_description(monkeypatch):
    sleeps = []
    gh = FakeGH([3])
    monkeypatch.setattr(cr.time, "sleep", sleeps.append)
    monkeypatch.setattr(cr, "evaluate", lambda *a, **k: ("pending", "waiting for Codex's 👍"))
    cr.evaluate_pr(gh, 3, CFG)
    assert sleeps == []


def test_thumbs_retry_fires_only_while_pending(monkeypatch):
    sleeps = []
    gh = FakeGH([3])
    monkeypatch.setattr(cr.time, "sleep", sleeps.append)
    monkeypatch.setattr(cr, "evaluate", lambda *a, **k: ("failure", cr.WAITING_FOR_THUMBS))
    assert cr.evaluate_pr(gh, 3, CFG)[1] == "failure" and sleeps == []


def test_why_gives_a_github_errors_message_and_only_the_type_otherwise():
    import gh_api

    err = gh_api.GitHubError(422, "statuses/abc")
    assert cr._why(err) == str(err) and "422" in cr._why(err) and "statuses/abc" in cr._why(err)
    # Anything else may carry secrets in its text, so only the class name is logged.
    assert cr._why(ValueError("token ghp_secret")) == "ValueError"


def test_a_failed_evaluation_logs_githubs_status_and_path(monkeypatch, capsys):
    gh = FakeGH([3], fail_on="/reviews")
    assert _run_main(monkeypatch, gh) == 1
    err = capsys.readouterr().err
    assert "evaluation failed" in err and "502" in err and "/reviews" in err


def test_a_non_github_failure_logs_only_the_exception_type(monkeypatch, capsys):
    gh = FakeGH([3])

    def post(path, body):
        raise RuntimeError("secret-token-value")

    gh.post = post
    assert _run_main(monkeypatch, gh) == 1
    err = capsys.readouterr().err
    assert "RuntimeError" in err and "secret-token-value" not in err


def test_a_failed_listing_logs_its_cause_and_survives_a_failed_fallback_post(monkeypatch, capsys):
    class GH(FakeGH):
        def paginate(self, path, key=None, max_pages=50):
            if path.startswith("pulls?state=open"):
                raise gh_api.GitHubError(503, "pulls")
            return super().paginate(path, key, max_pages)

        def post(self, path, body):
            raise gh_api.GitHubError(422, path)

    gh = GH([3])
    monkeypatch.setattr(gh_api, "from_env", lambda: (gh, {"check_run": {"head_sha": HEAD}}))
    assert cr.main() == 1
    err = capsys.readouterr().err
    assert "GitHub API 503 on pulls" in err and "GitHub API 422 on statuses/" in err


def test_other_errors_log_only_their_class(monkeypatch, capsys):
    gh = FakeGH([3])

    def get(path):
        raise KeyError("secret-ish body text")

    gh.get = get
    assert _run_main(monkeypatch, gh) == 1
    err = capsys.readouterr().err
    assert "KeyError" in err and "secret-ish" not in err
