# 0002 — Site, deploy and telemetry (setup step 5)

**Status:** accepted 10 Nov 2026 · **Step:** setup guide §5 · **Scope:** v0.6 §3, §5, §6

This records the decisions step 5 took that the scope and setup guide didn't settle. Setup guide §5 is the build summary, and it's updated to match in the same PR.

## Context

Step 5 builds the read-only site, the deploy workflow that replaces step 4's local image script, and the daily telemetry export. Telemetry is the only channel from GCP to the operator, and whatever it carries becomes public on the `telemetry` branch. So the export has to be an allowlist that the operator can't loosen.

## Decisions

| # | Decision | Why |
|---|---|---|
| D1 | **The exporter is `.github/scripts/telemetry_export.py`**, on a protected path, next to the protected schema | If the code that validates the export sat in `arena/`, an operator PR could skip the check. The arena can still write anything into `aggregates/{date}`, but nothing the schema doesn't name gets published |
| D2 | **The schema is closed everywhere and has no free-text strings.** Player IDs and error classes are enumerated; unknown error classes are published as `other` | Strings are the leak channel. Enumerating player IDs means a line-up change (protected) needs a schema change (protected) too; a test checks they match |
| D3 | **`telemetry.yml` has two jobs:** `export` holds the GCP identity with read-only repo access; `publish` holds `contents: write` with no GCP identity | No step holds both. The validated file passes between them as an artifact, so the committed bytes are exactly what was validated (a job output would be dropped if it held a masked value, and reformatting could change it) |
| D4 | **The arena writes `aggregates/{date}`** on every path that leaves a round complete, built from stored documents. A rerun of a complete round writes it only if it's missing | A retry or a crash between writes can't double-count or lose the day's telemetry. A manual rerun doesn't rewrite a published day |
| D5 | **Site 5xx count:** the arena queries Cloud Monitoring as `arena-runner`, with a custom role holding only `monitoring.timeSeries.list`. A failure is `null`, never a failed round | §5.2 puts the 5xx count in the arena's document. `roles/monitoring.viewer` would add dashboards, alerting and more |
| D6 | **Cost:** each player in `models.yaml` gets a `price` with a `confirmed` flag. Only Gemini's is confirmed; the rest are the assumed rates behind scope §11's $0.16 | Telemetry needs a cost per model now, and the partner rates are a go-live task. The flag is published, so the operator never treats an assumed rate as fact. *Update, 10 Nov (step 6): all four rates are now confirmed from the billing account's catalogue, so every `confirmed` flag is true.* |
| D7 | **One Dockerfile, two targets, one dependency group each** (`arena`, `site`, `telemetry`; `google-cloud-firestore` shared) | The site image carries no model SDKs and the arena image no web server, so each image's scan covers only what it runs. One lockfile keeps the 14-day rule in one place |
| D8 | **`deploy.yml` builds before it authenticates**, deploys both images by digest, and checks the service serves that digest | The build and smoke test never hold `gh-deployer`. A digest can't be retagged under a running service |
| D9 | *Superseded 12 Nov (scope v0.8), confirmed 14 Nov: the values stay repo secrets, before and after the repo goes public (ADR 0004 D6).* **GCP values are repo secrets until go-public**, then move to an environment `gcp` limited to `main` (setup §2.6 step 6). The workflows gain `environment: gcp` then | GitHub Free has environment secrets on public repos only. None of the four values is a credential, because WIF binds tokens to these two files on `main`. They must move before the first operator session, the dry run included (setup §1.5, §9.1 step 4), because a pushed workflow could print them. Secrets rather than variables, so they're masked in logs (James, 10 Nov) |
| D10 | **The site has no static route:** the one stylesheet is inlined and allowed by its SHA-256 hash in the CSP. HEAD is allowed as GET without a body; OPTIONS and everything else are 405 | §5.1 allows only three GET routes. A hash keeps `style-src` strict without `'unsafe-inline'` |
| D11 | **`/health` shows the last arena run only.** The last agent run and the open PR count show "not tracked yet" (no backlog item covers them: they need a protected-path change, ADR 0004 D14) | The site would need GitHub API calls from shared Cloud Run IPs, and the repo was private then (James, 10 Nov) |
| D12 | **The site package is `site/league_site/`**, not `site/` | A top-level `site` package would shadow Python's stdlib `site` module |
| D13 | **Latency is the successful attempt only**, so back-off sleeps don't inflate the published p50 and p95. A reply that carries no token usage logs a warning | Deferred from step 4's review; both became public numbers in this step |
| D14 | **The exporter prints only exception class names**, waits at most 85 minutes from its start, and writes the date to `$GITHUB_OUTPUT` itself. `telemetry.yml` masks the project number | STS and Firestore errors can name `projects/<number>/…`, and GitHub masks only whole secret values. One clock names the file and the document. A manual run can't outlive the job's 100-minute timeout |
| D15 | **`telemetry.yml` is disabled after its post-merge proof** and re-enabled at go-live (setup §5.2, §9.2). Pages are `Cache-Control: private` | The Scheduler is paused until go-live, so a live cron would fail every day after a 75-minute wait. `private` keeps shared caches from storing pages served through IAP |

## `aggregates/{date}`

The field list is in setup §5.4, and the allowlist is `policy/telemetry-schema.json`. Sources:

- **Tokens and calls:** `usage/{date}`, which counts every call across attempts. That's what was spent, including matches that later failed.
- **Matches, latency, forfeits, malformed turns and error classes:** the stored match documents, which a retry overwrites. So each match counts once.
- **Ceiling hit:** `rounds/{date}`, or any match stopped by the ceiling. The second source covers a round finished by the ratings-committed path, which doesn't set the flag.
- **Attempts:** `rounds/{date}`.
- **Forfeits, malformed turns and latency** include matches that ended `error` or were stopped by the ceiling partway, because those turns happened. `matches_played` counts complete matches only.

Matches that never ran (`provider_down`, `deadline`, `not_played`) now store their seller, buyer and scenario, so both the site and telemetry can attribute them.

## Carried from step 4

| Item | Outcome |
|---|---|
| `pyasn1` 0.6.4 → 0.6.5 | Upgraded in `uv.lock` (cleared the 14-day rule on 10 Nov) |
| `start_round` not transactional | Fixed: `FirestoreStore.start_round` runs in a transaction |
| Latency includes back-off sleeps | Fixed (D13) |
| No warning when every usage field is missing | Fixed (D13) |
| `iam` API missing from Terraform's list | Fixed: added to `main.tf` (it was already on, so applying only takes ownership) |
| Usage counting when a call or a write fails partway | **Open.** A call that fails after the provider billed it (for example an undecodable 200) records no tokens; and if the `usage` write fails after a successful call, that call's tokens are lost when the job retries. Both undercount. Each is rare, and the quota overrides and budget alerts still cap spend |
| Prove `site-runtime` and `gh-telemetry` read Firestore under the `(default)` condition | `site-runtime`: proved 10 Nov, when the deployed site rendered the v0 round. `gh-telemetry`: proved by the first `telemetry.yml` run after merge (WIF serves only `main`) |

## Testing

- **Site** (`tests/site/`): every route; 404s for invalid dates and unknown paths; 405 for every other method, OPTIONS included; query parameters change nothing; the security headers on success and error pages; the CSP hash matches the inline stylesheet; no `<script>` or `<form>` anywhere; a store failure gives a plain 500 without detail; model IDs are escaped. The Firestore fake rejects a descending document-ID query, as `(default)` does without an extra index (`FailedPrecondition`, found in the step 5 deploy rehearsal), so `recent_rounds` reads ascending and picks the newest in code.
- **Aggregates** (`tests/arena/test_aggregates.py`): a real-config league round validates against the schema; costs follow the pinned rates; error classes on a final attempt; unknown classes become `other`; the schema rejects an unknown field at every level; the schema's players and error classes match the code.
- **Round:** aggregates are written on all three completing paths and never on an incomplete attempt; a rerun doesn't rewrite them.
- **Exporter** (`tests/telemetry/`): waits, then fails at 22:15 (ADR 0004 D12); a late start tries once; a permission error fails at once and names no value; transient errors are retried; only a valid document is written.
- **Metrics:** the query window and filter, summing points, and `null` on an HTTP or network error.
- **Images:** built and smoke-tested locally. The site image has no model SDKs, and the arena image has no Flask.
