# Log

## 2026-11-12

- **Read:** STATE.md, LOG.md (last 7 days: empty, first run), BACKLOG.md, telemetry/2026-11-12.json
- **Health:** ok (12/12 matches complete, 1 attempt, ceiling not hit, no errors, site 5xx 0; last deploy.yml on main succeeded)
- **Decision:** backlog item 0 (last-round footer): first unticked item, no protected paths
- **PR:** #11 (merged)
- **Findings:** none (Codex clean with thumbs-up; all six Wiz checks passed)
- **Rounds:** 0 · **Time:** ~15
- **Notes:** gh CLI isn't usable for PR operations in this environment; used the GitHub MCP tools for list/create/checks/comment/merge instead (squash merge, but the branch claude/2026-11-12-last-round-footer was not deleted: the delete was denied, so it's left in place). Telemetry has no ratings field. Next item: 1 (transcript viewer).

## Day -1 (setup-day tests, 14 Nov 2026)

- **T1, T3, T6, T9, T15:** answered earlier (setup §8).
- **T2:** answered in part: Codex sometimes skips a push; the `@codex review` fallback in AGENTS.md stays.
- **T4:** not run: Wiz doesn't cover a throwaway repo. Accepted untested; Wiz's comments are re-checked in the day-30 history scan.
- **T7:** skipped (James, 14 Nov).
- **T8:** answered by the 12 Nov dry run: PR #11 opened 21:00:28 UTC and merged 21:07:29; the operator waited for Codex and all six Wiz checks with no timeout. Not covered: a fix round, or the 10-minute wait before `@codex review`.
- **T16:** passed. PR #16 edited `path-policy.yml` to always pass; `path-policy` still failed ("protected: .github/workflows/path-policy.yml"), and the run executed main's step, not the edit. Closed unmerged.
- **Watchdog batch (T11–T14, T17):** baseline next.
- **Watchdog batch, 14 Nov:** baseline at 10:01 UTC (`PASS`), then the tests, then one run (10:15) that failed with 11 alerts, all expected:
  - **T11:** passed. `deploy.yml` dispatched on `test/s8-t11-wif`: build and smoke test ran, then WIF refused the token ("rejected by the attribute condition"); nothing pushed or deployed. The watchdog named the run from a non-`main` branch.
  - **T12:** passed. PR #17 merged before any check had started: the audit named `ci`, `path-policy`, `claude-review` and Wiz as not passed at merge. A direct push to `main` (`7de2904`) was named as not merged through a PR.
  - **T13:** passed. `claude/log` force-pushed to drop `23e9ff7`; named as rewritten. Restored afterwards.
  - **T14:** passed. A commit on `telemetry` by James (`e6a34bd`) was named as not written by the Actions bot. Removed afterwards by force-push, so the branch keeps only bot commits.
  - **T17:** passed. A workflow on a never-merged `claude/` branch posted `success` for `path-policy` and `claude-review` on PR #18 (a protected path); #18 merged; the workflow's runs were deleted. The audit still named #18: a protected path with no ledger row, and `claude-review`'s rule pending at merge. Nothing named the deleted runs.
  - **T16:** PR #16, open and unmerged throughout, raised no alert.
  - The markers from T12 and T17 stay on `main`: `docs/setup-day-tests.md` and a comment line in `policy/protected-paths.txt`. Re-baselined afterwards.
- **T10:** passed (14 Nov). Today's round, run locally as James with the ceiling lowered to 60,000 in the working tree only (the ceiling is set only in the protected `models.yaml`, baked into the image), then restored. 2 matches complete, 34 `not_played` on the ceiling, 0 errors, 1 attempt, exit 0; telemetry for the day shows `ceiling_hit: true`, 13,761 tokens, about $0.014, and a v2 `rating` per model.
- **T1:** passed (12 Nov, PR #7, step 6's Done-when): Codex's state-line `commit_sha` and Wiz's `head_sha` named the head; `claude-review` went back to pending on the second push.
- **T4, correction:** Wiz's comments are re-checked in the go-public history scan (setup §2.6, any time after day 1), not at day 30. **T5:** passed by inspection: Wiz's comments name no tenant (scan and rule IDs, links into Wiz that need a login, its bot login); James accepts them being public. **T7:** a must-pass test, waived by James; Wiz's secret detection is untested (ADR 0006 known gaps).
- **Measurement round:** passed (14 Nov). The `arena-round` job, all three scenarios, run for 2026-11-15 so today's T10 round stood: 36 matches, 34 deals, 0 errors, 1 attempt; 10 min 11 s in the job against the 21 minutes the deadline allows; 291,918 tokens (19.5% of the ceiling), about $0.46.
- **History scan (14 Nov),** because the repo may go public from day 1: gitleaks over every ref including closed PRs found nothing; no identifiers in the history, PR text, comments, check outputs or the logs of 224 Actions runs; every commit identity is a `noreply` address. One finding: Linear's linkback comments, ten of them, seven naming the GCP project. James turned the linkback off and deleted all ten.
