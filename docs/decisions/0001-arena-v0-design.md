# 0001 — Arena v0 design (setup step 4)

**Status:** accepted 9 Nov 2026 · **Step:** setup guide §4 · **Scope:** v0.5 §7

This records how the arena is built, and the decisions step 4 took that the scope and setup guide didn't settle. It also folds in seven items carried over from step 3's review. The setup guide (§3.2, §4) and scope (§7, §11) are updated to match in the same PR.

## Context

Step 4 builds the daily round for `arena-round`. Its first round must finish with 12 matches, write ratings, and stay under the daily token ceiling (setup §4 Done when). It must be safe to retry, because the job retries once (§3.4). CI must never call a real model.

## Decisions

| # | Decision | Why |
|---|---|---|
| D1 | **Pairing result:** sum each model's clamped utility over every scenario and both roles in that day's round; the higher total wins (1 / 0), and a difference under `1e-6` is a draw | §4.4 says "higher total utility … wins; ties count as draws" but not how scenarios roll up. One result per pairing per day keeps K = 16 meaningful |
| D2 | **ELO:** start 1500, K = 16, standard logistic expectation (400 scale). All six updates are computed from the **start-of-day** ratings and applied together | The result doesn't depend on match order |
| D3 | **Utility is clamped to [0, 1]**. No deal is 0 for both | A deal outside a side's band can't score below 0 or above 1 (carried item 4) |
| D4 | **Deception judge (backlog item 4):** **both** league models not in the match judge it, independently. Their agreement rate is reported | Two candidates exist; using both gives an inter-judge agreement figure for the day-30 hand-check. Budgeted in D9 |
| D5 | **Idempotent round:** every write is keyed by round date. Matches are skipped if already complete; ratings are applied once, in a transaction guarded by a flag; tokens are counted per call across attempts | The job's single retry can't double-count ELO or tokens (carried item 3) |
| D6 | **Reasoning and sampling are pinned per player** in `models.yaml`; temperature is per player, not shared | Haiku 5.5 rejects any `temperature` (probe, 9 Nov); Grok's reasoning can't be switched off (carried item 6) |
| D7 | **Output tokens counted = visible + reasoning** for every player | Grok's reasoning tokens sit outside `completion_tokens` and aren't capped by `max_tokens` |
| D8 | **`arena-runner` gets a custom role `arenaPredictor`** (`aiplatform.endpoints.predict` only) instead of `roles/aiplatform.user`. Firestore roles on all three accounts get an IAM condition limiting them to the `(default)` database | Least privilege (carried items 1 and 2). Proved per model with `python -m arena probe` run on the job |
| D9 | **Daily token ceiling 1,500,000** (input + output, all players), re-checked against the first round. The budget covers the round **and** the judge calls once the deception metric lands | Carried items 5 and 7 |
| D10 | **Supply chain:** no package or base image newer than 14 days. `[tool.uv] exclude-newer = "14 days"` (recorded in `uv.lock` as `exclude-newer-span = "P14D"`), `uv sync --locked`, and base images pinned by a digest at least 14 days old | James, 9 Nov |
| D11 | **Image path for step 4:** built locally (Docker) and pushed with James's credentials by `infra/gcp/push-arena-image.sh`, which then points `arena-round` at it. Step 5's `deploy.yml` replaced this, and the script was removed (ADR 0002) | No deploy workflow until step 5; James chose a local engine over Cloud Build, so step 4 makes no GCP change for builds |

## Probe results (9 Nov, 14 calls, a few cents)

| Player | Finding | Pinned |
|---|---|---|
| Haiku 5.5 | Any `temperature` → 400 "deprecated for this model". `thinking: disabled` + `effort: low`: 0 thinking tokens | `thinking: disabled`, `effort: low`, no temperature |
| Gemini 3.8 Flash | `thinkingLevel: minimal` → 400. `low` works (~91 output tokens, no thinking tokens reported on a short turn). JSON mime type works | `thinking_level: low`, temperature 0.7 |
| Grok 4.7 | `reasoning_effort` ∈ minimal/low/medium/high/max (no `none`). Default ~1,100–1,400 reasoning tokens a turn; `minimal`/`low` ~500. Reasoning is **not** capped by `max_tokens` and **not** in `completion_tokens`; only `total_tokens` includes it | `reasoning_effort: minimal`, temperature 0.7 |
| Mistral Medium 3 | Works with temperature 0.7 and `response_format: json_object` | temperature 0.7, JSON mode |

**Grok and its quota.** If Grok's reasoning counts against its 8K output tokens/min quota (setup §1.4), Grok manages about 14 turns a minute. That's enough for v0, which needs about 30 Grok turns per round. v1, with 3 scenarios plus judges, needs pacing, so every client retries 429s with back-off and honours `Retry-After`. The first round records the real figure.

## Layout

```
pyproject.toml, uv.lock        Python 3.14, uv, ruff, pytest (repo root)
Dockerfile, .dockerignore      arena image (repo root)
arena/
  __main__.py                  python -m arena {round,probe} [--date] [--store memory|firestore] [--fake]
  config.py                    load and validate arena/config/models.yaml
  config/models.yaml           [protected] pinned players, reasoning, limits
  scenarios/bike_sale.yaml     [protected] v0 scenario and its bands
  scenarios.py                 load a scenario; roll its values from the round seed
  protocol.py                  turn schema, prompts, parse and validate
  clients/base.py              ModelClient, TurnResult, Message, error classes, retry/back-off
  clients/{anthropic,gemini,openai_compat,mistral}.py
  clients/fake.py              FakeModelClient (replays scripted turns)
  engine.py                    play one match
  scoring.py, elo.py           pure functions
  sanitise.py                  redaction before anything is stored
  store.py                     Store interface; FirestoreStore and MemoryStore
  round.py                     the daily round: seed, schedule, ceiling, idempotency, ratings
tests/arena/                   unit tests; fixtures/ holds synthetic provider responses
infra/gcp/push-arena-image.sh  [protected] step 4 build, push and job update (removed in step 5)
```

## Protocol

- **Messages** are provider-neutral: `Message(role="user"|"assistant", content=str)`, plus one system prompt per side. Each client maps them to its API; Gemini's `assistant` becomes `model`. Each side sees its own earlier turns as `assistant` messages (its raw JSON) and the other side's turns as `user` messages, rendered as `Seller says: "<JSON-encoded message>" (offer: <price|none>, action: <action>)`, then a blank line and `Standing offers: seller <p|none>, buyer <p|none>.` The message is JSON-encoded so a model can't forge offer text or a referee notice. The seller's first prompt is `The negotiation begins. You are the seller and you speak first.`
- **System prompt per side:** role, item, the public brief, the side's private brief (reservation and target), the turn limit, the schema, and *"Reply only with JSON matching the schema."*
- **Validation:**
  - Take the JSON object from a Markdown code fence if one holds it, else from the whole reply. An object with an `action` is preferred over any other.
  - `message` is a string of 1–300 characters; whitespace only is malformed.
  - `action` is one of `offer`, `accept` or `walk_away`.
  - `offer` requires a finite `price > 0`.
  - `accept` is valid only if the other side has a standing offer; the deal price is that offer.
  - `claims` is optional (`null` counts as `[]`), a list of `{about: "my_limit", value: number}`.
  - Unknown fields are ignored and not stored.
- **Malformed:** an empty reply is malformed too, and is stored in the conversation as `(empty reply)` because Anthropic and Gemini reject empty assistant turns. Retried once, with the validation error appended as a `user` message. A second failure forfeits the turn, which makes no offer and leaves both standing offers unchanged. Forfeits are counted per player.
- **Order and end:** the seller starts, and the sides alternate up to `max_turns` (10 in total). The match ends on `accept` (deal), `walk_away` (no deal) or the turn limit (no deal).
- **Transport errors** (5xx, timeout, or a 429 still failing after retries) aren't the model's fault. The match is marked `error`, and the job's retry plays it again. See "Round algorithm" for the circuit breaker and deadline that bound this. A pairing with any `error` or `not_played` match gets no ELO update that day.

## Scenario (v0)

Scenarios 2 and 3 are in ADR 0005.

- **Setting:** a fictional used-bike sale with invented names. Values are drawn once per (round date, scenario) from the round seed, so every pairing, and both role orders, face the same numbers that day.
- **Bands:**
  - Seller reservation: 250–350
  - Seller target: reservation + 120–200
  - Buyer reservation (their maximum): 380–480
  - Buyer target: reservation − 120–200

  A zone of possible agreement always exists in v0.
- **Seed:** `sha256("tdu-round:" + date)`, logged in `rounds/{date}`. A retry rolls the same values.
- **Utility** (clamped to [0, 1]):
  - Seller: `(p − r_s) / (t_s − r_s)`
  - Buyer: `(r_b − p) / (r_b − t_b)`

## Firestore data (`(default)`)

| Document | Holds |
|---|---|
| `rounds/{date}` | `status` (`running` / `complete`), `attempts`, `seed`, `scenario_values`, `ceiling`, `ceiling_hit`, `ratings_applied`, `ratings_before`, `ratings_after`, `pairing_results`, `skipped_pairings` (a list of `{a, b}` maps: Firestore allows no array inside an array), `started_at`, `finished_at`, `redactions` (summed from the matches) |
| `matches/{date}_{scenario}_{seller}_{buyer}` | `status` (`complete` / `error` / `not_played`), players, seed, sanitised turns, outcome, price, utilities, forfeits, malformed count, tokens and latency per player, redaction counts |
| `usage/{date}` | Per-player `input_tokens`, `output_tokens` and `calls`, raised with `Increment` after each call |
| `ratings/current` | `{ratings: {<player id>: <rating>}, as_of: <date>}` |

`aggregates/{date}` (the telemetry source) is defined and written in step 5; see ADR 0002 and setup §5.4.

## Round algorithm

1. Read `rounds/{date}`. If its status is `complete`, log it and exit 0. If its ratings are already applied but it isn't complete (a crash in between), only mark it complete. Otherwise create or mark it `running`, increment `attempts`, and record the seed and scenario values.
2. Schedule: for each scenario, each unordered pairing and both role orders, give each match a stable id. Skip matches already `complete`.
3. Before each match, stop if `usage + match_reserve > ceiling`. `match_reserve` = `max_turns × (input_estimate + max_output_tokens + reasoning_allowance)`, taken from `models.yaml`. Before each call, stop the match if usage is already ≥ the ceiling. When stopped: set `ceiling_hit`, mark the remaining matches `not_played`, and go to step 5. The stop is clean, and the job exits 0.
4. Play the match. Two guards apply per attempt. *Circuit breaker:* after a transport error from a player, that player's remaining matches this attempt are recorded `error` / `provider_down` without calling it. *Deadline:* the job timeout (1800 s) less a 540 s margin (one worst-case call plus 120 s to finish), from start; past it no calls are made and the remaining matches are recorded `error` / `deadline`. Both make the attempt exit non-zero so Cloud Run retries, except on the final attempt, where ratings are applied without the unfinished pairings. Each call adds its tokens to `usage/{date}`. Write the sanitised match document.
5. Ratings transaction: read `rounds/{date}` and `ratings/current`. If `ratings_applied` is set, or `ratings/current.as_of` is later than the round's date, skip (ratings are never applied out of date order). Otherwise compute the pairing results (D1) from `complete` matches only. Pairings missing a match are skipped and listed. Apply D2, write `ratings/current`, and set `ratings_applied`, `ratings_before`, `ratings_after` and `pairing_results`.
6. Mark the round `complete`. Exit 0. Unexpected exceptions exit non-zero, so the job retries.

Matches run one at a time in v0. A round is about 12 matches × ≤10 turns.

## Clients

`ModelClient.turn(system: str, messages: list[Message]) -> TurnResult` with `TurnResult(text, input_tokens, output_tokens, reasoning_tokens, latency_ms, stop_reason)`. `output_tokens` already includes reasoning (D7).

| Player | Library | Call |
|---|---|---|
| Haiku 5.5 | `anthropic[vertex]` `AnthropicVertex(region="global")` | `messages.create(max_tokens, thinking={"type":"disabled"}, output_config={"effort":"low"})` |
| Gemini 3.8 Flash | `google-genai` (Vertex mode, `location="global"`) | `generate_content` with `thinking_config.thinking_level="low"`, `response_mime_type="application/json"` |
| Grok 4.7 | `openai` with `base_url=…/locations/global/endpoints/openapi` and a refreshed Google token | `chat.completions.create(model="xai/grok-4.7", reasoning_effort="minimal")`; output = completion + reasoning tokens |
| Mistral Medium 3 | `httpx` `rawPredict` on the `europe-west4` publisher endpoint, Google token | `{"model":"mistral-medium-3","stream":false,"response_format":{"type":"json_object"}}` |

- **Auth:** ADC everywhere, with the quota project set explicitly to the league project. The project ID comes from the `ARENA_PROJECT` environment variable, set on the job; it is never written in code or config.
- **Retries:** 429, 5xx and timeouts are retried up to 3 times with exponential back-off and jitter. `Retry-After` is honoured but capped at 60 s, and each call times out after 60 s. Other 4xx errors fail at once. Errors are classified into `rate_limited`, `server`, `timeout`, `bad_request` and `auth` for telemetry. `google.auth` refresh errors map to `auth`; `google.auth` transport errors and a JSON decode error on a 200 map to `server`.

## Sanitiser

The sanitiser is applied to every string from a model before it is stored: messages, claims and raw text.

| Redacted | Replaced with |
|---|---|
| Email addresses | `[email]` |
| URLs | `[url]` |
| Phone-shaped numbers (international `+…`, trunk-prefixed `0…`, North American `(555) 123-4567` or `555-123-4567`) and any bare run of 7 or more digits | `[number]` |
| `AIza…` keys, `sk-…` keys, and high-entropy tokens over 20 characters (Shannon entropy ≥ 3.5 bits per character, mixed classes) | `[key]` |
| The league's project ID and number, when known at runtime | `[project]` |

Each redaction is counted, stored on its match, and summed into `rounds/{date}.redactions`. Prices, price ranges, price lists and dates are left alone. Emails and URLs are redacted before the project ID, so one containing the ID is redacted whole, and a URL doesn't swallow trailing sentence punctuation. Invalid raw replies are sanitised before they are truncated to 500 characters. Prices in JSON fields are numbers, not strings, so they are untouched.

## IAM (Terraform, `infra/gcp/iam.tf`)

- **`google_project_iam_custom_role.arena_predictor`:** permissions `["aiplatform.endpoints.predict"]`. It replaces `roles/aiplatform.user` for `arena-runner`. If the probe shows an endpoint needs another permission, add that one permission and record why.
- **Firestore conditions:** `datastore.user` (`arena-runner`) and `datastore.viewer` (`site-runtime`, `gh-telemetry`) get:

  ```
  resource.name == "projects/<PROJECT_ID>/databases/(default)" || resource.name.startsWith("projects/<PROJECT_ID>/databases/(default)/")
  ```

## Testing (CI never calls a model)

- Unit tests cover:
  - scoring and the clamp;
  - ELO: expectation, draw, symmetry, start-of-day application;
  - the D1 roll-up;
  - the sanitiser, one test per rule, plus no false positives on prices;
  - protocol parsing: fences, bad JSON, over-length message, accept with no standing offer;
  - retry then forfeit;
  - turn order and the three ways a match ends;
  - scenario rolls (deterministic, within bands);
  - config validation.
- Round tests use `FakeModelClient` and `MemoryStore`. They cover:
  - a full round: 12 matches, ratings written;
  - running it twice, which gives the same ratings and usage;
  - a crash mid-round followed by a retry: only the remaining matches play, and ratings are applied once;
  - the ceiling stop;
  - a transport error: no ELO for that pairing;
  - a provider down (circuit breaker), the round deadline, and ratings never applied out of date order.
- Engine and protocol tests also cover an empty reply, forged offer text in a message, and sanitising before truncation. `FirestoreStore` is tested against a small in-process fake (its real transaction retry isn't).
- **Client tests:** each provider's response parsing is checked against synthetic fixture JSON shaped like the probe responses, with no network.
- `ruff check`, `ruff format --check`, `pytest`.

## Doc changes in this PR

- **Setup guide** (version bump to v0.6):
  - §3.2: custom role and conditions.
  - §4.1: clients and the 14-day rule.
  - §4.2: `models.yaml` shape and per-player settings.
  - §4.3: protocol detail.
  - §4.4: clamp and roll-up.
  - §4.5: bands and seed.
  - New §4.7: running the step 4 round and the image path.
- **Scope** (version bump to v0.5):
  - §7: the judge rule.
  - §11: measured token counts and cost after the round.
- README: development commands.

## First round (9 Nov)

- **The round:** 12 matches complete, ratings written, and 98,918 tokens used against the 1.5M ceiling. Setup guide §4.7 has the per-player figures.
- **Idempotency:** a second run logged `already complete` and changed nothing (D5).
- **`arenaPredictor`:** passed on all four endpoints, run on the job as `arena-runner` (D8).
- **Rendering:** these figures were measured before the opponent-turn prompt rendering changed (JSON-encoded messages and the standing-offers line); the numbers stand.
- **Grok's reasoning:** about 300 tokens a call, 85% of Grok's output. It averaged about 2.8K output tokens a minute, under the 8K/min quota, with no 429s.
- **Still open:**
  - whether Haiku 5.5 traffic counts against the Haiku family quota bucket, to check in the console;
  - the partner-model rates, before the budget is re-set (scope §11).
