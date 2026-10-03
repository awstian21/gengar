import json

from scripts.export_autobtc_regime_ledger import export


def test_export_is_append_only_and_idempotent(tmp_path):
    source = tmp_path / "journal.jsonl"
    ledger = tmp_path / "ledger.jsonl"
    source.write_text(json.dumps({"ts": 1, "regime": "quiet_range", "outcome": "WIN"}) + "\n", encoding="utf-8")

    assert export(source, ledger) == (1, 0)
    assert export(source, ledger) == (0, 1)
    saved = json.loads(ledger.read_text(encoding="utf-8"))
    assert saved["source"] == "autobtc_journal"
    assert saved["regime"] == "quiet_range"
