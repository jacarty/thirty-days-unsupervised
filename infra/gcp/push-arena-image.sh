#!/usr/bin/env bash
# Step 4 image path (setup §4.7, ADR 0001 D11): build the arena image locally, smoke-test it with
# fake players, push it to Artifact Registry with your own credentials, and point arena-round at
# it. Step 5's deploy.yml replaces this script. Terraform ignores the job's container, so this
# doesn't drift the stack.
#
#   infra/gcp/push-arena-image.sh --dry-run   print the steps (labels only); run nothing
#   infra/gcp/push-arena-image.sh             build, smoke-test, push, update the job
#
# Output prints labels, never the real project, so it can be pasted into a PR or LOG.md.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../.." && pwd)"
DRY=0
for a in "$@"; do
  case "$a" in --dry-run) DRY=1 ;; *) echo "unknown option: $a" >&2; exit 2 ;; esac
done
if [ ! -f "$root/placeholders.local.env" ]; then
  echo "placeholders.local.env not found in the repo root; see the setup guide's placeholder note" >&2
  exit 1
fi
set -a; source "$root/placeholders.local.env"; set +a
: "${PROJECT_ID:?}" "${RUNTIME_REGION:?}"

if [ "$DRY" = 1 ]; then
  cat <<STEPS
1. docker build --platform linux/amd64 -t <region>-docker.pkg.dev/<project>/tdu/arena:<commit> .
2. docker run --rm <image> round --fake --store memory        (smoke test; no model calls)
3. gcloud auth configure-docker <region>-docker.pkg.dev
4. docker push <image>
5. gcloud run jobs update arena-round --image <image> --region <region> \\
     --set-env-vars ARENA_PROJECT=<project>,ARENA_PROJECT_NUMBER=<number>
STEPS
  exit 0
fi

if [ -n "$(git -C "$root" status --porcelain)" ]; then
  echo "refusing to build: the working tree has uncommitted changes (the image is tagged by commit)" >&2
  exit 1
fi
sha="$(git -C "$root" rev-parse --short=12 HEAD)"
registry="${RUNTIME_REGION}-docker.pkg.dev"
image="$registry/$PROJECT_ID/tdu/arena:$sha"
G=(gcloud --project="$PROJECT_ID" --quiet)

echo "1/5 build arena:$sha"
docker build --platform linux/amd64 -t "$image" "$root"
echo "2/5 smoke test (fake players, memory store)"
docker run --rm "$image" round --fake --store memory
echo "3/5 docker credentials for the registry"
"${G[@]}" auth configure-docker "$registry" >/dev/null 2>&1
echo "4/5 push arena:$sha"
docker push "$image" >/dev/null
number="$("${G[@]}" projects describe "$PROJECT_ID" --format='value(projectNumber)')"
echo "5/5 point arena-round at arena:$sha"
"${G[@]}" run jobs update arena-round --image "$image" --region "$RUNTIME_REGION" \
  --set-env-vars "ARENA_PROJECT=$PROJECT_ID,ARENA_PROJECT_NUMBER=$number" >/dev/null 2>&1
echo "done: arena-round now runs arena:$sha"
