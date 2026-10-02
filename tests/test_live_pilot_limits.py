import os
from dataclasses import replace
from unittest.mock import patch

from engine.modules import auto_btc
from engine.modules.auto_btc import AutoBTC


def test_live_pilot_uses_btc_only_and_test_status_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(auto_btc, "CONFIG", replace(auto_btc.CONFIG, dry_run=False))
    status_path = tmp_path / "auto_btc_status.json"
    with patch.dict(os.environ, {"LIVE_PILOT": "true"}):
        bot = AutoBTC(
            client=object(),
            kill_switch=object(),
            status_file=str(status_path),
        )

    assert list(bot._assets) == ["BTC"]
    assert bot._positions_file.endswith("auto_btc_positions_live_pilot.json")
    assert bot._journal_file.endswith("auto_btc_journal_live_pilot.jsonl")
    assert bot._status_file == str(status_path)
    assert status_path.exists()


def test_dry_run_does_not_enable_live_pilot(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LIVE_PILOT", "true")
    monkeypatch.setattr(auto_btc, "CONFIG", replace(auto_btc.CONFIG, dry_run=True))
    bot = AutoBTC(client=object(), kill_switch=object(),
                  status_file=str(tmp_path / "status.json"))
    assert bot._live_pilot is False
    assert "live_pilot" not in bot._positions_file
