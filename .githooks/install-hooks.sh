#!/usr/bin/env bash
# Install this repo's local git hooks (.pre-commit-config.yaml). Run once per clone; safe to rerun.
#   .githooks/install-hooks.sh          install pre-commit and the hooks
#   .githooks/install-hooks.sh --check  also run every hook against all files
# The hooks are a convenience, not a gate: the gates are the required checks on main and
# GitHub push protection.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
PRE_COMMIT_VERSION=4.6.2

need() { command -v "$1" > /dev/null || { echo "missing: $1 ($2)" >&2; exit 1; }; }
need uv "install from https://docs.astral.sh/uv/"
need git "install git"
command -v terraform > /dev/null \
  || echo "note:  terraform not found; the terraform-fmt and terraform-validate hooks will fail until it is (1.16.x)" >&2

if [ "$(pre-commit --version 2>/dev/null | awk '{print $2}')" != "$PRE_COMMIT_VERSION" ]; then
  uv tool install --force "pre-commit==$PRE_COMMIT_VERSION"
fi
echo "ok:    pre-commit $PRE_COMMIT_VERSION"

if [ -n "$(git config --get core.hooksPath || true)" ]; then
  echo "core.hooksPath is set, so pre-commit can't install; unset it with: git config --unset core.hooksPath" >&2
  exit 1
fi

# Installs the pre-commit, commit-msg and pre-push hooks (default_install_hook_types), then
# builds each hook's environment now, so the first commit isn't slow.
pre-commit install
pre-commit install-hooks
echo "ok:    hooks installed: $(cd .git/hooks && ls pre-commit commit-msg pre-push 2>/dev/null | tr '\n' ' ')"

if [ "${1:-}" = --check ]; then
  pre-commit run --all-files
fi
