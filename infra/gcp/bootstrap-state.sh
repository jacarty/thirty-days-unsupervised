#!/usr/bin/env bash
# One-off bootstrap before `tf.sh init` (setup §3). Three things Terraform can't do for itself:
# - enable the APIs it needs just to read the project (Resource Manager, Service Usage);
# - create IAP's service agent (the stable Google provider can't create service agents);
# - create the bucket that holds its own state: versioned, private, with uniform access.
# Safe to rerun. It prints labels, not real names, so its output can be shared.
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
if [ ! -f "$root/placeholders.local.env" ]; then
  echo "placeholders.local.env not found in the repo root; see the setup guide's placeholder note" >&2
  exit 1
fi
set -a; source "$root/placeholders.local.env"; set +a
: "${PROJECT_ID:?PROJECT_ID is not set}" "${RUNTIME_REGION:?RUNTIME_REGION is not set}"
bucket="gs://${PROJECT_ID}-tfstate"
G=(gcloud --project="$PROJECT_ID" --billing-project="$PROJECT_ID" --quiet)

# No --billing-project here: the league project can't bill an API that's still off, so quota
# goes to the gcloud default project.
gcloud services enable cloudresourcemanager.googleapis.com serviceusage.googleapis.com \
  --project="$PROJECT_ID" --quiet > /dev/null 2>&1 \
  || { echo "couldn't enable the Resource Manager and Service Usage APIs" >&2; exit 1; }
echo "ok:    Resource Manager and Service Usage APIs enabled"

"${G[@]}" services enable iap.googleapis.com > /dev/null 2>&1 \
  && "${G[@]}" beta services identity create --service=iap.googleapis.com > /dev/null 2>&1 \
  || { echo "couldn't enable IAP or create its service agent" >&2; exit 1; }
echo "ok:    IAP service agent exists"

if "${G[@]}" storage buckets describe "$bucket" > /dev/null 2>&1; then
  echo "ok:    state bucket exists"
else
  # A just-created bucket can take a moment to show up, so "you already own it" counts as done.
  if out="$("${G[@]}" storage buckets create "$bucket" --location="$RUNTIME_REGION" \
      --uniform-bucket-level-access --public-access-prevention 2>&1)"; then
    echo "made:  state bucket"
  elif grep -q "already own it" <<<"$out"; then
    echo "ok:    state bucket exists"
  else
    echo "couldn't create the state bucket (rerun gcloud storage buckets create by hand to see why)" >&2
    exit 1
  fi
fi

# Enforce the settings on every run, so an existing bucket can't stay public or unversioned.
# Retry briefly, because a just-created bucket can 404 for a short while.
for i in 1 2 3 4 5 6; do
  "${G[@]}" storage buckets update "$bucket" --versioning \
    --uniform-bucket-level-access --public-access-prevention > /dev/null 2>&1 && break
  [ "$i" = 6 ] && { echo "couldn't enforce the state bucket's settings" >&2; exit 1; }
  sleep 5
done
settings="$("${G[@]}" storage buckets describe "$bucket" \
  --format='value(versioning_enabled,uniform_bucket_level_access,public_access_prevention)' 2>/dev/null)" \
  || { echo "couldn't read the state bucket's settings" >&2; exit 1; }
if [ "$settings" = "$(printf 'True\tTrue\tenforced')" ]; then
  echo "ok:    state bucket is versioned, uniform-access and not public"
else
  echo "state bucket settings are wrong (expected versioned, uniform access, public access prevented)" >&2; exit 1
fi
