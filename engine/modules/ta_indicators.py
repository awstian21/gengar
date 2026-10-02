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


def calc_trade_entropy(trade_sizes: list[float], n_bins: int = 8) -> float:
    """
    Shannon entropy of trade size distribution (Singha 2025, arXiv:2512.15720).

    Key finding from the paper: when order-flow entropy falls below the 5th
    percentile, subsequent 5-minute absolute returns increase by a factor of 2.89
    (t=12.41, p<0.0001). Low entropy indicates trade sizes clustering in a narrow
    bucket — a signature of informed/institutional trading that precedes large
    directional moves.

    Entropy is sign-invariant: it detects THAT a large move is coming, not which
    direction. Use it to pause mean-reversion entries (StochRSI + BB lower band
    touch) until entropy recovers above the threshold.

    Implementation notes:
    - We bin trade sizes into n_bins equal-width buckets across [min, max].
    - Compute the Shannon entropy of the resulting probability distribution.
    - Returns entropy in bits in the range [0, log2(n_bins)].
      - 0 bits   = all trades identical size (max clustering = max informed trading)
      - log2(8)  = 3.0 bits = perfectly uniform (8-bin) = random, no clustering

    Operational thresholds (derived from Singha's 5th-percentile finding, mapped
    to our 8-bin discretization):
      - entropy < 1.5 bits → HIGH ALERT: pause mean-reversion entries.
        Widen BB multiplier to 2.5σ to avoid being caught in breakout.
      - 1.5 ≤ entropy ≤ 2.5 bits → CAUTION: use standard BB 2.0σ, reduce stake.
      - entropy > 2.5 bits → NORMAL: mean-reversion regime, full signal set active.

    Args:
        trade_sizes: List of recent trade sizes in USDC (must have ≥ 2 elements).
        n_bins:      Number of histogram bins (default 8, matching Singha's
                     15-state Markov → we use 8 for computational efficiency).

    Returns:
        entropy in bits [0.0, log2(n_bins)].
        Returns log2(n_bins) (maximum entropy) if input is empty or degenerate
        (safe default: assume normal regime rather than false alarm).
    """
    max_entropy = math.log2(n_bins)

    if len(trade_sizes) < 2:
        return max_entropy  # safe default: assume normal regime

    # Filter out zero or negative sizes (data quality guard)
    sizes = [s for s in trade_sizes if s > 0.0]
    if len(sizes) < 2:
        return max_entropy

    size_min = min(sizes)
    size_max = max(sizes)

    if size_max == size_min:
        # All trades identical size → zero entropy (perfect clustering)
        return 0.0

    # Build histogram: assign each trade to a bin index
    bin_counts = [0] * n_bins
    bin_width = (size_max - size_min) / n_bins
    for s in sizes:
        idx = int((s - size_min) / bin_width)
        idx = min(idx, n_bins - 1)  # clamp last edge into top bin
        bin_counts[idx] += 1

    # Shannon entropy: H = -Σ p_i × log2(p_i) over non-empty bins
    n_total = len(sizes)
    entropy = 0.0
    for count in bin_counts:
        if count > 0:
            p = count / n_total
            entropy -= p * math.log2(p)

    return entropy


def entropy_bb_multiplier(entropy_bits: float) -> float:
    """
    Map trade entropy to Bollinger Band standard-deviation multiplier.

    Singha (2025) regime schedule:
        entropy < 1.5 bits → widen to 2.5σ (breakout imminent, avoid fade)
        1.5 ≤ entropy ≤ 2.5 bits → standard 2.0σ
        entropy > 2.5 bits → normal 2.0σ (mean-reversion regime active)

    Returns:
        BB std_dev multiplier (float): use directly in calc_bb().
    """
    if entropy_bits < 1.5:
        return 2.5   # widen bands — breakout regime
    return 2.0       # standard mean-reversion regime


def is_mean_reversion_safe(entropy_bits: float) -> bool:
    """
    Returns True if entropy is high enough to safely enter mean-reversion trades.

    Threshold: entropy must be > 1.5 bits (Singha 2025 5th-percentile mapping).
    Below 1.5 bits → pause StochRSI + BB lower-band touch entries.

    Args:
        entropy_bits: Output of calc_trade_entropy().

    Returns:
        bool: True = safe to enter mean-reversion. False = pause entries.
    """
    return entropy_bits > 1.5
