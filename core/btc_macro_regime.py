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
