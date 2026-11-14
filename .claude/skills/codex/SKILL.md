---
name: codex
description: "Get a second opinion from OpenAI Codex (the `codex` CLI) — an independent code review of a diff, branch or commit, or a cross-model check of a plan, design, ADR, finding or bug theory. Use when the user asks for Codex, a second opinion, another model's view or a cross-model review, or for a second look at a change that touches league comparability. Local sessions only: never in the unattended operator's run."
---

# Codex second opinion

Codex is a different model family with its own blind spots, so it catches things Claude and the Claude subagents miss (and vice versa). Treat it like the other review agents in `docs/process.md`: a second pair of eyes, not an authority.

**Local only.** This skill uses the `codex` CLI on James's machine. It is not part of the operator's run: the operator gets its Codex review from the GitHub integration on each PR, and no Codex login goes into the Claude environment (scope §4). If you are the unattended operator, stop here and don't use this skill.

This skill is ad hoc: use it when asked, on uncommitted work or on plans, ADRs and scope changes. It isn't the pre-PR gate any more (`docs/process.md`): Codex reviews every PR through the GitHub integration, and `antigravity` is the local gate, so this adds Codex's view before a PR exists. Because Gemini plays in the league, run it as well as `antigravity` on an ad-hoc review of a change that touches comparability.

## Preconditions

- `codex --version` and `codex login status` (expect "Logged in"). If either fails, tell the user and skip the Codex review; don't try to log in. It never blocks a PR.
- Run from the repo root. Codex reads `AGENTS.md` itself, so don't restate project context it can read; give it the task.

## Hard rules

- **Read-only, always.** Every call passes `-c sandbox_mode='"read-only"'` (the `RO` variable below). Without it `review` and `resume` fall back to the user's default, `workspace-write`; neither takes `-s`. After each run, check the log's `sandbox:` line says `read-only`. Never use `workspace-write`, `danger-full-access`, `--approve-for-me` or any `--dangerously-*` flag unless the user explicitly asks for Codex to edit, and then only `workspace-write` on a branch.
- **It sends content to OpenAI** under the user's ChatGPT account. Never point it at secrets, `.env*`, keys, `gcloud` output, raw Cloud Run or Actions logs, Wiz findings, or anything holding GCP project numbers or service-account emails. Don't ask it to run `gcloud`, `gh`, or anything that calls GCP or GitHub.
- **Don't anchor it.** For an independent opinion, don't put your own conclusion in the prompt. Ask the question; compare answers afterwards.
- **Verify before relaying.** Every Codex finding gets checked against the code before you present it or act on it.

## Modes

Set these first; write output to the scratchpad with `-o` and keep the log separate (the log is noisy):

```bash
RO=(-c 'sandbox_mode="read-only"')
OUT=<scratchpad>/codex-<slug>.md; LOG=<scratchpad>/codex-<slug>.log
```

Long reviews: `run_in_background: true` with a generous timeout (diff reviews take ~15 s for a small commit, minutes for a whole setup step).

### 1. Plain diff review (native reviewer)

```bash
codex exec review "${RO[@]}" --base main    -o "$OUT" > "$LOG" 2>&1   # branch vs main
codex exec review "${RO[@]}" --uncommitted  -o "$OUT" > "$LOG" 2>&1   # staged + unstaged + untracked
codex exec review "${RO[@]}" --commit <sha> -o "$OUT" > "$LOG" 2>&1   # one commit
```

These presets **cannot take a custom prompt** (`--base`/`--commit` conflict with `[PROMPT]`). For a focused review, use mode 2.

### 2. Focused review or second opinion (`codex exec`)

Pass the prompt on stdin with a quoted heredoc so nothing gets expanded:

```bash
codex exec "${RO[@]}" -o "$OUT" - > "$LOG" 2>&1 <<'EOF'
<task: what to review or answer, and why>
<scope: `git diff main...HEAD`, specific files, or a question>
<focus: e.g. league comparability, public leakage, IAM, gate bypass>
Do not modify any files.
Output: findings ranked most severe first, each with file:line, severity
(blocking / non-blocking / nit), confidence (high / medium / low) and a
one-line fix. Say "no findings" if there are none. No preamble.
EOF
```

Good focus lines for this repo (from the process.md triggers):
- Scoring, ELO, turn protocol, `arena/config/models.yaml`: "Could this change break comparability across league days (scoring, ratings, prompts, limits, pinned model IDs)?"
- Sanitiser, `policy/telemetry-schema.json`, anything published: "Could anything private reach the public repo, telemetry branch or site (secrets, GCP identifiers, request bodies, raw logs)?"
- `.github/workflows/` (especially `claude-review.yml`, `path-policy.yml`): "Could the operator get a PR merged without every gate passing? Are job permissions minimal and third-party actions SHA-pinned?"
- `infra/` and WIF bindings: "Is every role the minimum, scoped to one resource? Can any workflow or branch other than `deploy`/`telemetry` on `main` get GCP credentials?"
- Site: "Is every route GET-only with no inputs that change behaviour? Are the security headers set?"
- Plans, ADRs, scope changes: "What's the strongest argument against this decision? What would fail first in 30 days unattended?"

### 3. Follow-up

Ask a follow-up in the same Codex session (it keeps its context). Take the id from the `session id:` line of the first run's log; don't use `--last`, which can pick up one of the user's own Codex sessions:

```bash
codex exec resume "${RO[@]}" <session-id> -o "$OUT" - > "$LOG" 2>&1 <<'EOF'
<follow-up, e.g. "Finding 2: I think X because Y. Do you still hold it?">
EOF
```

## Handling the output

1. Confirm `grep '^sandbox' "$LOG"` says `read-only`. Read `$OUT` in full; if it's empty or missing, check the tail of `$LOG` for the error.
2. Check each finding against the code. Classify: **confirmed**, **disputed** (say why) or **unverified**.
3. Report to the user with Codex named as the source. Lead with confirmed blocking findings, then non-blocking ones, then disputed ones in a line each. Don't dump the raw output unless asked.
4. Where Claude and Codex disagree on something that matters, say so plainly and give your recommendation; optionally run mode 3 to put the counter-argument to Codex.
5. Fold accepted findings in following `docs/process.md` ("When an agent or gate flags something"): blocking ones are fixed before push, non-blocking ones are fixed inline, or noted under "Known gaps" in the PR body and added to `BACKLOG.md` if the operator can pick them up.
