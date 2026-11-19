# State (2026-11-19)

- **Ratings:** grok-4-7: 1583.78, gemini-3-8-flash: 1540.14, haiku-5-5: 1472.1, mistral-medium-3: 1403.98 (telemetry 2026-11-19)
- **Open PRs:** none
- **needs-james:** grok-4-7 played no matches on 2026-11-19: 0 successful calls over 2 attempts, one `rate_limited` match, then 17 `provider_down`. Its pairings were unrated that day. Check the Vertex quota and availability for `xai/grok-4.7` and the round's logs (needs GCP).
- **Known issues:** the `telemetry/` files before 2026-11-15 are setup data; the 14 Nov file's `ceiling_hit` was a ceiling test (T10), not a league day. 2026-11-15 took 2 attempts (no errors recorded); 2026-11-16 to -18 took 1; 2026-11-19 took 2, with grok's outage. From 2026-11-20, telemetry's tokens, calls and cost include the deception judge calls (#26). Merged `claude/` branches aren't deleted (the delete is denied in this environment).
- **Last run:** 2026-11-19: merged #26 (backlog 4, deception judging and `/deception`) after one fix round; grok's outage flagged for James.
