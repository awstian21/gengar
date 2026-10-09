"""Binary-contract economics for AutoBTC's pre-fee USDC order notional."""

from __future__ import annotations


CRYPTO_TAKER_FEE_RATE = 0.07


def expected_roi(*, win_prob: float, price: float, fee_rate: float) -> float:
    """Expected net PnL divided by pre-fee USDC notional.

    A stake buys stake/price shares. The taker fee is paid on either outcome
    when the order matches: stake * fee_rate * (1 - price).
    """
    if not 0 <= win_prob <= 1 or not 0 < price < 1 or not 0 <= fee_rate < 1:
        raise ValueError("invalid probability, price, or fee rate")
    return win_prob / price - 1 - fee_rate * (1 - price)


def break_even_probability(*, price: float, fee_rate: float) -> float:
    if not 0 < price < 1 or not 0 <= fee_rate < 1:
        raise ValueError("invalid price or fee rate")
    return price * (1 + fee_rate * (1 - price))
