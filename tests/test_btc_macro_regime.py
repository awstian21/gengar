from core.btc_macro_regime import classify_macro, classify_timeframe


def candles(start: float, step: float, count: int = 60):
    return [start + step * i for i in range(count)]


def test_bear_alignment_marks_oversold_long_as_high_risk():
    regime = classify_macro(candles(100, -0.2), candles(100, -0.2))
    assert regime["label"] == "bear_trend"
    assert regime["oversold_long_risk"] == "high"


def test_bull_alignment_marks_oversold_long_as_lower_risk():
    regime = classify_macro(candles(100, 0.2), candles(100, 0.2))
    assert regime["label"] == "bull_trend"
    assert regime["oversold_long_risk"] == "lower"


def test_mixed_timeframes_are_elevated_risk():
    regime = classify_macro(candles(100, 0.2), candles(100, -0.2))
    assert regime["label"] == "mixed"
    assert regime["oversold_long_risk"] == "elevated"


def test_short_history_is_unknown():
    assert classify_timeframe([1.0] * 54).label == "unknown"
