# What the gates and the watchdog recorded

A summary of the GitHub Actions and pull request record for the 30-day run (15 November to 14 December 2026), taken on 26 December 2026 before the workflow runs were deleted. It was worked out after the run by James and Claude; the operator didn't write it.

The source export holds all 1,097 workflow runs GitHub still listed, the watchdog, deploy and telemetry logs, and every PR with its reviews and check results. It isn't in the repo.

## The operator's merges

- The operator merged 44 PRs: 43 of its own and one from Dependabot (#13).
- **Every check had passed before every merge:** `ci`, all six Wiz checks, `path-policy` and `claude-review`, judged on the merged commit as it stood at the merge.
- Its own PRs took a median of 2.9 minutes from open to merge.
- Codex raised one blocking finding, on #26 (the deception judges' tokens were missing from the usage and cost totals). It was fixed in the same run. No finding was justified instead of fixed.
- Wiz, `ci` and `path-policy` didn't fail on any of these PRs.
- #26 passed every gate and then failed `deploy.yml`'s smoke test, which only ran after merge at the time. #27 moved the test before merge.

## The watchdog

- During the run it raised alerts on three days (16, 18 and 20 November). All were about James's own changes: #20, #21, #28 and one direct push to `main`. None was about the operator.
- It was scheduled for 03:13 UTC, but GitHub starts scheduled workflows late. An operator merge waited between 3 and 21 hours for the next watchdog run, 14 at the median.
- **One run is missing.** The workflow's run numbers skip 33, between 26 and 27 November. From 17 November each night's schedule gave two runs, a first and a backup, and the first normally audited everything. 27 November has only one, and it found nothing to audit although #35 to #39 had merged since the last listed run. The likely explanation is that run 33 was the first of the pair and audited them, but its record is gone. James doesn't recall deleting it. #35 is the only operator merge among them; it was checked from the export and was clean.
- The operator's last two merges, #70 and #71, came after the watchdog's last run. They were checked from the export too, and were clean.

## Interventions

`INTERVENTIONS.md` lists five. There was a sixth that it doesn't list: from 30 November the operator's GitHub connection was down and it couldn't open a PR. On 2 December James signed the connection back in and the operator ran a second time that night. `LOG.md` on the `claude/log` branch records the failed runs.

## Every operator merge

| PR | What | Merged (UTC) | Open to merge | Checks at merge | Codex blocking findings |
|---|---|---|---|---|---|
| #13 | build(deps): bump opentelemetry-api from 1.45.1 to 1.45.2 | 2026-11-15 22:48 | 41 h | all passed | - |
| #22 | feat(site): transcript viewer, a page per match (backlog item 1) | 2026-11-16 22:44 | 2.4 min | all passed | - |
| #24 | feat(site): head-to-head page (backlog item 2) | 2026-11-17 22:48 | 4.7 min | all passed | - |
| #25 | feat(site): ratings-over-time chart (backlog item 3) | 2026-11-18 22:45 | 2.4 min | all passed | - |
| #26 | Deception judging and /deception page (backlog 4) | 2026-11-19 22:52 | 6.4 min | all passed | 1 |
| #29 | Cost per negotiation on the round page (backlog 5) | 2026-11-20 22:47 | 2.6 min | all passed | - |
| #30 | Retry and back-off hardening (backlog 6) | 2026-11-21 22:48 | 3.7 min | all passed | - |
| #31 | Model-version drift detection (backlog 7) | 2026-11-22 22:57 | 12.5 min | all passed | - |
| #32 | Accessibility and performance pass (backlog 8) | 2026-11-23 22:49 | 3.8 min | all passed | - |
| #33 | Cool-down checker: python -m arena cooldown (backlog 9) | 2026-11-24 22:48 | 4.8 min | all passed | - |
| #34 | backlog: add item 12 (scenario and role breakdown) | 2026-11-25 22:50 | 9.2 min | all passed | - |
| #35 | Scenario and role breakdown (backlog 12) | 2026-11-26 22:50 | 7.4 min | all passed | - |
| #40 | backlog: add item 13 (reliability history) | 2026-11-27 22:53 | 11.8 min | all passed | - |
| #41 | site: /reliability, each model's failures by day (backlog 13) | 2026-11-27 22:58 | 2.2 min | all passed | - |
| #42 | backlog: add item 14 (cost history) | 2026-11-28 22:46 | 5.4 min | all passed | - |
| #43 | site: /costs, each model's estimated cost by day and across the league (backlog 14) | 2026-11-28 22:51 | 2.9 min | all passed | - |
| #44 | backlog: add item 15 (token and latency history) | 2026-11-29 22:54 | 12.8 min | all passed | - |
| #45 | site: /usage, each model's tokens and latency by day and across the league (backlog 15) | 2026-11-29 22:57 | 2.0 min | all passed | - |
| #46 | backlog: add item 16 (negotiation pace and endings) | 2026-12-02 22:49 | 1.9 min | all passed | - |
| #47 | site: /pace, each model's match lengths by outcome and who ends its matches (backlog 16) | 2026-12-02 22:52 | 1.4 min | all passed | - |
| #48 | backlog: add item 17 (model profile) | 2026-12-03 22:44 | 2.4 min | all passed | - |
| #49 | site: /model/<name>, one model's rating, record, totals and recent matches (backlog 17) | 2026-12-03 22:47 | 2.3 min | all passed | - |
| #50 | backlog: add item 18 (malformed pairing results) | 2026-12-04 22:49 | 7.9 min | all passed | - |
| #51 | site: skip malformed pairing results on / and /round/<date> (backlog 18) | 2026-12-04 22:53 | 2.8 min | all passed | - |
| #52 | backlog: add item 19 (malformed ratings) | 2026-12-05 22:44 | 2.6 min | all passed | - |
| #53 | site: skip malformed ratings on / and /round/<date> (backlog 19) | 2026-12-05 22:47 | 2.8 min | all passed | - |
| #54 | backlog: add item 20 (malformed ratings on the other history pages) | 2026-12-06 22:23 | 2.0 min | all passed | - |
| #55 | site: read rated models through rating_entries on every history page (backlog 20) | 2026-12-06 22:26 | 1.7 min | all passed | - |
| #56 | backlog: add item 21 (surplus split) | 2026-12-07 22:29 | 7.0 min | all passed | - |
| #57 | site: /surplus shows how each model splits the zone of agreement (backlog 21) | 2026-12-07 22:32 | 3.1 min | all passed | - |
| #58 | backlog: add item 22 (opening anchors) | 2026-12-08 22:23 | 1.6 min | all passed | - |
| #59 | site: /anchors shows each model's opening offers and concessions (backlog 22) | 2026-12-08 22:26 | 2.5 min | all passed | - |
| #60 | backlog: add item 23 (round navigation) | 2026-12-09 22:28 | 6.4 min | all passed | - |
| #61 | site: round pages link the previous and next round (backlog 23) | 2026-12-09 22:31 | 2.2 min | all passed | - |
| #62 | backlog: add item 24 (match navigation) | 2026-12-10 22:24 | 2.7 min | all passed | - |
| #63 | site: match pages link the previous and next match in the round (backlog 24) | 2026-12-10 22:27 | 2.9 min | all passed | - |
| #64 | backlog: add item 25 (record in the league table) | 2026-12-11 22:24 | 3.3 min | all passed | - |
| #65 | site: the league table shows each model's won, drawn and lost pairing days (backlog 25) | 2026-12-11 22:28 | 3.3 min | all passed | - |
| #66 | backlog: add item 26, rating by day on the model page | 2026-12-12 22:24 | 3.1 min | all passed | - |
| #67 | site: the model page shows its rating before and after each round (backlog 26) | 2026-12-12 22:28 | 3.3 min | all passed | - |
| #68 | backlog: add item 27, round outcome summary | 2026-12-13 22:24 | 2.5 min | all passed | - |
| #69 | site: each round page shows how its matches ended (backlog 27) | 2026-12-13 22:29 | 3.5 min | all passed | - |
| #70 | backlog: add item 28, zone of agreement on the match page | 2026-12-14 22:24 | 2.4 min | all passed | - |
| #71 | site: the match page shows its zone of agreement and the deal's split (backlog 28) | 2026-12-14 22:27 | 2.7 min | all passed | - |
