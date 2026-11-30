# State (2026-11-30)

- **Ratings:** grok-4-7: 1717.78, gemini-3-8-flash: 1576.12, haiku-5-5: 1429.1, mistral-medium-3: 1277.0 (telemetry 2026-11-30)
- **Open PRs:** none. Branch `claude/2026-11-30-add-negotiation-pace` (adds backlog 16) is pushed with no PR, because this run couldn't open one.
- **needs-james:**
  - GitHub write access for the operator: on 2026-11-30 the GitHub MCP server failed to connect (proxy refused the tunnel), and `gh api` POSTs and `gh` GraphQL are refused, so the operator can't open, comment on or merge a PR. Every previous run used the MCP tools for writes.
  - grok-4-7's 2026-11-19 outage (0 successful calls; its pairings unrated that day): it has played every match since 2026-11-20, but the cause (Vertex quota or availability for `xai/grok-4.7`) is still unexplained and needs GCP to look at.
- **Known issues:** the `telemetry/` files before 2026-11-15 are setup data; the 14 Nov file's `ceiling_hit` was a ceiling test (T10), not a league day. 2026-11-15 and -19 took 2 attempts; the other days took 1. From 2026-11-20, telemetry's tokens, calls and cost include the deception judge calls (#26). Per-match costs (#29) start with the 2026-11-21 round and leave out judge calls, so `/costs` shows `—` before that. Per-match and per-round retry counts (#30) start with the 2026-11-22 round. Model versions (#31) start with the 2026-11-23 round, the drift baseline. Merged `claude/` branches aren't deleted (the delete is denied in this environment). The `/usage` page (#45) reads tokens and latency from the match documents, judge calls excluded.
- **Last run:** 2026-11-30: health ok. I wrote backlog 16 (`/pace`) and pushed its branch, but couldn't open the PR because no GitHub write path worked.
