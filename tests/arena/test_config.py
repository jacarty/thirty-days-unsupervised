from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from arena.config import DEFAULT_PATH, load_config


def test_load_shipped_config():
    cfg = load_config()
    ids = [p.id for p in cfg.players]
    assert ids == ["haiku-5-5", "gemini-3-8-flash", "grok-4-7", "mistral-medium-3"]
    assert cfg.limits.daily_token_ceiling == 1_500_000
    assert cfg.limits.max_turns == 10
    assert cfg.limits.max_output_tokens == 400
    by_id = {p.id: p for p in cfg.players}
    assert by_id["haiku-5-5"].temperature is None
    assert by_id["haiku-5-5"].reasoning == {"thinking": "disabled", "effort": "low"}
    assert by_id["grok-4-7"].reasoning == {"reasoning_effort": "minimal"}
    assert by_id["mistral-medium-3"].location == "europe-west4"


def _write(tmp_path: Path, mutate) -> Path:
    data = yaml.safe_load(DEFAULT_PATH.read_text())
    mutate(data)
    out = tmp_path / "models.yaml"
    out.write_text(yaml.safe_dump(data))
    return out


def test_rejects_unknown_field(tmp_path):
    path = _write(tmp_path, lambda d: d["limits"].update(surprise=1))
    with pytest.raises(ValidationError):
        load_config(path)


def test_rejects_duplicate_ids(tmp_path):
    def dup(d):
        d["players"][1]["id"] = d["players"][0]["id"]

    with pytest.raises(ValidationError, match="duplicate"):
        load_config(_write(tmp_path, dup))


def test_every_shipped_player_has_a_price():
    cfg = load_config()
    assert all(p.price is not None for p in cfg.players)
    gemini = cfg.player("gemini-3-8-flash").price
    assert gemini.confirmed and gemini.cost_usd(1_000_000, 1_000_000) == 9.0


def test_rejects_negative_price(tmp_path):
    data = yaml.safe_load(DEFAULT_PATH.read_text())
    data["players"][0]["price"]["input_per_mtok"] = -1
    bad = tmp_path / "models.yaml"
    bad.write_text(yaml.safe_dump(data))
    with pytest.raises(ValidationError):
        load_config(bad)
