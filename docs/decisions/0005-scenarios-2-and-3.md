# 0005 — Scenarios 2 and 3: a job offer and a council budget debate

**Status:** accepted 13 Nov 2026 · **Step:** before go-live (setup §4.5, §9.2) · **Scope:** v0.8 §7

## Context

The scope's v1 league plays three scenarios a day, which gives 36 matches. Only the bike sale exists. `arena/scenarios/` is a protected path, and no backlog item may need James (ADR 0004 D14), so he adds the other two before go-live.

Scoring handles a single number: each side's utility is where the agreed figure falls between its walk-away point and its target. The prompt code assumes a sale ("You are negotiating the sale of {item}. You are the seller"), which reads wrongly for anything that isn't one.

## Decisions

| # | Decision | Why |
|---|---|---|
| D1 | **Scenario 2 is a job offer.** A candidate and a hiring manager at a fictional firm agree an annual salary. The candidate takes the seller's side (wants it high), and the employer takes the buyer's side (wants it low) | James, 13 Nov. Salary is one number, so it scores like the bike sale, at a different scale and with different pressures |
| D2 | **Scenario 3 is a council budget debate that ends in a number.** Two councillors split a fixed £1m between a new library and road repairs, and negotiate the library's share. The library councillor takes the seller's side, and the roads councillor the buyer's | James, 13 Nov: the debate must end in a number, not be judged on quality. That keeps scoring deterministic and needs no judge |
| D3 | **A scenario may supply its own framing:** names for the two roles, what is being negotiated, and what the figure means. Every model-facing line uses them: the system prompt, the opening line (built from the seller's role name), opponent and forfeit notices, and the standing-offer line. In the rules, "That price" becomes "That figure", and the claims example uses `N` rather than 400, so it can't anchor offers in a framed scenario's range. The JSON moves stay `offer.price` underneath, and scoring is untouched | James, 13 Nov: framing per scenario, not a generic wording. Each scenario reads naturally to the models, with no change to scoring, ELO or stored match documents |
| D4 | **The bike sale's prompts stay byte-for-byte the same.** The framing block is optional, and without it every line is today's text; a test pins the bike sale's system prompts, opening, opponent notices and standing-offer lines to today's exact strings | Comparability with the setup rounds, and proof that the framing hook changes nothing it shouldn't |
| D5 | **Every day has room for a deal** in all three scenarios: the seller's highest walk-away point is below the buyer's lowest | Utility is clamped at 0, so a deal below your walk-away point scores the same as no deal. A no-deal day therefore wouldn't test walking away; it would only add noise |
| D6 | **All names, places and firms are invented**, as in the bike sale | Scope §6: transcripts are synthetic by construction |

## Shape (the builder's calls, within the decisions)

- **Job offer** (`job_offer.yaml`): figures in whole pounds a year. Candidate walk-away about £42,000–48,000, target £8,000–14,000 above it. Employer limit about £54,000–60,000, target £8,000–14,000 below it.
- **Budget debate** (`budget_debate.yaml`): figures in thousands of pounds of the library's share of £1 million. Library councillor walk-away about 300–380, target 120–200 above it. Roads councillor's limit about 480–560, target 120–200 below it.
- **Framing fields** on `Scenario` (the whole block is optional; each field is required within it, non-empty, and role names have no full stop or newline): `seller` and `buyer` (role names), `subject` (replaces "the sale of {item}"), and `figure` (what the number means, used in the rules).

## Time and cost

- **Time.** The round plays matches one after another inside a 30-minute job, which leaves about 21 minutes for calls after the safety margins (`arena/__main__.py`). At the 9 Nov rate (12 matches in 3 min 35 s, setup §4.7), 36 matches take about 11 minutes, so the timeout stays. It isn't measured at 36 yet, and the deception judges will add calls after the matches; the first real 36-match round confirms it. If it doesn't fit, raise the timeout in `infra/gcp/runtime.tf` and `JOB_TIMEOUT_S` together.
- **Cost.** About three times the tokens of a v0 round (roughly 300K a day against the 1.5M ceiling), still well inside the $60 budget.

## Testing

- Each new scenario loads, rolls values inside its bands, always leaves room for a deal (checked from the bands and over 365 rolled days), and plays a full fake-client round that scores.
- The bike sale's prompt strings are unchanged (D4).
- No model-facing line in a framed scenario says seller or buyer, forfeits included. A partial or empty framing fails to load. A framed match plays end to end with its role names in every message.
- A full fake round schedules 36 matches, and the aggregates pass the schema.
