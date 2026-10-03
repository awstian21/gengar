"""Observation-only regime labels for the AutoBTC evidence ledger."""
from __future__ import annotations


def classify(*, close: float, sma20: float | None, sma50: float | None,
             atr_pct: float, volume_ratio: float, rsi14: float | None) -> dict[str, object]:
    """Label the latest closed 15-minute candle without approving an order."""
    if not close or sma20 is None or sma50 is None:
        return {"label": "unknown", "atr_pct": atr_pct, "volume_ratio": volume_ratio}
    trend_gap = (sma20 - sma50) / close
    features = {
        "atr_pct": round(float(atr_pct), 6),
        "volume_ratio": round(float(volume_ratio), 3),
        "trend_gap": round(float(trend_gap), 6),
        "rsi14": round(float(rsi14), 2) if rsi14 is not None else None,
    }
    if atr_pct < 0.002 and abs(trend_gap) < 0.0015:
        label = "quiet_range"
    elif atr_pct >= 0.004 and volume_ratio >= 1.3:
        label = "expansion_up" if close > sma20 else "expansion_down"
    elif trend_gap >= 0.002 and close > sma20:
        label = "trend_up"
    elif trend_gap <= -0.002 and close < sma20:
        label = "trend_down"
    else:
        label = "volatile_range"
    return {"label": label, **features}
