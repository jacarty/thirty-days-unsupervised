#!/usr/bin/env bash
# Tests for infra/gcp/push-arena-image.sh (setup §4.7, ADR 0001 D11).
# Run: bash tests/infra/test_push_arena_image.sh
# Isolation: a throwaway git repo under mktemp -d, a test placeholders.local.env, HOME and git
# config pointed at the temp dir, and fake docker / gcloud first on PATH. The fakes log their
# args and print what the real tools print that matters here (BuildKit names the image tag;
# gcloud errors name the project), so the "labels only" promise is actually tested.
set -u
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PASS=0; FAIL=0; TMPDIRS=()
trap 'for d in "${TMPDIRS[@]:-}"; do [ -n "$d" ] && rm -rf "$d"; done' EXIT
CUR=""; BAD=0
begin() { CUR="$1"; BAD=0; }
check() { local d="$1"; shift; if ! "$@" >/dev/null 2>&1; then BAD=1; echo "      assertion failed: $d"; fi; }
end() { if [ "$BAD" = 0 ]; then PASS=$((PASS+1)); echo "PASS  $CUR"; else FAIL=$((FAIL+1)); echo "FAIL  $CUR"; fi; }

PROJ=secretproj-9; NUM=123456789012
new_env() {
  T="$(mktemp -d)"; TMPDIRS+=("$T")
  R="$T/repo"; mkdir -p "$R/infra/gcp" "$R/arena" "$T/bin" "$T/home"
  cp "$REPO_ROOT/infra/gcp/push-arena-image.sh" "$R/infra/gcp/"
  # Same shape as the real file: comments, an inline comment, a quoted value.
  printf '%s\n' "# GCP" "PROJECT_ID=\"$PROJ\"" \
    "RUNTIME_REGION=europe-west1        # Cloud Run, Scheduler, Firestore" > "$R/placeholders.local.env"
  printf '%s\n' placeholders.local.env '*.local.env' > "$R/.gitignore"
  echo 'print("arena")' > "$R/arena/__init__.py"
  : > "$T/docker.log"; : > "$T/gcloud.log"; echo 0 > "$T/smoke_rc"; : > "$T/gcloud_fail"
  export HOME="$T/home" GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null
  git -C "$R" init -q && git -C "$R" add -A \
    && git -C "$R" -c user.email=t@t -c user.name=t commit -qm init
  # A gitignored file under arena/ must never reach the build context.
  echo "TOKEN=leak" > "$R/arena/scratch.local.env"
  cat > "$T/bin/docker" <<FAKE
#!/usr/bin/env bash
echo "\$*" >> "$T/docker.log"
case "\$1" in
  build)
    [ "\${@: -1}" = - ] && tar -t > "$T/context.txt"
    tag=""; while [ \$# -gt 0 ]; do [ "\$1" = -t ] && tag="\$2"; shift; done
    echo "#9 naming to docker.io/library/\$tag done" ;;
  run) echo "round status=complete played=12"; exit "\$(cat "$T/smoke_rc")" ;;
  push) echo "The push refers to repository [\$2]" ;;
esac
exit 0
FAKE
  cat > "$T/bin/gcloud" <<FAKE
#!/usr/bin/env bash
echo "\$*" >> "$T/gcloud.log"
pat="\$(cat "$T/gcloud_fail")"
if [ -n "\$pat" ] && [[ "\$*" == *"\$pat"* ]]; then
  echo "ERROR: (gcloud) PERMISSION_DENIED on projects/$PROJ (number $NUM)" >&2; exit 1
fi
case "\$*" in *"projects describe"*) echo $NUM ;; esac
exit 0
FAKE
  chmod +x "$T/bin/"*
}
run() { PATH="$T/bin:$PATH" bash "$R/infra/gcp/push-arena-image.sh" "$@" > "$T/out" 2>&1; echo $? > "$T/rc"; }
rc() { [ "$(cat "$T/rc")" = "$1" ]; }
rc_nonzero() { [ "$(cat "$T/rc")" != 0 ]; }
has() { grep -qF -- "$2" "$1"; }
lacks() { ! grep -qF -- "$2" "$1"; }
no_ids() { lacks "$T/out" "$PROJ" && lacks "$T/out" "$NUM"; }
line_of() { grep -n -F -- "$2" "$1" | head -1 | cut -d: -f1; }
before() { local a b; a="$(line_of "$1" "$2")"; b="$(line_of "$1" "$3")"; [ -n "$a" ] && [ -n "$b" ] && [ "$a" -lt "$b" ]; }

begin "dry run prints labelled steps and touches nothing"
new_env; run --dry-run
check "exit 0" rc 0
check "no docker calls" test ! -s "$T/docker.log"
check "no gcloud calls" test ! -s "$T/gcloud.log"
check "mentions the job update" has "$T/out" "gcloud run jobs update arena-round"
check "says it edits docker config" has "$T/out" "~/.docker/config.json"
check "no real identifiers" no_ids
end

begin "dry run works without placeholders.local.env"
new_env; rm "$R/placeholders.local.env"; run --dry-run
check "exit 0" rc 0
end

begin "unknown option is rejected"
new_env; run --bogus
check "exit 2" rc 2
end

begin "refuses a dirty tree"
new_env; echo change >> "$R/arena/__init__.py"; run
check "exit non-zero" rc_nonzero
check "says why" has "$T/out" "uncommitted"
check "no docker calls" test ! -s "$T/docker.log"
end

begin "builds HEAD under a local tag, smoke-tests, tags, pushes, updates the job"
new_env; run
sha="$(git -C "$R" rev-parse --short=12 HEAD)"
img="europe-west1-docker.pkg.dev/$PROJ/tdu/arena:$sha"
check "exit 0" rc 0
check "build uses a local tag and stdin context" has "$T/docker.log" "build --platform linux/amd64 -t arena:$sha -"
check "context is the committed tree" has "$T/context.txt" "arena/__init__.py"
check "gitignored file not in context" lacks "$T/context.txt" "scratch.local.env"
check "smoke run on the local tag" has "$T/docker.log" "run --rm arena:$sha round --fake --store memory"
check "tags for the registry" has "$T/docker.log" "tag arena:$sha $img"
check "pushes the image" has "$T/docker.log" "push $img"
check "job update sets the image" has "$T/gcloud.log" "run jobs update arena-round --image $img"
check "job update keeps other env vars" has "$T/gcloud.log" "--update-env-vars ARENA_PROJECT=$PROJ,ARENA_PROJECT_NUMBER=$NUM"
check "order: build before push" before "$T/docker.log" "build" "push"
check "order: smoke before push" before "$T/docker.log" "run --rm" "push "
check "no real identifiers" no_ids
end

begin "a failing gcloud step names the step, hides identifiers, stops"
new_env; echo "run jobs update" > "$T/gcloud_fail"; run
check "exit non-zero" rc_nonzero
check "names the failed step" has "$T/out" "failed"
check "shows the error, scrubbed" has "$T/out" "PERMISSION_DENIED on projects/<project>"
check "no real identifiers" no_ids
end

begin "a failing project lookup stops before any docker call"
new_env; echo "projects describe" > "$T/gcloud_fail"; run
check "exit non-zero" rc_nonzero
check "no docker calls" test ! -s "$T/docker.log"
check "no real identifiers" no_ids
end

begin "stops before pushing if the smoke run fails"
new_env; echo 1 > "$T/smoke_rc"; run
check "exit non-zero" rc_nonzero
check "no push" lacks "$T/docker.log" "push "
check "no job update" lacks "$T/gcloud.log" "run jobs update"
end

echo "---"; echo "passed=$PASS failed=$FAIL"
[ "$FAIL" = 0 ]
