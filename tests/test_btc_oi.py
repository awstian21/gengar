from core.btc_oi import classify_oversold_oi, oi_change_pct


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
