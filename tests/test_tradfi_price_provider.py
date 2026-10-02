from core.tradfi_price_provider import parse_scanner_quote


def test_parse_scanner_quote_converts_change_to_previous_close():
    payload = {
        "data": [{"s": "OANDA:XAUUSD", "d": [4615.0, 2.0, "streaming"]}]
    }

    quote = parse_scanner_quote(payload, "OANDA:XAUUSD")

    assert quote is not None
    assert quote.price == 4615.0
    assert round(quote.previous_close, 6) == round(4615.0 / 1.02, 6)
    assert quote.return_pct == 0.02
    assert quote.update_mode == "streaming"


def test_parse_scanner_quote_rejects_wrong_symbol():
    payload = {"data": [{"s": "NASDAQ:QQQ", "d": [700.0, 1.0, "delayed"]}]}

    assert parse_scanner_quote(payload, "OANDA:XAUUSD") is None
