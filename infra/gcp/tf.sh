#!/usr/bin/env bash
# Run Terraform for the step 3 stack with values from placeholders.local.env, so no real
# value is ever written into a .tf or tfvars file.
#   infra/gcp/tf.sh init       first time (or after a backend change)
#   infra/gcp/tf.sh plan
#   infra/gcp/tf.sh apply
#   infra/gcp/tf.sh destroy    day 30 (keeps the state bucket and the APIs)
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../.." && pwd)"
if [ ! -f "$root/placeholders.local.env" ]; then
  echo "placeholders.local.env not found in the repo root; see the setup guide's placeholder note" >&2
  exit 1
fi
set -a; source "$root/placeholders.local.env"; set +a
: "${PROJECT_ID:?}" "${RUNTIME_REGION:?}" "${GITHUB_REPO:?}" "${REPO_ID:?}" "${SITE_DOMAIN:?}" "${DNS_PROJECT_ID:?}" "${DNS_ZONE:?}"

export TF_VAR_project_id="$PROJECT_ID"
export TF_VAR_region="$RUNTIME_REGION"
export TF_VAR_github_repo="$GITHUB_REPO"
export TF_VAR_repo_id="$REPO_ID"
export TF_VAR_site_domain="$SITE_DOMAIN"
export TF_VAR_dns_project_id="$DNS_PROJECT_ID"
export TF_VAR_dns_zone="$DNS_ZONE"
iap_members="$(python3 -c 'import json,sys; print(json.dumps([m.strip() for m in sys.argv[1].split(",") if m.strip()]))' "${IAP_MEMBERS:-}")"
site_access="${SITE_ACCESS:-iap}"
if [ "$site_access" = iap ] && [ "$iap_members" = "[]" ]; then
  echo "IAP_MEMBERS has no members; nobody could open the site (use SITE_ACCESS=closed for that)" >&2; exit 1
fi
export TF_VAR_site_access="$site_access"
export TF_VAR_iap_members="$iap_members"
# Go-live flips this to false (setup §9.2). Default: paused.
export TF_VAR_scheduler_paused="${SCHEDULER_PAUSED:-true}"

cmd="${1:-plan}"; shift || true
if [ "$cmd" = init ]; then
  exec terraform -chdir="$here" init -input=false -backend-config="bucket=${PROJECT_ID}-tfstate" "$@"
fi
exec terraform -chdir="$here" "$cmd" "$@"
