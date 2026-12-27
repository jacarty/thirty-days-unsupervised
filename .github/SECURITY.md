# Security Policy

## Reporting a vulnerability

This repository takes no public input: issues, discussions and private vulnerability reporting are turned off, and interaction limits keep everyone but collaborators from commenting or opening pull requests. During the run this was deliberate protection: an AI agent maintained the repo unattended, and nothing from the public was allowed to reach it.

If you find a security problem, please contact the repository owner directly through the details on their GitHub profile. Please don't include exploit detail in anything public.

## Status

This was a 30-day experiment, not production software. It ran from 15 November to 14 December 2026 and has finished: the agent is switched off, and the Google Cloud project, the site and its database have been deleted. None of it is still running.

The code isn't maintained, and its dependencies will age. Review and update them before running any of it.

## Scope

**In scope:** anything in this repo, its history, its pull requests or its Actions logs that exposes a secret or private data.

**Out of scope:** the league site and the Google Cloud project, which no longer exist, and vulnerabilities in the models themselves, Vertex AI, GitHub, Codex or Wiz. Report those to the vendor.

## Security measures during the run

- **Merge gates on every PR:** CI, a protected-path policy, a Wiz Code scan (IaC, dependencies and secrets) and a `claude-review` check. The repo was private, so these were advisory, apart from CI, which `main`'s ruleset required from 20 November and an admin could bypass. The agent's rules forbade merging without them, pushing to `main` and rewriting history, and a daily watchdog reported any breach.
- **No secrets in the repo.** Deploys used Workload Identity Federation, so there were no service-account keys. The agent's environment held no credentials and had no Google Cloud access.
- **Least-privilege service accounts:** one per workload, each scoped to the resources it needed.
- **Sanitised output.** Telemetry holds aggregates only, checked against an allowlist schema. Negotiation transcripts are synthetic and passed through a sanitiser before they were stored.
- **Spend limits:** a budget alert, per-model Vertex quota overrides, and a daily token ceiling in the arena.

Before the repo was made public, its full history, pull requests, comments and Actions logs were scanned for secrets and private identifiers.
