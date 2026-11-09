#!/usr/bin/env bash
# Step 4 image path (setup §4.7, ADR 0001 D11): build the arena image from the committed tree,
# smoke-test it with fake players, push it to Artifact Registry with your own credentials, and
# point arena-round at it. Step 5's deploy.yml replaces this script. Terraform ignores the job's
# container, so this doesn't drift the stack.
#
#   infra/gcp/push-arena-image.sh --dry-run   print the steps (labels only); run nothing
#   infra/gcp/push-arena-image.sh             build, smoke-test, push, update the job
#
# - The build context is `git archive HEAD`, so only committed files reach the image (never a
#   gitignored file under arena/), and the tag names exactly what was built.
# - `gcloud auth configure-docker` adds a credential helper for the registry to
#   ~/.docker/config.json (a merge; nothing else there changes).
# - Output prints labels, never the real project or its number, so it can be pasted into a PR or
#   LOG.md. A failing step prints its error with both scrubbed.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../.." && pwd)"
DRY=0
for a in "$@"; do
  case "$a" in --dry-run) DRY=1 ;; *) echo "unknown option: $a" >&2; exit 2 ;; esac
done

if [ "$DRY" = 1 ]; then
  cat <<'STEPS'
0. gcloud projects describe <project>                          (fails early if your login has expired)
1. git archive HEAD | docker build --platform linux/amd64 -t arena:<commit> -
2. docker run --rm arena:<commit> round --fake --store memory  (smoke test; no model calls)
3. gcloud auth configure-docker <region>-docker.pkg.dev        (adds a credential helper to ~/.docker/config.json)
4. docker tag arena:<commit> <region>-docker.pkg.dev/<project>/tdu/arena:<commit>; docker push <image>
5. gcloud run jobs update arena-round --image <image> --region <region> \
     --update-env-vars ARENA_PROJECT=<project>,ARENA_PROJECT_NUMBER=<number>
STEPS
  exit 0
fi

if [ ! -f "$root/placeholders.local.env" ]; then
  echo "placeholders.local.env not found in the repo root; see the setup guide's placeholder note" >&2
  exit 1
fi
# env_value KEY: the value from placeholders.local.env, without surrounding quotes or an inline
# comment (the file is shell syntax, but sourcing it would export every value to child tools).
env_value() {
  sed -n "s/^$1=//p" "$root/placeholders.local.env" | tail -1 \
    | sed -e 's/[[:space:]]#.*$//' -e 's/[[:space:]]*$//' -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'$/\1/"
}
PROJECT_ID="$(env_value PROJECT_ID)"
RUNTIME_REGION="$(env_value RUNTIME_REGION)"
: "${PROJECT_ID:?PROJECT_ID missing from placeholders.local.env}" "${RUNTIME_REGION:?RUNTIME_REGION missing}"
NUMBER=""
G=(gcloud --project="$PROJECT_ID" --quiet)
log="$(mktemp)"; trap 'rm -f "$log"' EXIT

# Project numbers are 10-13 digits; mask any such run, since the number may not be known yet.
scrub() { sed -e "s#${PROJECT_ID}#<project>#g" -e 's/[0-9]\{10,13\}/<number>/g'; }
# step <label> <command...>: run quietly; on failure, show the output scrubbed and stop.
step() {
  local label="$1"; shift
  echo "$label"
  if ! "$@" >"$log" 2>&1; then
    echo "  failed: $label" >&2
    scrub <"$log" | tail -20 >&2
    exit 1
  fi
}

if [ -n "$(git -C "$root" status --porcelain)" ]; then
  echo "refusing to build: the working tree has uncommitted changes (the image is tagged by commit)" >&2
  exit 1
fi
sha="$(git -C "$root" rev-parse --short=12 HEAD)"
registry="${RUNTIME_REGION}-docker.pkg.dev"
local_tag="arena:$sha"
image="$registry/$PROJECT_ID/tdu/arena:$sha"

step "0/5 check gcloud access to the project" "${G[@]}" projects describe "$PROJECT_ID" --format='value(projectNumber)'
NUMBER="$(tail -1 "$log")"
echo "1/5 build $local_tag from HEAD"
git -C "$root" archive --format=tar HEAD \
  | docker build --platform linux/amd64 -t "$local_tag" - 2>&1 | scrub | tail -3
echo "2/5 smoke test (fake players, memory store)"
docker run --rm "$local_tag" round --fake --store memory 2>&1 | scrub | tail -1
step "3/5 docker credentials for the registry" "${G[@]}" auth configure-docker "$registry"
step "4/5 push $local_tag" bash -c 'docker tag "$1" "$2" && docker push "$2"' _ "$local_tag" "$image"
step "5/5 point arena-round at $local_tag" "${G[@]}" run jobs update arena-round --image "$image" \
  --region "$RUNTIME_REGION" --update-env-vars "ARENA_PROJECT=$PROJECT_ID,ARENA_PROJECT_NUMBER=$NUMBER"
echo "done: arena-round now runs $local_tag"
