#!/usr/bin/env bash
# Tests for infra/gcp/{tf.sh,bootstrap-state.sh,verify.sh} (setup guide §3).
# Dependencies: bash, python3 (stdlib), coreutils. Run: bash tests/infra/test_gcp_scripts.sh
#
# Isolation: every test builds a throwaway tree under mktemp -d with copies of the scripts in
# <tmp>/infra/gcp/, a test <tmp>/placeholders.local.env, and fake gcloud / terraform / curl /
# sleep first on PATH. No real GCP, network, placeholders.local.env or infra/gcp/.terraform
# is touched. The fakes log their args and return canned output driven by files in <tmp>/fake.
set -u

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
GCP_SRC="$REPO_ROOT/infra/gcp"

PASS=0; FAIL=0; XFAIL=0
TMPDIRS=()
cleanup() { local d; for d in "${TMPDIRS[@]:-}"; do [ -n "$d" ] && rm -rf "$d"; done; }
trap cleanup EXIT

# --- reporting ---------------------------------------------------------------
CUR=""
ok()   { PASS=$((PASS+1)); echo "PASS  $CUR"; }
bad()  { FAIL=$((FAIL+1)); echo "FAIL  $CUR: $*"; }
xfail(){ XFAIL=$((XFAIL+1)); echo "XFAIL $CUR: $*"; }
ASSERT_FAILED=0
check() { local d="$1"; shift; if ! "$@" >/dev/null 2>&1; then ASSERT_FAILED=1; echo "      assertion failed: $d"; fi; }
begin() { CUR="$1"; ASSERT_FAILED=0; }
end()   { if [ "$ASSERT_FAILED" = 0 ]; then ok; else bad "see assertions above"; fi; }
# end_xfail <reason>: the test asserts the CORRECT behaviour; failing it is a known bug.
# If it unexpectedly passes, that is reported as a FAIL so the XFAIL gets removed.
end_xfail() {
  if [ "$ASSERT_FAILED" = 0 ]; then bad "expected failure (known bug) now passes; remove XFAIL"
  else xfail "$1"; fi
}

# --- fixture -----------------------------------------------------------------
# Fake behaviour knobs (files in $T/fake):
#   job_rc, keys_out, site_url, sched_state, describe_rc, create_rc, create_out,
#   update_fail_n (number of leading failures of `buckets update`), tf_wif (output of terraform),
#   curl_<code|loc>_<site|dom>
new_env() {
  T="$(mktemp -d)"; TMPDIRS+=("$T")
  mkdir -p "$T/infra/gcp" "$T/bin" "$T/fake"
  local s
  for s in tf.sh bootstrap-state.sh verify.sh; do cp "$GCP_SRC/$s" "$T/infra/gcp/$s"; done
  ENVF="$T/placeholders.local.env"
  printf '%s\n' \
    "PROJECT_ID=secretproj-9" "RUNTIME_REGION=europe-west1" "GITHUB_REPO=octo/test-repo" \
    "REPO_ID=repo-id-1" "IAP_MEMBERS=user:a@example.com" "SITE_DOMAIN=site.example.test" \
    "DNS_PROJECT_ID=dns-proj" "DNS_ZONE=dns-zone" > "$ENVF"
  local F="$T/fake"
  : > "$F/gcloud.log"; : > "$F/terraform.log"; : > "$F/curl.log"; : > "$F/sleep.log"
  echo 0 > "$F/job_rc"; : > "$F/keys_out"
  echo "https://league-site-abc.a.run.app" > "$F/site_url"; echo PAUSED > "$F/sched_state"
  echo 0 > "$F/describe_rc"; echo 0 > "$F/create_rc"; : > "$F/create_out"; echo 0 > "$F/update_fail_n"
  echo "projects/123/locations/global/workloadIdentityPools/github/providers/github" > "$F/tf_wif"
  echo internal > "$F/ingress"; echo 0 > "$F/plan_rc"; echo 0 > "$F/keys_fail_n"; echo 0 > "$F/site_rc"
  echo "billingAccounts/AAA-BBB" > "$F/billing_acct"; echo "billingAccounts/AAA-BBB/budgets/b1" > "$F/budget_out"
  printf 'True\tTrue\tenforced\n' > "$F/settings_out"
  echo 302 > "$F/curl_code_site"; echo "https://accounts.google.com/o/oauth2/v2/auth?x" > "$F/curl_loc_site"
  echo 302 > "$F/curl_code_dom";  echo "https://accounts.google.com/o/oauth2/v2/auth?y" > "$F/curl_loc_dom"

  cat > "$T/bin/gcloud" <<'FAKE'
#!/usr/bin/env bash
D="$FAKE_DIR"
printf '%s\n' "$*" >> "$D/gcloud.log"
RAW="RAWERR-leaky-detail projects/secretproj-9 caller@real.example"
case "$*" in
  *"services enable cloudresourcemanager"*) [ -f "$D/rm_fail" ] && { echo "$RAW" >&2; [ -f "$D/rm_fail_stdout" ] && echo "$RAW"; exit 1; } ;;
  *"services enable iap"*) [ -f "$D/iap_fail" ] && { echo "$RAW" >&2; echo "$RAW"; exit 1; } ;;
  *"beta services identity"*) [ -f "$D/identity_fail" ] && { echo "$RAW" >&2; echo "$RAW"; exit 1; } ;;
  *"run jobs execute"*) exit "$(cat "$D/job_rc")" ;;
  *"service-accounts keys list"*)
    n=$(grep -c "keys list" "$D/gcloud.log")
    [ "$n" -le "$(cat "$D/keys_fail_n")" ] && { echo "PERMISSION_DENIED" >&2; exit 1; }
    cat "$D/keys_out" ;;
  *"run services describe"*"run.googleapis.com/ingress"*) printf '%s' "$(cat "$D/ingress")" ;;
  *"run services describe"*) cat "$D/site_url"; exit "$(cat "$D/site_rc")" ;;
  *"billing projects describe"*) cat "$D/billing_acct" ;;
  *"billing budgets list"*) cat "$D/budget_out" ;;
  *"storage buckets describe"*"--format"*)
    [ -f "$D/settings_fail" ] && { echo "$RAW" >&2; echo "$RAW"; exit 1; }
    cat "$D/settings_out" ;;
  *"scheduler jobs describe"*) cat "$D/sched_state" ;;
  *"storage buckets describe"*) exit "$(cat "$D/describe_rc")" ;;
  *"storage buckets create"*) cat "$D/create_out"; exit "$(cat "$D/create_rc")" ;;
  *"storage buckets update"*)
    n=$(grep -c "storage buckets update" "$D/gcloud.log")
    [ "$n" -le "$(cat "$D/update_fail_n")" ] && { echo "transient" >&2; exit 1; }
    exit 0 ;;
esac
exit 0
FAKE
  cat > "$T/bin/terraform" <<'FAKE'
#!/usr/bin/env bash
D="$FAKE_DIR"
printf '%s\n' "$*" >> "$D/terraform.log"
env | grep '^TF_VAR_' | sort > "$D/tf_env"
case "$*" in
  *"output -raw wif_provider"*) cat "$D/tf_wif" ;;
  *"-detailed-exitcode"*) exit "$(cat "$D/plan_rc")" ;;
esac
exit 0
FAKE
  cat > "$T/bin/curl" <<'FAKE'
#!/usr/bin/env bash
D="$FAKE_DIR"
printf '%s\n' "$*" >> "$D/curl.log"
url="${*: -1}"; fmt=""
while [ $# -gt 0 ]; do [ "$1" = -w ] && fmt="$2"; shift; done
case "$url" in https://league-site-abc*) w=site ;; *) w=dom ;; esac
case "$fmt" in
  *http_code*) cat "$D/curl_code_$w" ;;
  *redirect_url*) cat "$D/curl_loc_$w" ;;
esac
FAKE
  cat > "$T/bin/sleep" <<'FAKE'
#!/usr/bin/env bash
echo "$*" >> "$FAKE_DIR/sleep.log"
FAKE
  chmod +x "$T/bin/"*
}

# run_script <name> [args...]: sets RC, OUT, ERR. Script-relevant vars are unset from the
# inherited environment so only the test env file counts.
run_script() {
  local name="$1"; shift
  OUT="$T/stdout"; ERR="$T/stderr"
  env -u PROJECT_ID -u RUNTIME_REGION -u GITHUB_REPO -u REPO_ID -u IAP_MEMBERS -u SITE_DOMAIN \
      -u DNS_PROJECT_ID -u DNS_ZONE -u SCHEDULER_PAUSED -u SITE_ACCESS $(env | grep -o '^TF_VAR_[A-Za-z_]*' | sed 's/^/-u /') \
    PATH="$T/bin:$PATH" FAKE_DIR="$T/fake" \
    bash "$T/infra/gcp/$name" "$@" >"$OUT" 2>"$ERR" </dev/null
  RC=$?
}
setenvf() { sed -i "/^$1=/d" "$ENVF"; [ $# -gt 1 ] && printf "%s=\"%s\"\n" "$1" "$2" >> "$ENVF"; return 0; }
tfenv() { grep "^$1=" "$T/fake/tf_env" | head -1 | cut -d= -f2-; }
gcalls() { cat "$T/fake/gcloud.log"; }
ngrep() { grep -c -- "$1" "$T/fake/$2" || true; }

# ============================== tf.sh ========================================
begin "tf.sh 1. exports TF_VAR_* from the env file"
new_env; run_script tf.sh plan
check "exit 0" test "$RC" = 0
check "project_id" test "$(tfenv TF_VAR_project_id)" = secretproj-9
check "region" test "$(tfenv TF_VAR_region)" = europe-west1
check "github_repo" test "$(tfenv TF_VAR_github_repo)" = octo/test-repo
check "repo_id" test "$(tfenv TF_VAR_repo_id)" = repo-id-1
check "site_domain" test "$(tfenv TF_VAR_site_domain)" = site.example.test
check "dns_project_id" test "$(tfenv TF_VAR_dns_project_id)" = dns-proj
check "dns_zone" test "$(tfenv TF_VAR_dns_zone)" = dns-zone
end

begin "tf.sh 2. iap_members: JSON list, trimmed, empties dropped"
new_env; setenvf IAP_MEMBERS "  user:a@example.com ,group:b@example.com ,, ,  serviceAccount:c@p.iam.gserviceaccount.com,"
run_script tf.sh plan
check "exit 0" test "$RC" = 0
check "exact list" python3 -I -c "
import json,sys
v=open('$T/fake/tf_env').read().split('TF_VAR_iap_members=',1)[1].split('\n',1)[0]
sys.exit(0 if json.loads(v)==['user:a@example.com','group:b@example.com','serviceAccount:c@p.iam.gserviceaccount.com'] else 1)"
end

begin "tf.sh 3. iap_members: single member is a one-element list"
new_env; run_script tf.sh plan
check "list" test "$(tfenv TF_VAR_iap_members)" = '["user:a@example.com"]'
end

begin "tf.sh 4. init passes -backend-config=bucket=<PROJECT_ID>-tfstate"
new_env; run_script tf.sh init -upgrade
check "exit 0" test "$RC" = 0
check "init line" grep -q -- "-chdir=$T/infra/gcp init -input=false -backend-config=bucket=secretproj-9-tfstate -upgrade" "$T/fake/terraform.log"
end

begin "tf.sh 5. other subcommands pass through unchanged (no backend-config)"
new_env; run_script tf.sh apply -auto-approve -target=x.y
check "exit 0" test "$RC" = 0
check "line" grep -qx -- "-chdir=$T/infra/gcp apply -auto-approve -target=x.y" "$T/fake/terraform.log"
check "no backend-config" test "$(ngrep backend-config terraform.log)" = 0
end

begin "tf.sh 6. no args defaults to plan"
new_env; run_script tf.sh
check "plan" grep -qx -- "-chdir=$T/infra/gcp plan" "$T/fake/terraform.log"
end

begin "tf.sh 7. missing IAP_MEMBERS fails clearly and does not run terraform"
new_env; setenvf IAP_MEMBERS; run_script tf.sh plan
check "non-zero" test "$RC" != 0
check "names the variable" grep -q "IAP_MEMBERS" "$ERR"
check "terraform not called" test ! -s "$T/fake/terraform.log"
end

begin "tf.sh 8. every required var is enforced"
new_env; allmiss=""
for v in PROJECT_ID RUNTIME_REGION GITHUB_REPO REPO_ID IAP_MEMBERS SITE_DOMAIN DNS_PROJECT_ID DNS_ZONE; do
  new_env; setenvf "$v"; run_script tf.sh plan
  { [ "$RC" != 0 ] && grep -q "$v" "$ERR"; } || allmiss="$allmiss $v"
done
check "all missing vars rejected (bad:$allmiss)" test -z "$allmiss"
end

begin "tf.sh 9. missing placeholders file fails clearly"
new_env; rm "$ENVF"; run_script tf.sh plan
check "non-zero" test "$RC" != 0
check "message" grep -q "placeholders.local.env not found" "$ERR"
check "terraform not called" test ! -s "$T/fake/terraform.log"
end

begin "tf.sh 10. IAP_MEMBERS with only separators fails with 'has no members'"
new_env; setenvf IAP_MEMBERS " , ,"; run_script tf.sh plan
check "non-zero" test "$RC" != 0
check "message" grep -q "IAP_MEMBERS has no members" "$ERR"
check "terraform not called" test ! -s "$T/fake/terraform.log"
end

begin "tf.sh 11. scheduler_paused defaults to true when SCHEDULER_PAUSED is unset"
new_env; run_script tf.sh plan
check "default" test "$(tfenv TF_VAR_scheduler_paused)" = true
end

begin "tf.sh 12. scheduler_paused follows SCHEDULER_PAUSED from the env file"
new_env; setenvf SCHEDULER_PAUSED false; run_script tf.sh plan
check "false" test "$(tfenv TF_VAR_scheduler_paused)" = false
end

begin "tf.sh 13. site_access defaults to iap"
new_env; run_script tf.sh plan
check "iap" test "$(tfenv TF_VAR_site_access)" = iap
end

begin "tf.sh 14. SITE_ACCESS=public and =closed are exported as given"
new_env; setenvf SITE_ACCESS public; run_script tf.sh plan
r1=$RC; v1="$(tfenv TF_VAR_site_access)"
new_env; setenvf SITE_ACCESS closed; run_script tf.sh plan
check "public" test "$r1" = 0 -a "$v1" = public
check "closed" test "$RC" = 0 -a "$(tfenv TF_VAR_site_access)" = closed
end

begin "tf.sh 15. empty IAP_MEMBERS + closed/public: no refusal, iap_members exported as []"
bad_m=""
for a in closed public; do
  new_env; setenvf SITE_ACCESS "$a"; setenvf IAP_MEMBERS " , ,"; run_script tf.sh plan
  { [ "$RC" = 0 ] && [ "$(tfenv TF_VAR_iap_members)" = '[]' ] && [ "$(tfenv TF_VAR_site_access)" = "$a" ]; } || bad_m="$bad_m $a"
done
check "all accepted (bad:$bad_m)" test -z "$bad_m"
end

begin "tf.sh 16. empty IAP_MEMBERS + explicit SITE_ACCESS=iap is refused"
new_env; setenvf SITE_ACCESS iap; setenvf IAP_MEMBERS " , ,"; run_script tf.sh plan
check "non-zero" test "$RC" != 0
check "message" grep -q "IAP_MEMBERS has no members" "$ERR"
check "terraform not called" test ! -s "$T/fake/terraform.log"
end

begin "tf.sh 18. IAP_MEMBERS unset + closed/public: no refusal, iap_members []"
bad_m=""
for a in closed public; do
  new_env; setenvf SITE_ACCESS "$a"; setenvf IAP_MEMBERS; run_script tf.sh plan
  { [ "$RC" = 0 ] && [ "$(tfenv TF_VAR_iap_members)" = '[]' ] && [ "$(tfenv TF_VAR_site_access)" = "$a" ]; } || bad_m="$bad_m $a"
done
check "all accepted (bad:$bad_m)" test -z "$bad_m"
end

begin "tf.sh 19. IAP_MEMBERS unset + iap (explicit or default): refused with 'has no members'"
bad_m=""
for a in iap ""; do
  new_env; [ -n "$a" ] && setenvf SITE_ACCESS "$a"; setenvf IAP_MEMBERS; run_script tf.sh plan
  { [ "$RC" != 0 ] && grep -q "IAP_MEMBERS has no members" "$ERR" && [ ! -s "$T/fake/terraform.log" ]; } || bad_m="$bad_m [$a]"
done
check "all refused (bad:$bad_m)" test -z "$bad_m"
end

begin "tf.sh 17. non-empty members + closed still exported normally"
new_env; setenvf SITE_ACCESS closed; run_script tf.sh plan
check "members" test "$(tfenv TF_VAR_iap_members)" = '["user:a@example.com"]'
end

# ========================= bootstrap-state.sh ================================
UPD="storage buckets update gs://secretproj-9-tfstate --versioning --uniform-bucket-level-access --public-access-prevention"
no_leak() { ! grep -q "secretproj-9" "$OUT" "$ERR"; }

begin "bootstrap 1. bucket exists: no create, settings enforced, project ID not printed"
new_env; run_script bootstrap-state.sh
check "exit 0" test "$RC" = 0
check "says exists" grep -q "ok:    state bucket exists" "$OUT"
check "no create" test "$(ngrep 'buckets create' gcloud.log)" = 0
check "enforce all three settings" grep -q -- "$UPD" "$T/fake/gcloud.log"
check "final msg" grep -q "ok:    state bucket is versioned, uniform-access and not public" "$OUT"
check "APIs enabled" grep -q "services enable cloudresourcemanager.googleapis.com serviceusage.googleapis.com --project=secretproj-9" "$T/fake/gcloud.log"
check "IAP agent" grep -q "beta services identity create --service=iap.googleapis.com" "$T/fake/gcloud.log"
check "project ID absent from output" no_leak
end

begin "bootstrap 2. bucket missing: created in region with uniform access and public access prevention"
new_env; echo 1 > "$T/fake/describe_rc"; run_script bootstrap-state.sh
check "exit 0" test "$RC" = 0
check "made msg" grep -q "made:  state bucket" "$OUT"
check "create flags" grep -q "storage buckets create gs://secretproj-9-tfstate --location=europe-west1 --uniform-bucket-level-access --public-access-prevention" "$T/fake/gcloud.log"
check "exactly one create" test "$(ngrep 'buckets create' gcloud.log)" = 1
check "settings enforced after create" grep -q -- "$UPD" "$T/fake/gcloud.log"
check "project ID absent from output" no_leak
end

begin "bootstrap 3. 'already own it' (409) on create counts as success"
new_env; echo 1 > "$T/fake/describe_rc"; echo 1 > "$T/fake/create_rc"
echo "ERROR: HTTPError 409: Your previous request to create the named bucket succeeded and you already own it." > "$T/fake/create_out"
run_script bootstrap-state.sh
check "exit 0" test "$RC" = 0
check "says exists" grep -q "ok:    state bucket exists" "$OUT"
check "settings still enforced" grep -q -- "$UPD" "$T/fake/gcloud.log"
end

no_raw() { ! grep -q "RAWERR\|403 caller\|real.example" "$OUT" "$ERR"; }
begin "bootstrap 4. any other create error fails with a fixed message, no raw gcloud text, skips enforcement"
new_env; echo 1 > "$T/fake/describe_rc"; echo 1 > "$T/fake/create_rc"
echo "ERROR: 403 caller does not have storage.buckets.create RAWERR secretproj-9 caller@real.example" > "$T/fake/create_out"
run_script bootstrap-state.sh
check "non-zero" test "$RC" != 0
check "fixed message" grep -q "couldn't create the state bucket (rerun gcloud storage buckets create by hand to see why)" "$ERR"
check "raw error not shown" no_raw
check "project ID absent" no_leak
check "no update" test "$(ngrep 'buckets update' gcloud.log)" = 0
check "no success msg" bash -c "! grep -q 'versioned' '$OUT'"
end

begin "bootstrap 4b. RM/Service Usage API enable failure: fixed message, raw text hidden, stops early"
new_env; : > "$T/fake/rm_fail"; run_script bootstrap-state.sh
check "non-zero" test "$RC" != 0
check "message" grep -q "couldn't enable the Resource Manager and Service Usage APIs" "$ERR"
check "raw error not shown" no_raw
check "project ID absent" no_leak
check "stopped before bucket work" test "$(ngrep 'storage buckets' gcloud.log)" = 0
check "no ok line" bash -c "! grep -q 'APIs enabled' '$OUT'"
end

begin "bootstrap 4b2. RM/Service Usage API enable failure that writes details to stdout must not echo them"
new_env; : > "$T/fake/rm_fail"; : > "$T/fake/rm_fail_stdout"; run_script bootstrap-state.sh
check "non-zero" test "$RC" != 0
check "raw error not shown" no_raw
check "project ID absent" no_leak
end

begin "bootstrap 4c. IAP enable or service-agent failure: fixed message, raw text hidden, stops early"
bad_f=""
for f in iap_fail identity_fail; do
  new_env; : > "$T/fake/$f"; run_script bootstrap-state.sh
  { [ "$RC" != 0 ] && grep -q "couldn't enable IAP or create its service agent" "$ERR" && no_raw && no_leak \
    && [ "$(ngrep 'storage buckets' gcloud.log)" = 0 ] && ! grep -q "service agent exists" "$OUT"; } || bad_f="$bad_f $f"
done
check "both cases (bad:$bad_f)" test -z "$bad_f"
end

begin "bootstrap 5. enforcement succeeds after transient failures (2 fails, 3rd ok)"
new_env; echo 2 > "$T/fake/update_fail_n"; run_script bootstrap-state.sh
check "exit 0" test "$RC" = 0
check "3 update calls" test "$(ngrep 'buckets update' gcloud.log)" = 3
check "slept twice" test "$(wc -l < "$T/fake/sleep.log")" = 2
check "final msg" grep -q "state bucket is versioned" "$OUT"
end

begin "bootstrap 6. enforcement succeeds on the 6th (last) attempt"
new_env; echo 5 > "$T/fake/update_fail_n"; run_script bootstrap-state.sh
check "exit 0" test "$RC" = 0
check "6 update calls" test "$(ngrep 'buckets update' gcloud.log)" = 6
end

begin "bootstrap 7. enforcement fails after 6 attempts"
new_env; echo 99 > "$T/fake/update_fail_n"; run_script bootstrap-state.sh
check "non-zero" test "$RC" != 0
check "exactly 6 attempts" test "$(ngrep 'buckets update' gcloud.log)" = 6
check "message" grep -q "couldn't enforce the state bucket's settings" "$ERR"
check "no success msg" bash -c "! grep -q 'versioned' '$OUT'"
check "project ID absent from output" no_leak
end

begin "bootstrap 8. missing placeholders file: friendly message, no gcloud call"
new_env; rm "$ENVF"; run_script bootstrap-state.sh
check "non-zero" test "$RC" != 0
check "message" grep -q "placeholders.local.env not found" "$ERR"
check "gcloud not called" test ! -s "$T/fake/gcloud.log"
end

begin "bootstrap 9. missing PROJECT_ID / RUNTIME_REGION fail clearly before any gcloud call"
bad_vars=""
for v in PROJECT_ID RUNTIME_REGION; do
  new_env; setenvf "$v"; run_script bootstrap-state.sh
  { [ "$RC" != 0 ] && grep -q "$v is not set" "$ERR" && [ ! -s "$T/fake/gcloud.log" ]; } || bad_vars="$bad_vars $v"
done
check "all rejected (bad:$bad_vars)" test -z "$bad_vars"
end

begin "bootstrap 10. final describe with wrong settings exits non-zero"
bad_vars=""
for st in "False\tTrue\tenforced" "True\tFalse\tenforced" "True\tTrue\tinherited"; do
  new_env; printf "$st\n" > "$T/fake/settings_out"; run_script bootstrap-state.sh
  { [ "$RC" != 0 ] && grep -q "state bucket settings are wrong" "$ERR"; } || bad_vars="$bad_vars [$st]"
done
check "all rejected (bad:$bad_vars)" test -z "$bad_vars"
end

begin "bootstrap 10b. wrong-settings message is fixed and shows no setting values"
new_env; printf 'False\tTrue\tinherited\n' > "$T/fake/settings_out"; run_script bootstrap-state.sh
check "non-zero" test "$RC" != 0
check "message" grep -q "state bucket settings are wrong (expected versioned, uniform access, public access prevented)" "$ERR"
check "no values" bash -c "! grep -q 'False\|inherited' '$ERR' '$OUT'"
end

begin "bootstrap 10c. final settings describe fails: fixed message, non-zero, no raw text, no project ID"
new_env; : > "$T/fake/settings_fail"; run_script bootstrap-state.sh
check "non-zero" test "$RC" != 0
check "message" grep -q "couldn't read the state bucket's settings" "$ERR"
check "raw text hidden" no_raw
check "project ID absent" no_leak
check "no success msg" bash -c "! grep -q 'not public' '$OUT'"
end

begin "bootstrap 11. wrong-settings error does not leak project ID"
new_env; printf 'False\tTrue\tenforced\n' > "$T/fake/settings_out"; run_script bootstrap-state.sh
check "no leak" no_leak
end

# ============================== verify.sh ====================================
leak_domain() { grep -q "site.example.test" "$OUT" "$ERR"; }
begin "verify 1. all checks pass: exit 0, eight PASS lines, no FAIL, no real names printed"
new_env; run_script verify.sh
check "exit 0" test "$RC" = 0
check "8 PASS" test "$(grep -c '^PASS' "$OUT")" = 8
check "no FAIL" bash -c "! grep -q '^FAIL' '$OUT'"
check "job executed in region" grep -q "run jobs execute arena-round --region=europe-west1 --wait" "$T/fake/gcloud.log"
check "keys checked for all 6 SAs" test "$(ngrep 'keys list' gcloud.log)" = 6
check "custom domain curled" grep -q "https://site.example.test" "$T/fake/curl.log"
check "domain label" grep -q "^PASS  custom domain is behind IAP" "$OUT"
check "domain not printed" bash -c "! grep -q 'site.example.test' '$OUT' '$ERR'"
check "project ID not printed" no_leak
end

begin "verify 2. job execute fails -> FAIL line, exit non-zero, other checks still run"
new_env; echo 1 > "$T/fake/job_rc"; run_script verify.sh
check "non-zero" test "$RC" != 0
check "FAIL line" grep -q "^FAIL  gcloud run jobs execute arena-round" "$OUT"
check "others still run" test "$(grep -c '^PASS' "$OUT")" = 7
end

begin "verify 3. user-managed key present -> FAIL with count"
new_env; printf '%s\n' "projects/p/serviceAccounts/x/keys/k1" "projects/p/serviceAccounts/x/keys/k2" > "$T/fake/keys_out"
run_script verify.sh   # fake prints the same 2 keys for each of the 6 SAs
check "non-zero" test "$RC" != 0
check "FAIL line with count" grep -q "^FAIL  12 user-managed service-account key(s)" "$OUT"
end

begin "verify 3b. one keys list call failing -> FAIL 'couldn't list', never a false PASS"
bad_n=""
for n in 1 3 5; do
  new_env; echo "$n" > "$T/fake/keys_fail_n"   # first N calls fail
  run_script verify.sh
  { [ "$RC" != 0 ] && grep -q "^FAIL  couldn't list service-account keys" "$OUT" \
    && ! grep -q "no user-managed service-account keys" "$OUT"; } || bad_n="$bad_n $n"
done
check "all cases (bad:$bad_n)" test -z "$bad_n"
end

begin "verify 4. site returns 200 (not IAP) -> FAIL"
new_env; echo 200 > "$T/fake/curl_code_site"; : > "$T/fake/curl_loc_site"; run_script verify.sh
check "non-zero" test "$RC" != 0
check "FAIL line" grep -q "^FAIL  league-site run.app URL: expected an IAP sign-in redirect, got HTTP 200" "$OUT"
end

begin "verify 4b. site redirects somewhere other than Google sign-in -> FAIL"
new_env; echo "https://evil.example/login" > "$T/fake/curl_loc_site"; run_script verify.sh
check "non-zero" test "$RC" != 0
check "FAIL line" grep -q "^FAIL  league-site run.app URL: expected" "$OUT"
end

begin "verify 4c. site URL describe fails or is empty -> FAIL 'couldn't read league-site's URL'"
new_env; echo 1 > "$T/fake/site_rc"; run_script verify.sh
r1=$RC; f1=$(grep -c "^FAIL  couldn't read league-site's URL" "$OUT")
new_env; : > "$T/fake/site_url"; run_script verify.sh
check "failing describe" test "$r1" != 0 -a "$f1" = 1
check "empty url non-zero" test "$RC" != 0
check "empty url FAIL line" grep -q "^FAIL  couldn't read league-site's URL" "$OUT"
check "curl not called for run.app url" bash -c "! grep -q 'run.app' '$T/fake/curl.log'"
end

begin "verify 5. custom domain returns 000 -> FAIL, domain name not printed"
new_env; echo 000 > "$T/fake/curl_code_dom"; : > "$T/fake/curl_loc_dom"; run_script verify.sh
check "non-zero" test "$RC" != 0
check "FAIL line" grep -q "^FAIL  custom domain: expected an IAP sign-in redirect, got HTTP 000" "$OUT"
check "site check still passes" grep -q "^PASS  league-site run.app URL is behind IAP" "$OUT"
check "domain not printed" bash -c "! grep -q 'site.example.test' '$OUT' '$ERR'"
end

begin "verify 6. scheduler ENABLED -> FAIL showing state"
new_env; echo ENABLED > "$T/fake/sched_state"; run_script verify.sh
check "non-zero" test "$RC" != 0
check "FAIL line" grep -q "^FAIL  arena-daily is ENABLED" "$OUT"
end

begin "verify 7. no wif_provider output -> FAIL"
new_env; : > "$T/fake/tf_wif"; run_script verify.sh
check "non-zero" test "$RC" != 0
check "FAIL line" grep -q "^FAIL  WIF provider missing from Terraform state" "$OUT"
check "asked terraform for wif_provider" grep -q "output -raw wif_provider" "$T/fake/terraform.log"
end

begin "verify 7b. diagnostic / malformed wif_provider strings FAIL"
bad_w=""
for w in "No outputs found" "projects/abc/locations/global/workloadIdentityPools/github/providers/github" \
         "projects/123/locations/global/workloadIdentityPools/gh/providers/github" \
         "projects/123/locations/global/workloadIdentityPools/github/providers/github/extra"; do
  new_env; echo "$w" > "$T/fake/tf_wif"; run_script verify.sh
  { [ "$RC" != 0 ] && grep -q "^FAIL  WIF provider missing" "$OUT"; } || bad_w="$bad_w [$w]"
done
check "all rejected (bad:$bad_w)" test -z "$bad_w"
end

begin "verify 8. each failure is isolated: only the one matching FAIL line appears"
new_env; echo ENABLED > "$T/fake/sched_state"; run_script verify.sh
check "exactly 1 FAIL" test "$(grep -c '^FAIL' "$OUT")" = 1
check "7 PASS" test "$(grep -c '^PASS' "$OUT")" = 7
end

begin "verify 9. multiple failures are all reported (no early exit)"
new_env; echo 1 > "$T/fake/job_rc"; echo ENABLED > "$T/fake/sched_state"; : > "$T/fake/tf_wif"; run_script verify.sh
check "non-zero" test "$RC" != 0
check "3 FAIL" test "$(grep -c '^FAIL' "$OUT")" = 3
end

begin "verify 10. --skip-job prints SKIP and never runs the job"
new_env; run_script verify.sh --skip-job
check "exit 0" test "$RC" = 0
check "SKIP line" grep -q "^SKIP  arena-round job run" "$OUT"
check "no job execute call" test "$(ngrep 'run jobs execute' gcloud.log)" = 0
check "7 PASS" test "$(grep -c '^PASS' "$OUT")" = 7
end

begin "verify 10b. --skip-job is not masked by a failing job"
new_env; echo 1 > "$T/fake/job_rc"; run_script verify.sh --skip-job
check "exit 0" test "$RC" = 0
end

begin "verify 11. unknown option exits 2 without calling anything"
new_env; run_script verify.sh --bogus
check "exit 2" test "$RC" = 2
check "message" grep -q "unknown option: --bogus" "$ERR"
check "gcloud not called" test ! -s "$T/fake/gcloud.log"
end

begin "verify 12. missing env file: friendly message, exit 1, no calls"
new_env; rm "$ENVF"; run_script verify.sh
check "exit 1" test "$RC" = 1
check "message" grep -q "placeholders.local.env not found" "$ERR"
check "gcloud not called" test ! -s "$T/fake/gcloud.log"
end

begin "verify 13. missing PROJECT_ID / RUNTIME_REGION / SITE_DOMAIN fail before any call"
bad_vars=""
for v in PROJECT_ID RUNTIME_REGION SITE_DOMAIN; do
  new_env; setenvf "$v"; run_script verify.sh
  { [ "$RC" != 0 ] && grep -q "$v" "$ERR" && [ ! -s "$T/fake/gcloud.log" ]; } || bad_vars="$bad_vars $v"
done
check "all rejected (bad:$bad_vars)" test -z "$bad_vars"
end

begin "verify 14. empty budgets list -> FAIL 'monthly budget missing'"
new_env; : > "$T/fake/budget_out"; run_script verify.sh
check "non-zero" test "$RC" != 0
check "FAIL line" grep -q "^FAIL  monthly budget missing" "$OUT"
check "budget filtered by project name" grep -q 'billing budgets list --billing-account=AAA-BBB --filter=displayName="secretproj-9 monthly"' "$T/fake/gcloud.log"
end

begin "verify 14b. budget present -> PASS"
new_env; run_script verify.sh
check "PASS line" grep -q "^PASS  monthly budget exists" "$OUT"
end

begin "verify 15. terraform plan exit codes: 0 PASS, 2 FAIL changes, other FAIL plan failed"
new_env; run_script verify.sh
check "0: PASS" grep -q "^PASS  terraform plan shows no changes" "$OUT"
check "plan called with flags" grep -q "plan -input=false -lock=false -detailed-exitcode" "$T/fake/terraform.log"
new_env; echo 2 > "$T/fake/plan_rc"; run_script verify.sh
check "2: non-zero" test "$RC" != 0
check "2: FAIL changes" grep -q "^FAIL  terraform plan shows changes" "$OUT"
new_env; echo 1 > "$T/fake/plan_rc"; run_script verify.sh
check "1: non-zero" test "$RC" != 0
check "1: FAIL failed" grep -q "^FAIL  terraform plan failed" "$OUT"
new_env; echo 7 > "$T/fake/plan_rc"; run_script verify.sh
check "7: FAIL failed" grep -q "^FAIL  terraform plan failed" "$OUT"
end

begin "verify 16. SITE_ACCESS=public: both site checks expect HTTP 200 and PASS"
new_env; setenvf SITE_ACCESS public; echo 200 > "$T/fake/curl_code_site"; echo 200 > "$T/fake/curl_code_dom"
: > "$T/fake/curl_loc_site"; : > "$T/fake/curl_loc_dom"; run_script verify.sh
check "exit 0" test "$RC" = 0
check "run.app public" grep -q "^PASS  league-site run.app URL is public (HTTP 200)" "$OUT"
check "domain public" grep -q "^PASS  custom domain is public (HTTP 200)" "$OUT"
check "8 PASS" test "$(grep -c '^PASS' "$OUT")" = 8
check "domain not printed" bash -c "! grep -q 'site.example.test' '$OUT' '$ERR'"
end

begin "verify 17. SITE_ACCESS=public: IAP redirect (302 to Google) now FAILs both checks"
new_env; setenvf SITE_ACCESS public; run_script verify.sh   # default fakes: 302 to accounts.google.com
check "non-zero" test "$RC" != 0
check "run.app FAIL" grep -q "^FAIL  league-site run.app URL: expected HTTP 200, got 302" "$OUT"
check "domain FAIL" grep -q "^FAIL  custom domain: expected HTTP 200, got 302" "$OUT"
check "domain not printed" bash -c "! grep -q 'site.example.test' '$OUT' '$ERR'"
end

begin "verify 18. SITE_ACCESS=public: custom domain 000 FAILs"
new_env; setenvf SITE_ACCESS public; echo 200 > "$T/fake/curl_code_site"; echo 000 > "$T/fake/curl_code_dom"; run_script verify.sh
check "non-zero" test "$RC" != 0
check "FAIL line" grep -q "^FAIL  custom domain: expected HTTP 200, got 000" "$OUT"
check "run.app PASS" grep -q "^PASS  league-site run.app URL is public" "$OUT"
end

begin "verify 19. SITE_ACCESS=iap/unset: IAP redirect expected; a 200 FAILs"
bad_m=""
for a in iap ""; do
  new_env; [ -n "$a" ] && setenvf SITE_ACCESS "$a"
  run_script verify.sh
  { [ "$RC" = 0 ] && grep -q "^PASS  custom domain is behind IAP" "$OUT"; } || bad_m="$bad_m [$a:redirect]"
  new_env; [ -n "$a" ] && setenvf SITE_ACCESS "$a"
  echo 200 > "$T/fake/curl_code_site"; echo 200 > "$T/fake/curl_code_dom"; : > "$T/fake/curl_loc_site"; : > "$T/fake/curl_loc_dom"
  run_script verify.sh
  { [ "$RC" != 0 ] && grep -q "^FAIL  custom domain: expected an IAP sign-in redirect, got HTTP 200" "$OUT" \
    && ! grep -q 'site.example.test' "$OUT" "$ERR"; } || bad_m="$bad_m [$a:200]"
done
check "all modes (bad:$bad_m)" test -z "$bad_m"
end

# closed_run <ingress> <code>: SITE_ACCESS=closed with both URLs returning <code>.
closed_run() {
  new_env; setenvf SITE_ACCESS closed; printf '%s' "$1" > "$T/fake/ingress"
  echo "$2" > "$T/fake/curl_code_site"; echo "$2" > "$T/fake/curl_code_dom"
  : > "$T/fake/curl_loc_site"; : > "$T/fake/curl_loc_dom"; run_script verify.sh
}
begin "verify 20. closed + internal ingress + 403/404: PASS with 'is closed (internal-only ingress, HTTP n)'"
bad_c=""
for c in 404 403; do
  closed_run internal $c
  { [ "$RC" = 0 ] && grep -q "^PASS  league-site run.app URL is closed (internal-only ingress, HTTP $c)" "$OUT" \
    && grep -q "^PASS  custom domain is closed (internal-only ingress, HTTP $c)" "$OUT" \
    && ! grep -q 'site.example.test' "$OUT" "$ERR"; } || bad_c="$bad_c $c"
done
check "all codes (bad:$bad_c)" test -z "$bad_c"
end

begin "verify 21. closed + internal ingress + 000/500/200/302: FAIL with 'expected Cloud Run's ingress denial'"
bad_c=""
for c in 000 500 200 302; do
  closed_run internal $c
  { [ "$RC" != 0 ] && grep -q "^FAIL  league-site run.app URL: expected Cloud Run's ingress denial (403 or 404), got HTTP $c" "$OUT" \
    && grep -q "^FAIL  custom domain: expected Cloud Run's ingress denial (403 or 404), got HTTP $c" "$OUT" \
    && ! grep -q 'site.example.test' "$OUT" "$ERR"; } || bad_c="$bad_c $c"
done
check "all codes (bad:$bad_c)" test -z "$bad_c"
end

begin "verify 22. closed + ingress 'all' + 404: FAIL with the ingress message, even though the code looks right"
closed_run all 404
check "non-zero" test "$RC" != 0
check "run.app FAIL" grep -q "^FAIL  league-site run.app URL: SITE_ACCESS=closed but the live ingress is all, not internal" "$OUT"
check "domain FAIL" grep -q "^FAIL  custom domain: SITE_ACCESS=closed but the live ingress is all, not internal" "$OUT"
check "no closed PASS" bash -c "! grep -q 'is closed' '$OUT'"
check "domain not printed" bash -c "! grep -q 'site.example.test' '$OUT' '$ERR'"
end

begin "verify 23. closed + empty ingress: FAIL 'unknown'"
closed_run "" 404
check "non-zero" test "$RC" != 0
check "run.app FAIL" grep -q "^FAIL  league-site run.app URL: SITE_ACCESS=closed but the live ingress is unknown, not internal" "$OUT"
check "domain FAIL" grep -q "^FAIL  custom domain: SITE_ACCESS=closed but the live ingress is unknown, not internal" "$OUT"
end

begin "verify 24. ingress is read only in closed mode, with the annotation format string"
closed_run internal 404
check "format used in closed mode" grep -q "run services describe league-site --region=europe-west1 --format=value(metadata.annotations.\"run.googleapis.com/ingress\")" "$T/fake/gcloud.log"
new_env; run_script verify.sh
check "not read in iap mode" test "$(ngrep 'run.googleapis.com/ingress' gcloud.log)" = 0
end

echo
echo "passed=$PASS failed=$FAIL xfailed=$XFAIL"
[ "$FAIL" = 0 ]
