#!/usr/bin/env bash
# The image smoke test (setup §5.3, §6.1): the built images run a full round with fake players
# and an in-memory store (no model calls, no GCP), and the site serves its routes.
#
#   .github/scripts/smoke.sh ARENA_IMAGE SITE_IMAGE
#
# ci.yml runs it on every PR, before merge, and deploy.yml runs it again before pushing, so a
# change that breaks it fails `ci` instead of the deploy (ADR 0004 D19). It looks for the
# round's own summary line, not the last line of output: steps after the round (judging, from
# backlog item 4) print their own lines after it.
set -euo pipefail

arena="${1:?usage: smoke.sh ARENA_IMAGE SITE_IMAGE}"
site="${2:?usage: smoke.sh ARENA_IMAGE SITE_IMAGE}"

# --network none: the fake round and the site test must need no network, so no GCP either.
out="$(docker run --rm --network none "$arena" round --fake --store memory)" || {
  rc=$?
  printf '%s\n' "$out"
  echo "FAIL  fake round: the arena exited $rc" >&2
  exit 1
}
printf '%s\n' "$out"
grep -q '^round status=complete played=36 ' <<<"$out" || { echo "FAIL  fake round" >&2; exit 1; }
echo "PASS  fake round in the image"

# The site's routes in the built image, against an in-memory store.
docker run --rm --network none --entrypoint python "$site" -c '
import gunicorn  # noqa: F401
from league_site import create_app
from league_site.store import FirestoreSiteStore, MemorySiteStore  # noqa: F401
c = create_app(MemorySiteStore()).test_client()
codes = {p: c.get(p).status_code for p in ("/", "/health", "/round/2026-01-01")}
assert codes == {"/": 200, "/health": 200, "/round/2026-01-01": 404}, codes
assert c.post("/").status_code == 405
print("PASS  site routes in the image")'
