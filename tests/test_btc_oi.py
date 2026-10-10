from core.btc_oi import classify_oversold_oi, classify_rsi_oi, oi_change_pct


def test_oi_down_during_falling_price_is_flush_candidate():
    regime = classify_oversold_oi(price_change_pct=-0.004, oi_change_pct=-0.003)
    assert regime.label == "flush_candidate"


def test_oi_up_during_falling_price_is_short_build():
    regime = classify_oversold_oi(price_change_pct=-0.004, oi_change_pct=0.003)
    assert regime.label == "short_build"


def test_oi_direction_without_price_is_not_a_signal():
    regime = classify_oversold_oi(price_change_pct=0.0, oi_change_pct=-0.003)
    assert regime.label == "not_price_down"


def test_oi_change_uses_last_two_valid_values():
    rows = [
        {"sumOpenInterestValue": "100"},
        {"sumOpenInterestValue": "110"},
    ]
    assert oi_change_pct(rows) == 0.1


def _rsi_context(direction, price_change, latest_qty, *, latest_ts=1_800_000, observed=1_800_100):
    rows = [
        {"timestamp": 900_000, "sumOpenInterest": "100", "sumOpenInterestValue": "1000"},
        {"timestamp": latest_ts, "sumOpenInterest": str(latest_qty), "sumOpenInterestValue": "1100"},
    ]
    return classify_rsi_oi(
        rows, direction=direction, price_change_pct=price_change,
        closed_candle_end_ms=1_800_000, observed_at_ms=observed,
    )


def test_rsi_oi_classifies_price_and_positioning_without_treating_usd_value_as_quantity():
    flush = _rsi_context("UP", -0.004, 99)
    assert (flush["label"], flush["shadow_decision"]) == ("flush_candidate", "ALLOW")
    assert flush["oi_change_pct"] == -0.01
    assert flush["oi_value_change_pct"] == 0.1

    short_build = _rsi_context("UP", -0.004, 101)
    assert (short_build["label"], short_build["shadow_decision"]) == ("short_build", "SKIP")

    short_cover = _rsi_context("DOWN", 0.004, 99)
    assert (short_cover["label"], short_cover["shadow_decision"]) == ("short_cover_candidate", "ALLOW")

    long_build = _rsi_context("DOWN", 0.004, 101)
    assert (long_build["label"], long_build["shadow_decision"]) == ("long_build", "SKIP")


def test_rsi_oi_rejects_future_and_stale_periods():
    future = [
        {"timestamp": 900_000, "sumOpenInterest": "100"},
        {"timestamp": 1_800_000, "sumOpenInterest": "99"},
        {"timestamp": 2_700_000, "sumOpenInterest": "50"},
    ]
    context = classify_rsi_oi(
        future, direction="UP", price_change_pct=-0.004,
        closed_candle_end_ms=1_800_000, observed_at_ms=2_700_000,
    )
    assert context["label"] == "flush_candidate"
    assert context["oi_period_end_ms"] == 1_800_000

    stale = _rsi_context("UP", -0.004, 99, observed=3_700_000)
    assert stale["label"] == "unavailable"


def test_rsi_oi_requires_consecutive_periods_and_price_alignment():
    nonconsecutive = [
        {"timestamp": 0, "sumOpenInterest": "100"},
        {"timestamp": 1_800_000, "sumOpenInterest": "99"},
    ]
    context = classify_rsi_oi(
        nonconsecutive, direction="UP", price_change_pct=-0.004,
        closed_candle_end_ms=1_800_000, observed_at_ms=1_800_100,
    )
    assert context["label"] == "unavailable"
    assert _rsi_context("UP", 0.004, 99)["shadow_decision"] == "UNSCORED"
