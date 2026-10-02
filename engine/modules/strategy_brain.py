"""
strategy_brain.py — Validated strategy learnings encoded as constants.

This module captures what we've learned from backtests and live trading.
Import constants/functions from here rather than re-deriving them.

Updated: 2026-04-15
"""

# ── BTC Daily Market Edge (from bt_daily_poly_markets.py, 6mo backtest) ──────
BTC_DAILY_SIGNAL_WR = {
    # Signal="DOWN" (BTC overbought, at upper BB)
    # Key = threshold above current price
    # Value = {hours: win_rate} where WR = P(BTC stays BELOW current+threshold%)
    "DOWN": {
        0.005: {8: 0.740, 12: 0.709, 24: 0.661, 48: 0.614},
        0.010: {8: 0.837, 12: 0.813, 24: 0.743, 48: 0.673},
        0.020: {8: 0.935, 12: 0.932, 24: 0.860, 48: 0.795},
        0.030: {8: 0.973, 12: 0.968, 24: 0.926, 48: 0.855},
        0.050: {8: 0.998, 12: 0.995, 24: 0.986, 48: 0.964},
    },
    # Signal="UP" (BTC oversold, at lower BB)
    # Value = {hours: win_rate} where WR = P(BTC stays ABOVE current-threshold%)
    "UP": {
        0.005: {8: 0.659, 12: 0.622, 24: 0.573, 48: 0.571},
        0.010: {8: 0.764, 12: 0.721, 24: 0.664, 48: 0.610},
        0.020: {8: 0.899, 12: 0.862, 24: 0.795, 48: 0.716},
        0.030: {8: 0.972, 12: 0.934, 24: 0.884, 48: 0.785},
        0.050: {8: 0.994, 12: 0.987, 24: 0.959, 48: 0.896},
    },
}

# Signal priority (DOWN is statistically stronger: Z=3.9 vs Z=0.7 at 24h)
BTC_DAILY_SIGNAL_PRIORITY = {"DOWN": 1.00, "UP": 0.85}

# ── WeeklyCrypto Learnings ─────────────────────────────────────────────────
# Proven working in live trading: +$8.43 unrealized, 100% ITM with BTC=$74k
# All 10 open positions profitable as of 2026-04-15

WEEKLY_CRYPTO_LEARNINGS = {
    "daily_vol": {"BTC": 0.025, "ETH": 0.030},    # validated vs live outcomes
    "ask_range": (0.40, 0.84),                      # [0.40] enough edge, [0.84] WR too hard
    "min_edge_by_days": {                            # minimum edge required per horizon
        1.0: 0.02,   # 1-day: 2% edge OK
        3.0: 0.04,   # 3-day: 4%
        7.0: 0.06,   # 7-day: 6%
        14.0: 0.10,  # >7-day: 10%
    },
    "stake_by_prob": {   # stake sizing by fundamental probability
        0.95: 5.00,
        0.90: 3.50,
        0.85: 2.50,
        0.00: 1.50,  # default
    },
    "ev_formula": "stake * (p * (1/ask - 1 - fee*(1-ask)) - (1-p))",
}

# ── AutoBTC Intraday Learnings ─────────────────────────────────────────────
AUTOBTC_INTRADAY_LEARNINGS = {
    "validated_wr": {
        "SMA5_15M_BTC": 0.89,  # 89% WR on 9 completed trades
        "RSI_15M_BTC":  1.00,  # 100% WR on 4 completed trades (small sample)
        "BB_StochRSI_bitstamp_oos": 0.569,  # out-of-sample 448 trades
    },
    "entry_params": {
        "max_entry_price": 0.62,   # EV negative above 0.63
        "min_entry_price": 0.35,
        "max_market_window_s": 7200,   # 2h for intraday
    },
    "note": "Designed for 5-15min resolution. Edge drops at >2h horizon.",
}

# ── Module Budget Allocation (as of 2026-04-15) ────────────────────────────
# Total available: $180.27
# All modules share GlobalBudget — these are soft per-module caps
MODULE_BUDGETS = {
    "AutoBTC":       120.0,   # primary — wait for intraday markets to return
    "WeeklyCrypto":   60.0,   # proven winner, only consistent earner
    "DailyBTC":       30.0,   # new — DOWN+UP signals on daily price markets
    "AutoSOL":        25.0,   # reduced — losing, uncertain edge
    "AutoETH":        20.0,   # reduced — losing, uncertain edge
    "AutoXRP":        15.0,   # reduced — losing, uncertain edge
    "CopyTrader":      0.0,   # PAUSED — net -$53.69 from sports
}

# ── Interpolation helper ───────────────────────────────────────────────────
def interpolate_brain_wr(signal: str, threshold: float, hours: float) -> float:
    """
    Interpolate the historical WR from BTC_DAILY_SIGNAL_WR.

    Args:
        signal: "UP" or "DOWN"
        threshold: absolute price distance as fraction (e.g. 0.02 for 2%)
        hours: time horizon in hours

    Returns: interpolated WR float
    """
    brain = BTC_DAILY_SIGNAL_WR.get(signal, {})
    if not brain:
        return 0.5

    thresholds = sorted(brain.keys())
    hours_keys = sorted(next(iter(brain.values())).keys())

    # Clamp
    threshold = max(thresholds[0], min(thresholds[-1], threshold))
    hours = max(hours_keys[0], min(hours_keys[-1], hours))

    # Find surrounding threshold keys
    t_lo = max((t for t in thresholds if t <= threshold), default=thresholds[0])
    t_hi = min((t for t in thresholds if t >= threshold), default=thresholds[-1])

    # Find surrounding hours keys
    h_lo = max((h for h in hours_keys if h <= hours), default=hours_keys[0])
    h_hi = min((h for h in hours_keys if h >= hours), default=hours_keys[-1])

    def get_wr(t: float, h: float) -> float:
        return brain[t][h]

    # Bilinear interpolation
    if t_lo == t_hi:
        wr_lo = get_wr(t_lo, h_lo)
        wr_hi = get_wr(t_lo, h_hi)
    else:
        t_frac = (threshold - t_lo) / (t_hi - t_lo)
        wr_lo = get_wr(t_lo, h_lo) + t_frac * (get_wr(t_hi, h_lo) - get_wr(t_lo, h_lo))
        wr_hi = get_wr(t_lo, h_hi) + t_frac * (get_wr(t_hi, h_hi) - get_wr(t_lo, h_hi))

    if h_lo == h_hi:
        return wr_lo

    h_frac = (hours - h_lo) / (h_hi - h_lo)
    return wr_lo + h_frac * (wr_hi - wr_lo)


def min_edge_for_days(days: float) -> float:
    """Adapted from WeeklyCrypto: more days = more uncertainty = more edge required."""
    thresholds = sorted(WEEKLY_CRYPTO_LEARNINGS["min_edge_by_days"].items())
    for days_limit, min_edge in thresholds:
        if days <= days_limit:
            return min_edge
    return thresholds[-1][1]
