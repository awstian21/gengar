from core.telegram_alerts import format_trade_closed, format_trade_opened


def test_format_trade_opened_identifies_live_autobtc_order():
    text = format_trade_opened({
        "asset": "Bitcoin Up or Down",
        "direction": "DOWN",
        "size_usdc": 2.0,
        "entry_price": 0.53,
        "strategy": "AUTO_BTC",
        "execution_mode": "LIVE",
        "signal": "RSI_15M_BTC",
        "market_slug": "btc-updown-15m-test",
    })

    assert "AUTO_BTC" in text
    assert "DOWN" in text
    assert "$2.00" in text
    assert "LIVE | APERTURA" in text
    assert "RSI_15M_BTC" in text
    assert "btc-updown-15m-test" in text


def test_format_trade_closed_reports_net_pnl():
    text = format_trade_closed({
        "asset": "Bitcoin Up or Down",
        "direction": "DOWN",
        "pnl_usdc": 1.71,
        "strategy": "AUTO_BTC",
        "execution_mode": "PAPER",
    })

    assert "WIN" in text
    assert "+$1.71" in text
    assert "PAPER | WIN" in text
    assert "PnL simulado" in text
