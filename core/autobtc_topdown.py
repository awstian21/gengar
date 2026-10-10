"""Closed-candle, top-down market context for AutoBTC paper evaluation.

This describes price structure. It does not supply a win probability or
authorize, veto, or resize an order.
"""
from __future__ import annotations

import math
from typing import Any


TIMEFRAMES = ("1M", "1w", "1d", "4h", "1h", "15m", "5m")
HIGHER_TIMEFRAMES = TIMEFRAMES[:5]
MIN_CLOSED_BARS = 20


def summarize_timeframe(candles: list[dict[str, Any]], now_ms: int) -> dict[str, Any]:
    """Describe direction using only 20 closed candles and 3-bar momentum."""
    result: dict[str, Any] = {
        "bias": "UNAVAILABLE", "closed_at_ms": None, "close": None,
        "sma20": None, "distance_to_sma20_pct": None,
        "three_bar_return_pct": None, "closed_bars": 0,
    }
    closed: dict[int, dict[str, Any]] = {}
    for candle in candles:
        try:
            end = int(candle["close_ts"])
            close = float(candle["close"])
        except (KeyError, ValueError, TypeError, OverflowError):
            continue
        if end < now_ms and close > 0 and math.isfinite(close):
            closed[end] = {"close": close}
    rows = sorted(closed.items())
    result["closed_bars"] = len(rows)
    if len(rows) < MIN_CLOSED_BARS:
        return result
    latest = rows[-1][1]["close"]
    previous_3 = rows[-4][1]["close"]
    sma20 = sum(row["close"] for _, row in rows[-20:]) / 20
    distance = latest / sma20 - 1
    momentum = latest / previous_3 - 1
    if distance > 0 and momentum > 0:
        bias = "UP"
    elif distance < 0 and momentum < 0:
        bias = "DOWN"
    else:
        bias = "MIXED"
    result.update(
        bias=bias, closed_at_ms=rows[-1][0], close=latest,
        sma20=sma20, distance_to_sma20_pct=distance,
        three_bar_return_pct=momentum,
    )
    return result


def build_topdown_context(
    symbol: str, summaries: dict[str, dict[str, Any]], observed_at_ms: int,
) -> dict[str, Any]:
    """Keep the full hierarchy and make daily-vs-macro alignment explicit."""
    frames = {
        frame: summaries.get(frame, {"bias": "UNAVAILABLE", "closed_at_ms": None})
        for frame in TIMEFRAMES
    }
    missing = [frame for frame in TIMEFRAMES if frames[frame]["bias"] == "UNAVAILABLE"]
    daily = frames["1d"]["bias"]
    macro = [frames[frame]["bias"] for frame in ("1M", "1w", "1d")]
    if daily not in ("UP", "DOWN"):
        alignment = "UNAVAILABLE" if daily == "UNAVAILABLE" else "MIXED"
    elif all(value == daily for value in macro):
        alignment = "ALIGNED"
    elif any(value in ("UP", "DOWN") and value != daily for value in macro[:2]):
        alignment = "COUNTERTREND"
    else:
        alignment = "MIXED"
    return {
        "source": "binance_spot_closed_klines", "symbol": symbol,
        "observed_at_ms": observed_at_ms, "frames": frames,
        "daily_bias": daily, "macro_alignment": alignment,
        "complete": not missing, "missing_timeframes": missing,
    }


def describe_signal_alignment(context: dict[str, Any], direction: str) -> dict[str, Any]:
    """Attach a signal's relation to the daily and 4h/1h/15m/5m views."""
    frames = context["frames"]
    daily = context["daily_bias"]
    if daily not in ("UP", "DOWN") or direction not in ("UP", "DOWN"):
        relation = "UNSCORED"
    else:
        relation = "WITH_DAILY" if direction == daily else "AGAINST_DAILY"
    local = {frame: frames[frame]["bias"] for frame in ("4h", "1h", "15m", "5m")}
    return {
        "direction": direction, "daily_relation": relation,
        "lower_timeframes": local,
        "confirming_timeframes": sum(value == direction for value in local.values()),
        "opposing_timeframes": sum(
            value in ("UP", "DOWN") and value != direction for value in local.values()
        ),
    }
