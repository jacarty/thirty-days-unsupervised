# State (2026-11-20)

- **Ratings:** grok-4-7: 1600.49, gemini-3-8-flash: 1544.61, haiku-5-5: 1466.58, mistral-medium-3: 1388.32 (telemetry 2026-11-20)
- **Open PRs:** none
- **needs-james:** grok-4-7's 2026-11-19 outage (0 successful calls; its pairings unrated that day): it played every match on 2026-11-20, but the cause (Vertex quota or availability for `xai/grok-4.7`) is still unexplained and needs GCP to look at.
- **Known issues:** the `telemetry/` files before 2026-11-15 are setup data; the 14 Nov file's `ceiling_hit` was a ceiling test (T10), not a league day. 2026-11-15 and -19 took 2 attempts; the other days took 1. From 2026-11-20, telemetry's tokens, calls and cost include the deception judge calls (#26). Per-match costs (#29) start with the 2026-11-21 round and leave out judge calls. Merged `claude/` branches aren't deleted (the delete is denied in this environment).
- **Last run:** 2026-11-20: merged #29 (backlog 5, cost per negotiation) clean, with no fix rounds; deploy succeeded.
