from datetime import date, datetime, timezone

from core.auto_btc_reporting import (
    load_resolved_trade_feed,
    reported_pnl,
    settlement_pnl,
    summarize_resolved_trades_for_day,
)


def test_settlement_pnl_uses_implied_shares_when_sdk_does_not_return_size():
    pnl = settlement_pnl(
        stake=2.0,
        entry_price=0.53,
        recorded_size=0.0,
        won=True,
        fee_rate=0.07,
    )

    assert pnl == 1.7078


def test_settlement_pnl_charges_match_fee_on_loss():
    assert settlement_pnl(
        stake=2.0, entry_price=0.50, recorded_size=0.0,
        won=False, fee_rate=0.07,
    ) == -2.07


def test_report_repairs_old_quote_captured_paper_loss_but_preserves_new_result():
    old = {
        "outcome": "LOSS", "pnl": -2.0, "stake": 2.0,
        "entry_price": 0.50, "fee_rate": 0.072,
        "quote_best_ask": 0.49,
    }
    assert reported_pnl(old) == -2.072
    assert reported_pnl({**old, "resolution_source": "gamma_closed_binary_outcome"}) == -2.0


def test_load_resolved_trade_feed_uses_final_journal_row(tmp_path):
    journal = tmp_path / "pilot.jsonl"
    journal.write_text(
        "{\"ts\": 100, \"title\": \"BTC market\", \"direction\": \"DOWN\", \"entry_price\": 0.53, \"stake\": 2, \"outcome\": null}\n"
        "{\"ts\": 200, \"title\": \"BTC market\", \"direction\": \"DOWN\", \"entry_price\": 0.53, \"stake\": 2, \"outcome\": \"WIN\", \"pnl\": 1.7074}\n",
        encoding="utf-8",
    )

    assert load_resolved_trade_feed(journal) == [{
        "asset": "BTC market",
        "direction": "DOWN",
        "pnl": 1.7074,
        "strategy": "AUTO_BTC",
        "entry_price": 0.53,
        "exit_price": 1.0,
        "time": "00:03:20",
    }]


def test_load_resolved_trade_feed_repairs_legacy_win_fee_only_pnl(tmp_path):
    journal = tmp_path / "pilot.jsonl"
    journal.write_text(
        "{\"ts\": 200, \"title\": \"BTC market\", \"direction\": \"DOWN\", \"entry_price\": 0.54, \"stake\": 2, \"outcome\": \"WIN\", \"pnl\": -0.0662}\n",
        encoding="utf-8",
    )

    trade = load_resolved_trade_feed(journal)[0]

    assert trade["pnl"] > 1.6


def test_summary_includes_only_resolutions_in_requested_local_day(tmp_path):
    journal = tmp_path / "pilot.jsonl"
    yesterday = int(datetime(2026, 8, 23, 23, 0, tzinfo=timezone.utc).timestamp())
    today = int(datetime(2026, 8, 24, 1, 0, tzinfo=timezone.utc).timestamp())
    journal.write_text(
        f'{{"ts": {yesterday}, "title": "old", "outcome": "WIN", "pnl": 1.0}}\n'
        f'{{"ts": {today}, "title": "new", "outcome": "LOSS", "pnl": -2.0}}\n',
        encoding="utf-8",
    )

    summary = summarize_resolved_trades_for_day(
        journal, date(2026, 8, 24), timezone.utc
    )

    assert summary == {"pnl": -2.0, "wins": 0, "losses": 1}
