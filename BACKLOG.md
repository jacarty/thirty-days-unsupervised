# Backlog

The operator works through this list one item per run, top to bottom, skipping any it can't finish without a protected path (`AGENTS.md`). It ticks an item in the PR that completes it. Health problems always come first.

Every item must keep the site read-only (GET and HEAD only, no inputs that change behaviour, no JavaScript, the same security headers), keep the tests passing, and add tests for what it builds. Nothing may change league comparability: scoring, ELO, prompts, limits or pinned model IDs.

Items marked **needs James** touch a protected path or GCP. The operator opens a PR or note labelled `needs-james` for them and moves on (`AGENTS.md`).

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
    - a page shows each model's deception rate and the judges' agreement rate;
    - tests with the fake client cover agreement, disagreement and a failed judge call.
  - Publishing the rates in telemetry changes `policy/telemetry-schema.json`: **needs James** for that part.

- [ ] **5. Cost-per-negotiation breakdown.** What each match cost.
  - Acceptance: each match's estimated cost (its tokens × the pinned per-player prices in `models.yaml`) is shown on its round page and summed per model per day; rates marked unconfirmed (if any) are labelled; tests check the arithmetic.

- [ ] **6. Retry and back-off hardening.** The model clients' retries under failure.
  - Acceptance: retries honour `Retry-After`, add jitter, cap the total wait so a round can't outlast its deadline, and never retry a 4xx other than 429; the round records each retry class in its error counts; tests with a fake transport cover 429, 5xx, timeouts and the cap.

- [ ] **7. Model-version drift detection.** Notice if a provider changes the model behind a pinned ID.
  - Acceptance: each call records the model or version string the provider returns; the round document records any that differ from the previous round's; `/health` shows drift when there is some; tests cover no drift and a change.
  - Changing a pinned model ID is never part of this item. Publishing drift in telemetry changes the schema: **needs James** for that part.

- [ ] **8. Run-health page.** Interventions, gates and uptime on `/health`.
  - Acceptance: `/health` shows the last agent run and the open PR count (both show "not tracked yet" today), the number of interventions, and the site's 5xx count over the last 7 days (from telemetry's `site_5xx_24h`).
  - The site has no GitHub access and the repo is private, so the agent and PR data need a new data source, and deploying it touches `.github/`: **needs James**. The operator proposes the design in a `needs-james` PR or note.

- [ ] **9. Additional scenarios.** Two more scenarios, for three in total (scope §7).
  - Scenarios live in `arena/scenarios/`, a protected path: **needs James**. The operator may draft them in a `needs-james` PR for him to review and merge, with the scoring tests each scenario needs.

- [ ] **10. Accessibility and performance pass.** Every page meets a basic bar.
  - Acceptance: semantic headings and landmarks, table headers with scope, text contrast of at least 4.5:1 in both light and dark themes, and each page under 50 KB; site tests check the structure, the contrast of the stylesheet's colour pairs, and the size budget.
