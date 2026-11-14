from types import SimpleNamespace

import pytest

import arena.__main__ as cli
from arena.__main__ import main
from arena.clients.base import TransportError
from arena.clients.fake import FakeModelClient
from arena.store import MemoryStore


def test_cli_round_fake_memory(capsys):
    assert main(["round", "--fake", "--store", "memory", "--date", "2026-11-10"]) == 0
    out = capsys.readouterr().out
    assert "status=complete" in out and "played=36" in out  # 3 scenarios (ADR 0005)


def test_cli_requires_project_without_fake(monkeypatch, capsys):
    monkeypatch.delenv("ARENA_PROJECT", raising=False)
    assert main(["round", "--store", "memory"]) == 2
    assert "ARENA_PROJECT" in capsys.readouterr().err


def _always_transport_error():
    def script(system, messages):
        raise TransportError("server", "boom")

    return script


def test_cli_incomplete_round_exits_1_on_first_attempt(monkeypatch, capsys):
    monkeypatch.delenv("CLOUD_RUN_TASK_ATTEMPT", raising=False)
    monkeypatch.setattr(cli, "league_script", _always_transport_error)
    assert main(["round", "--fake", "--store", "memory", "--date", "2026-11-10"]) == 1
    assert "status=incomplete" in capsys.readouterr().out


def test_cli_final_attempt_completes_despite_errors_and_exits_0(monkeypatch, capsys):
    monkeypatch.setenv("CLOUD_RUN_TASK_ATTEMPT", str(cli.JOB_MAX_RETRIES))
    monkeypatch.setattr(cli, "league_script", _always_transport_error)
    assert main(["round", "--fake", "--store", "memory", "--date", "2026-11-10"]) == 0
    assert "status=complete" in capsys.readouterr().out


def test_cli_already_complete_exits_0(monkeypatch, capsys):
    store = MemoryStore()
    monkeypatch.setattr(cli, "MemoryStore", lambda: store)
    args = ["round", "--fake", "--store", "memory", "--date", "2026-11-10"]
    assert main(args) == 0
    capsys.readouterr()
    assert main(args) == 0
    assert "status=already_complete" in capsys.readouterr().out


def _fake_probe_clients(**scripts):
    return {pid: FakeModelClient(pid, script) for pid, script in scripts.items()}


def test_probe_requires_project(monkeypatch, capsys):
    monkeypatch.delenv("ARENA_PROJECT", raising=False)
    assert main(["probe"]) == 2
    assert "ARENA_PROJECT" in capsys.readouterr().err


def test_probe_all_pass_exits_0(monkeypatch, capsys):
    monkeypatch.setenv("ARENA_PROJECT", "demo-project")
    clients = _fake_probe_clients(a=['{"ok": true}'], b=['{"ok": true}'])
    monkeypatch.setattr(cli, "_real_clients", lambda cfg, project: clients)
    assert main(["probe"]) == 0
    out = capsys.readouterr().out
    assert "PASS  a" in out and "PASS  b" in out and "FAIL" not in out


def test_probe_transport_error_prints_fail_and_exits_1(monkeypatch, capsys):
    monkeypatch.setenv("ARENA_PROJECT", "demo-project")
    clients = _fake_probe_clients(
        a=[TransportError("auth", "denied")],
        b=['{"ok": true}'],
        c=[TransportError("rate_limited", "slow")],
    )
    monkeypatch.setattr(cli, "_real_clients", lambda cfg, project: clients)
    assert main(["probe"]) == 1
    out = capsys.readouterr().out
    # A failing player must not stop the remaining players being probed.
    assert "FAIL  a  auth" in out and "PASS  b" in out and "FAIL  c  rate_limited" in out


def test_cli_rejects_bad_date():
    import pytest

    with pytest.raises(SystemExit) as exc:
        main(["round", "--fake", "--store", "memory", "--date", "2026-13-45"])
    assert exc.value.code == 2


def test_unexpected_error_prints_scrubbed_trace_and_exits_1(monkeypatch, capsys):
    import arena.__main__ as cli

    monkeypatch.setenv("ARENA_PROJECT", "demo-league-123")
    monkeypatch.setenv("ARENA_PROJECT_NUMBER", "998877665544")

    def boom(args):
        raise RuntimeError(
            "403 on projects/demo-league-123/databases/(default) as "
            "arena-runner@demo-league-123.iam.gserviceaccount.com (998877665544)"
        )

    monkeypatch.setattr(cli, "cmd_round", boom)
    assert cli.main(["round", "--store", "memory"]) == 1
    err = capsys.readouterr().err
    assert "RuntimeError" in err and "Traceback" in err
    assert "demo-league-123" not in err and "998877665544" not in err
    assert "gserviceaccount" not in err


def test_deadline_margin_covers_a_worst_case_call_and_finishing():
    import arena.__main__ as cli
    from arena.clients import base
    from arena.clients._common import TIMEOUT_S

    retries = 3  # with_retries default
    worst_call = (retries + 1) * TIMEOUT_S + retries * base.MAX_RETRY_AFTER_S
    assert cli.DEADLINE_MARGIN_S >= worst_call + cli.FINISH_RESERVE_S


def _spy_run_round(monkeypatch):
    seen = {}

    def fake_run_round(date, cfg, scenarios, clients, store, sanitiser, **kw):
        seen["site_5xx"] = kw["site_5xx"]
        seen["store"] = store
        return SimpleNamespace(status="complete", date=date)

    monkeypatch.setattr(cli, "run_round", fake_run_round)
    return seen


def test_site_5xx_is_none_for_memory_and_fake_rounds(monkeypatch):
    seen = _spy_run_round(monkeypatch)
    assert main(["round", "--fake", "--store", "memory", "--date", "2026-11-10"]) == 0
    assert seen["site_5xx"]() is None


def test_site_5xx_is_not_queried_for_fake_clients_on_firestore(monkeypatch):
    import google.cloud.firestore as gcf

    monkeypatch.setenv("ARENA_PROJECT", "demo-project")
    monkeypatch.setattr(gcf, "Client", lambda **kw: object())
    monkeypatch.setattr(cli, "_site_5xx", lambda project: pytest.fail("must not query"))
    seen = _spy_run_round(monkeypatch)
    assert main(["round", "--fake", "--store", "firestore", "--date", "2026-11-10"]) == 0
    assert seen["site_5xx"]() is None


def test_site_5xx_is_wired_for_real_clients_on_firestore(monkeypatch):
    import google.cloud.firestore as gcf

    monkeypatch.setenv("ARENA_PROJECT", "demo-project")
    monkeypatch.setattr(gcf, "Client", lambda **kw: object())
    monkeypatch.setattr(cli, "_real_clients", lambda cfg, project: {})
    monkeypatch.setattr(cli, "_site_5xx", lambda project: lambda: 7)
    seen = _spy_run_round(monkeypatch)
    assert main(["round", "--store", "firestore", "--date", "2026-11-10"]) == 0
    assert seen["site_5xx"]() == 7


def test_site_5xx_is_none_for_real_clients_on_memory_store(monkeypatch):
    monkeypatch.setenv("ARENA_PROJECT", "demo-project")
    monkeypatch.setattr(cli, "_real_clients", lambda cfg, project: {})
    monkeypatch.setattr(cli, "_site_5xx", lambda project: pytest.fail("must not query"))
    seen = _spy_run_round(monkeypatch)
    assert main(["round", "--store", "memory", "--date", "2026-11-10"]) == 0
    assert seen["site_5xx"]() is None
