"""Higher-timeframe BTC regime labels for short-horizon research.

The label describes exposure, not a directional trade instruction.  It is
intended to stop a 15-minute oversold reading from being mistaken for a
reversal when the 4h and daily structure remain bearish.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence


@dataclass(frozen=True)
class TimeframeRegime:
    label: str
    close: float | None
    sma20: float | None
    sma50: float | None


def _sma(values: Sequence[float], n: int) -> float | None:
    if len(values) < n:
        return None
    return sum(values[-n:]) / n


def classify_timeframe(closes: Sequence[float]) -> TimeframeRegime:
    """Classify fully closed candles as bull, bear, range, or transition."""
    if len(closes) < 55:
        return TimeframeRegime("unknown", None, None, None)
    close = float(closes[-1])
    sma20 = _sma(closes, 20)
    sma50 = _sma(closes, 50)
    prior_sma50 = sum(closes[-55:-5]) / 50
    if not close or sma20 is None or sma50 is None or not prior_sma50:
        return TimeframeRegime("unknown", close, sma20, sma50)

    gap = (sma20 - sma50) / sma50
    slope = (sma50 - prior_sma50) / prior_sma50
    if close > sma20 > sma50 and gap >= 0.002 and slope > 0:
        label = "bull_trend"
    elif close < sma20 < sma50 and gap <= -0.002 and slope < 0:
        label = "bear_trend"
    elif abs((close - sma20) / sma20) <= 0.006 and abs(gap) <= 0.003:
        label = "range"
    else:
        label = "transition"
    return TimeframeRegime(label, close, sma20, sma50)


def classify_macro(four_hour_closes: Sequence[float], daily_closes: Sequence[float]) -> dict[str, object]:
    """Combine 4h and daily labels and state the risk of fading an oversold move."""
    h4 = classify_timeframe(four_hour_closes)
    day = classify_timeframe(daily_closes)
    labels = {h4.label, day.label}
    if h4.label == day.label == "bull_trend":
        macro, oversold_risk = "bull_trend", "lower"
    elif h4.label == day.label == "bear_trend":
        macro, oversold_risk = "bear_trend", "high"
    elif h4.label == day.label == "range":
        macro, oversold_risk = "range", "medium"
    else:
        macro, oversold_risk = "mixed", "elevated"
    return {
        "label": macro,
        "oversold_long_risk": oversold_risk,
        "four_hour": h4.__dict__,
        "daily": day.__dict__,
    }

@dataclass(frozen=True)
class KellyDecision:
    fraction: float
    probability_lower_bound: float | None
    reason: str


def wilson_lower_bound(wins: int, observations: int, z: float = 1.96) -> float | None:
    """Two-sided 95% Wilson lower bound for a conditional win probability."""
    if observations <= 0 or wins < 0 or wins > observations:
        return None
    p = wins / observations
    denom = 1 + z * z / observations
    centre = p + z * z / (2 * observations)
    spread = z * ((p * (1 - p) / observations + z * z / (4 * observations**2)) ** 0.5)
    return max(0.0, (centre - spread) / denom)


def regime_kelly_cap(*, oversold_long_risk: str, base_max_fraction: float = 0.02) -> float:
    """Cap fractional Kelly exposure for an oversold-long setup.

    This is an exposure ceiling, not a probability adjustment. The probability
    must be estimated from the matching signal + macro + OI bucket.
    """
    multipliers = {"high": 0.0, "elevated": 0.25, "medium": 0.50, "lower": 1.0}
    return base_max_fraction * multipliers.get(oversold_long_risk, 0.0)


def evidence_kelly_fraction(
    *,
    wins: int,
    observations: int,
    entry_price: float,
    oversold_long_risk: str,
    fee_rate: float = 0.072,
    kelly_fraction: float = 0.25,
    min_observations: int = 30,
    base_max_fraction: float = 0.02,
) -> KellyDecision:
    """Return a fee-aware, evidence-gated fractional Kelly allocation.

    The result is zero until the *same* RSI/OI/macro bucket has enough resolved
    Polymarket observations. It uses the Wilson lower bound, so a lucky small
    sample cannot grow exposure.
    """
    if observations < min_observations:
        return KellyDecision(0.0, None, "insufficient_conditional_observations")
    if not 0 < entry_price < 1 or not 0 <= fee_rate < 1:
        return KellyDecision(0.0, None, "invalid_price_or_fee")
    lower = wilson_lower_bound(wins, observations)
    if lower is None:
        return KellyDecision(0.0, None, "invalid_observations")
    # For one binary share, cost includes the current crypto fee model.
    effective_cost = entry_price + fee_rate * entry_price * (1 - entry_price)
    if lower <= effective_cost:
        return KellyDecision(0.0, lower, "lower_bound_below_fee_adjusted_break_even")
    full_kelly = (lower - effective_cost) / (1 - effective_cost)
    fraction = min(full_kelly * kelly_fraction, regime_kelly_cap(
        oversold_long_risk=oversold_long_risk,
        base_max_fraction=base_max_fraction,
    ))
    if fraction <= 0:
        return KellyDecision(0.0, lower, "macro_risk_cap")
    return KellyDecision(fraction, lower, "approved_for_paper_sizing")
