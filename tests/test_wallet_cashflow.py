from research.wallet_cashflow import (
    candidate_verdict,
    render_markdown,
    summarize_wallet,
    load_wallet_snapshot,
    validate_wallet,
)


def test_summarize_wallet_counts_open_value_without_marking_cashflow_complete():
    activity = [
        {"type": "TRADE", "asset": "yes-1", "side": "BUY", "size": 10, "price": 0.40},
        {"type": "TRADE", "asset": "yes-1", "side": "SELL", "size": 4, "price": 0.70},
    ]
    positions = [
        {"asset": "yes-1", "size": 6, "currentValue": 4.20, "redeemable": False},
    ]

    summary = summarize_wallet(activity, positions)

    assert summary["buy_notional"] == 4.0
    assert summary["sell_notional"] == 2.8
    assert summary["current_value"] == 4.2
    assert summary["net_pnl"] == 3.0
    assert summary["open_positions"] == 1
    assert summary["cashflow_complete"] is False


def test_summarize_wallet_treats_redeemable_position_as_cashflow_complete():
    activity = [
        {"type": "TRADE", "asset": "yes-1", "side": "BUY", "size": 10, "price": 0.40},
    ]
    positions = [
        {"asset": "yes-1", "size": 10, "currentValue": 10.0, "redeemable": True},
    ]

    summary = summarize_wallet(activity, positions)

    assert summary["net_pnl"] == 6.0
    assert summary["redeemable_positions"] == 1
    assert summary["cashflow_complete"] is True


def test_summarize_wallet_counts_redeem_usdc_as_cash_in():
    activity = [
        {"type": "TRADE", "asset": "yes-1", "side": "BUY", "size": 10, "price": 0.40},
        {"type": "REDEEM", "usdcSize": 10.0},
    ]

    summary = summarize_wallet(activity, [])

    assert summary["redeem_notional"] == 10.0
    assert summary["net_pnl"] == 6.0


def test_summarize_wallet_ignores_rows_without_a_recognized_cashflow():
    activity = [
        {"type": "COMMENT", "asset": "yes-1", "side": "BUY", "size": 100, "price": 0.1},
        {"type": "TRADE", "asset": "yes-1", "side": "HOLD", "size": 100, "price": 0.1},
    ]

    summary = summarize_wallet(activity, [])

    assert summary["buy_notional"] == 0.0
    assert summary["sell_notional"] == 0.0
    assert summary["cashflow_complete"] is True


def test_candidate_verdict_requires_complete_cashflow_and_enough_trades():
    incomplete = {"cashflow_complete": False, "net_pnl": 20.0}
    assert candidate_verdict(incomplete, trade_count=250) == "needs_more_data"

    complete_but_small = {"cashflow_complete": True, "net_pnl": 20.0}
    assert candidate_verdict(complete_but_small, trade_count=99) == "needs_more_data"

    complete_positive = {"cashflow_complete": True, "net_pnl": 20.0}
    assert candidate_verdict(complete_positive, trade_count=100) == "candidate"

    complete_negative = {"cashflow_complete": True, "net_pnl": -20.0}
    assert candidate_verdict(
        complete_negative, trade_count=100, activity_complete=False
    ) == "needs_more_data"


def test_render_markdown_marks_audit_as_paper_only():
    summary = {
        "buy_notional": 4.0,
        "sell_notional": 2.8,
        "current_value": 4.2,
        "net_pnl": 3.0,
        "open_positions": 1,
        "redeemable_positions": 0,
        "cashflow_complete": False,
    }

    note = render_markdown("0x" + "a" * 40, summary, trade_count=2)

    assert "verdict: needs_more_data" in note
    assert "promotion_gate: paper_only" in note
    assert "closed-positions" in note


def test_validate_wallet_accepts_only_evm_addresses():
    assert validate_wallet("0x" + "a" * 40) == "0x" + "a" * 40
    assert validate_wallet("not-an-address") is None


def test_load_wallet_snapshot_requests_activity_and_positions_for_valid_wallet():
    seen = []

    def fetch_json(url):
        seen.append(url)
        return []

    snapshot = load_wallet_snapshot("0x" + "a" * 40, fetch_json)

    assert snapshot == {"activity": [], "positions": []}
    assert all("user=0x" + "a" * 40 in url for url in seen)
    assert len(seen) == 2
