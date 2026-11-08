#!/usr/bin/env bash
# Apply the rulesets in policy/rulesets/ to the repo (setup guide §2.4, §2.6).
# Creates each ruleset, or updates it in place if a repo-level ruleset with the
# same name exists. It never deletes rulesets it doesn't manage: watchdog check 3
# catches any extra ones.
#
# Create the `claude/log` and `telemetry` branches before the first run: their
# rulesets include `creation`, so nobody can create them once the rulesets are on.
#
#   infra/github/apply-rulesets.sh            full rulesets (after step 6: ci, path-policy,
#                                             claude-review and the Wiz check all exist)
#   infra/github/apply-rulesets.sh --base     drop required status checks (before step 6).
#                                             Refused if live `main` already has them, unless
#                                             --force is also given.
#   infra/github/apply-rulesets.sh --dry-run  print what would be sent. Makes read-only GETs only
#                                             (the ruleset list, plus live `main` with --base), so
#                                             it needs the repo to support rulesets.
#
# Needs placeholders.local.env (GITHUB_REPO, and WIZ_CHECK_NAME unless --base).
set -euo pipefail
cd "$(dirname "$0")/../.."
if [ ! -f placeholders.local.env ]; then
  echo "placeholders.local.env not found in the repo root; see the setup guide's placeholder note" >&2
  exit 1
fi
set -a; source placeholders.local.env; set +a

BASE=0; DRY=0; FORCE=0
for a in "$@"; do
  case "$a" in
    --base) BASE=1 ;;
    --dry-run) DRY=1 ;;
    --force) FORCE=1 ;;
    *) echo "unknown option: $a" >&2; exit 2 ;;
  esac
done
: "${GITHUB_REPO:?GITHUB_REPO is not set in placeholders.local.env}"
if [ "$BASE" = 0 ] && [ -z "${WIZ_CHECK_NAME:-}" ]; then
  echo "WIZ_CHECK_NAME is empty in placeholders.local.env; use --base or fill it in (test T6)" >&2
  exit 1
fi

# Repo-level rulesets only (not inherited org rulesets), as "name<TAB>id".
existing=$(gh api --paginate "repos/$GITHUB_REPO/rulesets?includes_parents=false" \
  --jq '.[] | select(.source_type == "Repository") | "\(.name)\t\(.id)"')

lookup_id() {
  local ids
  ids=$(printf '%s\n' "$existing" | awk -F'\t' -v n="$1" '$1 == n {print $2}')
  if [ "$(printf '%s' "$ids" | grep -c .)" -gt 1 ]; then
    echo "more than one ruleset named '$1'; fix by hand" >&2; exit 1
  fi
  printf '%s' "$ids"
}

# Check every managed name up front, so a duplicate stops the run before anything is written.
for f in policy/rulesets/*.json; do
  lookup_id "$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["name"])' "$f")" > /dev/null
done

if [ "$BASE" = 1 ] && [ "$FORCE" = 0 ]; then
  main_id=$(lookup_id main)
  if [ -n "$main_id" ] && gh api "repos/$GITHUB_REPO/rulesets/$main_id" \
      --jq '[.rules[].type] | index("required_status_checks") != null' | grep -q true; then
    echo "live 'main' ruleset already has required status checks; --base would remove them (add --force to proceed)" >&2
    exit 1
  fi
fi

for f in policy/rulesets/*.json; do
  body=$(BASE=$BASE python3 - "$f" <<'PY'
import json, os, re, sys

def fill(v):
    # Substitute ${VAR} placeholders on the parsed value, so a value can't break the JSON.
    if isinstance(v, str):
        def sub(m):
            if not os.environ.get(m.group(1)):
                sys.exit(f"{sys.argv[1]}: {m.group(1)} is not set")
            return os.environ[m.group(1)]
        return re.sub(r"\$\{([A-Z_]+)\}", sub, v)
    if isinstance(v, list):
        return [fill(x) for x in v]
    if isinstance(v, dict):
        return {k: fill(x) for k, x in v.items()}
    return v

d = json.load(open(sys.argv[1]))
if os.environ["BASE"] == "1":
    d["rules"] = [r for r in d["rules"] if r["type"] != "required_status_checks"]
print(json.dumps(fill(d)))
PY
)
  name=$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["name"])' "$body")
  id=$(lookup_id "$name")
  if [ "$DRY" = 1 ]; then
    echo "== $name ($([ -n "$id" ] && echo "update $id" || echo create))"; echo "$body"; continue
  fi
  if [ -n "$id" ]; then
    printf '%s' "$body" | gh api -X PUT "repos/$GITHUB_REPO/rulesets/$id" --input - --jq '"updated \(.name) (\(.enforcement))"'
  else
    printf '%s' "$body" | gh api -X POST "repos/$GITHUB_REPO/rulesets" --input - --jq '"created \(.name) (\(.enforcement))"'
  fi
done
