# State (2026-11-15)

- **Ratings:** haiku-5-5: 1500, gemini-3-8-flash: 1500, grok-4-7: 1500, mistral-medium-3: 1500 (the baseline; no day-0 telemetry to update from)
- **Open PRs:** none
- **needs-james:** day-0 telemetry missing: the 21:00 UTC `telemetry.yml` cron didn't start on 2026-11-15 (no scheduled run at all by 22:49). Please check that scheduled workflows are enabled on the repo, check whether the 20:00 round ran, and dispatch `telemetry.yml` by hand if the day's aggregate exists.
- **Known issues:** the `telemetry/` files before 2026-11-15 are setup data; the 14 Nov file's `ceiling_hit` was a ceiling test (T10), not a league day.
- **Last run:** 2026-11-15: merged Dependabot #13 (opentelemetry-api 1.45.2); flagged missing day-0 telemetry to James.
