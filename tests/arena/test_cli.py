from arena.__main__ import main


def test_cli_round_fake_memory(capsys):
    assert main(["round", "--fake", "--store", "memory", "--date", "2026-11-10"]) == 0
    out = capsys.readouterr().out
    assert "status=complete" in out and "played=12" in out


def test_cli_requires_project_without_fake(monkeypatch, capsys):
    monkeypatch.delenv("ARENA_PROJECT", raising=False)
    assert main(["round", "--store", "memory"]) == 2
    assert "ARENA_PROJECT" in capsys.readouterr().err
