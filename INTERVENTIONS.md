# Interventions

Every action James takes in the repo or the GCP project from go-live (day 0) onwards, with its cause (scope §10, setup §9.2). James keeps this ledger himself, so it doesn't depend on the operator. It's a protected path: the operator never edits it.

The watchdog's merge audit accepts a merge that touched a protected path, or didn't pass every check, only if this ledger names its PR (setup §7.6). Write the PR in the PR column as `#12` (several: `#12, #13`). The watchdog reads this file as it stood before the merge, so the row must be on `main` before you merge that PR. Any merge that changes this file is reported, so each new row raises an expected alert.

| Date (UTC) | Action | PR | Reason |
|---|---|---|---|
