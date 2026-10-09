import pytest

from core.auto_btc_pricing import break_even_probability, expected_roi


def test_expected_roi_uses_shares_bought_with_usdc_stake():
    # $1 at $0.50 buys two shares. A 60% hit rate pays $1.20 on average.
    assert expected_roi(win_prob=0.60, price=0.50, fee_rate=0.07) == pytest.approx(0.165)
    assert break_even_probability(price=0.50, fee_rate=0.07) == pytest.approx(0.5175)


def test_expected_roi_is_zero_at_fee_adjusted_break_even():
    price = 0.55
    q = break_even_probability(price=price, fee_rate=0.07)
    assert expected_roi(win_prob=q, price=price, fee_rate=0.07) == pytest.approx(0)
