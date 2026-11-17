#!/usr/bin/env bash
# Check step 3's Done-when (setup §3). Exits non-zero if any check fails. It prints labels,
# not real names, so its output can be pasted into a PR or LOG.md.
#
#   infra/gcp/verify.sh              all checks, including one run of arena-round
#   infra/gcp/verify.sh --skip-job   skip the job run. After step 4 the job is the real arena,
#                                    so a run spends model budget and writes a round.
set -uo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../.." && pwd)"
if [ ! -f "$root/placeholders.local.env" ]; then
  echo "placeholders.local.env not found in the repo root; see the setup guide's placeholder note" >&2
  exit 1
fi
set -a; source "$root/placeholders.local.env"; set +a
: "${PROJECT_ID:?}" "${RUNTIME_REGION:?}" "${SITE_DOMAIN:?}"
SKIP_JOB=0
for a in "$@"; do
  case "$a" in --skip-job) SKIP_JOB=1 ;; *) echo "unknown option: $a" >&2; exit 2 ;; esac
done
G=(gcloud --project="$PROJECT_ID" --billing-project="$PROJECT_ID" --quiet)
R="$RUNTIME_REGION"; FAIL=0
pass() { echo "PASS  $1"; }
fail() { echo "FAIL  $1"; FAIL=1; }

# behind_iap <label> <url>: anonymous requests must be redirected to Google sign-in.
behind_iap() {
  local code loc
  code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 20 "$2")"
  loc="$(curl -s -o /dev/null -w '%{redirect_url}' --max-time 20 "$2")"
  if [ "$code" = 302 ] && [[ "$loc" == https://accounts.google.com/* ]]; then
    pass "$1 is behind IAP (anonymous requests go to Google sign-in)"
  else fail "$1: expected an IAP sign-in redirect, got HTTP ${code:-none}"; fi
}

if [ "$SKIP_JOB" = 1 ]; then
  echo "SKIP  arena-round job run (--skip-job)"
elif out="$("${G[@]}" run jobs execute arena-round --region="$R" --wait 2>&1)"; then
  pass "gcloud run jobs execute arena-round succeeds"
else
  fail "gcloud run jobs execute arena-round"
  echo "  details: gcloud run jobs executions list --job=arena-round (not printed here, as it holds real names)" >&2
fi

keys=0; key_error=0
for name in arena-runner site-runtime scheduler-invoker gh-deployer gh-telemetry telemetry-trigger; do
  if listing="$("${G[@]}" iam service-accounts keys list --managed-by=user \
      --iam-account="$name@$PROJECT_ID.iam.gserviceaccount.com" --format='value(name)' 2>&1)"; then
    keys=$((keys + $(printf '%s' "$listing" | grep -c .)))
  else
    key_error=1; echo "  couldn't list keys for $name" >&2
  fi
done
if [ "$key_error" = 1 ]; then fail "couldn't list service-account keys"
elif [ "$keys" = 0 ]; then pass "no user-managed service-account keys"
else fail "$keys user-managed service-account key(s)"; fi

# is_public <label> <url>: anonymous requests must get the site (after go-public).
is_public() {
  local code
  code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 20 "$2")"
  [ "$code" = 200 ] && pass "$1 is public (HTTP 200)" || fail "$1: expected HTTP 200, got ${code:-none}"
}
# is_closed <label> <url>: kill switch. The live ingress must be internal-only, and an anonymous
# request must get Cloud Run's denial (403 or 404). A timeout or other error proves nothing.
is_closed() {
  local code
  code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 20 "$2")"
  if [ "$ingress" != internal ]; then
    fail "$1: SITE_ACCESS=closed but the live ingress is ${ingress:-unknown}, not internal"
  elif [ "$code" = 403 ] || [ "$code" = 404 ]; then
    pass "$1 is closed (internal-only ingress, HTTP $code)"
  else
    fail "$1: expected Cloud Run's ingress denial (403 or 404), got HTTP ${code:-none}"
  fi
}
case "${SITE_ACCESS:-iap}" in
  public) site_check=is_public ;;
  closed)
    site_check=is_closed
    ingress="$("${G[@]}" run services describe league-site --region="$R" \
      --format='value(metadata.annotations."run.googleapis.com/ingress")' 2>/dev/null)" ;;
  *) site_check=behind_iap ;;
esac
if url="$("${G[@]}" run services describe league-site --region="$R" --format='value(status.url)' 2>/dev/null)" \
    && [ -n "$url" ]; then
  "$site_check" "league-site run.app URL" "$url"
else fail "couldn't read league-site's URL"; fi
"$site_check" "custom domain" "https://$SITE_DOMAIN"

state="$("${G[@]}" scheduler jobs describe arena-daily --location="$R" --format='value(state)' 2>/dev/null)"
[ "$state" = PAUSED ] && pass "arena-daily is paused until go-live" || fail "arena-daily is ${state:-missing}"

BA="$("${G[@]}" billing projects describe "$PROJECT_ID" --format='value(billingAccountName)' 2>/dev/null)"
budget="$("${G[@]}" billing budgets list --billing-account="${BA#billingAccounts/}" \
  --filter="displayName=\"$PROJECT_ID monthly\"" --format='value(name)' 2>/dev/null)"
[ -n "$budget" ] && pass "monthly budget exists" || fail "monthly budget missing"

if provider="$("$here/tf.sh" output -raw wif_provider 2>/dev/null)" \
    && [[ "$provider" =~ ^projects/[0-9]+/locations/global/workloadIdentityPools/github/providers/github$ ]]; then
  pass "Terraform state holds the WIF provider"
else fail "WIF provider missing from Terraform state"; fi

"$here/tf.sh" plan -input=false -lock=false -detailed-exitcode > /dev/null 2>&1
case $? in
  0) pass "terraform plan shows no changes" ;;
  2) fail "terraform plan shows changes (drift, or unapplied code)" ;;
  *) fail "terraform plan failed" ;;
esac

exit $FAIL
