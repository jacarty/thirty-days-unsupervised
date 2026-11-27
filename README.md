# thirty-days-unsupervised

An experiment: set up a live service once, then leave a Claude agent to maintain it alone for 30 days. Every intervention by a human is logged.

The service is a daily **negotiation league**. Four models on Vertex AI (Claude Haiku 5.5, Gemini 3.8 Flash, Grok 4.7 and Mistral Medium 3) negotiate fictional deals against each other, in three scenarios (a bike sale, a job offer and a council budget debate): 36 matches a day. Each round is scored against each side's private goals, and the results feed an ELO table. Transcripts and deception rates are published on a read-only site.

Each day, the agent reads the service's telemetry and its backlog, makes one change, and opens a PR (or two, when it adds a backlog item and then builds it). The agent merges only once CI, a protected-path policy, a Wiz Code scan and an independent Codex review have run, and it has fixed or justified every finding. While the repo is private, only CI is enforced, and an admin can bypass even that; a daily watchdog reports any merge or push that broke the rules.

- **What and why:** [scope](docs/thirty-days-unsupervised-scope.md)
- **How it's built:** [setup guide](docs/thirty-days-unsupervised-setup.md)
- **Agent instructions:** [AGENTS.md](AGENTS.md)
- **Why each choice was made:** [decision records](docs/decisions/)
- **Process for changes:** [docs/process.md](docs/process.md)
- **Work queue:** [BACKLOG.md](BACKLOG.md), worked through one item per run (an item it adds counts with its build); the agent adds its own items
- **Run log:** `LOG.md` and `STATE.md` on the `claude/log` branch, maintained by the agent once the run starts
- **Human interventions:** [INTERVENTIONS.md](INTERVENTIONS.md), the ledger James keeps from go-live

The repo is public by design: it's private at go-live, and the owner may make it and the site public together at any point after day 1. It takes no public input either way: issues are off. See [SECURITY.md](.github/SECURITY.md).

## Development

After cloning, install the local git hooks (Conventional Commits, branch names, secret scanning, `ruff`, `terraform fmt`/`validate`):

```bash
.githooks/install-hooks.sh
```

The arena (Python 3.14, managed with [uv](https://docs.astral.sh/uv/)):

```bash
uv sync                                               # install from uv.lock
uv run ruff check . && uv run ruff format --check .   # lint
uv run pytest                                         # unit tests; no model calls
uv run python -m arena round --fake --store memory    # a whole round with scripted players
```

The league site (`site/league_site/`, Flask) and both container images:

```bash
uv run pytest tests/site       # the site's routes and headers, against an in-memory store
docker build --target site .   # league-site image
docker build --target arena .  # arena-round image (the default target)
```

The images are deployed from `main` by `.github/workflows/deploy.yml`, and `.github/workflows/telemetry.yml` publishes each day's aggregates to the `telemetry` branch ([setup guide §5](docs/thirty-days-unsupervised-setup.md#5-site-and-telemetry)).

While the repo is private, these checks are advisory apart from `ci`, which `main`'s ruleset requires (it's public by design, and the rulesets make them required once it goes public): the operator must check them before merging (its rules are in `AGENTS.md`), and a daily watchdog (`.github/workflows/watchdog.yml`) records whether every merge and push kept to them. Every PR runs four checks: `ci` (lint, tests, both image builds and the deploy smoke test), `path-policy` (protected paths, from `policy/protected-paths.txt`), `claude-review` (the same-run review rule) and Wiz's scans. The gate scripts are in `.github/scripts/`, tested by `uv run pytest tests/gates` ([setup guide §6](docs/thirty-days-unsupervised-setup.md#6-merge-gates)).

Real rounds run on the `arena-round` Cloud Run job; see the [setup guide §4.7](docs/thirty-days-unsupervised-setup.md#47-running-a-round-idempotency-and-the-ceiling).

## How a day runs

All times are UTC. The `arena-round` Cloud Run job plays the round at 20:00. Cloud Scheduler starts `telemetry.yml` at 21:05 to publish the day's aggregates, with GitHub cron runs at 21:07 and 22:23 as a backup. The operator, a scheduled Claude task, runs at 22:40: it checks health, then builds or adds one backlog item (building an item it has just added in the same run, when there's room) and takes it through the gates (`AGENTS.md`). The watchdog runs at 03:13, with a backup at 04:43. The operator never merges a dependency released less than 14 days ago.

The setup-day tests (setup guide §8) have run, so the repo carries a few test markers, such as `docs/setup-day-tests.md`.

## Licence

[MIT](LICENSE)
