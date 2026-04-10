"""
ta_indicators.py — Shared technical indicator calculations for GENGAR OS.

Pure functions — no side effects, no imports beyond math.
Used by auto_sol.py, auto_xrp.py, and future standalone strategy modules.
auto_btc.py keeps its own copies (legacy) to avoid breaking changes.
"""

import math
from typing import Optional


def calc_bb(closes: list[float], period: int, std_dev: float
            ) -> tuple[Optional[float], Optional[float], Optional[float]]:
    """Bollinger Bands. Returns (upper, middle, lower) for last candle."""
    if len(closes) < period:
        return (None, None, None)
    window = closes[-period:]
    sma = sum(window) / period
    variance = sum((x - sma) ** 2 for x in window) / period
    std = math.sqrt(variance)
    return (sma + std_dev * std, sma, sma - std_dev * std)


def calc_rsi_series(closes: list[float], period: int) -> list[float]:
    """RSI series for the last N+period values."""
    if len(closes) < period + 1:
        return []
    rsi_values = []
    for i in range(period, len(closes)):
        window = closes[i - period: i + 1]
        gains = [max(window[j] - window[j - 1], 0.0) for j in range(1, len(window))]
        losses = [max(window[j - 1] - window[j], 0.0) for j in range(1, len(window))]
        avg_gain = sum(gains) / period
        avg_loss = sum(losses) / period
        if avg_loss == 0:
            rsi_values.append(100.0)
        else:
            rs = avg_gain / avg_loss
            rsi_values.append(100.0 - (100.0 / (1.0 + rs)))
    return rsi_values


def calc_rsi(closes: list[float], period: int = 14) -> Optional[float]:
    """Simple RSI using average gain/loss over last `period` bars."""
    if len(closes) < period + 1:
        return None
    gains = [max(closes[i] - closes[i - 1], 0) for i in range(-period, 0)]
    losses = [max(closes[i - 1] - closes[i], 0) for i in range(-period, 0)]
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))


def calc_stochrsi(closes: list[float],
                  rsi_period: int = 14,
                  stoch_period: int = 14,
                  k_period: int = 3) -> Optional[float]:
    """StochRSI %K line (0-100)."""
    needed = rsi_period + stoch_period + k_period + 2
    if len(closes) < needed:
        return None
    rsi_series = calc_rsi_series(closes, rsi_period)
    if len(rsi_series) < stoch_period + k_period:
        return None
    stochrsi_vals = []
    for i in range(stoch_period - 1, len(rsi_series)):
        window = rsi_series[i - stoch_period + 1: i + 1]
        rsi_min = min(window)
        rsi_max = max(window)
        denom = rsi_max - rsi_min
        if denom == 0:
            stochrsi_vals.append(50.0)
        else:
            stochrsi_vals.append(100.0 * (rsi_series[i] - rsi_min) / denom)
    if len(stochrsi_vals) < k_period:
        return None
    k_window = stochrsi_vals[-k_period:]
    return sum(k_window) / k_period


def calc_sma(closes: list[float], period: int) -> Optional[float]:
    """Simple moving average."""
    if len(closes) < period:
        return None
    return sum(closes[-period:]) / period


def calc_vol_ma(volumes: list[float], period: int) -> Optional[float]:
    """Volume moving average for spike filter."""
    if len(volumes) < period:
        return None
    return sum(volumes[-period:]) / period


def calc_atr(candles: list[dict], period: int) -> Optional[float]:
    """Average True Range."""
    if len(candles) < period + 1:
        return None
    true_ranges = []
    for i in range(1, len(candles)):
        high = candles[i]["high"]
        low = candles[i]["low"]
        prev_close = candles[i - 1]["close"]
        tr = max(high - low, abs(high - prev_close), abs(low - prev_close))
        true_ranges.append(tr)
    recent = true_ranges[-period:]
    return sum(recent) / len(recent)
