"""telemetry.yml's exporter (.github/scripts/telemetry_export.py), with Firestore faked."""

import importlib.util
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from google.api_core import exceptions as gexc

from arena.clients.fake import FakeModelClient, league_script
from arena.config import load_config
from arena.round import run_round
from arena.sanitise import Sanitiser
from arena.scenarios import load_scenarios
from arena.store import MemoryStore

ROOT = Path(__file__).parents[2]
_spec = importlib.util.spec_from_file_location(
    "telemetry_export", ROOT / ".github" / "scripts" / "telemetry_export.py"
)
export = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(export)

TODAY = datetime.now(UTC).date().isoformat()


def _aggregates(date=TODAY):
    cfg = load_config()
    store = MemoryStore()
    clients = {p.id: FakeModelClient(p.id, league_script()) for p in cfg.players}
    run_round(date, cfg, load_scenarios(), clients, store, Sanitiser())
    # Round-trip through JSON, as Firestore hands back plain values.
    return json.loads(json.dumps(store.get_aggregates(date)))


def test_valid_aggregates_pass():
    export.validate(_aggregates(), export.load_schema(), TODAY)


def test_v2_document_carries_a_rating_per_model():
    doc = _aggregates()
    assert doc["schema_version"] == 2
    assert all(isinstance(m["rating"], float) for m in doc["models"].values())


def test_v1_document_is_rejected():
    doc = _aggregates()
    doc["schema_version"] = 1
    for m in doc["models"].values():
        del m["rating"]
    with pytest.raises(export.ExportError, match="schema_version"):
        export.validate(doc, export.load_schema(), TODAY)


def test_v2_document_without_ratings_is_rejected():
    doc = _aggregates()
    del doc["models"]["grok-4-7"]["rating"]
    with pytest.raises(export.ExportError, match="models/grok-4-7"):
        export.validate(doc, export.load_schema(), TODAY)


def test_unknown_field_fails_naming_the_path_not_the_value():
    doc = _aggregates()
    doc["models"]["grok-4-7"]["raw"] = "projects/secret-project"
    with pytest.raises(export.ExportError) as e:
        export.validate(doc, export.load_schema(), TODAY)
    assert "models/grok-4-7" in str(e.value) and "secret-project" not in str(e.value)


def test_wrong_date_fails():
    with pytest.raises(export.ExportError, match="different date"):
        export.validate(_aggregates("2026-01-01"), export.load_schema(), TODAY)


class _Clock:
    def __init__(self, start):
        self.t = start
        self.slept = []

    def now(self):
        return self.t

    def sleep(self, s):
        self.slept.append(s)
        self.t += timedelta(seconds=s)


START = datetime(2026, 11, 10, 21, 0, tzinfo=UTC)
DEADLINE = datetime(2026, 11, 10, 22, 15, tzinfo=UTC)


def test_waits_until_the_document_appears():
    clock, docs = _Clock(START), iter([None, None, {"x": 1}])
    assert export.wait_for(lambda d: next(docs), TODAY, DEADLINE, clock.now, clock.sleep) == {
        "x": 1
    }
    assert clock.slept == [300, 300]


def test_fails_loudly_at_the_deadline():
    clock = _Clock(START)
    with pytest.raises(export.ExportError, match="still missing at 22:15"):
        export.wait_for(lambda d: None, TODAY, DEADLINE, clock.now, clock.sleep)
    assert clock.t == DEADLINE  # the last sleep is trimmed to the deadline


def test_late_start_tries_once_then_fails():
    clock = _Clock(DEADLINE + timedelta(hours=8))
    with pytest.raises(export.ExportError):
        export.wait_for(lambda d: None, TODAY, DEADLINE, clock.now, clock.sleep)
    assert clock.slept == []


def test_permission_error_fails_at_once():
    clock = _Clock(START)

    def denied(date):
        raise gexc.PermissionDenied("projects/secret-project")

    with pytest.raises(export.ExportError) as e:
        export.wait_for(denied, TODAY, DEADLINE, clock.now, clock.sleep)
    assert "PermissionDenied" in str(e.value) and "secret-project" not in str(e.value)
    assert clock.slept == []


def test_transient_error_is_retried():
    clock, calls = _Clock(START), []

    def flaky(date):
        calls.append(date)
        if len(calls) == 1:
            raise gexc.ServiceUnavailable("blip")
        return {"x": 1}

    assert export.wait_for(flaky, TODAY, DEADLINE, clock.now, clock.sleep) == {"x": 1}


def test_main_writes_only_a_valid_file(tmp_path, monkeypatch, capsys):
    gh_output = tmp_path / "gh_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(gh_output))
    out = tmp_path / "telemetry"
    monkeypatch.setattr(export, "firestore_fetch", lambda project: lambda d: _aggregates())
    assert export.main(["--out-dir", str(out), "--project", "demo"]) == 0
    assert json.loads((out / f"{TODAY}.json").read_text())["date"] == TODAY
    assert gh_output.read_text() == f"date={TODAY}\n"
    assert "PASS" in capsys.readouterr().out

    bad = _aggregates()
    bad["extra"] = 1
    out2 = tmp_path / "bad"
    monkeypatch.setattr(export, "firestore_fetch", lambda project: lambda d: bad)
    assert export.main(["--out-dir", str(out2), "--project", "demo"]) == 1
    assert not out2.exists()


def test_unexpected_error_prints_only_its_class(tmp_path, monkeypatch, capsys):
    from google.auth.exceptions import RefreshError

    def boom(project):
        raise RefreshError("projects/123456789012/locations/global/workloadIdentityPools/x")

    monkeypatch.setattr(export, "firestore_fetch", boom)
    assert export.main(["--out-dir", str(tmp_path / "o"), "--project", "demo"]) == 1
    err = capsys.readouterr().err
    assert "RefreshError" in err and "123456789012" not in err


def test_render_is_stable():
    doc = _aggregates()
    assert export.render(doc) == export.render(json.loads(export.render(doc)))


def _capture_deadline(monkeypatch, start=datetime(2026, 11, 10, 21, 0, tzinfo=UTC)):
    seen = {}
    monkeypatch.setattr(export, "_now", lambda: start)

    def fake_wait(fetch, date, deadline, *a, **kw):
        seen["deadline"] = deadline
        raise export.ExportError("stop here")

    monkeypatch.setattr(export, "firestore_fetch", lambda project: None)
    monkeypatch.setattr(export, "wait_for", fake_wait)
    return seen


def test_wait_until_defaults_to_2215_utc(tmp_path, monkeypatch):
    seen = _capture_deadline(monkeypatch)
    assert export.main(["--out-dir", str(tmp_path / "o"), "--project", "demo"]) == 1
    d = seen["deadline"]
    assert (d.hour, d.minute, d.second, d.microsecond) == (22, 15, 0, 0) and d.tzinfo is UTC


def test_wait_until_is_parsed_as_hh_mm(tmp_path, monkeypatch):
    seen = _capture_deadline(monkeypatch, datetime(2026, 11, 10, 21, 30, tzinfo=UTC))
    export.main(["--out-dir", str(tmp_path / "o"), "--project", "demo", "--wait-until", "22:45"])
    assert (seen["deadline"].hour, seen["deadline"].minute) == (22, 45)


def test_wait_is_capped_inside_the_job_budget(tmp_path, monkeypatch):
    start = datetime(2026, 11, 10, 1, 0, tzinfo=UTC)  # a manual run long before the round
    seen = _capture_deadline(monkeypatch, start)
    export.main(["--out-dir", str(tmp_path / "o"), "--project", "demo"])
    assert seen["deadline"] == start + export.MAX_WAIT


def test_default_deadline_is_not_capped_for_an_on_time_start(tmp_path, monkeypatch):
    # 21:00 + MAX_WAIT is after 22:15, so the wall-clock deadline is the one that binds
    seen = _capture_deadline(monkeypatch)
    export.main(["--out-dir", str(tmp_path / "o"), "--project", "demo"])
    assert (
        seen["deadline"] == DEADLINE
        and seen["deadline"] < datetime(2026, 11, 10, 21, 0, tzinfo=UTC) + export.MAX_WAIT
    )


_real_wait_for = export.wait_for  # _capture_deadline replaces export.wait_for


def test_start_after_deadline_before_midnight_tries_once(tmp_path, monkeypatch):
    start = datetime(2026, 11, 10, 23, 30, tzinfo=UTC)  # late cron: 22:15 is already past
    seen = _capture_deadline(monkeypatch, start)
    export.main(["--out-dir", str(tmp_path / "o"), "--project", "demo"])
    assert seen["deadline"] == DEADLINE  # same-day 22:15, not rolled to tomorrow, not the cap
    clock = _Clock(start)
    with pytest.raises(export.ExportError, match="still missing at 22:15"):
        _real_wait_for(lambda d: None, TODAY, seen["deadline"], clock.now, clock.sleep)
    assert clock.slept == []


@pytest.mark.parametrize("bad", ["25:00", "4pm", "0415", "", "12:60"])
def test_bad_wait_until_is_a_usage_error(tmp_path, bad):
    with pytest.raises(SystemExit) as e:
        export.main(["--out-dir", str(tmp_path / "o"), "--project", "demo", "--wait-until", bad])
    assert e.value.code == 2


def test_failure_prints_to_stderr_and_writes_nothing(tmp_path, monkeypatch, capsys):
    out = tmp_path / "o"
    _capture_deadline(monkeypatch)
    assert export.main(["--out-dir", str(out), "--project", "demo"]) == 1
    assert "FAIL  stop here" in capsys.readouterr().err and not out.exists()


def test_ceiling_round_aggregates_validate_for_export():
    cfg = load_config()
    cfg = cfg.model_copy(
        update={"limits": cfg.limits.model_copy(update={"daily_token_ceiling": 5_000})}
    )
    store = MemoryStore()
    clients = {p.id: FakeModelClient(p.id, league_script()) for p in cfg.players}
    run_round(TODAY, cfg, load_scenarios(), clients, store, Sanitiser())
    doc = json.loads(json.dumps(store.get_aggregates(TODAY)))
    assert doc["ceiling_hit"] is True
    export.validate(doc, export.load_schema(), TODAY)


def test_schema_file_is_itself_valid():
    assert export.load_schema()["type"] == "object"


def test_publish_guard_checks_the_current_schema_version():
    # telemetry.yml's publish step re-checks the version with jq; it must match the builder's.
    from arena.aggregates import SCHEMA_VERSION

    workflow = (Path(__file__).parents[2] / ".github" / "workflows" / "telemetry.yml").read_text()
    assert f".schema_version == {SCHEMA_VERSION}'" in workflow
