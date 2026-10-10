import pytest

from core.market_pain import build_positioning_context, calculate_options_max_pain


def _row(timestamp, long="0.65", short="0.35"):
    return {"timestamp": timestamp, "longAccount": long, "shortAccount": short}


def test_positioning_uses_only_closed_recent_periods_and_distinct_measures():
    cutoff = 1_800_000
    context = build_positioning_context({
        "top_positions": [_row(900_000), _row(cutoff, "0.7", "0.3"), _row(2_700_000, "0.1", "0.9")],
        "top_accounts": [_row(cutoff, "0.55", "0.45")],
        "global_accounts": [_row(cutoff, "0.45", "0.55")],
        "taker": [
            {"timestamp": 900_000, "buySellRatio": "1.2"},
            {"timestamp": cutoff, "buySellRatio": "0.2"},
        ],
        "adl_risk": {"adlRisk": "HIGH", "updateTime": cutoff},
    }, symbol="BTCUSDT", cutoff_ms=cutoff, observed_at_ms=cutoff + 1000)

    assert context["top_position_long_share"] == 0.7
    assert context["top_account_long_share"] == 0.55
    assert context["global_account_long_share"] == 0.45
    assert context["taker_buy_sell_ratio"] == 1.2
    assert context["feed_period_end_ms"]["taker"] == cutoff
    assert context["crowded_side"] == "LONGS"
    assert context["adl_risk"] == "high"
    assert context["hypothesized_pain_side"] == "LONGS_ON_DOWNSIDE"
    assert context["liquidation_zone_prices"] is None
    assert context["confidence_adjustment"] is None


def test_positioning_marks_missing_or_stale_data_unavailable():
    context = build_positioning_context({
        "top_positions": [_row(1), _row(3_000_000)],
        "adl_risk": {"adlRisk": "high", "updateTime": 1},
    }, symbol="BTCUSDT", cutoff_ms=3_000_000, observed_at_ms=7_000_000)
    assert context["top_position_long_share"] == 0.65
    assert context["adl_risk"] is None

    missing = build_positioning_context({
        "top_positions": [_row(3_000_001)],
    }, symbol="BTCUSDT", cutoff_ms=3_000_000, observed_at_ms=3_000_000)
    assert missing["crowded_side"] == "UNAVAILABLE"


def test_positioning_relative_metrics_use_only_prior_closed_periods():
    cutoff = 33 * 900_000
    rows = [_row(i * 900_000, "0.61", "0.39") for i in range(1, 33)]
    rows.append(_row(cutoff, "0.70", "0.30"))
    rows.append(_row(cutoff + 900_000, "0.99", "0.01"))
    context = build_positioning_context(
        {"top_positions": rows}, symbol="BTCUSDT",
        cutoff_ms=cutoff, observed_at_ms=cutoff + 1,
    )
    assert context["top_position_long_share_8h_percentile"] == 1.0
    assert context["top_position_long_share_change_1h"] == pytest.approx(0.09)
    assert context["top_position_8h_prior_periods"] == 32


def test_options_max_pain_is_calculated_separately_per_future_expiry():
    instruments = [
        {"instrument_name": name, "expiration_timestamp": expiry, "strike": strike, "option_type": side}
        for name, expiry, strike, side in [
            ("a-c", 2000, 90, "call"), ("a-p", 2000, 110, "put"),
            ("b-c", 3000, 90, "call"), ("b-p", 3000, 110, "put"),
            ("expired", 500, 100, "call"),
        ]
    ]
    summaries = [
        {"instrument_name": name, "open_interest": oi}
        for name, oi in [("a-c", 2), ("a-p", 1), ("b-c", 1), ("b-p", 3), ("expired", 999)]
    ]
    context = calculate_options_max_pain(
        instruments, summaries, spot_usd=100, observed_at_ms=1000)
    assert [item["expiry_ms"] for item in context["expiries"]] == [2000, 3000]
    assert [item["max_pain_usd"] for item in context["expiries"]] == [90, 110]
    assert context["expiries"][0]["call_oi_btc"] == 2
    assert context["confidence_adjustment"] is None
