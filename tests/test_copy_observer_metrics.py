from core.copy_observer_metrics import (
    assess_copy_executability,
    best_book_price,
    copy_slippage,
    is_weather_market,
    wss_fast_path_active,
)


def test_best_book_price_uses_ask_for_buy_and_bid_for_sell():
    book = {
        "asks": [{"price": "0.61"}, {"price": "0.59"}],
        "bids": [{"price": "0.54"}, {"price": "0.56"}],
    }
    assert best_book_price(book, "BUY") == 0.59
    assert best_book_price(book, "SELL") == 0.56


def test_copy_slippage_is_positive_when_execution_is_worse():
    assert round(copy_slippage("BUY", 0.50, 0.55), 4) == 0.10
    assert round(copy_slippage("SELL", 0.50, 0.45), 4) == 0.10


def test_wss_fast_path_is_active_after_filtered_subscription():
    assert wss_fast_path_active(
        "INFO [LOG_HUB] Filtered subs [dRPC] -> maker=abc taker=def"
    ) is True
    assert wss_fast_path_active("INFO [COPY_OBSERVER] ACTIVE PAPER") is False


def test_copy_executability_requires_measured_wss_latency_and_bounded_slippage():
    assert assess_copy_executability(
        source="polygon_order_filled_wss", latency_s=1.2, slippage=0.015
    ) == "paper_candidate"
    assert assess_copy_executability(
        source="data_api_poll", latency_s=0.0, slippage=0.0
    ) == "observe_rest"
    assert assess_copy_executability(
        source="polygon_order_filled_wss", latency_s=None, slippage=0.0
    ) == "observe_latency_unmeasured"
    assert assess_copy_executability(
        source="polygon_order_filled_wss", latency_s=1.2, slippage=0.03
    ) == "reject_slippage"


def test_copy_executability_rejects_wss_quote_that_is_too_slow():
    assert assess_copy_executability(
        source="polygon_order_filled_wss", latency_s=2.01, slippage=0.0
    ) == "reject_latency"


def test_is_weather_market_accepts_temperature_and_rejects_sports():
    assert is_weather_market("Will the highest temperature in Lima be 23C?")
    assert not is_weather_market("Will Mumbai win the cricket match?")
