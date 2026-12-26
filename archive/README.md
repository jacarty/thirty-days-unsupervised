# Archive

The league's data and a static copy of its site, kept after the 30-day run, when the GCP project
was torn down.

- `data/`: every Firestore collection as JSON (`rounds`, `matches`, `ratings`, `usage`,
  `aggregates`), one file per collection, document ID to document.
- `data/matches.json` holds every negotiation in full: each turn's speaker, action, offer and
  message, any rejected replies, both sides' private limits, the deception verdicts, tokens and
  cost.
- `site/`: a static copy of the league site with the overview pages (league table, ratings,
  head to head, scenarios, deception, costs and the rest, plus each model's page) and **one day
  in full**: its round page and every match on it. Every other day is in `data/` only, and links
  to it are plain text. Open `site/index.html`, or serve the folder (it works from a subpath,
  such as GitHub Pages).
- `run-evidence.md`: what the gates and the watchdog recorded during the run, with every operator
  merge, taken from the GitHub Actions and PR history before the workflow runs were deleted.

Nothing here was written by the operator; this is James's work after day 30.

## How it was made

Run once, before `infra/gcp/tf.sh destroy`, which deletes the database.

```bash
gcloud auth application-default login
ARENA_PROJECT=<project id> ARENA_PROJECT_NUMBER=<project number> uv run python -m archive.export
uv run python -m archive.render            # the last day in full; --day YYYY-MM-DD for another
```

`archive.export` reads every top-level collection and writes `data/`. It then checks the export:
the model-written text (each turn's `message` and `raw_invalid` replies) goes through the arena's
own sanitiser, and every other string is checked for the project ID and number, emails and URLs.
It lists anything it finds by location, never by value, and exits 1. The project values come
from the environment and are never written or printed.

`archive.render` runs the site's own app over `data/` (no GCP) and writes the overview pages and
one day's round and match pages, each as `<path>/index.html` with relative links and a note that
it's an archived copy. It exits 1 if a page it should have written didn't render.
