import asyncio
import importlib
import json


def test_dashboard_reads_paper_autobtc_status_fixture(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "auto_btc_status.json").write_text(
        json.dumps({"phase": "signals", "mode": "DRY_RUN", "last_action": "idle"}),
        encoding="utf-8",
    )

    server = importlib.import_module("dashboard.server")
    payload = asyncio.run(server.btc_status())

    assert payload == {
        "phase": "signals", "mode": "DRY_RUN", "last_action": "idle", "active": True,
    }
