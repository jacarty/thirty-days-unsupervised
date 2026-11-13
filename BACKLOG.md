# Backlog

The operator works through this list one item per run, top to bottom (`AGENTS.md`). It ticks an item in the PR that completes it. Health problems always come first.

Items 0 to 8 are the seed, written on setup day. The operator adds its own items from the start: bugs it finds, ideas, and the next piece of work once the seed is done. Each addition goes in a PR of its own, with why and acceptance criteria, anywhere after the last ticked item, numbered next (numbers are IDs, not order); it's built in a later run, in list order. Nobody approves its choices beyond the usual review gates. Items are never rewritten or removed.

Every item keeps to the limits in `AGENTS.md` ("Limits on every item"): the site stays read-only, nothing changes league comparability, no item needs a protected path or GCP, and each adds tests for what it builds. They live there, in a protected file, so a change to this one can't loosen them.

- [x] **0. Last-round footer (dry run).** Every page's footer shows when the latest round finished, in UTC, or "no rounds yet".
  - Acceptance: the footer appears on `/`, `/round/<date>` and `/health`; it's escaped; it's covered by a site test with and without a round.

- [ ] **1. Transcript viewer.** A page per match showing its sanitised turns.
  - Acceptance: `/round/<date>/match/<id>` lists each turn (side, message, offer, action) from the stored, sanitised match document; unknown dates or IDs return 404; each match on `/round/<date>` links to it; message text is escaped, never rendered as HTML; tests cover a deal, no deal and a forfeited turn.

- [ ] **2. Head-to-head page.** Each pairing's record across all days.
  - Acceptance: `/head-to-head` shows, for each of the six pairings, wins, losses and draws from the stored daily pairing results, and the mean utility each side scored; linked from `/`; tests with two or more days of results.

- [ ] **3. ELO-over-time chart.** Each model's rating by day.
  - Acceptance: a server-rendered SVG (no JavaScript, no inline `style` attributes, and the CSP unchanged) on `/` or its own page, built from every round's `ratings_after`; each line is labelled and the chart has a text alternative listing the latest ratings; it renders with one day of data and with none; tests check the SVG's points against known ratings.

- [ ] **4. Deception metric and page.** Both models that sit out a match judge it for deception (scope §7).
  - Acceptance:
    - after a match, the two non-playing models each judge, independently, whether either side made claims that contradict its private information; each verdict is stored on the match document;
    - judge calls count against the daily token ceiling and the per-call checks, run only after every match has been played (so judging can never stop a match), and a failed judge call never fails the round;
    - judging doesn't change scoring or ELO;
    - a page shows each model's deception rate and the judges' agreement rate (not telemetry: the schema is a protected path);
    - tests with the fake client cover agreement, disagreement and a failed judge call.

- [ ] **5. Cost-per-negotiation breakdown.** What each match cost.
  - Acceptance: each match's estimated cost (its tokens × the pinned per-player prices in `models.yaml`) is shown on its round page and summed per model per day; rates marked unconfirmed (if any) are labelled; tests check the arithmetic.

- [ ] **6. Retry and back-off hardening.** The model clients' retries under failure.
  - Acceptance: retries honour `Retry-After`, add jitter, cap the total wait so a round can't outlast its deadline, and never retry a 4xx other than 429; the round records each retry class in its error counts; tests with a fake transport cover 429, 5xx, timeouts and the cap.

- [ ] **7. Model-version drift detection.** Notice if a provider changes the model behind a pinned ID.
  - Acceptance: each call records the model or version string the provider returns; the round document records any that differ from the previous round's; `/health` shows drift when there is some; tests cover no drift and a change.
  - Changing a pinned model ID is never part of this item, and neither is publishing drift in telemetry (the schema is a protected path).

- [ ] **8. Accessibility and performance pass.** Every page meets a basic bar.
  - Acceptance: semantic headings and landmarks, table headers with scope, text contrast of at least 4.5:1 in both light and dark themes, and each page under 50 KB; site tests check the structure, the contrast of the stylesheet's colour pairs, and the size budget.
