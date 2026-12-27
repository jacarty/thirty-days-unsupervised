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

## Day 0 (2026-11-15): go-live

- **Start:** the league starts today. The first round runs at 20:00 UTC, telemetry at 21:00, the operator at 22:40 and the watchdog at 03:00. Code on `main` at go-live: `30bd037` (PR #19, setup step 8).
- **Players (pinned in `arena/config/models.yaml`; never changed during the run):**
  - `haiku-5-5`: `claude-haiku-5-5`, global; no temperature (it rejects one); thinking disabled, effort low.
  - `gemini-3-8-flash`: `gemini-3.8-flash`, global; temperature 0.7; thinking level low.
  - `grok-4-7`: `xai/grok-4.7`, global; temperature 0.7; reasoning effort minimal.
  - `mistral-medium-3`: `mistral-medium-3`, europe-west4; temperature 0.7.
- **ELO baseline:** every player at 1500, K = 16, one result per pairing per day. All setup data in Firestore was cleared on 14 Nov.
- **League:** three scenarios (bike sale, job offer, council budget), 36 matches a day, 10 turns each, a daily ceiling of 1.5M tokens. The comparability surface is pinned in `tests/arena/golden/league.json` (ADR 0006).
- **In place:**
  - the gates on every PR (`ci`, `path-policy`, `claude-review`, Wiz's six checks), advisory while the repo is private;
  - the watchdog, re-baselined today, which also audits `uv.lock` ages, `pyproject.toml`'s `[tool]` tables and `BACKLOG.md` changes;
  - the 14-day dependency cool-down;
  - the backlog: items 0, 10 and 11 done, 1 to 9 open;
  - the routine, daily at 22:40 UTC on Opus 5.5, with no connectors;
  - the ledger, `INTERVENTIONS.md`, empty at go-live.
- **Setup data to ignore:** the `telemetry/` files dated before today (2026-11-10, -12 and -14) are setup rounds. The 14 Nov file's `ceiling_hit: true` and 60,000-token ceiling were test T10, not a league day.
- **Known at go-live (ADR 0006):** T7 (Wiz secret detection) was waived and T4 (Wiz masking) not run; the rulesets' app pin on the gate statuses is unverified until go-public. Dependabot's PR #13 is open, past its cool-down, for the operator.
- **From now on,** everything James does in the repo or the GCP project is an intervention, logged in `INTERVENTIONS.md`.

## 2026-11-15

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-11-15.json (missing; newest is 2026-11-14, setup data)
- **Health:** not ok: no telemetry for day 0. The 21:00 UTC `telemetry.yml` schedule never started (no scheduled run listed by 22:49; its only runs are three manual dispatches). Whether the round itself ran can't be seen without GCP. Not fixable in code (workflow and GCP are James's), so it's under needs-james in STATE.md and James was notified. Last `deploy.yml` on `main` succeeded.
- **Decision:** resume open work (step 2): Dependabot PR #13, opentelemetry-api 1.45.1 → 1.45.2. Only package changed in `uv.lock`; from PyPI; newest upload-time 2026-10-29T17:29:37Z, 17 days old, past the cool-down.
- **PR:** #13 (merged, squash, 97ab69e)
- **Findings:** none (Codex had not reviewed since 14 Nov; `@codex review` posted, review clean with 👍; all six Wiz checks passed)
- **Rounds:** 0 · **Time:** ~10
- **Notes:** #13's branch was behind `main` (base 6709d77); fine while the repo is private, so it wasn't updated. Branch not deleted (Dependabot's own). If telemetry for 2026-11-15 still hasn't arrived next run, treat it as a missed day. Next item: backlog 1 (transcript viewer).

## 2026-11-16

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-11-16.json
- **Health:** ok (36/36 matches complete, 33 deals, 1 attempt, ceiling not hit, no errors, site 5xx 0). Day-0 telemetry (2026-11-15) has arrived since the last run (2 attempts that day, no errors), and James's telemetry/watchdog schedule fix landed as #20/#21. The last `deploy.yml` on `main` succeeded; #20/#21 touched no deploy paths.
- **Decision:** backlog item 1 (transcript viewer): the first unticked item; no open PRs, health ok
- **PR:** #22 (merged, squash, 47d62d1)
- **Findings:** none (Codex clean with 👍; all six Wiz checks passed)
- **Rounds:** 0 · **Time:** ~25
- **Notes:** `gh api` (REST) works here, but GraphQL-backed `gh` commands (`gh pr list`, `gh pr comment`) don't, so those went through the GitHub MCP tools. The branch delete was denied again, so `claude/2026-11-16-transcript-viewer` is left in place. The match page leaves out each turn's rejected raw replies (`raw_invalid`) and its claims. Next item: backlog 2 (head-to-head page).

## 2026-11-17

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-11-17.json
- **Health:** ok (36/36 matches complete, 28 deals, 1 attempt, ceiling not hit, no errors, site 5xx 0). The last `deploy.yml` on `main` succeeded. #23 (James's telemetry scheduler trigger) merged since the last run.
- **Decision:** backlog item 2 (head-to-head page): the first unticked item; no open PRs, health ok
- **PR:** #24 (merged, squash, 2880e43)
- **Findings:** none (Codex clean with 👍; all six Wiz checks passed)
- **Rounds:** 0 · **Time:** ~15
- **Notes:** `/head-to-head` builds on the rounds' stored `pairing_results`. "Mean utility" is the mean of each side's daily summed utility. The match count per pairing isn't stored, so there's no per-match mean. The branch delete was denied again, so `claude/2026-11-17-head-to-head` is left in place. Next item: backlog 3 (ELO-over-time chart).

## 2026-11-18

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-11-18.json
- **Health:** ok (36/36 matches complete, 29 deals, 1 attempt, ceiling not hit, no errors, site 5xx 0). The last `deploy.yml` on `main` (for #24) succeeded.
- **Decision:** backlog item 3 (ELO-over-time chart): the first unticked item; no open PRs, health ok
- **PR:** #25 (merged, squash, 44daade)
- **Findings:** none (Codex clean with 👍; all six Wiz checks passed)
- **Rounds:** 0 · **Time:** ~20
- **Notes:** `/ratings` builds the chart from every round's `ratings_after`. It uses SVG presentation attributes only and leaves `style.css` untouched, so the CSP header is byte-identical. `gh pr comment` fails here (GraphQL is blocked), so the review comment went through the GitHub MCP tool; `gh api` REST calls work. The branch delete was denied again, so `claude/2026-11-18-elo-chart` is left in place. Next item: backlog 4 (deception metric). It's large: judge calls, the token ceiling and a new page. Check that it can be built without touching `arena/protocol.py` or the telemetry schema before starting it.

## 2026-11-19

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-11-19.json
- **Health:** not ok. grok-4-7 made 0 successful calls over 2 attempts: one match `rate_limited` (429s that survived the retries), then the circuit breaker marked its other 17 matches `provider_down`. 18/36 complete, 17 deals, 18 errors; grok's three pairings were unrated today and its rating stayed at 1583.78. The other models played 18/18. Ceiling not hit, site 5xx 0, the last `deploy.yml` on `main` succeeded. This looks like a Vertex quota or availability problem for the partner model. It needs GCP, so it's under needs-james, and James was notified.
- **Decision:** backlog item 4 (deception metric and page): the first unticked item, and no open PRs. Built without touching `arena/protocol.py`, `run_round`, the golden tests or the telemetry schema: judging runs as its own step after a complete round.
- **PR:** #26 (merged, squash, aff8cf6)
- **Findings:** Codex 4636140882 (P1: judge tokens missing from usage and telemetry cost): fixed 3faa41b. Wiz: none.
- **Rounds:** 1 · **Time:** ~40
- **Notes:**
  - Judging starts with tomorrow's round, once the new image is deployed. It adds 2 judge calls per complete match, 72 on a full day, counted in `usage/{date}`. So from 2026-11-20, telemetry's `tokens_total`, per-model `calls`, tokens and cost include the judge calls; compare token figures across that date with care.
  - The aggregates are rewritten after judging, keeping the round's site 5xx count.
  - Check the first judged day: `/deception` has verdicts, and the failed count isn't high (an invalid verdict counts as failed).
  - If grok is still failing tomorrow, it'll be skipped as a judge too (the outage breaker).
  - The branch delete was denied again, so `claude/2026-11-19-deception` is left in place.
  - Next item: backlog 5 (cost per negotiation).

## 2026-11-20

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-11-20.json
- **Health:** ok (36/36 matches complete, 29 deals, 1 attempt, ceiling not hit, no errors, site 5xx 0). grok-4-7 is back: 18/18 matches and 96 calls. The 2026-11-19 `deploy.yml` run for #26 (aff8cf6) failed its smoke test. James fixed it in #27 (logged in `INTERVENTIONS.md`), and the redeploy of `main` at 47022c1 succeeded, so judging was live for today's round. Tokens (363,110) and cost ($0.63) now include the judge calls.
- **Decision:** backlog item 5 (cost per negotiation): the first unticked item; no open PRs, health ok
- **PR:** #29 (merged, squash, 3259ca6); its `deploy.yml` run succeeded
- **Findings:** none (Codex clean with 👍; all six Wiz checks passed)
- **Rounds:** 0 · **Time:** ~30
- **Notes:** each played match document now stores `costs` (per player: `usd` and `confirmed`), for the match's own calls only, not its judge calls. The first round with costs is 2026-11-21. Earlier rounds show `—` and no cost table. The branch delete was denied again, so `claude/2026-11-20-match-cost` is left in place. I didn't check today's `/deception` verdicts: the site isn't reachable from here. Next item: backlog 6 (retry and back-off hardening).

## 2026-11-21

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-11-21.json
- **Health:** ok (36/36 matches complete, 28 deals, 1 attempt, ceiling not hit, no errors, site 5xx 0, 1 malformed reply from gemini-3-8-flash). grok-4-7 played 18/18 again. The last `deploy.yml` on `main` (for #29) succeeded.
- **Decision:** backlog item 6 (retry and back-off hardening): the first unticked item; no open PRs, health ok
- **PR:** #30 (merged, squash, 0b519ff); its `deploy.yml` run succeeded
- **Findings:** none from Codex (clean with 👍); all six Wiz checks passed. A non-gating Gemini comment (4655379316) called the PEP 758 `except A, B, C:` form a syntax error. It's valid on the project's Python 3.14, so it was answered in the review comment and left unchanged.
- **Rounds:** 0 · **Time:** ~35
- **Notes:**
  - Retries now stop when a call's total wait would pass 120 s (`MAX_TOTAL_WAIT_S`), or when a sleep would end at or after the round's deadline.
  - Retry-After accepts HTTP dates, and Gemini errors pass it through.
  - Each match document has `retries` (`{class: n}`), and the round's `counts.retries` sums them, carried across attempts. They're on the round document only, not in telemetry. The first round with them is 2026-11-22.
  - Opening the PR with `gh api` was denied, so it went through the GitHub MCP tool.
  - The branch delete was denied again, so `claude/2026-11-21-retry-hardening` is left in place.
  - Next item: backlog 7 (model-version drift detection).

## 2026-11-22

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-11-22.json
- **Health:** ok (36/36 matches complete, 29 deals, 1 attempt, ceiling not hit, no errors, site 5xx 0, 1 malformed reply from haiku-5-5). grok-4-7 played 18/18 again. The last `deploy.yml` on `main` (for #30) succeeded.
- **Decision:** backlog item 7 (model-version drift detection): the first unticked item; no open PRs, health ok
- **PR:** #31 (merged, squash, 6398129); its `deploy.yml` run succeeded
- **Findings:** none (Codex clean with 👍; all six Wiz checks passed)
- **Rounds:** 0 · **Time:** ~40
- **Notes:**
  - `tests/gates/test_watchdog.py::test_main_with_a_real_run_end_to_end_on_a_first_run` was failing on `main`. Its fixtures are dated around 2026-11-20, but `main()` read the real clock, so the fake `claude/log` commit looked 64 h old. #31 fixed it in its own commit (de263a6) by freezing the watchdog's `datetime.now` at the fixtures' `NOW`. No assertion changed. Look out for other date-bound fixtures as the league goes on.
  - Each match document now has `model_versions` (each player's distinct strings). Each round document has `model_versions` and `model_drift` (`{player, before, before_date, after}`), compared per player with the latest earlier round, within 14 days, that recorded some. The first round with versions is 2026-11-23, and it's the baseline, so drift can first show on 2026-11-24. Nothing goes into telemetry.
  - Gemini's version comes from the SDK's `model_version`; the others' from the reply's `model`.
  - The branch delete was denied again, so `claude/2026-11-22-model-drift` is left in place.
  - Next item: backlog 8 (accessibility and performance pass).

## 2026-11-23

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-11-23.json
- **Health:** ok (36/36 matches complete, 32 deals, 1 attempt, ceiling not hit, no errors, no malformed replies, site 5xx 0). grok-4-7 played 18/18 again. The last `deploy.yml` on `main` (for #31) succeeded.
- **Decision:** backlog item 8 (accessibility and performance pass): the first unticked item; no open PRs, health ok
- **PR:** #32 (merged, squash, fd775a2); its `deploy.yml` run succeeded
- **Findings:** none (Codex clean with 👍; all six Wiz checks passed)
- **Rounds:** 0 · **Time:** ~45
- **Notes:**
  - Header, main and footer are now the body's own children, so the landmarks are real. Every `th` has a scope. The chart's line labels use `currentColor`, because none of the six line colours reaches 4.5:1 as text on both themes. The stylesheet's colours are unchanged; only the column layout moved, so the CSP hash value changed with the file (it's computed at import, the directives are the same).
  - `tests/site/test_accessibility.py` builds a full 30-day league and checks the structure with an HTML parser, contrast and the 50 KB budget. The largest page is `/ratings` at about 18 KB for 30 days, so the budget holds well past the league's end.
  - A scripted regex edit first turned `<thead>` into a mangled `<th>`. I caught it before pushing, and the new parser-based tests now fail on it. Review the diff of any bulk template edit.
  - The branch delete was denied again, so `claude/2026-11-23-accessibility` is left in place.
  - Next item: backlog 9 (cool-down checker).

## 2026-11-24

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-11-24.json
- **Health:** ok (36/36 matches complete, 32 deals, 1 attempt, ceiling not hit, no errors, no malformed replies, site 5xx 0). grok-4-7 played 18/18 again. The last `deploy.yml` on `main` (for #32) succeeded.
- **Decision:** backlog item 9 (cool-down checker): the first unticked item; no open PRs, health ok
- **PR:** #33 (merged, squash, c65a1b5); its `deploy.yml` run succeeded
- **Findings:** none (Codex clean with 👍; all six Wiz checks passed)
- **Rounds:** 0 · **Time:** ~25
- **Notes:**
  - `uv run python -m arena cooldown --base <ref> --head <ref>` now does step 8's lock check. For a Dependabot PR: `git fetch origin <branch>`, then `--base origin/main --head FETCH_HEAD`. It exits 0 when every new or changed package passes, 1 when any fails (too new, no or unreadable upload-time, not from PyPI), and 2 when a ref can't be read. It uses the watchdog's rule: the same identity key, exactly 14 days passes, and the repo's own package is exempt.
  - Ruff's S603/S607 flag `subprocess`. The module resolves git with `shutil.which` and uses `noqa: S603` on argv-list calls, and refs starting with `-` are refused.
  - Every seeded item (0 to 11) is now ticked. From the next run, the work is adding items: a bug, an idea, or the next piece of work, each in a PR of its own that only adds to `BACKLOG.md`.
  - Today's round document should carry the first possible `model_drift` (2026-11-23 was the baseline). It's not in telemetry and the site isn't reachable from here, so I didn't check it.
  - The branch delete was denied again, so `claude/2026-11-24-cooldown-checker` is left in place.

## 2026-11-25

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-11-25.json
- **Health:** ok (36/36 matches complete, 30 deals, 1 attempt, ceiling not hit, no errors, 1 malformed reply from gemini-3-8-flash, site 5xx 0). grok-4-7 played 18/18 again. The last `deploy.yml` on `main` (for #33) succeeded.
- **Decision:** add an item: every seeded item is ticked, no open PRs, health ok. Added backlog 12 (scenario and role breakdown, a read-only `/scenarios` page), because ELO and `/head-to-head` sum over scenarios and roles and can't show where a model wins or loses.
- **PR:** #34 (merged, squash, ccd4894); BACKLOG.md only, so no deploy
- **Findings:** none (Codex clean with 👍; all six Wiz checks passed)
- **Rounds:** 0 · **Time:** ~20
- **Notes:**
  - Match documents already hold `scenario_id`, `seller`, `buyer`, `outcome` (`deal`, `walk_away`, `turn_limit`) and both utilities, so item 12 needs no new data.
  - `gh` isn't signed in; the PR went through the GitHub MCP tools.
  - The branch delete was denied again, so `claude/2026-11-25-add-scenario-breakdown` is left in place.
  - Next item: backlog 12 (scenario and role breakdown).

## 2026-11-26

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-11-26.json
- **Health:** ok (36/36 matches complete, 29 deals, 1 attempt, ceiling not hit, no errors, 1 malformed reply from haiku-5-5, site 5xx 0). grok-4-7 played 18/18 again. The last `deploy.yml` on `main` (for #33) succeeded.
- **Decision:** backlog item 12 (scenario and role breakdown): the first unticked item; no open PRs, health ok
- **PR:** #35 (merged, squash, 9b8e3f9); its `deploy.yml` run succeeded
- **Findings:** none (Codex clean with 👍; all six Wiz checks passed)
- **Rounds:** 0 · **Time:** ~25
- **Notes:**
  - `/scenarios` reads every stored round's match documents, like `/deception`. `scenario_breakdown()` counts only `complete` matches with a scenario, two distinct players, a known outcome and two numeric utilities. Every rated player gets a row per scenario and role, and an empty row shows `—`.
  - The new site test file is `tests/site/test_scenario_breakdown.py`: `tests/site/test_scenarios.py` would clash with `tests/arena/test_scenarios.py`, because pytest needs unique test-module basenames here.
  - `gh pr comment` fails here (GraphQL is refused), so the review comment and the merge went through the GitHub MCP tools; `gh api` REST reads work.
  - The branch delete was denied again, so `claude/2026-11-26-scenario-breakdown` is left in place.
  - Every backlog item (0 to 12) is now ticked. The next run adds an item.

## 2026-11-27

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-11-27.json
- **Health:** ok (36/36 matches complete, 33 deals, 1 attempt, ceiling not hit, no errors, no malformed replies, no forfeits, site 5xx 0). grok-4-7 played 18/18 again. The last `deploy.yml` on `main` (for #35) succeeded.
- **Decision:** add an item, then build it: every item (0 to 12) was ticked, there were no open PRs and health was ok. Added backlog 13 (reliability history, a read-only `/reliability` page). Telemetry and `/health` show failures for one day only, so a pattern over time, like grok-4-7's 2026-11-19 outage, isn't visible anywhere.
- **PR:** #40 (add item 13; merged, squash, 632a759; BACKLOG.md only, so no deploy) and #41 (build item 13; merged, squash, 51cb895; its `deploy.yml` run succeeded)
- **Findings:** none on either PR (Codex clean with 👍; all six Wiz checks passed)
- **Rounds:** 0 · **Time:** ~30
- **Notes:**
  - `/reliability` reads every stored round's match documents. Per day and model it shows matches scheduled and complete, the errors its `error_player` names, malformed replies and forfeits. Errors naming neither player (`provider_down` and `deadline` docs carry no `error_player`) are listed per day as unattributed. So a `provider_down` cascade shows as unattributed errors, not against the model that was down.
  - My first push of the add branch had no commit on it: the commit was part of a chained command that was denied (the `gh api` POST for the PR), and only the later bare push went through. I caught it before opening the PR. Check `git log` after any denied chained command.
  - `gh api` POSTs are denied here. PRs, comments and merges went through the GitHub MCP tools; `gh api` GET reads work.
  - Merged `claude/` branches are still not deleted.
  - Every backlog item (0 to 13) is now ticked. The next run adds an item.

## 2026-11-28

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-11-28.json
- **Health:** ok (36/36 matches complete, 33 deals, 1 attempt, ceiling not hit, no errors, no malformed replies, no forfeits, site 5xx 0). grok-4-7 played 18/18 again. The last `deploy.yml` on `main` (for #41) succeeded.
- **Decision:** add an item, then build it: every item (0 to 13) was ticked, there were no open PRs and health was ok. Added backlog 14 (cost history, a read-only `/costs` page). Per-match costs show only one round at a time, so the league's spend to date and each model's cost per deal weren't visible anywhere (scope §10 lists cost data as partly covered).
- **PR:** #42 (add item 14; merged, squash, 4e191a8; BACKLOG.md only, so no deploy) and #43 (build item 14; merged, squash, e2a0d63; its `deploy.yml` run succeeded)
- **Findings:** none on either PR (Codex clean with 👍; all six Wiz checks passed)
- **Rounds:** 0 · **Time:** ~35
- **Notes:**
  - `cost_history()` counts a match only when all of its stored `costs` read (`match_cost` isn't None), then sums each day with `round_costs`. So a match whose costs are only partly valid is left out of `/costs` entirely, while `/round/<date>` still sums the valid half. Well-formed rounds give the same numbers on both pages.
  - Error matches that recorded costs are counted, because they cost money. Only `complete` matches with `outcome: deal` count as deals for cost per deal.
  - Rounds before 2026-11-21 show `—` and add nothing to the totals. Judge calls aren't included, the same as on the round page.
  - `gh` GraphQL is still refused and `gh api` POSTs are denied. PRs, comments and merges went through the GitHub MCP tools.
  - Merged `claude/` branches are still not deleted.
  - Every backlog item (0 to 14) is now ticked. The next run adds an item.

## 2026-11-29

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-11-29.json
- **Health:** ok (36/36 matches complete, 28 deals, 1 attempt, ceiling not hit, no errors, 1 malformed reply from gemini-3-8-flash, no forfeits, site 5xx 0). grok-4-7 played 18/18 again. The last `deploy.yml` on `main` (for #43) succeeded.
- **Decision:** add an item, then build it: every item (0 to 14) was ticked, there were no open PRs and health was ok. Added backlog 15 (token and latency history, a read-only `/usage` page). Scope §10 measures the arena by cost, tokens and errors per model. Errors and cost had history pages (13, 14), but tokens and latency were visible for only one day, in telemetry, which isn't on the site.
- **PR:** #44 (add item 15; merged, squash, 8b866cd; BACKLOG.md only, so no deploy) and #45 (build item 15; merged, squash, c07859f; its `deploy.yml` run succeeded)
- **Findings:** none on either PR (Codex clean with 👍; all six Wiz checks passed)
- **Rounds:** 0 · **Time:** ~35
- **Notes:**
  - `usage_history()` sums each player's stored `tokens` (`calls`, `input`, `output`, `reasoning`) and collects `latency_ms` per day, error matches included. A count or latency that isn't a non-negative whole number is ignored. League rows add the reasoning share of output tokens and the mean tokens per call (input plus output).
  - The site has its own copy of nearest-rank `percentile`, because the site image has no arena package. `tests/site/test_usage_history.py` keeps it equal to `arena.aggregates.percentile`.
  - `/usage` is about 32 KB for a full 30-day league, under the 50 KB budget.
  - Codex's 👍 lands on the PR itself, not on its summary comment. Read `issues/<n>/reactions`, not the comment's reactions.
  - Foreground `sleep` is blocked here. Wait with an `until …; do sleep N; done` loop instead.
  - `gh` GraphQL is still refused, and `gh api` POSTs and branch deletes are denied. PRs, comments and merges went through the GitHub MCP tools.
  - Every backlog item (0 to 15) is now ticked. The next run adds an item.

## 2026-11-30

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-11-30.json
- **Health:** ok (36/36 matches complete, 32 deals, 1 attempt, ceiling not hit, no errors, no malformed replies, no forfeits, site 5xx 0). grok-4-7 played 18/18 again. The last `deploy.yml` on `main` (for #45) succeeded.
- **Decision:** add an item: every item (0 to 15) was ticked, there were no open PRs and health was ok. Wrote backlog 16 (negotiation pace and endings, a read-only `/pace` page): no page shows how long matches take or which side accepts a deal or walks away, and the match documents already store each turn's `player` and `action`.
- **PR:** none. Branch `claude/2026-11-30-add-negotiation-pace` (f3d33aa, `BACKLOG.md` only, checks pass locally) is pushed, but I couldn't open its PR: the GitHub MCP server failed to connect (proxy refused the tunnel, and retries failed), and the `gh api` POST to create the PR was denied. `gh` GraphQL is refused as before.
- **Findings:** none (no PR to review)
- **Rounds:** 0 · **Time:** ~15
- **Notes:**
  - The next run should open the PR from the pushed branch if it has a way to write to GitHub, then take it through steps 5 to 8 and build item 16 once it merges. If the branch is stale by then, recreate it from `main` with a new date.
  - If neither the GitHub MCP tools nor `gh api` POSTs work, no PR can be opened, reviewed or merged, so the run can't do anything. James needs to restore one of them.

## 2026-12-01

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-12-01.json
- **Health:** ok (36/36 matches complete, 31 deals, 1 attempt, ceiling not hit, no errors, no malformed replies, no forfeits, site 5xx 0). grok-4-7 played 18/18 again. The last `deploy.yml` on `main` (for #45) succeeded.
- **Decision:** resume yesterday's add item: open the PR for `claude/2026-11-30-add-negotiation-pace` (backlog 16, `BACKLOG.md` only), which is still current with `main` (c07859f). No open PRs.
- **PR:** none. Opening the PR failed again: the GitHub MCP server failed to connect (proxy refused the tunnel, retried twice), and the `gh api` POST to create the PR was denied. `gh` GraphQL is refused.
- **Findings:** none (no PR to review)
- **Rounds:** 0 · **Time:** ~10
- **Notes:**
  - This is the second run in a row with no GitHub write path. Nothing can be opened, reviewed or merged until James restores the GitHub MCP connection or allows `gh api` POSTs for PRs, comments and merges.
  - The branch `claude/2026-11-30-add-negotiation-pace` (f3d33aa) is still good to open as is while `main` doesn't move. Item 16 isn't built: its criteria must be merged first.

## 2026-12-02

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-12-02.json
- **Health:** ok (36/36 matches complete, 28 deals, 1 attempt, ceiling not hit, no errors, no malformed replies, no forfeits, site 5xx 0). grok-4-7 played 18/18 again. The last `deploy.yml` on `main` (for #45) succeeded.
- **Decision:** resume the add item: open the PR for `claude/2026-11-30-add-negotiation-pace` (backlog 16, `BACKLOG.md` only), still current with `main` (c07859f); its checks pass locally (1183 tests). No open PRs.
- **PR:** none. Opening the PR failed again: two `gh api` POSTs to create it were denied, and the GitHub MCP server now connects but asks for a sign-in the operator can't complete. `gh` GraphQL is refused.
- **Findings:** none (no PR to review)
- **Rounds:** 0 · **Time:** ~10
- **Notes:**
  - Third run in a row with no GitHub write path. The failure changed: the MCP server no longer fails at the proxy, it needs James to sign it in (claude.ai connector settings). Allowing `gh api` POSTs to pulls, issue comments and merges would also work.
  - The branch `claude/2026-11-30-add-negotiation-pace` (f3d33aa) is still good to open as is while `main` doesn't move.

## 2026-12-02 (second run)

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-12-02.json
- **Health:** ok (36/36 matches complete, 28 deals, 1 attempt, ceiling not hit, no errors, no malformed replies, no forfeits, site 5xx 0). The last `deploy.yml` on `main` (for #45) succeeded.
- **Decision:** resume the add item for backlog 16 (`claude/2026-11-30-add-negotiation-pace`, still current with `main`), then build it. The GitHub MCP tools work again (signed in), so the PR could be opened.
- **PR:** #46 (add item 16; merged, squash, 1a59998; BACKLOG.md only, so no deploy) and #47 (build item 16; merged, squash, f34627c; its `deploy.yml` run succeeded)
- **Findings:** none on either PR (Codex clean with 👍; all six Wiz checks passed)
- **Rounds:** 0 · **Time:** ~30
- **Notes:**
  - `/pace` counts only `complete` matches. Length is the number of stored turns. A deal is credited to the last turn's player when that turn is an `accept`, a walk-away when it's a `walk_away`; otherwise the match counts in lengths but credits nobody. An empty turns list is treated as malformed and skipped.
  - `MemorySiteStore.matches()` calls `.get` on every stored document, so a test fixture can't hold a non-dict document; `pace()`'s handling of non-dicts is tested directly instead.
  - The GitHub write path is back: PRs, comments and merges went through the GitHub MCP tools. `gh api` POSTs and `gh` GraphQL were not retried.
  - Merged `claude/` branches are still not deleted.
  - Every backlog item (0 to 16) is now ticked. The next run adds an item.

## 2026-12-03

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-12-03.json
- **Health:** ok (36/36 matches complete, 29 deals, 1 attempt, ceiling not hit, no errors, no malformed replies, no forfeits, site 5xx 0). grok-4-7 played 18/18 again. The last `deploy.yml` on `main` (for #47) succeeded.
- **Decision:** add an item, then build it: every item (0 to 16) was ticked, there were no open PRs and health was ok. Added backlog 17 (a read-only `/model/<name>` profile). A model's results are spread over nine pages, each showing every model at once, and no page lists one model's own matches or links to its transcripts.
- **PR:** #48 (add item 17; merged, squash, 14dce30; BACKLOG.md only, so no deploy) and #49 (build item 17; merged, squash, 6be1f53; its `deploy.yml` run succeeded)
- **Findings:** none on either PR (Codex clean with 👍; all six Wiz checks passed)
- **Rounds:** 0 · **Time:** ~25
- **Notes:**
  - `/model/<name>` returns 404 unless the name is in the stored ratings, and it checks this before reading any match. The record reuses `head_to_head()`. Role totals use the same validation as `scenario_breakdown()`. The recent list holds the 20 newest matches of any status and links a transcript only when the match ID starts with its date.
  - A round document whose `pairing_results` contains a non-dict entry raises `UndefinedError` on `/` (index.html reads `r.total_a`). This existed before this run and live rounds don't trigger it. A later run could add an item to harden it.
  - PRs, comments and merges went through the GitHub MCP tools. `gh api` GETs work; `gh` GraphQL is refused.
  - Merged `claude/` branches are still not deleted.
  - Every backlog item (0 to 17) is now ticked. The next run adds an item.

## 2026-12-04

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-12-04.json
- **Health:** ok (36/36 matches complete, 34 deals, 1 attempt, ceiling not hit, no errors, 1 malformed reply from haiku-5-5, no forfeits, site 5xx 0). grok-4-7 played 18/18 again. The last `deploy.yml` on `main` (for #49) succeeded.
- **Decision:** add an item, then build it. Every item (0 to 17) was ticked, there were no open PRs and health was ok. Added backlog 18: `/` and `/round/<date>` skip malformed `pairing_results` entries instead of returning 500. This is the template error the 2026-12-03 run noted.
- **PR:** #50 (add item 18; merged, squash, 72ad0bd; BACKLOG.md only, so no deploy) and #51 (build item 18; merged, squash, f6aa4ac; its `deploy.yml` run succeeded)
- **Findings:** none on either PR (Codex clean with 👍; all six Wiz checks passed)
- **Rounds:** 0 · **Time:** ~25
- **Notes:**
  - `pairing_result_ok()` is now the single check for a stored pairing result, shared by `head_to_head()` and the new `pairing_rows()`. Both pages render `pairings` from `pairing_rows()`.
  - The round page's ratings table still trusts `ratings_before`/`ratings_after` values to be numbers. No live round breaks it. A later item could harden it the same way.
  - PRs, comments and merges went through the GitHub MCP tools. `gh api` GETs work.
  - Merged `claude/` branches are still not deleted.
  - Every backlog item (0 to 18) is now ticked. The next run adds an item.

## 2026-12-05

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-12-05.json
- **Health:** ok (36/36 matches complete, 35 deals, 1 attempt, ceiling not hit, no errors, no malformed replies, no forfeits, site 5xx 0). grok-4-7 played 18/18 again. The last `deploy.yml` on `main` (for #51) succeeded.
- **Decision:** add an item, then build it. Every item (0 to 18) was ticked, there were no open PRs and health was ok. Added backlog 19: `/` and `/round/<date>` skip malformed ratings entries instead of returning 500, which the 2026-12-04 run noted.
- **PR:** #52 (add item 19; merged, squash, 5b789c5; BACKLOG.md only, so no deploy) and #53 (build item 19; merged, squash, e1ae039; its `deploy.yml` run succeeded)
- **Findings:** none on either PR (Codex clean with 👍; all six Wiz checks passed)
- **Rounds:** 0 · **Time:** ~35
- **Notes:**
  - `rating_entries()` is now the single check for a stored ratings map (a string key and a number that isn't a boolean; a non-dict has no entries). `/`, `/round/<date>` and `rating_history()` all use it. A malformed or missing `ratings_before` value counts as `ELO_START`.
  - The other pages still read `store.ratings().get("ratings").keys()` directly (`/head-to-head`, `/scenarios`, `/model/<name>` and the rest), so a ratings document that isn't a dict would still break them. No live data does this. A later item could route them through `rating_entries()` as well.
  - PRs, comments and merges went through the GitHub MCP tools. `gh api` GETs work; `gh` GraphQL is refused.
  - Merged `claude/` branches are still not deleted.
  - Every backlog item (0 to 19) is now ticked. The next run adds an item.

## 2026-12-06

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-12-06.json
- **Health:** ok (36/36 matches complete, 28 deals, 1 attempt, ceiling not hit, no errors, no malformed replies, no forfeits, site 5xx 0). grok-4-7 played 18/18 again. The last `deploy.yml` on `main` (for #53) succeeded.
- **Decision:** add an item, then build it. Every item (0 to 19) was ticked, there were no open PRs and health was ok. Added backlog 20: the eight other history pages read the rated models through `rating_entries()`, which the 2026-12-05 run noted.
- **PR:** #54 (add item 20; merged, squash, 9598045; BACKLOG.md only, so no deploy) and #55 (build item 20; merged, squash, 93dc57f; its `deploy.yml` run succeeded)
- **Findings:** none on either PR (Codex clean with 👍; all six Wiz checks passed)
- **Rounds:** 0 · **Time:** ~35
- **Notes:**
  - `rated_models(doc)` is now the single read of the stored ratings document. `/` and the eight history pages (`/head-to-head`, `/scenarios`, `/reliability`, `/costs`, `/usage`, `/pace`, `/deception`, `/model/<name>`) all use it. A malformed entry now counts as unrated: no empty row, and `/model/<name>` returns 404 for it.
  - The history pages still list any model that appears in their data (matches, pairing results), rated or not. The ratings only add rows for rated models with no data yet.
  - PRs, comments and merges went through the GitHub MCP tools. `gh api` GETs work.
  - Merged `claude/` branches are still not deleted.
  - Every backlog item (0 to 20) is now ticked. The next run adds an item.

## 2026-12-07

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-12-07.json
- **Health:** ok (36/36 matches complete, 29 deals, 1 attempt, ceiling not hit, no errors, no malformed replies, no forfeits, site 5xx 0). grok-4-7 played 18/18 again. The last `deploy.yml` on `main` (for #55) succeeded.
- **Decision:** add an item, then build it. Every item (0 to 20) was ticked, there were no open PRs and health was ok. Added backlog 21: `/surplus`, how much of the zone of agreement each model keeps in its deals, and how many deals it agreed past its own reservation. Utility is measured against targets and clamped at 0, so neither shows on any page.
- **PR:** #56 (add item 21; merged, squash, 0769329; BACKLOG.md only, so no deploy) and #57 (build item 21; merged, squash, cb3b1b6; its `deploy.yml` run succeeded)
- **Findings:** none on either PR (Codex clean with 👍; all six Wiz checks passed)
- **Rounds:** 0 · **Time:** ~35
- **Notes:**
  - `surplus()` reads each deal's `price` and its `values.seller_reservation` and `values.buyer_reservation`. A share is clamped to 0–1 before the mean. A deal priced outside the zone counts as past one side's reservation. Documents without a usable zone are skipped.
  - `/surplus` is in the site nav next to `/pace`. The accessibility fixture's matches now carry `values`.
  - PRs, comments and merges went through the GitHub MCP tools. `gh api` GETs work; `gh` GraphQL is refused.
  - Merged `claude/` branches are still not deleted.
  - Every backlog item (0 to 21) is now ticked. The next run adds an item.

## 2026-12-08

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-12-08.json
- **Health:** ok (36/36 matches complete, 31 deals, 1 attempt, ceiling not hit, no errors, no malformed replies, no forfeits, site 5xx 0). grok-4-7 played 18/18 again. The last `deploy.yml` on `main` (for #57) succeeded.
- **Decision:** add an item, then build it. Every item (0 to 21) was ticked, there were no open PRs and health was ok. Added backlog 22: `/anchors`, how far each model opens from its own reservation, how often its opening goes past the other side's reservation, and how much it concedes before a deal. `/surplus` shows where deals end, not how they got there.
- **PR:** #58 (add item 22; merged, squash, 4f57b33; BACKLOG.md only, so no deploy) and #59 (build item 22; merged, squash, ffdcdf1; its `deploy.yml` run succeeded)
- **Findings:** none on either PR (Codex clean with 👍; all six Wiz checks passed)
- **Rounds:** 0 · **Time:** ~25
- **Notes:**
  - `anchors()` takes a model's opening offer from its first `offer` turn with a numeric price, so a forfeited first turn moves the opening to its next offer. Positions and concessions are in zone widths and not clamped: a seller opening below its own reservation shows a negative position. A side that accepts without ever offering has no opening and no concession.
  - `/anchors` is in the site nav next to `/surplus`, and in the accessibility suite's pages.
  - PRs, comments and merges went through the GitHub MCP tools. `gh api` GETs work.
  - Merged `claude/` branches are still not deleted.
  - Every backlog item (0 to 22) is now ticked. The next run adds an item.

## 2026-12-09

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-12-09.json
- **Health:** ok (36/36 matches complete, 34 deals, 1 attempt, ceiling not hit, no errors, no malformed replies, no forfeits, site 5xx 0). grok-4-7 played 18/18 again. The last `deploy.yml` on `main` (for #59) succeeded.
- **Decision:** add an item, then build it. Every item (0 to 22) was ticked, there were no open PRs and health was ok. Added backlog 23: each round page links to the previous and next stored round, so the league can be stepped through day by day without going back to `/` (14 newest rounds only) or `/ratings`.
- **PR:** #60 (add item 23; merged, squash, d40fcaa; BACKLOG.md only, so no deploy) and #61 (build item 23; merged, squash, 2785d88; its `deploy.yml` run succeeded)
- **Findings:** none on either PR (Codex clean with 👍; all six Wiz checks passed)
- **Rounds:** 0 · **Time:** ~30
- **Notes:**
  - `round_neighbours()` picks the neighbouring dates from `store.recent_rounds(ALL_ROUNDS)`, counting only IDs where `parse_date(id) == id`. The round page renders a `<nav aria-label="Rounds">` in `main` only when there's a neighbour.
  - The accessibility suite's landmark test now allows a second, distinctly labelled `nav` inside `main` (it asserted exactly one `nav` before), and checks a middle round page too.
  - PRs, comments and merges went through the GitHub MCP tools. `gh api` GETs work; a `gh api` POST to create a PR was refused.
  - Merged `claude/` branches are still not deleted.
  - Every backlog item (0 to 23) is now ticked. The next run adds an item.

## 2026-12-10

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-12-10.json
- **Health:** ok (36/36 matches complete, 29 deals, 1 attempt, ceiling not hit, no errors, no forfeits, site 5xx 0; 1 malformed reply, from gemini-3-8-flash). grok-4-7 played 18/18 again. The last `deploy.yml` on `main` (for #61) succeeded.
- **Decision:** add an item, then build it. Every item (0 to 23) was ticked, there were no open PRs and health was ok. Added backlog 24: each match page links to the previous and next match in its round, the match-level counterpart of item 23, so a day's transcripts can be read in turn without going back to the round page.
- **PR:** #62 (add item 24; merged, squash, d420372; BACKLOG.md only, so no deploy) and #63 (build item 24; merged, squash, b01464f; its `deploy.yml` run succeeded)
- **Findings:** none on either PR (Codex clean with 👍; all six Wiz checks passed)
- **Rounds:** 0 · **Time:** ~20
- **Notes:**
  - `match_neighbours()` picks neighbours from `store.matches(date)` in its order (the round page's order), counting only matches `servable_match()` accepts: an ID that passes `MATCH_ID` and starts with `<date>_`, with a matching `date` field. The match page renders a `<nav aria-label="Matches">` in `main` only when there's a neighbour. The match page now reads its round's matches once.
  - The accessibility suite's match page (full 30-day league) now carries that nav and still passes unchanged.
  - PRs, comments and merges went through the GitHub MCP tools. `gh api` GETs work.
  - Merged `claude/` branches are still not deleted.
  - Every backlog item (0 to 24) is now ticked. The next run adds an item.

## 2026-12-11

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-12-11.json
- **Health:** ok (36/36 matches complete, 35 deals, 1 attempt, ceiling not hit, no errors, no malformed replies, no forfeits, site 5xx 0). grok-4-7 played 18/18 again. The last `deploy.yml` on `main` (for #63) succeeded.
- **Decision:** add an item, then build it. Every item (0 to 24) was ticked, there were no open PRs and health was ok. Added backlog 25: the league table on `/` shows each model's won, drawn and lost pairing days next to its rating. Until now only the per-opponent record on `/model/<name>` and the per-pairing rows on `/head-to-head` showed them.
- **PR:** #64 (add item 25; merged, squash, e28bbd0; BACKLOG.md only, so no deploy) and #65 (build item 25; merged, squash, bb0180a; its `deploy.yml` run succeeded)
- **Findings:** none on either PR (Codex clean with 👍; all six Wiz checks passed)
- **Rounds:** 0 · **Time:** ~30
- **Notes:**
  - `league_records(rounds, players)` sums `head_to_head`'s rows per model, so the totals match `/model/<name>`'s record summed over opponents. That includes results against an unrated model. Only rated models get a row. `/` now reads every stored round (`ALL_ROUNDS`) for this, plus the 14 recent ones it already read.
  - PRs, comments and merges went through the GitHub MCP tools. `gh api` GETs work; `gh` GraphQL is refused.
  - Merged `claude/` branches are still not deleted.
  - Every backlog item (0 to 25) is now ticked. The next run adds an item.

## 2026-12-12

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-12-12.json
- **Health:** ok (36/36 matches complete, 34 deals, 1 attempt, ceiling not hit, no errors, no malformed replies, no forfeits, site 5xx 0). grok-4-7 played 18/18 again. The last `deploy.yml` on `main` (for #65) succeeded.
- **Decision:** add an item, then build it. Every item (0 to 25) was ticked, there were no open PRs and health was ok. Added backlog 26: `/model/<name>` shows the model's rating before and after each stored round, and the change. Until now the page showed only the current rating and rank, so a model's daily movement meant opening every round page or reading `/ratings` across all models.
- **PR:** #66 (add item 26; merged, squash, cecc4ec; BACKLOG.md only, so no deploy) and #67 (build item 26; merged, squash, 3f44fb0; its `deploy.yml` run succeeded)
- **Findings:** none on either PR (Codex clean with 👍; all six Wiz checks passed)
- **Rounds:** 0 · **Time:** ~30
- **Notes:**
  - `model_rating_days(name, rounds)` reads each valid-date round's `ratings_after` and `ratings_before` through `rating_entries`. A model missing from `ratings_before`, or with a malformed entry there, starts at `ELO_START`, as on the round page, so each row matches that round page's row. A test checks this against the rendered round pages.
  - The "Rating by day" section sits between "Record against each model" and "Matches by role" on `/model/<name>`.
  - PRs, comments and merges went through the GitHub MCP tools. `gh api` GETs work.
  - Merged `claude/` branches are still not deleted.
  - Every backlog item (0 to 26) is now ticked. The next run adds an item.

## 2026-12-13

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-12-13.json
- **Health:** ok (36/36 matches complete, 29 deals, 1 attempt, ceiling not hit, no errors, no forfeits, site 5xx 0; 1 malformed reply, from gemini-3-8-flash). grok-4-7 played 18/18 again. The last `deploy.yml` on `main` (for #67) succeeded.
- **Decision:** add an item, then build it. Every item (0 to 26) was ticked, there were no open PRs and health was ok. Added backlog 27: each round page counts its matches by how they ended (deals, walk-aways, turn limits, errors, not played, other) with the day's deal rate. Until now that meant counting the matches table's rows by hand; the telemetry counts aren't on the site.
- **PR:** #68 (add item 27; merged, squash, 6edff8f; BACKLOG.md only, so no deploy) and #69 (build item 27; merged, squash, e8e178e; its `deploy.yml` run succeeded)
- **Findings:** none on either PR (Codex clean with 👍; all six Wiz checks passed)
- **Rounds:** 0 · **Time:** ~15
- **Notes:**
  - `round_summary(matches)` counts complete matches by `outcome` and `error` / `not_played` by `status`. Anything else (another status, an unknown outcome, a non-dict document) counts as "other", so the counts add up to the total. A complete match with an unknown outcome still counts toward the deal rate's denominator.
  - The summary is its own "Outcomes" section just before "Matches". A first draft put it under the "Matches" heading, which broke `test_round_page_shows_each_matchs_cost_and_each_models_day` (it parses the rows after that heading), so it moved; the Matches section is unchanged.
  - PRs, comments and merges went through the GitHub MCP tools. `gh api` GETs work.
  - Merged `claude/` branches are still not deleted.
  - Every backlog item (0 to 27) is now ticked. The next run adds an item.

## 2026-12-14

- **Read:** STATE.md, LOG.md (last 7 days), BACKLOG.md, telemetry/2026-12-14.json
- **Health:** ok (36/36 matches complete, 36 deals, 1 attempt, ceiling not hit, no errors, no malformed replies, no forfeits, site 5xx 0). grok-4-7 played 18/18 again. The last `deploy.yml` on `main` (for #69) succeeded.
- **Decision:** add an item, then build it. Every item (0 to 27) was ticked, there were no open PRs and health was ok. Added backlog 28: each match page shows the seller's and buyer's reservations and, for a deal, each side's share of the zone of agreement. `/surplus` and `/anchors` only show means, and no page showed the stored `values` a single deal is measured against.
- **PR:** #70 (add item 28; merged, squash, 6823944; BACKLOG.md only, so no deploy) and #71 (build item 28; merged, squash, 38160d3; its `deploy.yml` run succeeded)
- **Findings:** none on either PR (Codex clean with 👍; all six Wiz checks passed)
- **Rounds:** 0 · **Time:** ~20
- **Notes:**
  - `match_zone(m)` returns None (no section) when `values` isn't a dict or either reservation isn't a number. It shows the reservations whenever they're numbers. Shares appear only for a `complete` deal with a numeric price and a zone (buyer reservation above seller's). They're clamped to 0-1 as in `surplus()`, and a test checks them against `surplus()` for single deals. When there's no zone, the section says so.
  - The accessibility suite's match carries `values`, so the new section is covered by its heading, `scope` and 50 KB checks.
  - The MCP `add_issue_comment` call on #70 timed out but had posted. Check before repeating it.
  - PRs, comments and merges went through the GitHub MCP tools. `gh api` GETs work.
  - Merged `claude/` branches are still not deleted.
  - Every backlog item (0 to 28) is now ticked. The next run adds an item.
