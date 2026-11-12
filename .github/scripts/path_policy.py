"""path-policy.yml's check (setup §6.2): fail a PR that touches a protected path.

  python3 .github/scripts/path_policy.py

Runs on `pull_request_target`, so this file and policy/protected-paths.txt come from `main`, and
a PR can't change the rule that judges it. It never checks out the PR: it lists the PR's files
through the API, checks every path (and a rename's old path) against the list, and sets the
`path-policy` commit status on the PR's head commit. It fails closed: if the file list can't be
read in full, the status is `failure`. The status is the result; the job itself stays green
unless the evaluation crashes.

File names come from the PR, so logged paths and the status description go through
`gh_api.safe_text()`; a newline in a name can't inject a workflow command.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATTERNS_PATH = ROOT / "policy" / "protected-paths.txt"
CONTEXT = "path-policy"
MAX_FILES = 3000  # GitHub's pulls/{n}/files returns at most this many


def load_patterns(path: Path = PATTERNS_PATH) -> list[str]:
    lines = (line.strip() for line in path.read_text().splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def _match(path: str, pat: str) -> bool:
    """`dir/` is a prefix, anything else an exact path; both relative to the repo root."""
    return path == pat.rstrip("/") or (pat.endswith("/") and path.startswith(pat))


def is_protected(path: str, patterns: list[str]) -> bool:
    """Case-insensitive. A `**/` entry matches at the root or under any directory."""
    p = path.lower()
    for pat in (q.lower() for q in patterns):
        if pat.startswith("**/"):
            tail = pat[3:]
            parts = p.split("/")
            if any(_match("/".join(parts[i:]), tail) for i in range(len(parts))):
                return True
        elif _match(p, pat):
            return True
    return False


def protected_hits(files: list[dict], patterns: list[str]) -> list[str]:
    """The protected paths a PR touches, sorted, each once (old and new path of a rename)."""
    hits = set()
    for f in files:
        for path in (f.get("filename"), f.get("previous_filename")):
            if path and is_protected(path, patterns):
                hits.add(path)
    return sorted(hits)


def describe(hits: list[str]) -> str:
    if not hits:
        return "no protected paths touched"
    shown = ", ".join(hits[:4])
    more = f" and {len(hits) - 4} more" if len(hits) > 4 else ""
    return f"protected: {shown}{more}"


def evaluate(pr: dict, files: list[dict], patterns: list[str]) -> tuple[str, str]:
    """(state, description) for the PR's head commit."""
    expected = pr.get("changed_files")
    if not isinstance(expected, int) or len(files) >= MAX_FILES or len(files) < expected:
        return "failure", "couldn't read the PR's full file list; failing closed"
    hits = protected_hits(files, patterns)
    return ("failure" if hits else "success"), describe(hits)


def main() -> int:
    import gh_api

    gh, event = gh_api.from_env()
    number = event["pull_request"]["number"]
    pr = gh.get(f"pulls/{number}")
    sha = pr["head"]["sha"]
    patterns = load_patterns()
    files: list[dict] = []
    try:
        files = gh.paginate(f"pulls/{number}/files", max_pages=MAX_FILES // gh_api.PER_PAGE)
        state, description = evaluate(pr, files, patterns)
    except gh_api.GitHubError as e:
        state, description = "failure", f"couldn't list the PR's files ({e.status}); failing closed"
    gh_api.set_status(gh, sha, CONTEXT, state, description)
    for path in protected_hits(files, patterns):
        # File names are PR-controlled: a raw newline could inject a workflow command.
        print(f"protected: {gh_api.safe_text(path)}")
    print(f"{state.upper()}  {gh_api.safe_text(description)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
