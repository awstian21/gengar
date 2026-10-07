from core.btc_macro_regime import (
    classify_macro,
    classify_timeframe,
    evidence_kelly_fraction,
    regime_kelly_cap,
)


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


def test_kelly_is_zero_without_conditional_evidence():
    decision = evidence_kelly_fraction(
        wins=9, observations=10, entry_price=0.50, oversold_long_risk="lower"
    )
    assert decision.fraction == 0.0
    assert decision.reason == "insufficient_conditional_observations"


def test_kelly_is_zero_in_bear_risk_even_with_evidence():
    decision = evidence_kelly_fraction(
        wins=50, observations=60, entry_price=0.50, oversold_long_risk="high"
    )
    assert decision.fraction == 0.0
    assert decision.reason == "macro_risk_cap"


def test_kelly_uses_fee_adjusted_lower_bound_and_cap():
    decision = evidence_kelly_fraction(
        wins=80, observations=100, entry_price=0.50, oversold_long_risk="elevated"
    )
    assert decision.probability_lower_bound is not None
    assert 0 < decision.fraction <= regime_kelly_cap(oversold_long_risk="elevated")
