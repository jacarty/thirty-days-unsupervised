# thirty-days-unsupervised

## Project Overview

A daily negotiation league between four models on Vertex AI, maintained for 30 days by an unattended Claude agent. The agent works through `BACKLOG.md` one item per run, and every change goes through PR gates. A human intervenes only on protected paths and kill criteria, and every intervention is logged.

- Scope and rules: [docs/thirty-days-unsupervised-scope.md](docs/thirty-days-unsupervised-scope.md)
- Build detail: [docs/thirty-days-unsupervised-setup.md](docs/thirty-days-unsupervised-setup.md)
- Process for setup-time work: [docs/process.md](docs/process.md)

`CLAUDE.md` only imports this file. All agent instructions live here, so Claude and Codex read the same rules.

<!-- TODO before go-live (setup guide §7.1, §7.2): operator run procedure, "never" rules,
     protected-path handling, review-comment and LOG.md formats, and Codex review guidelines. -->

