import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

from research.reconcile_autobtc_journals import reconcile_journal, summarize_openings


def _ts(day: int, minute: int) -> int:
    return int(datetime(2026, 10, day, 13, minute, tzinfo=ZoneInfo("America/Lima")).timestamp())


def test_counts_openings_once_and_pairs_later_closes_without_merging_signals(tmp_path):
    path = tmp_path / "journal.jsonl"
    rows = [
        {"ts": _ts(8, 1), "title": "same market", "signal": "SMA5", "direction": "DOWN", "stake": 5, "outcome": None},
        {"ts": _ts(8, 1), "title": "same market", "signal": "RSI", "direction": "UP", "stake": 5, "outcome": None},
        {"ts": _ts(8, 10), "title": "same market", "signal": "SMA5", "direction": "DOWN", "stake": 5, "outcome": "LOSS", "pnl": -5},
        {"ts": _ts(9, 1), "title": "same market", "signal": "RSI", "direction": "UP", "stake": 5, "token_id": "late-backfill", "outcome": "WIN", "pnl": 4},
    ]
    path.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")

    openings, orphan_closes = reconcile_journal(path, date(2026, 10, 8), "PAPER")

    assert not orphan_closes
    assert summarize_openings(openings) == {
        "openings": 2, "closed": 2, "unmatched": 0,
        "wins": 1, "losses": 1, "pnl": -1.0,
    }


def test_reports_missing_close_instead_of_dropping_entry(tmp_path):
    path = tmp_path / "journal.jsonl"
    path.write_text(json.dumps({
        "ts": _ts(8, 1), "token_id": "token-1", "signal": "RSI",
        "title": "market", "direction": "UP", "outcome": None,
    }), encoding="utf-8")
    openings, _ = reconcile_journal(path, date(2026, 10, 8), "PAPER")
    assert summarize_openings(openings)["unmatched"] == 1
