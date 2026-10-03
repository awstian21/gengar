from core.autobtc_regime import classify


def test_classifies_quiet_range():
    result = classify(close=100, sma20=100.05, sma50=100, atr_pct=0.001, volume_ratio=0.9, rsi14=50)
    assert result["label"] == "quiet_range"


def test_classifies_expansion_direction():
    result = classify(close=105, sma20=100, sma50=99, atr_pct=0.005, volume_ratio=1.5, rsi14=65)
    assert result["label"] == "expansion_up"


def test_classifies_directional_trend():
    result = classify(close=101, sma20=100.5, sma50=99.8, atr_pct=0.003, volume_ratio=1.0, rsi14=55)
    assert result["label"] == "trend_up"
