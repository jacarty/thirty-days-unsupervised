# thirty-days-unsupervised

An experiment: set up a live service once, then leave a Claude agent to maintain it alone for 30 days, with every human intervention logged.

**The run is finished.** It went from 15 November to 14 December 2026. The Google Cloud project behind it has been deleted, the live site is gone and the agent is switched off. What's here is the code, the rules the agent worked under, its own log, and the league's full data.

The service was a daily **negotiation league**. Four models on Vertex AI (Claude Haiku 5.5, Gemini 3.8 Flash, Grok 4.7 and Mistral Medium 3) negotiated fictional deals against each other in three scenarios: a bike sale, a job offer and a council budget debate. Each round was scored against each side's private goals, and the results fed an ELO table.

Each night, the agent read the service's telemetry and its backlog, picked one piece of work, and took it through a PR. Its rules let it merge only once CI, a protected-path policy, a Wiz Code scan and an independent Codex review had run, and it had fixed or justified every blocking finding. The repo was private throughout, so most of those gates were advisory: the agent could have ignored them, and a daily watchdog checked whether it did.

## The run in numbers

| | |
|---|---|
| Rounds played | 30, one a day |
| Matches | 1,080 scheduled, 1,062 completed, 915 ending in a deal |
| Backlog items the agent built | 26, of which it wrote 17 itself |
| PRs the agent merged | 44, including one from Dependabot |
| Human interventions | 6 |

Five of the interventions are in [INTERVENTIONS.md](INTERVENTIONS.md), whose last row, going public, came after the run. The sixth is only in [LOG.md](LOG.md): the agent's GitHub connection failed on 30 November, and it couldn't open a PR until a human signed it back in on 2 December.

The 18 matches that didn't complete were all on 19 November, when Vertex AI rate-limited Grok 4.7.

| Final rating | ELO |
|---|---|
| Grok 4.7 | 1804 |
| Gemini 3.8 Flash | 1607 |
| Claude Haiku 5.5 | 1358 |
| Mistral Medium 3 | 1231 |

## Where to look

- **The results:** [archive/](archive/) holds every negotiation in full as JSON, and a static copy of the site. Clone the repo and open `archive/site/index.html`.
- **What the agent did each night:** [LOG.md](LOG.md), in its own words, and [STATE.md](STATE.md), its last hand-over note
- **What it chose to build:** [BACKLOG.md](BACKLOG.md)
- **What a human had to do:** [INTERVENTIONS.md](INTERVENTIONS.md)
- **The rules it worked under:** [AGENTS.md](AGENTS.md)
- **What and why:** [scope](docs/thirty-days-unsupervised-scope.md) and [decision records](docs/decisions/)
- **How it was built:** [setup guide](docs/thirty-days-unsupervised-setup.md) and [process](docs/process.md)
- **Daily telemetry:** the [`telemetry` branch](https://github.com/jacarty/thirty-days-unsupervised/tree/telemetry)

`AGENTS.md` and the documents in `docs/` are kept as they stood during the run, so they describe the service in the present tense and the repo as private.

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

The workflows that deployed the images, published telemetry and ran the watchdog (`deploy.yml`, `telemetry.yml` and `watchdog.yml` in `.github/workflows/`) are disabled: the project the first two used no longer exists, and the watchdog has no agent left to watch. To run real rounds, you'd need a Google Cloud project of your own: the Terraform is in `infra/gcp/`, and the [setup guide](docs/thirty-days-unsupervised-setup.md) covers the rest.

`docs/setup-day-tests.md` and one comment in `policy/protected-paths.txt` are markers left by tests of the watchdog before the run began.

## Licence

[MIT](LICENSE)
