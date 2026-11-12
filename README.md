# thirty-days-unsupervised

An experiment: set up a live service once, then leave a Claude agent to maintain it alone for 30 days. Every intervention by a human is logged.

The service is a daily **negotiation league**. Four models on Vertex AI (Claude Haiku 5.5, Gemini 3.8 Flash, Grok 4.7 and Mistral Medium 3) negotiate fictional deals against each other. Each round is scored against each side's private goals, and the results feed an ELO table. Transcripts and deception rates are published on a read-only site.

Each day, the agent reads the service's telemetry and its backlog, makes one change, and opens a PR. The agent merges only once CI, a protected-path policy, a Wiz Code scan and an independent Codex review have run, and it has fixed or justified every finding. The repo is private, so nothing enforces that; a daily watchdog reports any merge or push that broke the rules.

- **What and why:** [scope](docs/thirty-days-unsupervised-scope.md)
- **How it's built:** [setup guide](docs/thirty-days-unsupervised-setup.md)
- **Agent instructions:** [AGENTS.md](AGENTS.md)
- **Run log:** `LOG.md` and `STATE.md` on the `claude/log` branch, maintained by the agent once the run starts

This repo takes no public input: issues are off and the repo is private. See [SECURITY.md](.github/SECURITY.md).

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

The repo stays private for the whole run, so these checks are advisory: the operator must check them before merging (its rules are in `AGENTS.md`), and a daily watchdog (`.github/workflows/watchdog.yml`) records whether every merge and push kept to them. Every PR runs four checks: `ci` (lint, tests, both image builds), `path-policy` (protected paths, from `policy/protected-paths.txt`), `claude-review` (the same-run review rule) and Wiz's scans. The gate scripts are in `.github/scripts/`, tested by `uv run pytest tests/gates` ([setup guide §6](docs/thirty-days-unsupervised-setup.md#6-merge-gates)).

Real rounds run on the `arena-round` Cloud Run job; see the [setup guide §4.7](docs/thirty-days-unsupervised-setup.md#47-running-a-round-idempotency-and-the-ceiling).

The process for changes is in [docs/process.md](docs/process.md).

## Licence

[MIT](LICENSE)
