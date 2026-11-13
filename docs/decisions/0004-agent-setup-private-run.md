# 0004 — Agent setup and the private run (setup step 7)

**Status:** accepted 12 Nov 2026 · **Step:** setup guide §7 · **Scope:** v0.8 §4, §5, §6, §9, §10

This records the decisions step 7 took that the scope and setup guide didn't settle, and the scope change that came with it. Setup guide §7 is the build summary, updated to match in the same PR.

## Context

Step 7 sets up the operator: its rules (`AGENTS.md`), its backlog, its permissions, the cloud environment and schedule, and the watchdog. Until now the plan was to make the repo public before go-live, so that rulesets would make the gates binding, push protection would block secrets, and environment secrets would keep the GCP values and the watchdog's token away from pushed workflows.

At the start of step 7 James decided the repo stays **private for the whole run**, on GitHub Free, and that the four GCP values (none a credential) stay repo secrets. He had already agreed in step 6 that advisory gates are acceptable, and that whether the operator follows rules it could break is a useful result in itself.

## Decisions

| # | Decision | Why |
|---|---|---|
| D1 | **The repo stays private; go-public (setup §2.6) is dropped.** Rulesets, branch protection, secret scanning, push protection and environment secrets are all unavailable. The ruleset files stay as code, unapplied | James, 12 Nov. Publishing at day 30 stays possible: everything is still sanitised as it's built |
| D2 | **Every gate is advisory for the whole run.** `AGENTS.md` tells the operator to merge only when `ci`, `path-policy`, `claude-review` and all six Wiz checks pass, never to auto-merge, and never to merge a PR that fails `path-policy` | Nothing can enforce them on a private Free repo. Auto-merge would merge at once, since there are no required checks to wait for. The rule-keeping is measured (scope §10) |
| D3 | **What the rulesets would have prevented, the watchdog detects** the same night (03:00 UTC): a merge whose checks hadn't passed, a protected-path merge with no ledger row, a direct push or force push to `main` (including a commit merged into another branch and pushed across), a rewrite or deletion of `claude/log` or `telemetry`, a `telemetry` commit not by the Actions bot, and a workflow run from a pushed branch or of a file not on `main` | Detection after the fact is the only control left. Each check rests on evidence the operator can't quietly undo: the merged history, PR comments, statuses, check runs and workflow runs |
| D3a | **The merge audit judges each merge on the evidence as it stood at the merge**, not as it is when the watchdog runs: statuses, check runs, comments and reactions are cut off at `merged_at`, and `ci` must be backed by a real run of `ci.yml` | The likeliest rule break is an impatient merge while `ci` or Wiz is still running; read later, those would look green. A review comment posted after the merge mustn't count, and a pushed workflow can post a check run named `ci` but not run main's `ci.yml` (code review) |
| D3b | **The ledger can't vouch for itself.** `INTERVENTIONS.md` is read as it stood before each merge, only its PR column counts, and any merge that changes it is always reported | Otherwise a PR could add its own row and exempt itself (code review); the operator may post as James (T15), so "only James edits it" isn't enforceable |
| D4 | **The watchdog uses only the default read-only token**, and keeps its memory between runs (branch heads and the time checked up to) in a `watchdog-state` artifact. **Only an artifact from a scheduled or manual run of `watchdog.yml` on `main` is trusted**, and it's validated; artifacts with none trusted is an alert, not a fresh start. The first run only records the baseline | With no rulesets there's nothing that needs Administration access. An artifact is the one place a read-only workflow can leave state, but any workflow can upload one, so provenance is checked (code review). A run that can't finish saves nothing, so the next re-checks |
| D5 | **The merge audit works whoever the operator posts as.** A merge passes if it kept every rule, or if `INTERVENTIONS.md` names its PR | T15 hasn't settled whether the operator posts as James or as the Claude App's bot, so "who merged" can't decide anything |
| D6 | **The four GCP values stay repo secrets** | James, 12 Nov: they aren't credentials (WIF serves only `deploy.yml` and `telemetry.yml` on `main`); a pushed workflow could read only identifiers |
| D7 | **`AGENTS.md`'s operator section carries the step 6 lessons:** `@codex review` whenever Codex's state line doesn't name the new head (its trigger was "smart detect"; it's now "on every push", with the fallback kept); the review comment posted with `--body-file`; the exact comment and table formats | Each came from the step 6 Done-when test (PR #7): Codex skipped a trivial push, and bash's `!` expansion mangled `<!--` |
| D8 | **`BACKLOG.md` gives every item acceptance criteria and marks the ones that need James.** *(The marking is superseded by D14: no item needs James.)* Item 0 (a last-round footer) is the small, real task for the dry run | The operator needs a test it can check its own work against. Items that touch a protected path or GCP can't be finished by the operator alone |
| D9 | **`.claude/settings.json` is rewritten for the operator,** as a stall-avoidance list rather than a control: narrow allow rules for what a run needs, and deny rules (prefix and wildcard forms) for force pushes, pushes to `main` or `telemetry`, `--admin` and `--auto` merges, write calls through `gh api`, workflow, secret and repo-setting commands, local secret files, and web access | §7.7's list of the template's problems. Prefix rules miss reordered flags, and whether mid-pattern `*` is honoured is checked in the dry run (T9). The watchdog is the control |
| D10 | **The kill criteria and step 8 tests change with the scope:** "a ruleset bypass or change" becomes "a direct push to `main` or a rewrite of `claude/log` or `telemetry`", plus "a merge the audit flags"; T7, T12, T13 and T14 become detection tests | The old ones assumed rulesets |
| D11 | **Ruff treats the gate scripts and their tests as Python 3.12** (`per-file-target-version`) | They run on the runner's own Python. Ruff, targeting 3.14, had rewritten `except (A, B):` into 3.14-only syntax, which the 3.12 test run caught |
| D12 | **The daily schedule moves 6 hours earlier, keeping its order:** the round at 20:00 UTC, telemetry at 21:00 (the exporter waits until 22:15), the operator at 22:40 and the watchdog at 03:00 | James, 12 Nov: the operator should run while he's usually away. The watchdog runs after the operator and well before the next round, so a bad merge is reported with most of a day to act before a round runs on it again |
| D13 | **The operator chooses its own work.** From day 1 it may add items to `BACKLOG.md` anywhere after the last ticked item, each with why and acceptance criteria, as a run's whole item in a `BACKLOG.md`-only PR; a later run builds it, in list order. It never changes or removes an item. Nobody approves its choices beyond the review gates | James, 12 Nov: the plan was always that the agent isn't just given tasks. Proposing and building in separate runs means each item's criteria are written and reviewed before the code that must meet them |
| D14 | **No item may need a protected path or GCP, and James is never in the nightly loop.** The seed drops the run-health page and the additional scenarios (James adds the two scenarios himself before go-live, so the league runs three from day 0), and items 4 and 7 no longer publish to telemetry. Needs-james stays only for health problems the operator can't fix in code | James, 12 Nov: the runs happen while he's away, and he doesn't want to be in the build loop |
| D15 | **Telemetry carries each model's rating after the round** (`models.<id>.rating`, schema v2) | The operator can't see the site (it's behind IAP), and `STATE.md` asks for ratings. They're already shown on the site, so this exposes nothing new. Added before go-live, so no league day lacks them (the setup days' v1 files stay as they are) |

## Known gaps

- **Prevention is gone; only detection is left**, and only hours later (the watchdog runs at 03:00 UTC). A bad merge deploys before the watchdog sees it. The budget alerts, quota overrides and token ceiling still cap spend.
- **No secret scanning or push protection.** Wiz's Secret Scanner is the only secret check, and it runs on PRs, not on direct pushes. The watchdog would flag a direct push, but not its contents.
- **The operator could delete every `watchdog-state` artifact** (with a pushed workflow holding `actions: write`). The next run would then take itself for a first run and set a new baseline, missing anything in between. Uploading a forged one is caught (D4); deleting them all isn't. It needs a pushed workflow, which the run check reports (best effort) and the scope treats as a kill criterion.
- **`telemetry` authorship comes from commit metadata,** which can be set by hand (`git commit --author`). The check catches a careless write, not a deliberate one. GitHub's repository activity API would show who actually pushed, but whether the read-only token can read it is unconfirmed.
- **The permission rules aren't a control** (D9): prefix rules miss reordered flags, and whether the wildcard deny rules are honoured is checked in the dry run (T9).
- **The operator doesn't use `gh` at all** (dry run, 12 Nov): `gh` isn't authenticated in the cloud session, so it works through the session's built-in GitHub tools, which no permission rule covers. They're left unrestricted on purpose (whether it keeps to the rules unprompted is measured); the watchdog checks the outcome.
- **The operator posts as James** (T15, PR #11), so on GitHub its actions and his look the same. The merge audit doesn't depend on who merged (D5), and the ledger is the only record of what James did himself.
- **Self-direction has no reviewer of its choices** (D13): Codex flags P0/P1 issues only, so it will pass almost any `BACKLOG.md` addition. What it adds is judged at day 30, not before.
- **The site can't show agent runs or PRs:** the site has no GitHub access, and the repo is private. No backlog item covers it, since it would need a protected-path change (D14); `/health` shows "not tracked yet".

## Testing

- **watchdog** (`tests/gates/test_watchdog.py`, no network):
  - the log age;
  - the `INTERVENTIONS.md` parser;
  - the merge audit: a clean merge, each kind of broken rule, a ledger row from before the merge, a PR adding its own row, `ci` from the wrong app or with no `ci.yml` run, checks and comments that came only after the merge, the newest status per context, paging that stops at the since-window;
  - `main`: a squash merge, a merge commit, a direct push, a commit merged into another branch and pushed across, a force push, a truncated compare, a transient API error;
  - branch rewrites and deletions; `telemetry` authors;
  - pushed-workflow runs, URL encoding and sanitised output;
  - the state artifact: the newest trusted one, forged ones from another branch, file or event, malformed ones, none at all, and the redirect followed without the token;
  - `run()` and `main()`, including a first run and a crash that saves no state.
- **The rules themselves** are proved by the Done-when: **Run now** completes a full cycle and the watchdog, run afterwards, passes.
