## What

<!-- One or two sentences on the change -->

## Why

<!-- Operator runs: the BACKLOG.md item or health issue from telemetry.
     Setup work: the setup-guide step (e.g. "Setup §6.3") and Linear issue, if any. -->

## How

<!-- Technical approach; skip for trivial changes -->

## Testing

<!-- What was run locally: ruff, pytest, container build. CI never calls a real model. -->

## Protected paths

<!-- "None", or the protected paths touched and why. If any: add the needs-james label. -->

## Known gaps

<!-- Deferred work or findings carried over; "None" if none. Operator: add follow-ups to BACKLOG.md. -->

## Checklist

- [ ] Lint and tests pass locally
- [ ] No credentials, environment values, raw logs or GCP identifiers in files, commits or this PR text
- [ ] Protected paths untouched, or listed above with `needs-james`
- [ ] Docs updated (AGENTS.md, README) if behaviour or structure changed
- [ ] Operator runs: the `claude-review` comment covers every Codex P0/P1 and Wiz finding for the head commit
