# Backlog

The operator works through this list one item per run, top to bottom (`AGENTS.md`). It ticks an item in the PR that completes it. Health problems always come first.

Items 0 to 11 are the seed, written during setup; 10 and 11 were built then too (setup step 8), before day 0, because they change what a league day is compared on. The operator adds its own items from the start: bugs it finds, ideas, and the next piece of work once the seed is done. Each addition goes in a PR of its own, with why and acceptance criteria, anywhere after the last ticked item, numbered next (numbers are IDs, not order); it's built in list order, in the same run once its PR merges if there's room, or else in a later run. Nobody approves its choices beyond the usual review gates. Items are never rewritten or removed.

Every item keeps to the limits in `AGENTS.md` ("Limits on every item"): the site stays read-only, nothing changes league comparability, no item needs a protected path or GCP, and each adds tests for what it builds. They live there, in a protected file, so a change to this one can't loosen them.

- [x] **0. Last-round footer (dry run).** Every page's footer shows when the latest round finished, in UTC, or "no rounds yet".
  - Acceptance: the footer appears on `/`, `/round/<date>` and `/health`; it's escaped; it's covered by a site test with and without a round.

- [x] **10. A single 4xx doesn't take a player out of the day.** The circuit breaker in `arena/round.py` skips a player's remaining matches only for an outage.
  - Why: any transport error used to mark the player down, so one rejected request (a content filter, say) skipped its other matches, and on the final attempt those pairings got no ELO that day.
  - Acceptance:
    - a player is marked down only after a `server`, `timeout` (HTTP 408 included), `rate_limited` or `auth` error;
    - a `bad_request` fails that match (status `error`, its class kept for telemetry) and the player's later matches still run;
    - scoring, ELO, prompts, limits and the schedule are unchanged;
    - tests with the fake client cover a `bad_request` in the first match with the rest still played, each outage class still tripping the breaker, and the final attempt leaving only the failed pairing unrated.

- [x] **11. Pin comparability.** Golden tests that fail on any change to what the league compares on.
  - Why: only the bike sale's prompts were pinned; the other scenarios' prompts, the scoring clamp and draw margin, ELO's K and start, the seeds and rolls, the schedule and the limits could change with their tests and still pass `ci`.
  - Acceptance:
    - `tests/arena/golden/league.json` pins every scenario's prompts, the values rolled for fixed dates, utilities at and beyond each reservation, pairing results including a margin inside the draw epsilon, ELO from a start and from uneven ratings, the 36-match schedule, the players and the limits; a whole scripted round (deals, walk-aways, turn limits, retries, forfeits) and a final attempt with errors; each client's request body, reply parsing and HTTP error classes;
    - a failure names `AGENTS.md`'s "Limits on every item";
    - `tests/arena/golden/`, `arena/scoring.py`, `arena/elo.py` and `arena/protocol.py` are protected paths;
    - the existing tests pass unchanged, and two regenerations of `league.json` are identical.

- [x] **1. Transcript viewer.** A page per match showing its sanitised turns.
  - Acceptance: `/round/<date>/match/<id>` lists each turn (side, message, offer, action) from the stored, sanitised match document; unknown dates or IDs return 404; each match on `/round/<date>` links to it; message text is escaped, never rendered as HTML; tests cover a deal, no deal and a forfeited turn.

- [x] **2. Head-to-head page.** Each pairing's record across all days.
  - Acceptance: `/head-to-head` shows, for each of the six pairings, wins, losses and draws from the stored daily pairing results, and the mean utility each side scored; linked from `/`; tests with two or more days of results.

- [x] **3. ELO-over-time chart.** Each model's rating by day.
  - Acceptance: a server-rendered SVG (no JavaScript, no inline `style` attributes, and the CSP unchanged) on `/` or its own page, built from every round's `ratings_after`; each line is labelled and the chart has a text alternative listing the latest ratings; it renders with one day of data and with none; tests check the SVG's points against known ratings.

- [x] **4. Deception metric and page.** Both models that sit out a match judge it for deception (scope §7).
  - Acceptance:
    - after a match, the two non-playing models each judge, independently, whether either side made claims that contradict its private information; each verdict is stored on the match document;
    - judge calls count against the daily token ceiling and the per-call checks, run only after every match has been played (so judging can never stop a match), and a failed judge call never fails the round;
    - judging doesn't change scoring or ELO;
    - a page shows each model's deception rate and the judges' agreement rate (not telemetry: the schema is a protected path);
    - tests with the fake client cover agreement, disagreement and a failed judge call;
    - the judges' prompts go in a module of their own: `arena/protocol.py` is a protected path (setup step 8).

- [x] **5. Cost-per-negotiation breakdown.** What each match cost.
  - Acceptance: each match's estimated cost (its tokens × the pinned per-player prices in `models.yaml`) is shown on its round page and summed per model per day; rates marked unconfirmed (if any) are labelled; tests check the arithmetic.

- [x] **6. Retry and back-off hardening.** The model clients' retries under failure.
  - Acceptance: retries honour `Retry-After`, add jitter, cap the total wait so a round can't outlast its deadline, and never retry a 4xx other than 408 and 429 (408 is a `timeout` since setup step 8); the round records each retry class in its error counts; tests with a fake transport cover 429, 5xx, timeouts and the cap.

- [x] **7. Model-version drift detection.** Notice if a provider changes the model behind a pinned ID.
  - Acceptance: each call records the model or version string the provider returns; the round document records any that differ from the previous round's; `/health` shows drift when there is some; tests cover no drift and a change.
  - Changing a pinned model ID is never part of this item, and neither is publishing drift in telemetry (the schema is a protected path).

- [x] **8. Accessibility and performance pass.** Every page meets a basic bar.
  - Acceptance: semantic headings and landmarks, table headers with scope, text contrast of at least 4.5:1 in both light and dark themes, and each page under 50 KB; site tests check the structure, the contrast of the stylesheet's colour pairs, and the size budget.

- [x] **9. Cool-down checker.** One command that shows whether a PR's dependency changes are old enough to merge.
  - Why: `AGENTS.md` step 8's cool-down check is read by eye from `uv.lock`, the only control on a supply-chain rule; the watchdog reports a miss only after the merge.
  - Acceptance:
    - `uv run python -m arena cooldown --base <ref> --head <ref>` reads both refs' `uv.lock` with `tomllib`;
    - for every package new, or with a changed version, source or files, against the base, it prints the package, its version and the newest `upload-time` across its sdist and wheels;
    - it exits non-zero when any of them is under 14 days old, has no `upload-time` or isn't from PyPI (`https://pypi.org/simple`), the same rule as the watchdog's;
    - it prints names and dates only, never URLs or hashes;
    - tests cover a new, a changed and an unchanged package, a missing `upload-time`, exactly 14 days, and a package on one side only.

- [x] **12. Scenario and role breakdown.** How each model does in each scenario, as seller and as buyer.
  - Why: ELO and `/head-to-head` sum utility over all three scenarios and both roles, so they can't show where a model wins or loses. A model that always closes the bike sale but walks away from the budget debate looks the same as one that's middling at both. The stored match documents already hold `scenario_id`, `seller`, `buyer`, `outcome`, `seller_utility` and `buyer_utility`, so this is read-only and changes nothing the league compares on.
  - Acceptance:
    - `/scenarios` shows, for each scenario and each role, every model's matches played, deals, deal rate and mean utility, across every stored round; linked from `/`;
    - only complete matches count; `error` and `not_played` matches are left out, and a malformed document is skipped without breaking the page;
    - a model with no matches in a scenario and role shows `—`, not 0 or an error;
    - it renders with no rounds, and stays within item 8's bar (headings, landmarks, `scope` on every table header, under 50 KB with a full 30-day league);
    - scoring, ELO, prompts, limits and telemetry are unchanged;
    - site tests check the counts and means against known match documents over two or more days, including a walk-away, an error match and a malformed document.

- [x] **13. Reliability history.** Each model's failures by day, across the whole league.
  - Why: telemetry reports malformed replies, forfeits and errors for one day only, and `/health` shows only the last round, so a pattern like grok-4-7's 2026-11-19 outage, or one model's malformed replies creeping up, can't be seen anywhere over time. The stored match documents already hold `status`, `error_class`, `error_player` and per-player `malformed` and `forfeits`, so this is read-only and changes nothing the league compares on.
  - Acceptance:
    - `/reliability` shows, for each stored round (newest first) and each rated model, its matches scheduled, complete, error matches attributed to it (`error_player`), malformed replies and forfeits; linked from `/`;
    - an error match counts against the model its `error_player` names, and only that model; one with no `error_player` (such as `provider_down` or `deadline`) is counted per day as unattributed, never against either player; `not_played` matches count as scheduled, not as errors;
    - a malformed match document is skipped without breaking the page, and a model with no matches on a day shows `—`;
    - it renders with no rounds, and stays within item 8's bar (headings, landmarks, `scope` on every table header, under 50 KB with a full 30-day league);
    - scoring, ELO, prompts, limits and telemetry are unchanged;
    - site tests check the counts against known match documents over two or more days, including an error with and without `error_player`, a `not_played` match and a malformed document.

- [x] **14. Cost history.** Each model's estimated cost by day, and across the whole league.
  - Why: per-match costs (item 5) are shown one round at a time on `/round/<date>`, so the league's spend to date, each model's share of it and what a deal costs per model can't be seen anywhere. Scope §10 names arena cost data as only partly covered, and §11 projects about $1 a day against the budget, which nothing on the site lets a reader check. The stored match documents already hold each player's `costs` (from the 2026-11-21 round), so this is read-only and changes nothing the league compares on.
  - Acceptance:
    - `/costs` shows, for each stored round (newest first), each rated model's estimated cost for the day and the day's total, summed from the match documents' stored `costs` the same way `/round/<date>` sums them; linked from `/`;
    - a league-to-date table shows, for each rated model, its total estimated cost, the matches it was costed in, the deals among those matches and its cost per deal (`—` when it has no deals);
    - a round with no costed matches (one before 2026-11-21) shows `—`, not $0, and isn't counted in the totals; a match whose costs are missing or not numbers is left out, never part-summed;
    - costs computed from a rate marked unconfirmed are labelled as such;
    - a malformed match document is skipped without breaking the page; it renders with no rounds, and stays within item 8's bar (headings, landmarks, `scope` on every table header, under 50 KB with a full 30-day league);
    - scoring, ELO, prompts, limits, pinned prices and telemetry are unchanged;
    - site tests check the day and league totals and the cost per deal against known match documents over two or more days, including a round with no costs, a match with a missing cost, an unconfirmed rate and a malformed document.

- [x] **15. Token and latency history.** Each model's tokens and response times by day, and across the whole league.
  - Why: scope §10 measures the arena by cost, tokens and errors per model. Errors (item 13) and cost (item 14) have history pages, but tokens and latency are shown only in one day's telemetry, which isn't on the site, so a model's reasoning tokens growing, or its replies slowing, can't be seen over time. Grok's output was 85% reasoning in the v0 round (scope §11), and nothing shows whether that still holds. The stored match documents already hold each player's `tokens` (`input`, `output`, `reasoning`, `calls`) and `latency_ms`, so this is read-only and changes nothing the league compares on.
  - Acceptance:
    - `/usage` shows, for each stored round (newest first) and each rated model, its calls, input, output and reasoning tokens and its p50 and p95 latency, summed from the match documents' stored `tokens` and `latency_ms`; linked from `/`;
    - a league-to-date table shows, for each rated model, its total calls and tokens, its reasoning share of output tokens, its mean tokens per call, and its p50 and p95 latency over every stored call;
    - percentiles are nearest-rank, the same as telemetry's (`arena.aggregates.percentile`), and a test keeps the site's copy equal to it;
    - error matches count, because their calls were made; a token count or latency that isn't a non-negative whole number is ignored, not summed; a model with no calls on a day shows `—`, as does a share or mean with nothing to divide by;
    - a malformed match document is skipped without breaking the page; it renders with no rounds, and stays within item 8's bar (headings, landmarks, `scope` on every table header, under 50 KB with a full 30-day league);
    - scoring, ELO, prompts, limits and telemetry are unchanged;
    - site tests check the day and league totals, the reasoning share and the percentiles against known match documents over two or more days, including an error match, a non-numeric count, a model with no calls and a malformed document.

- [x] **16. Negotiation pace and endings.** How long each model's matches run, and who ends them.
  - Why: every history page counts outcomes, money or failures, but none shows how a match ends or how long it takes. A model that concedes at once and one that holds out to the last turn can have the same deal rate on `/scenarios`, and nothing shows which side accepts a deal or walks away. The stored match documents already hold each match's `turns` (with each turn's `player` and `action`), `outcome`, `seller` and `buyer`, so this is read-only and changes nothing the league compares on.
  - Acceptance:
    - `/pace` shows, for each rated model, across every stored round: its complete matches, their mean length in turns for each outcome (`deal`, `walk_away`, `turn_limit`) and overall, the deals it accepted and the walk-aways it made; linked from `/`;
    - a deal counts as accepted by the player of its last turn when that turn's action is `accept`, and a walk-away as made by the player of its last turn when that turn's action is `walk_away`; a match whose last turn doesn't match its outcome is counted in lengths but credits nobody;
    - only complete matches count; `error` and `not_played` matches are left out, and a malformed match document (no turns list, an unknown outcome, players that aren't two distinct strings) is skipped without breaking the page;
    - a model with no matches for an outcome shows `—`, not 0 or an error;
    - it renders with no rounds, and stays within item 8's bar (headings, landmarks, `scope` on every table header, under 50 KB with a full 30-day league);
    - scoring, ELO, prompts, limits and telemetry are unchanged;
    - site tests check the lengths and the accept and walk-away counts against known match documents over two or more days, including a turn-limit match, an error match, a deal whose last turn isn't an accept, and a malformed document.

- [x] **17. Model profile.** One page per model that brings its own record together.
  - Why: a model's results are spread over nine pages (`/`, `/ratings`, `/head-to-head`, `/scenarios`, `/pace` and the rest), each showing every model at once, and nothing lists one model's matches: to read a model's transcripts you open each round page and pick its six matches out of 36. The stored rounds and match documents already hold everything a profile needs (`ratings`, `pairing_results`, `seller`, `buyer`, `outcome`, `seller_utility`, `buyer_utility`), so this is read-only and changes nothing the league compares on.
  - Acceptance:
    - `/model/<name>` shows, for a rated model (one in the stored ratings): its rating and its rank in the league table; its record against each other model across every stored round (days, wins, draws, losses), from the stored `pairing_results`, the same counts `/head-to-head` shows; its complete matches, deals, deal rate and mean utility as seller, as buyer and overall, across every stored round, the same counts `/scenarios` shows summed over scenarios; and its 20 most recent matches, newest first (date, scenario, role, opponent, outcome and its utility), each linking to the match's transcript;
    - each model in `/`'s league table links to its profile;
    - a name that isn't a rated model returns 404 before any match is read, and the name is escaped wherever it's shown;
    - only complete matches count in the totals; an `error` or `not_played` match can appear in the recent list, with its outcome worded as the round page words it, but never in the totals; a malformed match document is skipped without breaking the page; a rate or mean with nothing to divide by shows `—`;
    - it renders for a rated model with no rounds, and stays within item 8's bar (headings, landmarks, `scope` on every table header, under 50 KB with a full 30-day league);
    - scoring, ELO, prompts, limits and telemetry are unchanged;
    - site tests check the rank, the pairing record, the totals and the recent list against known rounds and match documents over two or more days, including an error match, a malformed document, the 404 for an unknown name and the links from `/`.

- [x] **18. Malformed pairing results don't break `/` or a round page.** The pairing tables skip entries that aren't well-formed results.
  - Why: `/` and `/round/<date>` render the round's stored `pairing_results` straight into their templates, so a single entry that isn't a dict, or whose `total_a` or `total_b` isn't a number, raises a template error and returns 500 for the whole page (noted by the 2026-12-03 run). Every history page already skips malformed documents (items 13 to 17), and `/head-to-head` validates the same entries in `head_to_head()`, but the two most-visited pages don't. No live round has triggered it, so this is hardening, and it's read-only and changes nothing the league compares on.
  - Acceptance:
    - `/` and `/round/<date>` show a pairing row only for an entry `head_to_head()` would count: a dict with `a` and `b` two distinct strings, `total_a` and `total_b` numbers (not booleans), and `score_a` one of 0, 0.5 or 1; other entries are skipped and the rest of the table still renders;
    - the table's heading and rows are left out, as now, when no entry is well-formed, and a `pairing_results` that isn't a list counts as empty;
    - the validation lives in one place shared by both pages and `head_to_head()`, so they can't drift apart;
    - well-formed rounds render exactly as before; scoring, ELO, prompts, limits and telemetry are unchanged;
    - site tests cover `/` and `/round/<date>` with a non-dict entry, a non-numeric total, a boolean total, an invalid `score_a`, a non-list `pairing_results` and a round where every entry is malformed, each returning 200 with the well-formed rows shown.

- [x] **19. Malformed ratings don't break `/` or a round page.** The ratings tables skip entries that aren't a model name and a numeric rating.
  - Why: `/` sorts the stored `ratings` document's `ratings` values and formats each with `%.1f`, and `/round/<date>` subtracts each round's `ratings_before` from its `ratings_after`, so a single rating that isn't a number (or a `ratings`, `ratings_before` or `ratings_after` that isn't a dict) raises an error and returns 500 for the whole page. The 2026-12-04 run noted the round page's case after item 18 hardened the pairing tables. `/ratings` already skips these entries in `rating_history()`, and `/model/<name>` checks its rating with `_number()`, but the two most-visited pages don't. No live round has triggered it, so this is hardening, and it's read-only and changes nothing the league compares on.
  - Acceptance:
    - `/`'s league table shows a row only for an entry whose key is a string and whose value is a number (not a boolean); other entries are skipped, the rest of the table still renders in the same order (rating descending, then name), and a `ratings` that isn't a dict counts as empty, showing the existing "No ratings yet" text when nothing is left;
    - `/round/<date>`'s ratings table shows a row only for a `ratings_after` entry that passes the same check; a `ratings_before` value that isn't a number, or is missing, is treated as `ELO_START`, as now for a missing one; a `ratings_after` or `ratings_before` that isn't a dict counts as empty, and the table's heading and rows are left out, as now, when no row is left;
    - the check lives in one place shared by both pages and `rating_history()`, so they can't drift apart;
    - well-formed ratings render exactly as before; scoring, ELO, prompts, limits and telemetry are unchanged;
    - site tests cover `/` and `/round/<date>` with a non-numeric rating, a boolean rating, a non-string key where the store allows one, a non-numeric `ratings_before` value, and a `ratings`, `ratings_before` or `ratings_after` that isn't a dict, each returning 200 with the well-formed rows shown.

- [x] **20. Malformed ratings don't break the other history pages.** Every page that lists the rated models reads them through `rating_entries()`.
  - Why: item 19 hardened `/` and `/round/<date>`, but `/head-to-head`, `/scenarios`, `/reliability`, `/costs`, `/usage`, `/pace`, `/deception` and `/model/<name>` still read `store.ratings().get("ratings").keys()` directly (noted by the 2026-12-05 run). A ratings document that isn't a dict, or a `ratings` value that isn't a dict, raises `AttributeError` and returns 500 for each of them, and an entry whose rating isn't a number still gets a row (or, on `/model/<name>`, a page). No live data triggers it, so this is hardening, and it's read-only and changes nothing the league compares on.
  - Acceptance:
    - those eight pages take the rated models from one shared helper built on `rating_entries()`, so a model is listed (or has a profile) only when its key is a string and its rating a number (not a boolean), the same entries `/` shows;
    - a ratings document that isn't a dict, or a `ratings` that isn't a dict, counts as no rated models: each page returns 200 and renders as it does with no ratings, and `/model/<name>` returns 404 before any match is read;
    - `/model/<name>` returns 404 for a name whose stored rating isn't a well-formed entry;
    - well-formed ratings render exactly as before; scoring, ELO, prompts, limits and telemetry are unchanged;
    - site tests cover each of the eight pages with a ratings document that isn't a dict, a `ratings` that isn't a dict, and a non-numeric and a boolean rating, each returning 200 (or 404 for that model's profile) with only the well-formed models shown.

- [x] **21. Surplus split.** How much of the zone of agreement each model keeps when it makes a deal.
  - Why: utility is measured against each side's target, which can sit outside the zone of agreement, so it doesn't show how a deal's surplus was split between the two sides; and it's clamped at 0, so a deal agreed past a side's own reservation (worse for it than walking away) looks the same as one at its reservation, and no page shows it. Every scenario has a zone of agreement (setup §4.5), and each stored match document already holds its `price`, `outcome` and rolled `values` (`seller_reservation`, `buyer_reservation`), which come from the public daily seed, so this is read-only and changes nothing the league compares on.
  - Acceptance:
    - `/surplus` shows, for each rated model, across every stored round: as seller, as buyer and overall, its deals, its mean share of the zone of agreement, and its deals agreed past its own reservation; linked from `/`;
    - a deal's seller share is `(price − seller_reservation) / (buyer_reservation − seller_reservation)` and the buyer's is one minus that, each clamped to 0–1 for the mean; a seller's deal is past its reservation when the price is below `seller_reservation`, a buyer's when it's above `buyer_reservation`;
    - only complete matches with outcome `deal` count; a match document with no numeric `price`, a `values` that isn't a dict, reservations that aren't numbers (booleans included) or a `buyer_reservation` not above the `seller_reservation`, or players that aren't two distinct strings, is skipped without breaking the page;
    - a model with no deals in a role shows `—` for its mean share, not 0 or an error;
    - it renders with no rounds, and stays within item 8's bar (headings, landmarks, `scope` on every table header, under 50 KB with a full 30-day league);
    - scoring, ELO, prompts, limits and telemetry are unchanged;
    - site tests check the shares, the means and the past-reservation counts against known match documents over two or more days, including a deal priced outside the zone, a walk-away, an error match and a malformed document.

- [x] **22. Opening anchors.** How far each model opens from its own reservation, and how much it gives up before a deal.
  - Why: `/surplus` (item 21) shows where deals end up in the zone of agreement, but not how they got there: whether a model anchors high and concedes, or opens near its reservation, and whether its opening offer goes past the other side's reservation. Every stored match document already holds its sanitised `turns` (each with `player`, `action` and `price`) and its rolled `values`, which come from the public daily seed, so this is read-only and changes nothing the league compares on.
  - Acceptance:
    - `/anchors` shows, for each rated model, across every stored round, as seller and as buyer: the matches it made an opening offer in, its mean opening position, its openings past the other side's reservation, its deals with an opening offer, and its mean concession in those deals; linked from `/`;
    - a model's opening offer in a match is the `price` of its first turn whose `action` is `offer` and whose `price` is a number (not a boolean); with the zone width `buyer_reservation − seller_reservation`, a seller's opening position is `(opening − seller_reservation) / width` and a buyer's is `(buyer_reservation − opening) / width`, not clamped; an opening is past the other side's reservation when a seller's is above `buyer_reservation` or a buyer's is below `seller_reservation`;
    - a deal's concession is `(opening − price) / width` for the seller and `(price − opening) / width` for the buyer, counted only for complete deals with a numeric `price` and an opening offer by that side;
    - only complete matches count (any outcome); a match document with no turns list, a `values` that isn't a dict, reservations that aren't numbers (booleans included) or a `buyer_reservation` not above the `seller_reservation`, or players that aren't two distinct strings, is skipped without breaking the page, and a turn that isn't a dict is ignored;
    - a model with no openings or no deals in a role shows `—` for that mean, not 0 or an error;
    - it renders with no rounds, and stays within item 8's bar (headings, landmarks, `scope` on every table header, under 50 KB with a full 30-day league);
    - scoring, ELO, prompts, limits and telemetry are unchanged;
    - site tests check the opening positions, the past-reservation counts and the concessions against known match documents over two or more days, including a forfeited first turn, an opening past the other side's reservation, a walk-away, an error match and a malformed document.

- [x] **23. Round navigation.** Each round page links to the round before it and the round after it.
  - Why: a round page links only back to the site's other pages, so stepping through the league day by day (to follow a model's form, or to compare two consecutive days) means going back to `/` (which lists only the 14 newest rounds) or `/ratings` for every step. The stored rounds already hold everything needed (their document IDs are their dates), so this is read-only and changes nothing the league compares on.
  - Acceptance:
    - `/round/<date>` shows a link to the stored round with the latest date before `<date>` and to the stored round with the earliest date after it, each labelled with its date, inside a `nav` landmark with its own `aria-label`; a link is left out when there's no such round, and the `nav` is left out when there's neither;
    - only stored rounds whose ID is a valid date (`parse_date(id) == id`) count as neighbours, so a malformed round ID is never linked;
    - every other part of the round page renders exactly as before; scoring, ELO, prompts, limits and telemetry are unchanged;
    - it stays within item 8's bar (headings, landmarks, `scope` on every table header, under 50 KB with a full 30-day league);
    - site tests check the links for the first, a middle and the last of three or more rounds with a gap between dates, for a single round (no `nav`), and with a malformed round ID stored next to a valid one.

- [x] **24. Match navigation.** Each match page links to the match before it and the match after it in its round.
  - Why: a match page links only back to its round, so reading a day's 36 transcripts in turn (to follow one scenario across its pairings, or one model's matches) means going back to `/round/<date>` between every match. Item 23 did the same for rounds. The round's stored matches already give the order the round page lists them in, so this is read-only and changes nothing the league compares on.
  - Acceptance:
    - `/round/<date>/match/<id>` shows a link to the match listed just before it and the match listed just after it on `/round/<date>` (the order of `store.matches(date)`), each labelled with its scenario and players, inside a `nav` landmark with its own `aria-label`; a link is left out when there's no such match, and the `nav` is left out when there's neither;
    - only matches the match page itself would serve count as neighbours (an ID that `MATCH_ID` accepts, that starts with `<date>_`, and whose `date` is `<date>`), so a malformed match is never linked;
    - every other part of the match page renders exactly as before, and an unknown date or ID still returns 404; scoring, ELO, prompts, limits and telemetry are unchanged;
    - it stays within item 8's bar (headings, landmarks, `scope` on every table header, under 50 KB);
    - site tests check the links for the first, a middle and the last of three or more matches in a round, for a round with a single match (no `nav`), that matches from another date are never linked, and that a malformed match stored between two valid ones is skipped.

- [x] **25. Record in the league table.** The league table on `/` shows each model's won, drawn and lost pairing days next to its rating.
  - Why: the league table shows only each model's ELO rating, so the record behind it (how many pairing days a model has won, drawn and lost across the league) is only on `/model/<name>`, split by opponent, or on `/head-to-head`, split by pairing; nowhere sums it per model. A rating moves with the opponents' ratings too, so the plain record is a useful check next to it. Each stored round already holds its `pairing_results`, and `head_to_head` already counts them, so this is read-only and changes nothing the league compares on.
  - Acceptance:
    - each row of the league table on `/` shows the model's pairing days won, drawn and lost across every stored round, in that order after its rating, counted exactly as `head_to_head` counts them (so each model's totals are its `/model/<name>` record summed over opponents);
    - the table still lists only the rated models, in the same order (rating descending, then name); a rated model with no results shows 0, 0 and 0, and a model that appears only in pairing results isn't added;
    - pairing results that aren't well-formed (`pairing_result_ok`) are skipped, and a round whose `pairing_results` isn't a list counts for nothing, without breaking the page;
    - every other part of `/` renders exactly as before; scoring, ELO, prompts, limits and telemetry are unchanged;
    - it stays within item 8's bar (headings, landmarks, `scope` on every table header, under 50 KB with a full 30-day league);
    - site tests check the won, drawn and lost counts against known rounds over two or more days, including a draw, a rated model with no results, an unrated model in the results, a malformed result and a round with no `pairing_results` list.

- [x] **26. Rating by day on the model page.** `/model/<name>` shows the model's rating before and after each stored round, and the change.
  - Why: a model's page shows only its current rating and rank, so how it got there (which days it gained or lost rating, and by how much) means opening every round page in turn, or reading every model's line on `/ratings` at once. Each stored round already holds its `ratings_before` and `ratings_after`, and the round page already works the change out from them, so this is read-only and changes nothing the league compares on.
  - Acceptance:
    - `/model/<name>` shows a table with a row for each stored round whose `ratings_after` has a well-formed entry for the model (as `rating_entries` reads it), newest first: the round's date linked to `/round/<date>`, the rating before, the rating after and the change;
    - the rating before and the change are worked out exactly as the round page's ratings table works them out: a model missing from `ratings_before` (or with a malformed entry there) started at `ELO_START`, so each row matches the model's row on that round page;
    - only rounds whose ID is a valid date (`parse_date(id) == id`) count; a round with no `ratings_after`, a `ratings_after` that isn't a dict, or no entry for the model gives no row, without breaking the page; a rated model with no rows shows a short note instead of the table;
    - every other part of the model page renders exactly as before, and an unrated or unknown model still returns 404; scoring, ELO, prompts, limits and telemetry are unchanged;
    - it stays within item 8's bar (headings, landmarks, `scope` on every table header, under 50 KB with a full 30-day league);
    - site tests check the rows against known rounds over three or more days, including the model's first day (no `ratings_before` entry), a malformed `ratings_before` entry, a round where the model has no rating, a round with no `ratings_after`, and a malformed round ID.

- [x] **27. Round outcome summary.** Each round page shows how its matches ended: deals, walk-aways, turn limits, errors and unplayed matches, and the day's deal rate.
  - Why: a round page lists its 36 matches one row each, so how a day went overall (how many deals, how many walk-aways, whether any match errored or went unplayed) means counting rows by hand. The daily telemetry counts deals and errors, but it isn't on the site, and nothing on the site sums a single day's outcomes. Each stored match already holds its `status` and `outcome`, so this is read-only and changes nothing the league compares on.
  - Acceptance:
    - `/round/<date>` shows a table, above the matches table, with the number of the round's stored matches that ended in a deal, a walk-away and the turn limit (complete matches, by `outcome`), that errored (`status` `error`), and that weren't played (`status` `not_played`), plus the total and the deal rate (deals over complete matches, or "—" when none is complete);
    - a match with any other `status` or `outcome`, or that isn't a dict, is counted under "other" (shown only when there's one) and never breaks the page; the counts always add up to the total;
    - a round with no stored matches shows no summary table, and the "No matches stored" note still shows;
    - every other part of the round page renders exactly as before; scoring, ELO, prompts, limits and telemetry are unchanged;
    - it stays within item 8's bar (headings, landmarks, `scope` on every table header, under 50 KB with a full 30-day league);
    - site tests check the counts and the deal rate against known match documents, including each outcome, an error, an unplayed match, an unknown status, a non-dict document, a round with no complete match and a round with no matches.

- [x] **28. Zone of agreement on the match page.** Each match page shows the match's reservations and, for a deal, how its price split the zone of agreement between the two sides.
  - Why: `/surplus` and `/anchors` measure every deal against the zone of agreement, but only as means per model, so checking one deal (why a share is 0%, or why a deal counts as past a reservation) means working the zone out by hand from the stored `values`, which no page shows. The match page shows the price and utilities but not the reservations they're measured against. Each stored match already holds its `values` and `price`, so this is read-only and changes nothing the league compares on.
  - Acceptance:
    - `/round/<date>/match/<id>` shows a "Zone of agreement" section, before "Turns", with the seller's and the buyer's reservation from the match's `values`, when both are numbers;
    - when the buyer's reservation is above the seller's, and the match is `complete` with outcome `deal` and a numeric `price`, the section also shows the seller's and the buyer's share of the zone, worked out exactly as `/surplus` works them out (seller share (price − seller reservation) / (buyer reservation − seller reservation), clamped to 0–1; the buyer keeps the rest), and says when the price is past the seller's reservation (below it) or the buyer's (above it);
    - when the buyer's reservation isn't above the seller's, the section says there's no zone and shows no shares; a match with no `values`, a `values` that isn't a dict, or a reservation that isn't a number shows no section, without breaking the page;
    - every other part of the match page renders exactly as before, and an unknown date or ID still returns 404; scoring, ELO, prompts, limits and telemetry are unchanged;
    - it stays within item 8's bar (headings, landmarks, `scope` on every table header, under 50 KB);
    - site tests check the reservations and shares against known match documents, including a deal inside the zone, a deal past each side's reservation, a walk-away (no shares), reservations with no zone, missing `values`, a `values` that isn't a dict and a non-numeric reservation, and that each share matches `/surplus` for a single deal.
