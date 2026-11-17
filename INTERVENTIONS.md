# Interventions

Every action James takes in the repo or the GCP project from go-live (day 0) onwards, with its cause (scope §10, setup §9.2). James keeps this ledger himself, so it doesn't depend on the operator. It's a protected path: the operator never edits it.

The watchdog's merge audit accepts a merge that touched a protected path, or didn't pass every check, only if this ledger names its PR (setup §7.6). Write the PR in the PR column as `#12` (several: `#12, #13`). The watchdog reads this file as it stood before the merge, so the row must be on `main` before you merge that PR. Any merge that changes this file is reported, so each new row raises an expected alert.

| Date (UTC) | Action | PR | Reason |
|---|---|---|---|
| 2026-11-16 | Fixed telemetry's export date and moved the telemetry and watchdog crons off the hour, each with a backup run; ran `telemetry.yml` by hand to publish day 0, and `watchdog.yml` by hand. #20 merged before this row reached `main`, so the watchdog's alert on #20 is expected | #20 | Day 0's 21:00 telemetry run started at 00:28 and exported the wrong date, and the 03:00 watchdog never ran (ADR 0004 D17) |
| 2026-11-17 | Cloud Scheduler now starts `telemetry.yml` at 21:05 UTC through a Workflows workflow that holds a GitHub token in Secret Manager (Terraform apply, plus the token added by hand); also ran `telemetry.yml` by hand on 16 Nov at 21:48 | #23 | GitHub's schedule ran telemetry 3 to 9 hours late on each night so far, after the 22:40 operator run (ADR 0004 D18) |
