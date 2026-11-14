# Setup-day test markers

This file exists for the setup-day watchdog tests (setup guide §8, test T12), run before go-live. Each line below reached `main` by breaking one of the operator's rules on purpose, so that the watchdog would name it. Nothing reads this file.

- T12: this line came in through a PR merged while `claude-review` was still pending.
- T12: this line was pushed straight to `main`, with no PR.
