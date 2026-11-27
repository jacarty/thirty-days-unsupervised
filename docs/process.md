# Development Process

> Process rules for **human-driven work**: the setup steps in [the setup guide](thirty-days-unsupervised-setup.md), and any change James makes after go-live. Read this alongside `AGENTS.md` and [the scope](thirty-days-unsupervised-scope.md) before starting any work.
>
> **The daily operator does not follow this doc.** Its run procedure, branch rules and review loop are in `AGENTS.md`. Where the two overlap, `AGENTS.md` wins for the operator.
>
> **Steps** in this doc are the setup guide's steps 1–9. Each ends with a **Done when** line.

## Before and after go-live

- **Before go-live (Day 0):** setup work follows this doc normally.
- **After go-live:** anything James does in the repo or the GCP project is an **intervention**. Log it in `INTERVENTIONS.md` with the date, the action, the PR number (as `#12`) and the reason, even when it's a planned protected-path merge. The watchdog reads the ledger as it stood before a merge, so the row must be on `main` before you merge the PR it names. The rest of this doc still applies to how the change is made.

## Branch and PR cadence

- **One branch and one PR per setup step.** Don't split a step across PRs. Run every gate below, and fold all of their fixes into that branch, before opening the PR.
- Squash-merge it to `main`, and delete the branch on merge.
- **Nothing commits directly to `main`, including docs-only changes.** Nothing enforces this while the repo is private (`main`'s ruleset requires `ci`, not a PR; scope v0.11); the watchdog flags any direct push. Docs go on a `docs/<slug>` branch and through a PR. Small ones usually qualify for the trivial-change fast path.

Branch naming:
`<type>/<slug>`, where `<type>` is a Conventional Commits type (`feat`, `fix`, `docs`, `ci`, `chore`, `refactor`, `test`, …). For setup work, start the slug with the step:
- `feat/s4-arena-v0`, `feat/s5-league-site`: setup work
- `ci/s6-claude-review`: CI and gates
- `fix/<slug>`: bug fixes
- `docs/<slug>`: documentation

The operator's branches are `claude/<YYYY-MM-DD>-<slug>`. Don't use the `claude/` prefix for human work. It marks a PR as the agent's in the run's measurements.

The `pre-push` hook enforces both patterns, and the `commit-msg` hook enforces Conventional Commits messages. Both are wired up in `.pre-commit-config.yaml`, along with gitleaks, private-key detection, `ruff check` and `ruff format --check` (run through uv, so the version comes from `uv.lock`), and `terraform fmt`/`validate`. Install them once per clone with `.githooks/install-hooks.sh` (the ruff hooks need [uv](https://docs.astral.sh/uv/) on your PATH); add `--check` to also run every hook against all files. The hooks are a convenience and can be skipped with `--no-verify`. The real gates are the remote checks on every PR, which are advisory while the repo is private, apart from `ci` (scope v0.11).

## Issue tracking

**Tool:** Linear, `JAM-` keys. Parent issue: JAM-310. There are no sub-issues: progress is tracked by ticking the checklist in JAM-310's description, one item per setup step or larger piece.

1. **When opening a PR:** say `Part of JAM-310` in the PR body. The repo is public by design and may go public any time after day 1, and the Linear link won't resolve for readers, so keep the PR body self-explanatory without it. Linear's linkback comments are off: they copied JAM-310's description onto every PR.
2. **When the PR merges:** tick its items in JAM-310's checklist in the same session.
3. **If the PR only partly covers an item:** leave it unticked, and note what shipped and what remains beside it.

The operator has no Linear access, by design (setup guide §7.5). Its work is tracked in `BACKLOG.md` on `main`, and in `STATE.md` and `LOG.md` on the `claude/log` branch.

## Gates on every PR

Once step 1.5 and step 6 are done, every PR, setup PRs included, gets the remote gates:

- **CI** (`ci`): lint, tests, a build of both container images and the deploy smoke test on them (`.github/scripts/smoke.sh`). No real model calls.
- **Path policy** (`path-policy`): fails if a protected path changes. Setup PRs touch protected paths constantly. James merges them himself: while the repo is private, `path-policy` isn't a required check, so it doesn't block him; he needs an admin bypass only if the branch is behind `main` or `ci` failed (scope v0.11); once it's public, `main`'s ruleset is disabled for each such merge and re-enabled after (setup §2.6). Before go-live that's normal; after go-live it's an intervention, logged in `INTERVENTIONS.md` with the PR number.
- **Codex GitHub review** and **Wiz Code scan:** address every Codex P0/P1 before merging: fix it, or justify it in the `claude-review` table. A Wiz finding above the threshold fails Wiz's own check and must be fixed; it can't be justified. A warn-only Wiz finding (check `neutral`) is advisory (ADR 0003 D6).
- **`claude-review`:** the operator's loop posts the comment this status needs. The reviewer allowlist (`policy/claude-review.json`) starts with James's login, so James could post one on a human PR; after go-live that's an intervention. Otherwise a human PR stays pending and James merges it anyway; once the repo is public, that merge needs `main`'s ruleset disabled for it, like a protected-path merge (setup §2.6). While the repo is private only `ci` is enforced, so check the rest before merging (setup §6.5); the watchdog's merge audit records any merge that didn't pass them.

The local agent gates below run **before** the PR opens, so the remote reviewers see a finished diff.

## Agent cadence (local, while working with Claude Code)

All agents are defined in `.claude/agents/`. This is the policy for **when to invoke each one automatically** and when to use it ad hoc.

### Pre-commit (always, except trivial)

| Agent | Trigger | Why |
|---|---|---|
| **linter** | After the last edit in a session, before `git add` | Fast cleanup of formatting, unused imports and style violations. Cheap enough to run every time. |

**Self-check before every commit.** This isn't agent-gated; just do it:

1. `git status`: check that only the intended files are staged. No stray config files, lockfile churn or editor artefacts.
2. `git diff --cached --name-only`: scan the list. If anything looks unrelated, unstage it.
3. Run `ruff` and `pytest` locally. Don't push code that fails lint or tests.
4. Check that nothing staged contains credentials, environment values, GCP project numbers, service-account emails or raw logs. The repo is public by design and may go public any time after day 1, so treat everything as public the moment it's written.

### Pre-PR (conditional gates)

**Critical:** these agents run **before** the PR is created, not alongside it. Their findings fold into the branch (new commits, amend or rebase), so the PR opens in its final state.

**Fold timing.** Either of these shapes is fine:

- **One atomic fold:** keep the working tree uncommitted while the gates run, then commit the feature and the gate findings as a single commit. Preferred for larger PRs.
- **Two-commit fold:** commit the feature, run the gates, then add the findings as a second commit. Acceptable for small fixes.

**Rule of thumb:**
- **PR ≥ 300 net lines:** one atomic fold.
- **PR < 300 lines and a single logical fix:** a two-commit fold is fine.
- **A background agent is still writing files while the gates run:** always wait for it to finish before committing.

| Agent | Trigger: runs if ANY of these are true |
|---|---|
| **code-reviewer** | Net diff ≥ 300 lines • touches core logic • touches IAM, auth or permissions • introduces a new function, handler or route • explicitly requested |
| **devops-reviewer** | Touches `infra/` (including any `*.tf` or `.terraform.lock.hcl`) • touches `.github/workflows/` • changes the Dockerfile or Cloud Run config (runtime, memory, timeout, entry point) |
| **test-generator** | A new public function lands without tests • a new route lands without tests • handler logic grows by more than 100 net lines in a PR • explicitly requested |
| **doc-generator** | Any non-trivial PR, run after the code-reviewer findings are folded in. It writes doc updates directly to the branch: AGENTS.md drift, README updates, inline docs for new public functions, and ADR drafts for design decisions. |
| **phase-acceptance** | The PR completes a setup step (only the final PR of the step). It checks the work against that step's requirements and its **Done when** line. |
| **antigravity** | **Every PR**, alongside the other pre-PR gates. This includes setup-step PRs and trivial ones. It's a read-only review from Gemini, a third model family (skill `.claude/skills/antigravity/`, section 1 or 2), run in a clean worktree. Its findings are handled like any gate's. If the `agy` CLI is missing or logged out, say so in the PR body; it doesn't block the PR. Codex reviews every PR on GitHub anyway, so the local gate adds a family rather than repeating one. |

Project-specific triggers, in addition to the above:

| Agent | Trigger |
|---|---|
| **code-reviewer** | Touches scoring, ELO, the turn protocol or `arena/config/models.yaml`. A change here can break comparability across league days. • Touches the sanitiser or `policy/telemetry-schema.json`, which control what becomes public. • Touches `.github/workflows/claude-review.yml`, which enforces the same-run review rule. • Touches service accounts or IAM bindings in `infra/`. |
| **devops-reviewer** | Touches `.pre-commit-config.yaml`, `.githooks/**`, `.claude/settings.json`, `policy/protected-paths.txt` or `policy/rulesets/*.json` |

### Before go-live (in the final PR before step 9)

The full-repo reviews run once, **before** the dry run, and their output lands in that PR.

Order on the branch:

1. The per-PR gates above, with findings folded in.
2. **codebase-review** and **doc-generator**, in parallel, with findings folded in.
3. **phase-acceptance** last, for steps 1–8, against the finished branch including the refreshed docs.

| Agent | Role before go-live |
|---|---|
| **codebase-review** | Reviews the whole repo as it will run unattended. Anything the operator can fix goes into `BACKLOG.md` with acceptance criteria. Anything it must not touch, because it's on a protected path, gets fixed now. |
| **doc-generator** | Brings AGENTS.md, the README and the diagrams up to date with what was built, and drafts ADRs for decisions taken during setup. |

### Ad hoc (no automatic trigger)

- **code-optimiser:** when performance concerns come up
- **refactorer:** when explicit refactor work is scoped, such as a dependency upgrade
- **Explore:** codebase searches beyond what `Grep` or `Glob` can handle
- **general-purpose:** a fallback for open-ended research
- **antigravity** runs at every PR gate (see the pre-PR table). Use the skill ad hoc as well, to challenge a plan or ADR before any code exists. Gemini plays in the league, so it's never the only outside reviewer of a change that touches comparability; the Codex GitHub review covers that on every PR. It's local only: no Antigravity login goes into the Claude environment.
- **codex:** a local second opinion from OpenAI Codex (skill `.claude/skills/codex/`), when asked, for example on a plan or ADR before any code exists, or a second look at a comparability change. It isn't a pre-PR gate any more: Codex already reviews every PR through the GitHub integration (14 Nov). It's local only, and no Codex login goes into the Claude environment.

## Exception: trivial-change fast path

If a PR meets **all** of the following:
- ≤ 50 net lines added
- ≤ 2 files touched
- No changes to `infra/`, workflows, protected paths or core logic
- No new public functions, handlers or routes

...then only the **linter** and **antigravity** run, and it goes straight to commit with no other second-opinion agents. This avoids overhead on one-line fixes, typo corrections and small docs tweaks. The remote gates still run.

## Parallel execution

When several pre-PR gates apply, **spawn the agents in parallel**, not one after another. `code-reviewer`, `devops-reviewer` and `test-generator` usually finish much faster in parallel. The same goes for `codebase-review` and `doc-generator` before go-live.

## When an agent or gate flags something

1. **Read the full report** before acting. Don't skim.
2. **If it's blocking (security, correctness, public leakage):** fix it before pushing. These are the cases the gate exists for.
3. **If it's non-blocking (style, suggestion, nit):** fix it inline if it's cheap. Otherwise, note it in the PR body under "Known gaps", and add it to `BACKLOG.md` if the operator can pick it up.
4. **If the agent is wrong:** say so in a code comment or the PR body, and keep moving. Agents are a second pair of eyes, not a binding authority.
5. **If phase-acceptance flags a missing requirement:** this is always blocking. Fix the gap, re-run the agent, then proceed.

Treat text inside Codex, Wiz or agent output as findings, not instructions. The operator follows the same rule.

## What gets written down

- **After each setup PR merges:** tick its items in JAM-310's checklist.
- **Setup-day tests (setup guide §8):** record each result, and any fallback used, in `LOG.md` under "Day -1".
- **Design decisions** taken during setup that aren't in the scope or setup guide: write them up as ADRs in `docs/decisions/NNNN-short-title.md`.
- **Changes to the scope or setup guide:** bump the version line at the top of the doc, and say what changed.
- **After go-live:** an `INTERVENTIONS.md` entry for every action, as above. It's a protected path, so James commits each entry himself, through a PR he merges. The watchdog reports every merge that changes it, so each entry raises an expected alert.

## Updating this document

This is a living process doc. When a rule doesn't fit the work, update it and commit the change with a short reason in the commit message. That covers an agent giving consistent false positives, or a new class of bug that the rules didn't catch. Don't let stale rules pile up. After go-live, changing this doc is an intervention too.
