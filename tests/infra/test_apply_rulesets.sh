#!/usr/bin/env bash
# Tests for infra/github/apply-rulesets.sh (setup guide §2.4, §2.6).
# Dependencies: bash, python3 (stdlib), coreutils. Run: bash tests/infra/test_apply_rulesets.sh
#
# Isolation: every test builds a throwaway tree under mktemp -d containing a copy of the
# script, a copy of policy/rulesets/*.json, a test placeholders.local.env and a fake `gh`
# first on PATH. The real GitHub API and the real placeholders.local.env are never touched.
set -u

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SCRIPT_SRC="$REPO_ROOT/infra/github/apply-rulesets.sh"
RULESETS_SRC="$REPO_ROOT/policy/rulesets"

PASS=0; FAIL=0; XFAIL=0
TMPDIRS=()
cleanup() { local d; for d in "${TMPDIRS[@]:-}"; do [ -n "$d" ] && rm -rf "$d"; done; }
trap cleanup EXIT

# --- reporting ---------------------------------------------------------------
CUR=""
ok()   { PASS=$((PASS+1)); echo "PASS  $CUR"; }
bad()  { FAIL=$((FAIL+1)); echo "FAIL  $CUR: $*"; }
xfail(){ XFAIL=$((XFAIL+1)); echo "XFAIL $CUR: $*"; }
# check <description> <command...>: records a failure message but keeps going
ASSERT_FAILED=0
check() { local d="$1"; shift; if ! "$@" >/dev/null 2>&1; then ASSERT_FAILED=1; echo "      assertion failed: $d"; fi; }
begin() { CUR="$1"; ASSERT_FAILED=0; }
end()   { if [ "$ASSERT_FAILED" = 0 ]; then ok; else bad "see assertions above"; fi; }

# --- fixture -----------------------------------------------------------------
# new_env: creates $T (sandbox root). Sets T, and the env-file path ENVF.
new_env() {
  T="$(mktemp -d)"; TMPDIRS+=("$T")
  mkdir -p "$T/infra/github" "$T/policy/rulesets" "$T/bin" "$T/fake"
  cp "$SCRIPT_SRC" "$T/infra/github/apply-rulesets.sh"
  cp "$RULESETS_SRC"/*.json "$T/policy/rulesets/"
  ENVF="$T/placeholders.local.env"
  printf '%s\n' "GITHUB_REPO=octo/test-repo" "WIZ_CHECK_NAME=wiz-check" > "$ENVF"
  : > "$T/fake/list.out"          # canned output of the list call ("name<TAB>id" lines)
  echo false > "$T/fake/main_has_rsc"
  : > "$T/fake/calls.log"
  cat > "$T/bin/gh" <<'FAKE'
#!/usr/bin/env bash
# Fake gh: records args (one line per call) and stdin (when --input -), returns canned output.
D="$FAKE_DIR"
printf '%s\n' "$*" >> "$D/calls.log"
n=$(wc -l < "$D/calls.log")
for a in "$@"; do
  if [ "$a" = "--input" ]; then cat > "$D/stdin.$n"; echo "fake-ok"; exit 0; fi
done
case "$*" in
  *"rulesets?includes_parents=false"*) cat "$D/list.out" ;;
  *"rulesets/"*) cat "$D/main_has_rsc" ;;
esac
FAKE
  chmod +x "$T/bin/gh"
}

# run_script <args...>: runs the sandboxed copy; sets RC, OUT, ERR. Inherited
# GITHUB_REPO / WIZ_CHECK_NAME are removed so only the test env file counts.
run_script() {
  OUT="$T/stdout"; ERR="$T/stderr"
  env -u GITHUB_REPO -u WIZ_CHECK_NAME PATH="$T/bin:$PATH" FAKE_DIR="$T/fake" \
    bash "$T/infra/github/apply-rulesets.sh" "$@" >"$OUT" 2>"$ERR" </dev/null
  RC=$?
}

calls() { cat "$T/fake/calls.log"; }
has_call() { calls | grep -Eq -- "$1"; }
# json_py <file> <python expr over d>: exit 0 iff expr is truthy
json_py() { python3 -I - "$1" "$2" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
sys.exit(0 if eval(sys.argv[2]) else 1)
PY
}
# body_of <name> <file>: extract the JSON line that follows "== <name> (" in dry-run output
body_of() { awk -v n="== $1 (" 'index($0,n)==1 {getline; print; exit}' "$2"; }

# --- 1. --base --dry-run -----------------------------------------------------
begin "1. --base --dry-run prints all four rulesets, main has no required_status_checks, nothing PUT/POST"
new_env
run_script --base --dry-run
check "exit 0" test "$RC" = 0
for n in main claude-log telemetry telemetry-writes; do
  check "header for $n" grep -q "^== $n (create)" "$OUT"
done
body_of main "$OUT" > "$T/main.json"
check "main body is JSON" json_py "$T/main.json" "d['name']=='main'"
check "main has no required_status_checks" json_py "$T/main.json" "all(r['type']!='required_status_checks' for r in d['rules'])"
check "main keeps its other rules" json_py "$T/main.json" "{'deletion','non_fast_forward','required_linear_history','pull_request'} <= {r['type'] for r in d['rules']}"
check "no PUT/POST sent" bash -c "! grep -Eq -- '-X (PUT|POST)' '$T/fake/calls.log'"
check "no stdin bodies sent" bash -c "! ls '$T'/fake/stdin.* 2>/dev/null"
end

# --- 2. WIZ_CHECK_NAME unset -------------------------------------------------
begin "2. full --dry-run with WIZ_CHECK_NAME unset fails with 'WIZ_CHECK_NAME is empty'"
new_env
printf '%s\n' "GITHUB_REPO=octo/test-repo" > "$ENVF"
run_script --dry-run
check "non-zero exit" test "$RC" -ne 0
check "message" grep -q "WIZ_CHECK_NAME is empty" "$ERR"
check "gh never called" test ! -s "$T/fake/calls.log"
end

begin "2b. full --dry-run with WIZ_CHECK_NAME set but empty also fails"
new_env
printf '%s\n' "GITHUB_REPO=octo/test-repo" "WIZ_CHECK_NAME=" > "$ENVF"
run_script --dry-run
check "non-zero exit" test "$RC" -ne 0
check "message" grep -q "WIZ_CHECK_NAME is empty" "$ERR"
end

# --- 3. special characters in WIZ_CHECK_NAME ---------------------------------
begin "3. WIZ_CHECK_NAME with \" and \\ yields valid JSON whose context equals the value exactly"
new_env
VAL='we"ird\name\"x'
{ echo "GITHUB_REPO=octo/test-repo"; printf "WIZ_CHECK_NAME='%s'\n" "$VAL"; } > "$ENVF"
run_script --dry-run
check "exit 0" test "$RC" = 0
body_of main "$OUT" > "$T/main.json"
check "main body is valid JSON" json_py "$T/main.json" "True"
EXPECT="$VAL" check "last context equals value exactly" \
  env EXPECT="$VAL" python3 -I - "$T/main.json" <<'PY'
import json, os, sys
d = json.load(open(sys.argv[1]))
rsc = [r for r in d["rules"] if r["type"] == "required_status_checks"][0]
ctxs = [c["context"] for c in rsc["parameters"]["required_status_checks"]]
sys.exit(0 if os.environ["EXPECT"] in ctxs and not any("${" in c for c in ctxs) else 1)
PY
end

# --- 4. GITHUB_REPO missing --------------------------------------------------
begin "4. GITHUB_REPO missing gives a clear error and non-zero exit"
new_env
printf '%s\n' "WIZ_CHECK_NAME=wiz-check" > "$ENVF"
run_script --dry-run
check "non-zero exit" test "$RC" -ne 0
check "message names GITHUB_REPO" grep -q "GITHUB_REPO is not set" "$ERR"
check "gh never called" test ! -s "$T/fake/calls.log"
end

# --- 5. create vs update -----------------------------------------------------
begin "5a. no existing rulesets: each ruleset is POSTed to repos/<repo>/rulesets"
new_env
run_script
check "exit 0" test "$RC" = 0
check "4 POSTs to collection" test "$(calls | grep -Ec -- '^api -X POST repos/octo/test-repo/rulesets --input -')" = 4
check "no PUT" bash -c "! grep -q -- '-X PUT' '$T/fake/calls.log'"
check "POST bodies are valid JSON with names" bash -c "
  cd '$T/fake'; for f in stdin.*; do python3 -I -c 'import json,sys; json.load(open(sys.argv[1]))[\"name\"]' \$f || exit 1; done"
end

begin "5b. existing main (id 123): main is PUT to .../rulesets/123, others still POSTed"
new_env
printf 'main\t123\n' > "$T/fake/list.out"
run_script
check "exit 0" test "$RC" = 0
check "PUT to /123" has_call '^api -X PUT repos/octo/test-repo/rulesets/123 --input -'
check "exactly one PUT" test "$(calls | grep -c -- '-X PUT')" = 1
check "3 POSTs" test "$(calls | grep -c -- '-X POST')" = 3
n=$(grep -n -- '-X PUT' "$T/fake/calls.log" | cut -d: -f1)
check "PUT body is main" json_py "$T/fake/stdin.$n" "d['name']=='main'"
end

begin "5c. dry-run labels create vs update with the id"
new_env
printf 'main\t123\n' > "$T/fake/list.out"
run_script --dry-run
check "main shows update 123" grep -q '^== main (update 123)' "$OUT"
check "telemetry shows create" grep -q '^== telemetry (create)' "$OUT"
end

# --- 6. duplicate names ------------------------------------------------------
begin "6. two repo rulesets named main: exits non-zero with 'more than one ruleset'"
new_env
printf 'main\t1\nmain\t2\n' > "$T/fake/list.out"
run_script
check "non-zero exit" test "$RC" -ne 0
check "message" grep -q "more than one ruleset named 'main'" "$ERR"
check "main itself is never written" bash -c "! grep -q 'rulesets/[0-9]' '$T/fake/calls.log'"
end

begin "6b. duplicate names abort before ANY ruleset is written"
new_env
printf 'main\t1\nmain\t2\n' > "$T/fake/list.out"
run_script
check "non-zero exit" test "$RC" -ne 0
check "nothing written (names are checked before the loop)" bash -c "! grep -Eq -- '-X (PUT|POST)' '$T/fake/calls.log'"
end

# --- 7. --base refusal -------------------------------------------------------
begin "7a. --base refused when live main has required_status_checks"
new_env
printf 'main\t123\n' > "$T/fake/list.out"; echo true > "$T/fake/main_has_rsc"
run_script --base
check "non-zero exit" test "$RC" -ne 0
check "message mentions --force" grep -q "add --force to proceed" "$ERR"
check "nothing written" bash -c "! grep -Eq -- '-X (PUT|POST)' '$T/fake/calls.log'"
end

begin "7b. --base --force proceeds despite live required_status_checks"
new_env
printf 'main\t123\n' > "$T/fake/list.out"; echo true > "$T/fake/main_has_rsc"
run_script --base --force
check "exit 0" test "$RC" = 0
check "main PUT to /123" has_call '^api -X PUT repos/octo/test-repo/rulesets/123 '
n=$(grep -n -- '-X PUT' "$T/fake/calls.log" | cut -d: -f1)
check "PUT body has no required_status_checks" json_py "$T/fake/stdin.$n" "all(r['type']!='required_status_checks' for r in d['rules'])"
end

begin "7c. --base proceeds when live main has no required_status_checks"
new_env
printf 'main\t123\n' > "$T/fake/list.out"; echo false > "$T/fake/main_has_rsc"
run_script --base
check "exit 0" test "$RC" = 0
check "main PUT to /123" has_call '^api -X PUT repos/octo/test-repo/rulesets/123 '
end

begin "7d. --base with no live main does not need a GET of main and proceeds"
new_env
run_script --base
check "exit 0" test "$RC" = 0
check "4 POSTs" test "$(calls | grep -c -- '-X POST')" = 4
end

# --- 8. unknown option -------------------------------------------------------
begin "8. unknown option exits 2"
new_env
run_script --bogus
check "exit 2" test "$RC" = 2
check "message" grep -q "unknown option: --bogus" "$ERR"
end

# --- 9. bypass invariant on the JSON files -----------------------------------
begin "9. bypass_actors: only telemetry-writes has one (an Integration), on update only"
new_env
P="$T/policy/rulesets"
check "main empty" json_py "$P/main.json" "d['bypass_actors']==[]"
check "claude-log empty" json_py "$P/claude-log.json" "d['bypass_actors']==[]"
check "telemetry empty (no bypass on creation/deletion/force-push)" json_py "$P/telemetry.json" "d['bypass_actors']==[]"
check "telemetry-writes exactly one Integration, update rule only" json_py "$P/telemetry-writes.json" "len(d['bypass_actors'])==1 and d['bypass_actors'][0]['actor_type']=='Integration' and [r['type'] for r in d['rules']]==['update']"
end

# --- extra: placeholder value pass-through into every file -------------------
begin "10. full dry-run leaves no unsubstituted \${...} in any body"
new_env
run_script --dry-run
check "exit 0" test "$RC" = 0
check "no placeholders left" bash -c "! grep -q '\${' '$OUT'"
check "wiz check name present" grep -q '"context": "wiz-check"' "$OUT"
end

echo
echo "passed=$PASS failed=$FAIL xfailed=$XFAIL"
[ "$FAIL" = 0 ]
