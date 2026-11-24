"""Backlog item 9: `python -m arena cooldown --base <ref> --head <ref>`."""

import shutil
import subprocess
from datetime import UTC, datetime, timedelta

import pytest

from arena import cooldown
from arena.__main__ import main

NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)
OLD = "2026-10-01T00:00:00Z"
NEW = "2026-11-20T00:00:00Z"
PYPI = '{ registry = "https://pypi.org/simple" }'
URL = "https://files.pythonhosted.org/packages/aa/bb/secret-looking-path"
HASH = "sha256:0123456789abcdef"


def pkg(name, version, sdist=OLD, wheels=(OLD,), source=PYPI):
    """A uv.lock [[package]] block, each file given by its upload-time (None for none)."""

    def f(up, ext):
        stamp = f', upload-time = "{up}"' if up else ""
        return f'{{ url = "{URL}/{name}-{version}{ext}", hash = "{HASH}", size = 1{stamp} }}'

    out = f'[[package]]\nname = "{name}"\nversion = "{version}"\nsource = {source}\n'
    if sdist is not ...:
        out += f"sdist = {f(sdist, '.tar.gz')}\n"
    if wheels:
        out += "wheels = [\n" + "".join(f"    {f(w, '.whl')},\n" for w in wheels) + "]\n"
    return out + "\n"


def lock(*blocks):
    return 'version = 1\nrequires-python = ">=3.14"\n\n' + "".join(blocks)


SELF = '[[package]]\nname = "tdu-arena"\nversion = "0.1.0"\nsource = { virtual = "." }\n\n'


def statuses(base, head, now=NOW):
    return {(r.name, r.version): r.status for r in cooldown.check(base, head, now)}


def test_new_changed_and_unchanged_packages():
    base = lock(pkg("same", "1.0"), pkg("bumped", "1.0"))
    head = lock(pkg("same", "1.0"), pkg("bumped", "1.1"), pkg("added", "2.0", wheels=(NEW,)))
    assert statuses(base, head) == {("bumped", "1.1"): "ok", ("added", "2.0"): "too new"}


def test_a_new_wheel_under_the_same_version_is_checked_again():
    base = lock(pkg("x", "1.0"))
    head = lock(pkg("x", "1.0", wheels=(OLD, NEW)))
    rows = cooldown.check(base, head, NOW)
    assert [(r.name, r.status, r.uploaded) for r in rows] == [
        ("x", "too new", datetime(2026, 11, 20, tzinfo=UTC))
    ]


def test_a_changed_source_is_checked_again():
    base = lock(pkg("x", "1.0"))
    head = lock(pkg("x", "1.0", source='{ registry = "https://example.org/simple" }'))
    assert statuses(base, head) == {("x", "1.0"): "not from PyPI"}


def test_newest_upload_time_across_sdist_and_wheels_counts():
    head = lock(pkg("x", "1.0", sdist=NEW, wheels=(OLD,)))
    [row] = cooldown.check(None, head, NOW)
    assert row.uploaded == datetime(2026, 11, 20, tzinfo=UTC) and row.status == "too new"


def test_no_upload_time_fails_but_one_missing_file_time_is_ignored():
    assert statuses(None, lock(pkg("x", "1.0", sdist=None, wheels=(None,)))) == {
        ("x", "1.0"): "no upload-time"
    }
    assert statuses(None, lock(pkg("y", "1.0", sdist=None, wheels=(OLD,)))) == {("y", "1.0"): "ok"}


@pytest.mark.parametrize(
    ("age", "status"),
    [
        (timedelta(days=14), "ok"),
        (timedelta(days=14, seconds=-1), "too new"),
        (timedelta(days=30), "ok"),
    ],
)
def test_exactly_14_days_is_old_enough(age, status):
    up = (NOW - age).isoformat()
    assert statuses(None, lock(pkg("x", "1.0", sdist=up, wheels=(up,)))) == {("x", "1.0"): status}


def test_a_package_on_one_side_only():
    # Removed (on the base only): nothing to check. Added (on the head only): checked.
    assert cooldown.check(lock(pkg("gone", "1.0")), lock(), NOW) == []
    assert statuses(lock(), lock(pkg("new", "1.0"))) == {("new", "1.0"): "ok"}
    # No lock at all on the base: everything on the head is new.
    assert statuses(None, lock(pkg("a", "1.0"), pkg("b", "1.0", wheels=(NEW,)))) == {
        ("a", "1.0"): "ok",
        ("b", "1.0"): "too new",
    }


def test_the_repos_own_package_is_exempt():
    assert cooldown.check(None, lock(SELF), NOW) == []


def test_an_unreadable_upload_time_fails():
    text = lock(pkg("x", "1.0", sdist="2026-10-01T00:00:00", wheels=()))  # naive
    assert statuses(None, text) == {("x", "1.0"): "unreadable upload-time"}
    text = lock(pkg("y", "1.0", sdist="yesterday", wheels=()))
    assert statuses(None, text) == {("y", "1.0"): "unreadable upload-time"}


def test_a_lock_that_does_not_parse_is_an_error():
    with pytest.raises(cooldown.LockError):
        cooldown.check("not = [toml", lock(), NOW)


def test_render_prints_names_and_dates_never_urls_or_hashes():
    head = lock(pkg("added", "2.0", wheels=(NEW,)), pkg("fine", "1.0"))
    out = "\n".join(cooldown.render(cooldown.check(None, head, NOW), NOW))
    assert "FAIL  added 2.0  2026-11-20 00:00 UTC  4d  too new" in out
    assert "PASS  fine 1.0  2026-10-01 00:00 UTC  54d  ok" in out
    assert "1 of 2 packages fail" in out
    assert "http" not in out and "sha256" not in out and "files.pythonhosted" not in out


def test_render_with_nothing_changed():
    assert cooldown.render([], NOW) == ["no new or changed packages in uv.lock"]


def test_control_characters_in_names_are_dropped():
    text = lock(pkg("x", "1.0")).replace('name = "x"', 'name = "x\\u001b[2Jy"')
    [row] = cooldown.check(None, text, NOW)
    assert row.name == "x[2Jy"


# The command, end to end, against a real git repo.


def _git(repo, *args):
    git = shutil.which("git")
    subprocess.run([git, "-C", str(repo), *args], check=True, capture_output=True)  # noqa: S603


@pytest.fixture
def repo(tmp_path, monkeypatch):
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "config", "user.email", "test@example.invalid")
    _git(tmp_path, "config", "user.name", "test")
    _git(tmp_path, "config", "commit.gpgsign", "false")

    def commit(text, branch):
        _git(tmp_path, "switch", "-q", "-C", branch)
        (tmp_path / "uv.lock").write_text(text)
        _git(tmp_path, "add", "uv.lock")
        _git(tmp_path, "commit", "-q", "-m", branch)

    commit(lock(SELF, pkg("same", "1.0")), "main")
    commit(lock(SELF, pkg("same", "1.0"), pkg("fresh", "1.0", wheels=(NEW,))), "fresh")
    _git(tmp_path, "switch", "-q", "main")
    commit(lock(SELF, pkg("same", "1.0"), pkg("aged", "3.0")), "aged")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cooldown, "datetime", _FrozenDatetime)
    return tmp_path


class _FrozenDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW


def test_cli_passes_an_old_enough_change(repo, capsys):
    assert main(["cooldown", "--base", "main", "--head", "aged"]) == 0
    out = capsys.readouterr().out
    assert "PASS  aged 3.0" in out and "all 1 packages pass" in out


def test_cli_fails_a_too_new_change(repo, capsys):
    assert main(["cooldown", "--base", "main", "--head", "fresh"]) == 1
    out = capsys.readouterr().out
    assert "FAIL  fresh 1.0  2026-11-20 00:00 UTC  4d  too new" in out
    assert "http" not in out and "sha256" not in out


def test_cli_with_no_changes(repo, capsys):
    assert main(["cooldown", "--base", "main", "--head", "main"]) == 0
    assert "no new or changed packages" in capsys.readouterr().out


@pytest.mark.parametrize("ref", ["no-such-ref", "--output=/tmp/x", ""])
def test_cli_refuses_a_bad_ref(repo, capsys, ref):
    assert main(["cooldown", "--base", "main", f"--head={ref}"]) == 2
    assert "not a git ref" in capsys.readouterr().out


def test_cli_with_no_lock_on_the_base(repo, capsys):
    _git(repo, "switch", "-q", "--orphan", "empty")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "empty")
    assert main(["cooldown", "--base", "empty", "--head", "fresh"]) == 1
    assert "FAIL  fresh 1.0" in capsys.readouterr().out
