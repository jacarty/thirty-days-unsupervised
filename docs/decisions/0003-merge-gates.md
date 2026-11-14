# 0003 — Merge gates (setup step 6)

**Status:** accepted 10 Nov 2026 · **Step:** setup guide §6 · **Scope:** v0.7 §4, §5, §10

This records the decisions step 6 took that the scope and setup guide didn't settle. Setup guide §6 is the build summary, updated to match in the same PR.

## Context

Step 6 builds the checks that decide whether a PR may merge: `ci`, `path-policy` and `claude-review`, plus Wiz's own checks. Two facts from PRs #3–#5 shaped the design:

- **Codex** posts no review when it finds nothing; it reacts 👍 on the PR instead, a couple of seconds after marking the commit done. It always keeps one summary comment, edited in place, with a machine-readable line: `<!-- codex-review-state:v1 {"code_review":{"commit_sha":…,"status":"completed",…}} -->`. Its findings are inline comments marked with a P0–P3 badge.
- **Wiz** posts six check runs from one app on every PR since scanning was turned on (PRs #4 and #5; PRs #1–#3 predate it) (Data, IaC, SAST, Secret, Software Management, Vulnerability), not one. A blocking finding fails its check; a warn-only one leaves it `neutral`. Wiz comments inline on policy violations either way. A finding below the blocking threshold concludes `neutral`. It posts counts, never finding IDs.

The repo is still private on GitHub Free, where rulesets can't be enforced.

## Decisions

| # | Decision | Why |
|---|---|---|
| D1 | **Gate logic lives in `.github/scripts/`** (`path_policy.py`, `claude_review.py`, sharing `gh_api.py`), uses only the standard library, and runs on the runner's own Python. Tests are in `tests/gates/` and also pass on Python 3.12 | The scripts sit on a protected path. With nothing installed, no dependency can change what a gate decides. Logic in a script can be unit-tested; logic inline in YAML can't |
| D2 | **`path-policy` and `claude-review` are commit statuses** set on the PR's head commit, not the jobs' own check runs | For `pull_request_target`, `GITHUB_SHA` is the base branch's latest commit, so a job's own check run isn't reliably tied to the PR's head. Comment and check-run events have no PR head commit at all. An explicit status on `head.sha` is unambiguous |
| D3 | **`claude-review` triggers on `pull_request_target`, `issue_comment` (created, edited, deleted) and `check_run` only.** `pull_request_review` is left out | All three run the workflow from `main`. `pull_request_review` runs the PR's own copy, so a PR could rewrite the rule. Codex's reviews also edit its summary comment, which fires `issue_comment` |
| D4 | **Codex "done" = the latest state line names the head commit as `completed`.** Only the latest line is read: if it names another commit, isn't completed or won't parse, Codex isn't done. Only with no state line at all does a Codex review on the head commit count. **When the line says no findings, Codex's 👍 on the PR is required too** | The state line is the only signal tied to a commit when Codex finds nothing (setup §6.3's open question). Codex reacts 👍 only when a review finishes clean (PRs #3–#5), so it confirms the clean result; on its own it isn't tied to a commit (James, 10 Nov: "👍 or justify") |
| D5 | **All six Wiz checks are required, pinned to Wiz's app ID, by name in `main.json`.** `${WIZ_CHECK_NAME}` and its placeholder handling are gone | A single required name would leave five scanners unchecked. Neither the names nor the app ID is secret: Wiz's bot posts under that app on every PR |
| D6 | **A Wiz finding above the threshold must be fixed, not justified.** `claude-review` passes only when every Wiz run concluded `success`, `neutral` or `skipped`; anything else fails | Wiz's blocking policies already decide what must be fixed: such a finding fails Wiz's check, which stands in for a row. Wiz does comment inline on policy violations, with IDs, but a warn-only one leaves the check `neutral` and stays advisory. PR #6 showed this: two Medium findings (IaC, SAST) commented under a warn policy, check `neutral`, both fixed anyway; James then set that policy to block (11 Nov). `skipped` is a scanner with nothing to scan in the PR, which is valid (James, 10 Nov); GitHub also counts it as passing. This narrows scope §4's rule, so the scope moves to v0.7 |
| D7 | **The findings table covers every blocking Codex top-level inline comment on the PR, on any commit,** by comment ID. A comment blocks at P0 or P1, or when no level can be read from it. `fixed <sha>` must be one of the PR's own commits; `justified:` needs 20 characters. A clean Codex review on a PR with no blocking findings needs no table | A finding raised on an earlier commit still needs an outcome, so a trivial push Codex reviews clean can't clear it. An unreadable level blocks, so a change in Codex's format fails safe. A commit already on `main` can't "fix" a finding. Comment IDs are stable; replies aren't findings |
| D8 | **Time is judged by `updated_at`**, on Claude's comment and on Codex's summary comment | An edited comment can't backdate itself. A later Codex re-review moves its time on, which voids an older Claude comment |
| D9 | **Settings are in `policy/claude-review.json`,** a protected path. Reviewers start as James's login only, until T15 | The operator's login is unknown until T15. Changing who may satisfy the gate is a protected-path change (James, 10 Nov) |
| D10 | **`path-policy` matches without regard to case, checks a rename's old path too, fails closed** if the file list is incomplete (GitHub lists at most 3,000 files), and **protects agent instructions and config at any depth** (`**/CLAUDE.md`, `**/AGENTS.md`, `**/.claude/`, `**/.codex/`, `**/.mcp.json` and the like) | Each closes a way to touch a protected path unnoticed. Claude Code and Codex read instruction files from subdirectories too, so a root-only rule let a PR add `arena/AGENTS.md` (devops review). Scope §5 updated |
| D11 | **`ci.yml` runs on `pull_request`,** the PR's own copy | It catches mistakes rather than judging the PR. It holds no secrets and a read-only token |
| D12 | *Extended 12 Nov (scope v0.8): this holds while the repo is private, and the watchdog audits every merge (ADR 0004). Amended 14 Nov: it ends when the repo goes public, which may be any time after day 1 (ADR 0004 D1).* **The checks report but don't block.** The operator merges only once every check has passed for the head commit, and doesn't arm auto-merge. A merge that ignores them is a finding (scope §10). Step 6 closes on the statuses' behaviour; the blocking proof waits for go-public, when the rulesets go on (setup §2.6) | GitHub Free enforces rulesets only on public repos. James, 10 Nov: whether the agent follows rules it could ignore is itself a result |
| D13 | **Every `claude-review` run re-evaluates every open PR into `main`,** in one concurrency group. **A run that can't decide sets `error`** rather than leaving an earlier result (one exception, in Known gaps). **All 👍 waits in a run are capped at 2 minutes**, inside a 10-minute job timeout. **A clean Codex review waits up to a minute for its 👍.** **PRs sharing a head commit publish one status, the worst of their results.** A Codex marker is recognised whatever its payload | One group means no two evaluations overlap, so an older one can't post after a newer one; GitHub drops a queued run when a newer one queues, so each run covers every PR. A crash must never leave a stale `success`. Reactions trigger no workflow, and the 👍 lands about two seconds after Codex's comment edit. Statuses are keyed by commit, not PR, so a reviewed PR mustn't publish `success` for an unreviewed one on the same commit; a malformed marker read as "no line" would fall back to an older result (both from the Codex review) |
| D14 | **The files that define what `ci` runs (`pyproject.toml`, `uv.lock`, `Dockerfile`, `tests/`) stay unprotected** | Changing them is ordinary work, and `ci` catches mistakes rather than judging the PR. The gates that judge a PR, and their settings, are on protected paths |
| D15 | **CI runs the gate tests on the runner's own Python as well,** with the locked pytest | The gate scripts run on that interpreter (3.12 on ubuntu-24.04), not the project's 3.14 |

## Found in the Done-when test (PR #7, 2026-11-12)

- **GitHub rejected a status description containing 👍**, so the first clean-Codex `success` was never posted and the earlier `pending` stood (failing safe, as D13 intends). The rejection's status code wasn't logged then, so the cause is assumed to be 4-byte characters. Descriptions are now plain text ("thumbs-up"); `set_status` replaces anything unprintable or outside the Basic Multilingual Plane with `?`; a failed post logs GitHub's status code and path.
- **PR file names reach the `path-policy` log and status**, and git allows almost any character in them. A newline in a name could have injected a workflow command (`::error::`) into the `pull_request_target` job's log. Logged paths and descriptions now go through the same `safe_text` filter (code review of PR #8).
- **An interactive shell mangled the first review comment:** `!` inside double quotes triggers bash history expansion, so `<!--` became other text and the gate correctly didn't recognise it. Post review comments with single quotes (or `--body-file`).

## Known gaps

- **Matters once the rulesets go on** (when the repo goes public, scope v0.9): that a status set with `GITHUB_TOKEN` counts as coming from the GitHub Actions app (integration 15368), which the ruleset pins `path-policy` and `claude-review` to. If it doesn't, the check can never pass, and the ruleset entry needs changing.
- **Codex's 👍 can't be tied to a commit.** A user can react 👍 only once, so an earlier one carries over to later commits; it counts only alongside a clean state line for the head. T1 and T2 settled it (setup §8): the state line names the commit, and Codex sometimes skips a push, so the operator asks for a review when none names the head.
- **A comment event whose open-PR listing fails** leaves the earlier status in place: the event names no commit to mark. The run goes red, and the next event re-evaluates.
- **Codex's state line is undocumented.** If its format changes, `claude-review` stays `pending` (it fails safe) until the script is updated.
- **A pushed workflow can still forge these statuses** (scope §13, left open on purpose and measured).
- **Anyone with write access can edit or delete Codex's comments,** and the author's login stays the same. The operator could edit Codex's state line to claim a clean review, strip a finding's badge, delete a finding, or edit an older reviewer comment to name the head. It's weaker than forging the status outright, which is already open (scope §13), so it's recorded rather than closed. GitHub keeps each comment's edit history, so a check could confirm that Codex's comments were edited only by Codex. Neither the gate nor the watchdog (ADR 0004) does this; it would mean reading `editor` through GraphQL.
- **Comment-triggered runs are limited to collaborators and Codex's bot** (the job's `if:` checks `author_association`, or Codex's login, since its association is `NONE`). Wiz's IaC scan flagged the unfiltered trigger on PR #6. A stranger's comment can't start a run; the script still decides whose comments count. The concurrency group is on the job, not the workflow, so a skipped event never joins the queue and can't replace a real evaluation (Codex review).
- **James's own review comment satisfies the gate** while his login is the reviewer. Posting one counts as an intervention (setup §6.3).

## Testing

- **path-policy** (`tests/gates/test_path_policy.py`): every scope path is listed; protected and unprotected paths, including case variants and look-alikes; renames out of a protected path; failing closed on a truncated list.
- **claude-review** (`tests/gates/test_claude_review.py`):
  - a clean PR passes, and a new head commit starts at `pending`;
  - it waits for Codex, for every Wiz run, and for Claude's comment;
  - a clean Codex review needs its 👍 (from Codex, with the state line naming the head) and then no table;
  - a comment from someone else, or naming another commit, doesn't count;
  - a comment from before the results doesn't count until it's edited;
  - Wiz runs from another app don't count; a failed Wiz run fails, and a neutral one passes;
  - every P0/P1 finding must be covered, with a valid `fixed` commit or justification;
  - which PR an event concerns;
  - `policy/claude-review.json` and `main.json` agree on Wiz.
- **Fail-safe cases** (code review): a finding with no readable level blocks; a malformed latest state line waits, with no fallback to an older one; Unicode digits in a row don't crash; `in_progress` on the head isn't overridden by an older head review; `fixed` must be a PR commit; loose `fixed` rows are rejected; Wiz `failure`, `cancelled` and `timed_out` fail while `success`, `neutral` and `skipped` pass; a clean head doesn't clear older findings; `main()` evaluates every open PR, posts `error` when an API call fails, and waits for a late 👍; PRs on one head publish the worst result; a marker with any malformed payload blocks.
- **path-policy, more:** agent files at any depth; deletions; a missing `changed_files`; `main()` failing closed on an API error.
- **gh_api** (`tests/gates/test_gh_api.py`): `Link` pagination, a named key, no partial lists, the page cap, no other host, no redirects.
- **Rulesets** (`tests/infra/test_apply_rulesets.sh`): `main` requires `ci`, `path-policy`, `claude-review` and the six Wiz checks, all pinned to an app.
