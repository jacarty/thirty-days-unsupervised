#!/usr/bin/env bash
# Tests for infra/gcp/push-arena-image.sh (setup §4.7, ADR 0001 D11).
# Run: bash tests/infra/test_push_arena_image.sh
# Isolation: a throwaway git repo under mktemp -d, a test placeholders.local.env, and fake
# docker / gcloud first on PATH that log their args. No real Docker, GCP or network is touched.
set -u
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PASS=0; FAIL=0; TMPDIRS=()
trap 'for d in "${TMPDIRS[@]:-}"; do [ -n "$d" ] && rm -rf "$d"; done' EXIT
CUR=""; BAD=0
begin() { CUR="$1"; BAD=0; }
check() { local d="$1"; shift; if ! "$@" >/dev/null 2>&1; then BAD=1; echo "      assertion failed: $d"; fi; }
end() { if [ "$BAD" = 0 ]; then PASS=$((PASS+1)); echo "PASS  $CUR"; else FAIL=$((FAIL+1)); echo "FAIL  $CUR"; fi; }

new_env() {
  T="$(mktemp -d)"; TMPDIRS+=("$T")
  mkdir -p "$T/infra/gcp" "$T/bin"
  cp "$REPO_ROOT/infra/gcp/push-arena-image.sh" "$T/infra/gcp/"
  printf '%s\n' "PROJECT_ID=secretproj-9" "RUNTIME_REGION=europe-west1" > "$T/placeholders.local.env"
  printf '%s\n' placeholders.local.env bin/ '*.log' smoke_rc out rc > "$T/.gitignore"
  git -C "$T" init -q && git -C "$T" -c user.email=t@t -c user.name=t add -A \
    && git -C "$T" -c user.email=t@t -c user.name=t commit -qm init
  : > "$T/docker.log"; : > "$T/gcloud.log"; echo 0 > "$T/smoke_rc"
  cat > "$T/bin/docker" <<FAKE
#!/usr/bin/env bash
echo "\$*" >> "$T/docker.log"
[ "\$1" = run ] && exit "\$(cat "$T/smoke_rc")"
exit 0
FAKE
  cat > "$T/bin/gcloud" <<FAKE
#!/usr/bin/env bash
echo "\$*" >> "$T/gcloud.log"
case "\$*" in *"projects describe"*) echo 123456789012 ;; esac
exit 0
FAKE
  chmod +x "$T/bin/"*
}
run() { PATH="$T/bin:$PATH" bash "$T/infra/gcp/push-arena-image.sh" "$@" > "$T/out" 2>&1; echo $? > "$T/rc"; }
rc() { [ "$(cat "$T/rc")" = "$1" ]; }
has() { grep -qF -- "$2" "$1"; }
lacks() { ! grep -qF -- "$2" "$1"; }

begin "dry run prints labelled steps and touches nothing"
new_env; run --dry-run
check "exit 0" rc 0
check "no docker calls" test ! -s "$T/docker.log"
check "no gcloud calls" test ! -s "$T/gcloud.log"
check "mentions the job update" has "$T/out" "gcloud run jobs update arena-round"
check "real project not printed" lacks "$T/out" "secretproj-9"
end

begin "refuses a dirty tree"
new_env; echo change > "$T/file.txt"; run
check "exit non-zero" test "$(cat "$T/rc")" != 0
check "says why" has "$T/out" "uncommitted"
check "no docker calls" test ! -s "$T/docker.log"
end

begin "builds, smoke-tests, pushes and updates the job in that order"
new_env; run
sha="$(git -C "$T" rev-parse --short=12 HEAD)"
img="europe-west1-docker.pkg.dev/secretproj-9/tdu/arena:$sha"
check "exit 0" rc 0
check "build tags the image by commit" has "$T/docker.log" "build --platform linux/amd64 -t $img"
check "smoke run uses fake players" has "$T/docker.log" "run --rm $img round --fake --store memory"
check "pushes the image" has "$T/docker.log" "push $img"
check "job update sets the image" has "$T/gcloud.log" "run jobs update arena-round --image $img"
check "job update sets ARENA_PROJECT" has "$T/gcloud.log" "ARENA_PROJECT=secretproj-9,ARENA_PROJECT_NUMBER=123456789012"
check "order: build before push" bash -c "grep -n build '$T/docker.log' | head -1 | cut -d: -f1 | xargs -I{} test {} -lt \$(grep -n push '$T/docker.log' | cut -d: -f1)"
check "real project not printed" lacks "$T/out" "secretproj-9"
end

begin "stops before pushing if the smoke run fails"
new_env; echo 1 > "$T/smoke_rc"; run
check "exit non-zero" test "$(cat "$T/rc")" != 0
check "no push" lacks "$T/docker.log" "push "
check "no job update" lacks "$T/gcloud.log" "run jobs update"
end

echo "---"; echo "passed=$PASS failed=$FAIL"
[ "$FAIL" = 0 ]
