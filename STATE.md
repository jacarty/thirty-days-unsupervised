# State (2026-12-04)

- **Ratings:** grok-4-7: 1736.74, gemini-3-8-flash: 1597.67, haiku-5-5: 1404.56, mistral-medium-3: 1261.03 (telemetry 2026-12-04)
- **Open PRs:** none
- **needs-james:**
  - grok-4-7's 2026-11-19 outage (0 successful calls; its pairings unrated that day): it has played every match since 2026-11-20, but the cause (Vertex quota or availability for `xai/grok-4.7`) is still unexplained and needs GCP to look at.
- **Known issues:** the `telemetry/` files before 2026-11-15 are setup data; the 14 Nov file's `ceiling_hit` was a ceiling test (T10), not a league day. 2026-11-15 and -19 took 2 attempts; the other days took 1. From 2026-11-20, telemetry's tokens, calls and cost include the deception judge calls (#26). Per-match costs (#29) start with the 2026-11-21 round and leave out judge calls, so `/costs` shows `—` before that. Per-match and per-round retry counts (#30) start with the 2026-11-22 round. Model versions (#31) start with the 2026-11-23 round, the drift baseline. Merged `claude/` branches aren't deleted (the delete is denied in this environment). The `/usage` page (#45) reads tokens and latency from the match documents, judge calls excluded. `gh api` POSTs and `gh` GraphQL are refused here; writes go through the GitHub MCP tools.
- **Last run:** 2026-12-04: added and built backlog 18 (malformed pairing results on `/` and `/round/<date>`, #50 and #51, both merged; deploy succeeded).
