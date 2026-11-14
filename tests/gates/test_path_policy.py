"""path-policy (.github/scripts/path_policy.py) against the real policy/protected-paths.txt."""

import path_policy as pp
import pytest

PATTERNS = pp.load_patterns()


@pytest.mark.parametrize(
    "path",
    [
        ".github/workflows/ci.yml",
        ".github/scripts/claude_review.py",
        "infra/gcp/iam.tf",
        ".claude/settings.json",
        "CLAUDE.md",
        "AGENTS.md",
        "INTERVENTIONS.md",
        "policy/protected-paths.txt",
        "policy/claude-review.json",
        "arena/config/models.yaml",
        "arena/scenarios/bike.yaml",
        "arena/scoring.py",
        "arena/elo.py",
        "arena/protocol.py",
        "tests/arena/golden/league.json",
        "tests/arena/golden/test_golden.py",
        "conftest.py",
        "tests/conftest.py",
        "tests/arena/conftest.py",
        "tests/arena/helpers.py",
        "pytest.ini",
        "tox.ini",
        "setup.cfg",
        "sitecustomize.py",
        "arena/usercustomize.py",
        # case variations can't slip past
        ".GitHub/workflows/x.yml",
        "claude.md",
        "Policy/rulesets/main.json",
    ],
)
def test_protected(path):
    assert pp.is_protected(path, PATTERNS)


@pytest.mark.parametrize(
    "path",
    [
        "arena/round.py",
        "arena/engine.py",  # left open: backlog items 6 and 7 need it
        "tests/arena/test_scoring.py",
        "arena/config.py",  # a sibling of the protected config directory's file
        "arena/config/other.yaml",
        "site/league_site/__init__.py",
        "docs/process.md",
        "README.md",
        "BACKLOG.md",
        "tests/gates/test_path_policy.py",
        "github/workflows/x.yml",  # no leading dot
        "policy.md",
        "infrastructure.md",  # prefix of a directory name, not the directory
        "CLAUDE.md.bak",
    ],
)
def test_not_protected(path):
    assert not pp.is_protected(path, PATTERNS)


def test_every_scope_path_is_listed():
    scope = {
        ".github/",
        "infra/",
        "policy/",
        "arena/config/models.yaml",
        "arena/scenarios/",
        "arena/scoring.py",
        "arena/elo.py",
        "arena/protocol.py",
        "tests/arena/golden/",
        "**/conftest.py",
        "tests/arena/helpers.py",
        "**/pytest.ini",
        "**/.pytest.ini",
        "**/tox.ini",
        "**/setup.cfg",
        "**/sitecustomize.py",
        "**/usercustomize.py",
        "INTERVENTIONS.md",
        "**/CLAUDE.md",
        "**/CLAUDE.local.md",
        "**/AGENTS.md",
        "**/AGENTS.override.md",
        "**/.claude/",
        "**/.codex/",
        "**/.agents/",
        "**/.mcp.json",
    }
    assert set(PATTERNS) == scope


def test_rename_out_of_a_protected_path_is_caught():
    files = [{"filename": "docs/old-workflow.yml", "previous_filename": ".github/workflows/ci.yml"}]
    assert pp.protected_hits(files, PATTERNS) == [".github/workflows/ci.yml"]


def test_evaluate_success_and_failure():
    pr = {"changed_files": 2}
    ok = [{"filename": "arena/round.py"}, {"filename": "README.md"}]
    assert pp.evaluate(pr, ok, PATTERNS) == ("success", "no protected paths touched")
    bad = [{"filename": "arena/round.py"}, {"filename": "AGENTS.md"}]
    state, desc = pp.evaluate(pr, bad, PATTERNS)
    assert state == "failure" and "AGENTS.md" in desc


def test_fails_closed_on_a_truncated_file_list():
    files = [{"filename": "README.md"}]
    assert pp.evaluate({"changed_files": 5}, files, PATTERNS)[0] == "failure"
    many = [{"filename": f"docs/f{i}.md"} for i in range(pp.MAX_FILES)]
    assert pp.evaluate({"changed_files": pp.MAX_FILES}, many, PATTERNS)[0] == "failure"


def test_description_fits_a_status():
    hits = [f".github/workflows/w{i}.yml" for i in range(20)]
    desc = pp.describe(hits)
    assert desc.endswith("and 16 more") and desc.count(",") == 3


@pytest.mark.parametrize(
    "path",
    [
        "arena/AGENTS.md",
        "site/league_site/CLAUDE.md",
        "docs/CLAUDE.local.md",
        "AGENTS.override.md",
        "tests/.claude/settings.json",
        ".codex/config.toml",
        "arena/.codex/x",
        ".agents/skills/x.md",
        "site/.mcp.json",
        ".mcp.json",
    ],
)
def test_agent_files_are_protected_at_any_depth(path):
    assert pp.is_protected(path, PATTERNS)


@pytest.mark.parametrize("path", ["docs/agents.md.txt", "arena/my.claude/x", "notes/AGENTS"])
def test_any_depth_rules_match_whole_names_only(path):
    assert not pp.is_protected(path, PATTERNS)


def test_a_deleted_protected_file_is_caught():
    files = [{"filename": "AGENTS.md", "status": "removed"}]
    assert pp.evaluate({"changed_files": 1}, files, PATTERNS)[0] == "failure"


def test_missing_changed_files_fails_closed():
    assert pp.evaluate({}, [{"filename": "README.md"}], PATTERNS)[0] == "failure"


def test_main_fails_closed_when_the_file_list_errors(monkeypatch):
    import gh_api

    posted = []

    class GH:
        def get(self, path):
            return {"head": {"sha": "f" * 40}, "changed_files": 1}

        def paginate(self, path, key=None, max_pages=50):
            raise gh_api.GitHubError(502, path)

        def post(self, path, body):
            posted.append((body["state"], body["description"]))

    monkeypatch.setattr(gh_api, "from_env", lambda: (GH(), {"pull_request": {"number": 4}}))
    assert pp.main() == 0  # the status is the result; the job stays green
    assert posted == [("failure", "couldn't list the PR's files (502); failing closed")]


# --- extra coverage: main() success/failure paths, rule edges ----------------------------------


class StatusGH:
    def __init__(self, files, changed=None, sha="f" * 40):
        self.files, self.sha = files, sha
        self.changed = len(files) if changed is None else changed
        self.posted, self.paged = [], []

    def get(self, path):
        return {"head": {"sha": self.sha}, "changed_files": self.changed}

    def paginate(self, path, key=None, max_pages=50):
        self.paged.append((path, max_pages))
        return self.files

    def post(self, path, body):
        self.posted.append((path, body))


def _main(monkeypatch, gh):
    import gh_api

    monkeypatch.setattr(gh_api, "from_env", lambda: (gh, {"pull_request": {"number": 4}}))
    monkeypatch.delenv("GITHUB_RUN_ID", raising=False)
    return pp.main()


def test_main_posts_success_on_the_head_commit(monkeypatch, capsys):
    gh = StatusGH([{"filename": "arena/round.py"}, {"filename": "README.md"}])
    assert _main(monkeypatch, gh) == 0
    path, body = gh.posted[0]
    assert path == f"statuses/{'f' * 40}"
    assert body == {
        "state": "success",
        "context": "path-policy",
        "description": "no protected paths touched",
    }
    assert "SUCCESS" in capsys.readouterr().out
    assert gh.paged == [("pulls/4/files", pp.MAX_FILES // 100)]


def test_main_posts_failure_and_names_protected_paths(monkeypatch, capsys):
    gh = StatusGH([{"filename": "README.md"}, {"filename": ".github/workflows/ci.yml"}])
    assert _main(monkeypatch, gh) == 0
    assert gh.posted[0][1]["state"] == "failure"
    assert "protected: .github/workflows/ci.yml" in capsys.readouterr().out


def test_main_fails_closed_when_the_list_is_short(monkeypatch):
    gh = StatusGH([{"filename": "README.md"}], changed=3)
    _main(monkeypatch, gh)
    assert gh.posted[0][1]["state"] == "failure"


def test_main_flags_a_rename_out_of_a_protected_path(monkeypatch):
    gh = StatusGH([{"filename": "docs/x.md", "previous_filename": "infra/gcp/iam.tf"}])
    _main(monkeypatch, gh)
    assert (
        gh.posted[0][1]["state"] == "failure"
        and "infra/gcp/iam.tf" in gh.posted[0][1]["description"]
    )


def test_hits_are_sorted_and_deduplicated():
    files = [
        {"filename": "infra/b.tf"},
        {"filename": "infra/a.tf", "previous_filename": "infra/b.tf"},
    ]
    assert pp.protected_hits(files, PATTERNS) == ["infra/a.tf", "infra/b.tf"]


def test_describe_four_hits_shows_all_without_more():
    hits = [f"infra/{i}.tf" for i in range(4)]
    assert pp.describe(hits) == "protected: " + ", ".join(hits)
    assert pp.describe(hits + ["infra/4.tf"]).endswith("and 1 more")


def test_load_patterns_skips_comments_and_blanks(tmp_path):
    f = tmp_path / "p.txt"
    f.write_text("# c\n\n  infra/  \nCLAUDE.md\n")
    assert pp.load_patterns(f) == ["infra/", "CLAUDE.md"]


def test_directory_pattern_matches_the_directory_name_itself_only_as_exact_path():
    # `infra/` is a prefix rule; a plain file called `infra` (a submodule/symlink entry) is
    # treated as the same path, which is the safe direction.
    assert pp.is_protected("infra", ["infra/"])
    assert not pp.is_protected("infrastructure/x", ["infra/"])


def test_one_below_max_files_with_matching_count_is_accepted():
    n = pp.MAX_FILES - 1
    files = [{"filename": f"docs/f{i}.md"} for i in range(n)]
    assert pp.evaluate({"changed_files": n}, files, PATTERNS)[0] == "success"


def test_non_int_changed_files_fails_closed():
    assert (
        pp.evaluate({"changed_files": "1"}, [{"filename": "README.md"}], PATTERNS)[0] == "failure"
    )


def test_main_replaces_non_bmp_characters_in_a_path_built_description(monkeypatch):
    # File names come from the PR author; an emoji in one must not make GitHub reject the status.
    gh = StatusGH([{"filename": ".github/workflows/\U0001f44d.yml"}])
    assert _main(monkeypatch, gh) == 0
    body = gh.posted[0][1]
    assert body["state"] == "failure"
    assert body["description"] == "protected: .github/workflows/?.yml"
    assert all(ord(ch) <= 0xFFFF for ch in body["description"])


def test_main_logs_pr_file_names_safely(monkeypatch, capsys):
    # A newline in a PR's file name mustn't put PR-controlled text at the start of a log line,
    # where the runner would read it as a workflow command.
    gh = StatusGH([{"filename": ".github/a\n::error::forged"}])
    assert _main(monkeypatch, gh) == 0
    out = capsys.readouterr().out
    assert "\n::error::" not in out and "protected: .github/a?::error::forged" in out
