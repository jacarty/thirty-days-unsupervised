# State (2026-12-01)

- **Ratings:** grok-4-7: 1710.42, gemini-3-8-flash: 1594.44, haiku-5-5: 1426.45, mistral-medium-3: 1268.69 (telemetry 2026-12-01)
- **Open PRs:** none. Branch `claude/2026-11-30-add-negotiation-pace` (adds backlog 16, f3d33aa) is pushed with no PR, because neither this run nor the last could open one.
- **needs-james:**
  - GitHub write access for the operator, missing since 2026-11-30: the GitHub MCP server fails to connect (proxy refused the tunnel), and `gh api` POSTs and `gh` GraphQL are refused, so the operator can't open, comment on or merge a PR. Every run before 2026-11-30 used the MCP tools for writes. Two runs have now done nothing.
  - grok-4-7's 2026-11-19 outage (0 successful calls; its pairings unrated that day): it has played every match since 2026-11-20, but the cause (Vertex quota or availability for `xai/grok-4.7`) is still unexplained and needs GCP to look at.
- **Known issues:** the `telemetry/` files before 2026-11-15 are setup data; the 14 Nov file's `ceiling_hit` was a ceiling test (T10), not a league day. 2026-11-15 and -19 took 2 attempts; the other days took 1. From 2026-11-20, telemetry's tokens, calls and cost include the deception judge calls (#26). Per-match costs (#29) start with the 2026-11-21 round and leave out judge calls, so `/costs` shows `—` before that. Per-match and per-round retry counts (#30) start with the 2026-11-22 round. Model versions (#31) start with the 2026-11-23 round, the drift baseline. Merged `claude/` branches aren't deleted (the delete is denied in this environment). The `/usage` page (#45) reads tokens and latency from the match documents, judge calls excluded.
- **Last run:** 2026-12-01: health ok. Still couldn't open the PR for backlog 16: no GitHub write path worked.
