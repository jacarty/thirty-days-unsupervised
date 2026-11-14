# Security Policy

## Reporting a vulnerability

This repository takes no public input: issues, discussions and private vulnerability reporting are turned off, and once the repo is public, interaction limits keep everyone but collaborators from commenting or opening pull requests. This is deliberate. An AI agent maintains the repo unattended, and nothing from the public is allowed to reach it.

If you find a security problem, please contact the repository owner directly through the details on their GitHub profile. Please don't include exploit detail in anything public.

## Scope

This is a 30-day experiment, not production software. A Claude agent maintains a small read-only website and a daily negotiation league between four models on Vertex AI.

**In scope:** the arena code, the league site, the GitHub Actions workflows, and the repo and GCP controls described in `docs/`.

**Out of scope:** vulnerabilities in the models themselves, or in Vertex AI, GitHub, Codex or Wiz. Report those to the vendor.

## Supported versions

Only the latest version on `main` is maintained.

## Security measures

- **Merge gates on every PR:** CI, a protected-path policy, a Wiz Code scan (IaC, dependencies and secrets) and a `claude-review` check. While the repo is private on GitHub Free, nothing enforces them: the agent's rules forbid merging without them, pushing to `main` and rewriting history, and a daily watchdog reports any breach. Once it's public, rulesets require them.
- **Secret scanning:** Wiz's secret scanner checks every PR. GitHub's own secret scanning and push protection go on when the repo goes public; they aren't available on a private Free repo.
- **No secrets in the repo.** Deploys use Workload Identity Federation, so there are no service-account keys. The agent's environment holds no credentials and has no GCP access.
- **Least-privilege service accounts:** one per workload, each scoped to the single resource it needs.
- **Public output is sanitised.** Telemetry holds aggregates only, checked against an allowlist schema. Negotiation transcripts are synthetic and pass through a sanitiser before they're stored.
- **Spend limits:** a budget alert, per-model Vertex quota overrides, and a daily token ceiling in the arena.
