"""
auto_btc_backtest_v2.py
=======================
Comprehensive BTC Polymarket backtest extending ma_analysis.py to:
  - 5m timeframe
  - Bitstamp out-of-sample data
  - 15 combined strategies (A-O)
  - ATR optimization
  - Dual-TF confirmation
  - EV simulation table

Run from D:\\claude\\polybot:
    python research/auto_btc_backtest_v2.py
"""

import sys
sys.stdout.reconfigure(encoding='utf-8')

import os
import json
import time
import math
import requests
import numpy as np
import pandas as pd
from datetime import datetime, timezone, timedelta
from pathlib import Path

# ---------------------------------------------------------------------------
# PATHS
# ---------------------------------------------------------------------------
BASE = Path("D:/claude/polybot/research")
BINANCE_15M  = BASE / "btc_ohlcv_15m_binance.json"
BINANCE_5M   = BASE / "btc_ohlcv_5m_binance.json"
BITSTAMP_15M = BASE / "btc_bitstamp_15m.json"
BITSTAMP_5M  = BASE / "btc_bitstamp_5m.json"
MARKETS_JSON = BASE / "polymarket_btc_markets.json"
RESULTS_MD   = BASE / "auto_btc_backtest_v2_results.md"
RESULTS_CSV  = BASE / "auto_btc_backtest_v2.csv"

FRESH_HOURS = 24  # skip re-fetch if file is newer than this

# ---------------------------------------------------------------------------
# PART 1: DATA FETCHING
# ---------------------------------------------------------------------------

def _file_is_fresh(path: Path, hours: int = FRESH_HOURS) -> bool:
    if not path.exists():
        return False
    age_h = (time.time() - path.stat().st_mtime) / 3600
    return age_h < hours


def fetch_bitstamp_ohlc(step: int, days: int = 90) -> list[dict]:
    """
    Fetch OHLC from Bitstamp for the last `days` days.
    step=900 → 15m, step=300 → 5m
    Bitstamp returns max 1000 candles per request; page backwards.
    Returns list of dicts: timestamp, open, high, low, close, volume
    """
    url = "https://www.bitstamp.net/api/v2/ohlc/btcusd/"
    end_ts   = int(time.time())
    start_ts = end_ts - days * 86400
    candles  = []
    current_end = end_ts

    print(f"  Fetching Bitstamp step={step}s ({days} days) ...", end="", flush=True)
    max_iters = 30
    for _ in range(max_iters):
        params = {
            "step":  step,
            "limit": 1000,
            "start": max(start_ts, current_end - 1000 * step),
            "end":   current_end,
        }
        try:
            resp = requests.get(url, params=params, timeout=20)
            resp.raise_for_status()
            data = resp.json().get("data", {}).get("ohlc", [])
        except Exception as e:
            print(f"\n    WARNING: Bitstamp fetch error: {e}")
            break

        if not data:
            break

        for c in data:
            candles.append({
                "timestamp": int(c["timestamp"]),
                "open":      float(c["open"]),
                "high":      float(c["high"]),
                "low":       float(c["low"]),
                "close":     float(c["close"]),
                "volume":    float(c["volume"]),
            })

        oldest = int(data[0]["timestamp"])
        print(".", end="", flush=True)
        if oldest <= start_ts:
            break
        current_end = oldest
        time.sleep(0.3)

    # de-duplicate and sort
    seen = {}
    for c in candles:
        seen[c["timestamp"]] = c
    result = sorted(seen.values(), key=lambda x: x["timestamp"])
    result = [c for c in result if c["timestamp"] >= start_ts]
    print(f" {len(result)} candles")
    return result


def fetch_bitstamp_data():
    """Fetch and cache Bitstamp 15m and 5m data if not fresh."""
    for step, path in [(900, BITSTAMP_15M), (300, BITSTAMP_5M)]:
        label = "15m" if step == 900 else "5m"
        if _file_is_fresh(path):
            print(f"  Bitstamp {label}: using cached file ({path.name})")
        else:
            candles = fetch_bitstamp_ohlc(step, days=90)
            if candles:
                with open(path, "w") as f:
                    json.dump(candles, f)
                print(f"  Saved {len(candles)} candles → {path.name}")
            else:
                print(f"  WARNING: no Bitstamp {label} data fetched")


def fetch_binance_update():
    """Refresh Binance data if stale (append recent candles)."""
    for interval, path in [("15m", BINANCE_15M), ("5m", BINANCE_5M)]:
        if _file_is_fresh(path):
            print(f"  Binance {interval}: file is fresh, skipping update")
            continue
        print(f"  Binance {interval}: fetching latest 1000 candles ...", end="", flush=True)
        url = "https://api.binance.com/api/v3/klines"
        params = {"symbol": "BTCUSDT", "interval": interval, "limit": 1000}
        try:
            resp = requests.get(url, params=params, timeout=20)
            resp.raise_for_status()
            raw = resp.json()
            new_candles = [
                {
                    "timestamp": int(k[0]) // 1000,
                    "open":  float(k[1]),
                    "high":  float(k[2]),
                    "low":   float(k[3]),
                    "close": float(k[4]),
                    "volume": float(k[5]),
                }
                for k in raw
            ]
            # merge with existing
            existing = []
            if path.exists():
                with open(path) as f:
                    existing = json.load(f)
            merged = {int(c["timestamp"]): c for c in existing + new_candles}
            sorted_candles = sorted(merged.values(), key=lambda x: int(x["timestamp"]))
            with open(path, "w") as f:
                json.dump(sorted_candles, f)
            print(f" {len(sorted_candles)} total candles saved")
        except Exception as e:
            print(f"\n    WARNING: Binance fetch failed: {e}")


# ---------------------------------------------------------------------------
# PART 2: DATA LOADING & NORMALISATION
# ---------------------------------------------------------------------------

def load_ohlcv(path: Path) -> pd.DataFrame:
    """Load OHLCV JSON → sorted DataFrame with numeric columns."""
    with open(path) as f:
        data = json.load(f)
    df = pd.DataFrame(data)
    df["timestamp"] = df["timestamp"].astype(int)
    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = df[col].astype(float)
    return df.sort_values("timestamp").reset_index(drop=True)


def load_polymarket_outcomes() -> dict:
    """Return {start_ts: +1 (Up) or -1 (Down)} from resolved markets."""
    with open(MARKETS_JSON) as f:
        markets = json.load(f)
    outcome_map = {}
    for m in markets:
        if m.get("winner") in ("Up", "Down"):
            outcome_map[int(m["start_ts"])] = 1 if m["winner"] == "Up" else -1
    return outcome_map


# ---------------------------------------------------------------------------
# PART 3: INDICATOR FUNCTIONS (all pandas-based, no lookahead)
# ---------------------------------------------------------------------------

def calc_bb(close: pd.Series, period: int = 20, std_mult: float = 2.25):
    """Bollinger Bands. Returns (upper, mid, lower)."""
    mid   = close.rolling(period).mean()
    sigma = close.rolling(period).std(ddof=1)
    return mid + std_mult * sigma, mid, mid - std_mult * sigma


def calc_stochrsi(close: pd.Series, rsi_p: int = 14, stoch_p: int = 14, k_p: int = 3) -> pd.Series:
    """StochRSI K line."""
    delta    = close.diff()
    gain     = delta.clip(lower=0)
    loss     = (-delta).clip(lower=0)
    avg_gain = gain.ewm(com=rsi_p - 1, adjust=False).mean()
    avg_loss = loss.ewm(com=rsi_p - 1, adjust=False).mean()
    rs       = avg_gain / avg_loss.replace(0, np.nan)
    rsi      = 100 - (100 / (1 + rs))
    rsi_min  = rsi.rolling(stoch_p).min()
    rsi_max  = rsi.rolling(stoch_p).max()
    stoch    = (rsi - rsi_min) / (rsi_max - rsi_min).replace(0, np.nan) * 100
    return stoch.rolling(k_p).mean()


def calc_sma(close: pd.Series, n: int) -> pd.Series:
    return close.rolling(n).mean()


def calc_ema(close: pd.Series, n: int) -> pd.Series:
    return close.ewm(span=n, adjust=False).mean()


def _wma(series: pd.Series, n: int) -> pd.Series:
    weights = np.arange(1, n + 1, dtype=float)
    return series.rolling(n).apply(lambda x: np.dot(x, weights) / weights.sum(), raw=True)


def calc_tema(close: pd.Series, n: int) -> pd.Series:
    e1 = calc_ema(close, n)
    e2 = calc_ema(e1, n)
    e3 = calc_ema(e2, n)
    return 3 * e1 - 3 * e2 + e3


def calc_hma(close: pd.Series, n: int) -> pd.Series:
    """Hull MA = WMA(2*WMA(n/2) - WMA(n), sqrt(n))."""
    half_n  = max(int(n / 2), 1)
    sqrt_n  = max(int(math.sqrt(n)), 1)
    raw     = 2 * _wma(close, half_n) - _wma(close, n)
    return _wma(raw, sqrt_n)


def calc_vwap_daily(df: pd.DataFrame) -> pd.Series:
    """Cumulative VWAP resetting each UTC calendar day."""
    df2         = df.copy()
    df2["date"] = pd.to_datetime(df2["timestamp"], unit="s", utc=True).dt.date
    df2["tp"]   = (df2["high"] + df2["low"] + df2["close"]) / 3
    df2["tpv"]  = df2["tp"] * df2["volume"]
    df2["cum_tpv"] = df2.groupby("date")["tpv"].cumsum()
    df2["cum_v"]   = df2.groupby("date")["volume"].cumsum()
    return df2["cum_tpv"] / df2["cum_v"]


def calc_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """Average True Range."""
    h   = df["high"]
    l   = df["low"]
    pc  = df["close"].shift(1)
    tr  = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(com=period - 1, adjust=False).mean()


def calc_adx(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """ADX (trend strength 0-100)."""
    up_move   = df["high"].diff()
    down_move = -df["low"].diff()
    pos_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    neg_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
    atr    = calc_atr(df, period)
    smooth_pos = pd.Series(pos_dm, index=df.index).ewm(com=period - 1, adjust=False).mean()
    smooth_neg = pd.Series(neg_dm, index=df.index).ewm(com=period - 1, adjust=False).mean()
    di_pos  = 100 * smooth_pos / atr.replace(0, np.nan)
    di_neg  = 100 * smooth_neg / atr.replace(0, np.nan)
    dx      = 100 * (di_pos - di_neg).abs() / (di_pos + di_neg).replace(0, np.nan)
    return dx.ewm(com=period - 1, adjust=False).mean()


def calc_volume_ma(volume: pd.Series, n: int = 20) -> pd.Series:
    return volume.rolling(n).mean()


# ---------------------------------------------------------------------------
# PART 4: SIGNAL GENERATION
# ---------------------------------------------------------------------------

def _price_vs_ma_signal(close: pd.Series, ma: pd.Series, threshold: float) -> pd.Series:
    """
    Mean-reversion signal: if close > ma*(1+t) → DOWN (short), close < ma*(1-t) → UP.
    Shifted by 1 so signal[i] uses only data up to i (no lookahead).
    Returns Series of +1, -1, 0.
    """
    ratio = close / ma
    sig   = pd.Series(0, index=close.index)
    sig[ratio < (1 - threshold)]  =  1   # below MA → expect reversion up
    sig[ratio > (1 + threshold)]  = -1   # above MA → expect reversion down
    return sig.shift(1).fillna(0).astype(int)


def build_all_signals(df: pd.DataFrame) -> dict:
    """
    Compute all 15 strategy signals on df.
    Returns dict: {strategy_id: pd.Series of +1/-1/0 indexed as df}
    Signal at index i is based on data up to i-1 (shift(1) applied).
    """
    close  = df["close"]
    volume = df["volume"]

    # --- Indicators (no shift yet — shift applied in signal logic) ---
    bb_up, bb_mid, bb_lo = calc_bb(close, 20, 2.25)
    bb_up_loose, _, bb_lo_loose = calc_bb(close, 20, 2.0)
    stoch_k  = calc_stochrsi(close)
    sma5     = calc_sma(close, 5)
    ema5     = calc_ema(close, 5)
    tema21   = calc_tema(close, 21)
    hma14    = calc_hma(close, 14)
    vwap     = calc_vwap_daily(df)
    atr      = calc_atr(df, 14)
    vol_ma20 = calc_volume_ma(volume, 20)

    # --- BB+StochRSI raw signal (before shift) ---
    bb_up_sig    = (close < bb_lo) & (stoch_k < 20)   # oversold → UP
    bb_down_sig  = (close > bb_up) & (stoch_k > 80)   # overbought → DOWN
    bb_sig_raw   = pd.Series(0, index=df.index)
    bb_sig_raw[bb_up_sig]   =  1
    bb_sig_raw[bb_down_sig] = -1

    bb_lo_up    = (close < bb_lo_loose) & (stoch_k < 20)
    bb_lo_down  = (close > bb_up_loose) & (stoch_k > 80)
    bb_loose_raw = pd.Series(0, index=df.index)
    bb_loose_raw[bb_lo_up]   =  1
    bb_loose_raw[bb_lo_down] = -1

    # --- Price vs MA raw signals (before shift) ---
    def pma_raw(ma, t):
        sig = pd.Series(0, index=df.index)
        sig[close < ma * (1 - t)] =  1
        sig[close > ma * (1 + t)] = -1
        return sig

    sma5_raw  = pma_raw(sma5, 0.005)
    ema5_raw  = pma_raw(ema5, 0.005)
    tema21_raw = pma_raw(tema21, 0.005)
    hma14_raw  = pma_raw(hma14, 0.005)
    vwap_05_raw = pma_raw(vwap, 0.005)
    vwap_03_raw = pma_raw(vwap, 0.003)

    # --- Volume spike ---
    vol_spike_raw = volume > vol_ma20 * 1.3

    # --- VWAP side (for filter) ---
    above_vwap = close > vwap   # mean reversion: price above vwap → down candidate ok
    below_vwap = close < vwap

    # --- ATR filter ---
    atr_in_range = (atr >= 50) & (atr <= 200)

    # --- Compose signals (all shifted by 1 → no lookahead) ---
    def shift(s):
        return s.shift(1).fillna(0).astype(int)

    sigs = {}

    # A) BB + StochRSI baseline
    sigs["A_BB_STOCHRSI"]     = shift(bb_sig_raw)

    # B-E) Price vs MA, 0.5% threshold
    sigs["B_SMA5_05"]         = shift(sma5_raw)
    sigs["C_EMA5_05"]         = shift(ema5_raw)
    sigs["D_TEMA21_05"]       = shift(tema21_raw)
    sigs["E_HMA14_05"]        = shift(hma14_raw)

    # F-G) VWAP
    sigs["F_VWAP_05"]         = shift(vwap_05_raw)
    sigs["G_VWAP_03"]         = shift(vwap_03_raw)

    # H) BB + StochRSI + volume spike
    h_raw = bb_sig_raw.copy()
    h_raw[(bb_sig_raw != 0) & ~vol_spike_raw] = 0
    sigs["H_BB_STOCHRSI_VOL"] = shift(h_raw)

    # I) BB + StochRSI + VWAP side agreement
    i_raw = bb_sig_raw.copy()
    # UP signal valid only when price below VWAP (oversold AND below VWAP)
    # DOWN signal valid only when price above VWAP
    i_raw[(bb_sig_raw ==  1) & ~below_vwap] = 0
    i_raw[(bb_sig_raw == -1) & ~above_vwap] = 0
    sigs["I_BB_STOCHRSI_VWAP"] = shift(i_raw)

    # J) SMA5 OR BB (union → more trades)
    j_raw = sma5_raw.copy()
    # fill zeros from BB signal
    j_raw[j_raw == 0] = bb_sig_raw[j_raw == 0]
    # if they disagree, set 0
    disagree = (sma5_raw != 0) & (bb_sig_raw != 0) & (sma5_raw != bb_sig_raw)
    j_raw[disagree] = 0
    sigs["J_SMA5_BB_UNION"]   = shift(j_raw)

    # K) SMA5 AND EMA5 agree
    k_raw = pd.Series(0, index=df.index)
    k_raw[(sma5_raw == ema5_raw) & (sma5_raw != 0)] = sma5_raw[(sma5_raw == ema5_raw) & (sma5_raw != 0)]
    sigs["K_SMA5_EMA5_AGREE"] = shift(k_raw)

    # L) Triple agree: SMA5 + EMA5 + VWAP_05
    l_raw = pd.Series(0, index=df.index)
    agree3 = (sma5_raw == ema5_raw) & (ema5_raw == vwap_05_raw) & (sma5_raw != 0)
    l_raw[agree3] = sma5_raw[agree3]
    sigs["L_TRIPLE_AGREE"]    = shift(l_raw)

    # M) BB loose (2.0σ) + StochRSI
    sigs["M_BB_LOOSE"]        = shift(bb_loose_raw)

    # N) BB loose OR SMA5 (maximum trades)
    n_raw = sma5_raw.copy()
    n_raw[n_raw == 0] = bb_loose_raw[n_raw == 0]
    disagree_n = (sma5_raw != 0) & (bb_loose_raw != 0) & (sma5_raw != bb_loose_raw)
    n_raw[disagree_n] = 0
    sigs["N_BB_LOOSE_SMA5"]   = shift(n_raw)

    # O) BB+StochRSI filtered by ATR 50-200
    o_raw = bb_sig_raw.copy()
    o_raw[~atr_in_range] = 0
    sigs["O_ATR_FILTER"]      = shift(o_raw)

    return sigs


# ---------------------------------------------------------------------------
# PART 5: BACKTEST ENGINE
# ---------------------------------------------------------------------------

def backtest(signals: pd.Series, df: pd.DataFrame,
             candle_period_s: int = 900,
             entry_price: float = 0.55,
             fee_rate: float = 0.02,
             use_next_candle: bool = True) -> dict:
    """
    For each non-zero signal at index i:
      - Outcome: direction of next candle (close[i+1] vs close[i])
        For UP signal: win if close[i+1] > close[i]
        For DOWN signal: win if close[i+1] < close[i]
      - EV per trade = wr*(1-entry) - (1-wr)*entry - fee*entry

    Returns dict with keys: n, wins, losses, wr, ev_per_trade, ev_total,
                            trades_per_day, entry_price
    """
    if not use_next_candle:
        raise ValueError("Only next-candle outcome supported")

    close = df["close"]
    ts    = df["timestamp"]

    idx   = signals[signals != 0].index.tolist()
    # ensure we can look one ahead
    idx   = [i for i in idx if i + 1 < len(df)]

    wins = 0
    losses = 0
    for i in idx:
        direction = signals.iloc[i]
        moved_up  = close.iloc[i + 1] > close.iloc[i]
        if direction == 1:
            win = moved_up
        else:
            win = not moved_up
        if win:
            wins += 1
        else:
            losses += 1

    n = wins + losses
    if n == 0:
        return {"n": 0, "wins": 0, "losses": 0, "wr": 0.0,
                "ev_per_trade": 0.0, "ev_total": 0.0,
                "trades_per_day": 0.0, "entry_price": entry_price}

    wr  = wins / n
    # EV: bet $1 at entry_price on a binary outcome
    # If win: profit = (1 - entry_price) per dollar staked
    # If lose: lose entry_price per dollar staked
    # Fee charged on entry (2% of entry price)
    ev  = wr * (1 - entry_price) - (1 - wr) * entry_price - fee_rate * entry_price

    # Trades per day
    if len(ts) > 1:
        span_days = (ts.iloc[-1] - ts.iloc[0]) / 86400
    else:
        span_days = 1.0
    trades_per_day = n / max(span_days, 1.0)

    return {
        "n": n,
        "wins": wins,
        "losses": losses,
        "wr": wr,
        "ev_per_trade": ev,
        "ev_total": ev * n,
        "trades_per_day": trades_per_day,
        "entry_price": entry_price,
    }


def run_strategy_grid(signals_dict: dict, df: pd.DataFrame,
                      candle_period_s: int = 900,
                      entry_prices: list = None) -> pd.DataFrame:
    """Run all strategies x entry prices → summary DataFrame."""
    if entry_prices is None:
        entry_prices = [0.45, 0.50, 0.55, 0.60, 0.65]

    rows = []
    for strat_id, sig in signals_dict.items():
        n_signals = (sig != 0).sum()
        for ep in entry_prices:
            res = backtest(sig, df, candle_period_s, ep)
            rows.append({
                "strategy":        strat_id,
                "entry_price":     ep,
                "n":               res["n"],
                "wins":            res["wins"],
                "losses":          res["losses"],
                "wr":              round(res["wr"], 4),
                "ev_per_trade":    round(res["ev_per_trade"], 4),
                "ev_total":        round(res["ev_total"], 4),
                "trades_per_day":  round(res["trades_per_day"], 2),
            })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# PART 6: ATR OPTIMIZATION
# ---------------------------------------------------------------------------

def atr_range_test(df: pd.DataFrame, candle_period_s: int = 900) -> pd.DataFrame:
    """Test different ATR filter ranges for BB_STOCHRSI."""
    close  = df["close"]
    bb_up, _, bb_lo = calc_bb(close, 20, 2.25)
    stoch_k = calc_stochrsi(close)
    atr     = calc_atr(df, 14)

    bb_sig_raw = pd.Series(0, index=df.index)
    bb_sig_raw[(close < bb_lo) & (stoch_k < 20)] =  1
    bb_sig_raw[(close > bb_up) & (stoch_k > 80)] = -1

    ranges = [
        ("50-150",    50, 150),
        ("80-300",    80, 300),
        ("100-400",  100, 400),
        ("50-500",    50, 500),
        ("No filter",  0, 9999),
    ]

    rows = []
    for label, lo, hi in ranges:
        filtered = bb_sig_raw.copy()
        filtered[~((atr >= lo) & (atr <= hi))] = 0
        sig_shifted = filtered.shift(1).fillna(0).astype(int)
        res = backtest(sig_shifted, df, candle_period_s, entry_price=0.55)
        rows.append({
            "atr_range": label,
            "n":         res["n"],
            "wr":        round(res["wr"], 4),
            "ev_055":    round(res["ev_per_trade"], 4),
            "trades_day": round(res["trades_per_day"], 2),
        })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# PART 7: DUAL TIMEFRAME ANALYSIS
# ---------------------------------------------------------------------------

def dual_tf_analysis(df_15m: pd.DataFrame, df_5m: pd.DataFrame) -> dict:
    """
    Compare: WR(15m only) vs WR(5m only) vs WR(dual-TF confirm).
    Dual-TF: for each 15m signal, check if a 5m signal in the same direction
    fired within the same 15-minute window.
    """
    sigs_15m = build_all_signals(df_15m)
    sigs_5m  = build_all_signals(df_5m)

    # Use BB_STOCHRSI as the reference strategy
    sig15 = sigs_15m["A_BB_STOCHRSI"]
    sig5  = sigs_5m["A_BB_STOCHRSI"]

    # Map each 5m signal to its 15m bucket (floor to 900s boundary)
    ts5 = df_5m["timestamp"]
    sig5_map = {}  # {15m_ts: direction}
    for i in sig5[sig5 != 0].index:
        if i + 1 >= len(df_5m):
            continue
        raw_ts = ts5.iloc[i]
        bucket = (raw_ts // 900) * 900
        sig5_map[bucket] = sig5.iloc[i]

    ts15  = df_15m["timestamp"]
    close = df_15m["close"]

    # Evaluate each 15m signal
    res_15m_only = {"wins": 0, "losses": 0}
    res_dual     = {"wins": 0, "losses": 0}
    res_5m_only  = {"wins": 0, "losses": 0}

    for i in sig15[sig15 != 0].index:
        if i + 1 >= len(df_15m):
            continue
        direction = sig15.iloc[i]
        bucket    = ts15.iloc[i]
        moved_up  = close.iloc[i + 1] > close.iloc[i]
        win       = (direction == 1 and moved_up) or (direction == -1 and not moved_up)

        # 15m standalone
        if win:
            res_15m_only["wins"] += 1
        else:
            res_15m_only["losses"] += 1

        # Dual-TF: 5m confirms same direction
        if sig5_map.get(bucket) == direction:
            if win:
                res_dual["wins"] += 1
            else:
                res_dual["losses"] += 1

    # 5m standalone
    for i in sig5[sig5 != 0].index:
        if i + 1 >= len(df_5m):
            continue
        direction = sig5.iloc[i]
        moved_up  = df_5m["close"].iloc[i + 1] > df_5m["close"].iloc[i]
        win       = (direction == 1 and moved_up) or (direction == -1 and not moved_up)
        if win:
            res_5m_only["wins"] += 1
        else:
            res_5m_only["losses"] += 1

    def wr(d):
        n = d["wins"] + d["losses"]
        return round(d["wins"] / n, 4) if n > 0 else 0.0, n

    wr15, n15   = wr(res_15m_only)
    wrdual, ndu = wr(res_dual)
    wr5, n5     = wr(res_5m_only)

    return {
        "15m_only":  {"wr": wr15, "n": n15},
        "dual_tf":   {"wr": wrdual, "n": ndu},
        "5m_only":   {"wr": wr5,   "n": n5},
    }


# ---------------------------------------------------------------------------
# PART 8: EV SIMULATION TABLE
# ---------------------------------------------------------------------------

def ev_table(results_df: pd.DataFrame, top_n: int = 5,
             stake: float = 3.0) -> str:
    """
    Build a formatted EV table for top_n strategies at entry prices 0.50/0.55/0.60.
    stake = dollars wagered per trade.
    """
    # Select best strategy per name at entry=0.55
    pivot = results_df[results_df["entry_price"] == 0.55].copy()
    pivot = pivot.sort_values("ev_per_trade", ascending=False).drop_duplicates("strategy")
    top_strats = pivot["strategy"].head(top_n).tolist()

    header = (
        f"{'Strategy':<22} | {'@0.50':>8} | {'@0.55':>8} | {'@0.60':>8} | "
        f"{'Trades/d':>9} | {'Est$/d@$3':>10}"
    )
    sep    = "-" * len(header)
    lines  = [header, sep]

    for strat in top_strats:
        sub = results_df[results_df["strategy"] == strat]
        def ev_at(ep):
            row = sub[sub["entry_price"] == ep]
            if row.empty:
                return 0.0, 0.0
            return row["ev_per_trade"].iloc[0], row["trades_per_day"].iloc[0]

        ev50, tpd50 = ev_at(0.50)
        ev55, tpd55 = ev_at(0.55)
        ev60, _     = ev_at(0.60)

        est_per_day = ev55 * stake * tpd55

        def fmt_ev(ev):
            s = f"+${ev*stake:.2f}" if ev >= 0 else f"-${abs(ev*stake):.2f}"
            return s.rjust(8)

        lines.append(
            f"{strat:<22} | {fmt_ev(ev50)} | {fmt_ev(ev55)} | {fmt_ev(ev60)} | "
            f"{tpd55:>9.1f} | "
            f"{('+$' if est_per_day >= 0 else '-$') + str(abs(round(est_per_day, 2))):>10}"
        )

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# MAIN
# ---------------------------------------------------------------------------

def main():
    print("=" * 65)
    print("AutoBTC Backtest v2")
    print(f"Run date: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}")
    print("=" * 65)

    # ---- Part 1: Fetch data ----
    print("\n[1] Fetching / updating data ...")
    fetch_bitstamp_data()
    fetch_binance_update()

    # ---- Load datasets ----
    print("\n[2] Loading datasets ...")
    datasets = {}
    for label, path in [
        ("binance_15m", BINANCE_15M),
        ("binance_5m",  BINANCE_5M),
        ("bitstamp_15m", BITSTAMP_15M),
        ("bitstamp_5m",  BITSTAMP_5M),
    ]:
        if path.exists():
            df = load_ohlcv(path)
            datasets[label] = df
            ts_range = (
                datetime.fromtimestamp(df["timestamp"].iloc[0], tz=timezone.utc).strftime("%Y-%m-%d"),
                datetime.fromtimestamp(df["timestamp"].iloc[-1], tz=timezone.utc).strftime("%Y-%m-%d"),
            )
            print(f"  {label:<15}: {len(df):>5} candles  {ts_range[0]} → {ts_range[1]}")
        else:
            print(f"  {label:<15}: FILE NOT FOUND ({path.name})")

    polymarket_outcomes = load_polymarket_outcomes()
    print(f"  Polymarket resolved markets: {len(polymarket_outcomes)}")

    # ---- Part 3-5: Run strategy grid ----
    all_results = []

    ENTRY_PRICES = [0.45, 0.50, 0.55, 0.60, 0.65]

    print("\n[3] Running strategy backtests ...")
    for ds_label, df in datasets.items():
        period_s = 900 if "15m" in ds_label else 300
        print(f"\n  Dataset: {ds_label} ({len(df)} candles, {period_s}s candles)")
        sigs = build_all_signals(df)
        res  = run_strategy_grid(sigs, df, period_s, ENTRY_PRICES)
        res.insert(0, "dataset", ds_label)
        all_results.append(res)

    results_df = pd.concat(all_results, ignore_index=True)

    # ---- ATR optimization ----
    print("\n[4] ATR range optimization (Binance 15m) ...")
    atr_df = atr_range_test(datasets["binance_15m"], candle_period_s=900)
    print(atr_df.to_string(index=False))

    # ---- Dual TF analysis ----
    print("\n[5] Dual-TF analysis (Binance 15m + 5m) ...")
    dual = dual_tf_analysis(datasets["binance_15m"], datasets["binance_5m"])
    print(f"  15m only : WR={dual['15m_only']['wr']:.1%}  N={dual['15m_only']['n']}")
    print(f"  5m only  : WR={dual['5m_only']['wr']:.1%}  N={dual['5m_only']['n']}")
    print(f"  Dual TF  : WR={dual['dual_tf']['wr']:.1%}  N={dual['dual_tf']['n']}")

    # ---- Summary table (binance_15m, entry=0.55) ----
    print("\n[6] Strategy summary — Binance 15m, entry@0.55 ...")
    summary = (
        results_df[
            (results_df["dataset"] == "binance_15m") &
            (results_df["entry_price"] == 0.55)
        ]
        .sort_values("ev_per_trade", ascending=False)
        [["strategy", "n", "wr", "ev_per_trade", "trades_per_day"]]
    )
    print(summary.to_string(index=False))

    # ---- EV simulation table ----
    print("\n[7] EV Simulation Table (Binance 15m, stake=$3) ...")
    bn15_results = results_df[results_df["dataset"] == "binance_15m"]
    ev_tbl = ev_table(bn15_results, top_n=5, stake=3.0)
    print(ev_tbl)

    # ---- Out-of-sample comparison (if Bitstamp available) ----
    print("\n[8] Out-of-sample validation (Bitstamp vs Binance) @ 15m, entry=0.55 ...")
    for ds in ["binance_15m", "bitstamp_15m"]:
        sub = results_df[
            (results_df["dataset"] == ds) &
            (results_df["entry_price"] == 0.55)
        ].sort_values("ev_per_trade", ascending=False).head(5)
        if not sub.empty:
            print(f"\n  {ds}:")
            print(sub[["strategy", "n", "wr", "ev_per_trade"]].to_string(index=False))

    # ---- Save CSV ----
    results_df.to_csv(RESULTS_CSV, index=False)
    print(f"\nSaved full results → {RESULTS_CSV}")

    # ---- Build markdown report ----
    _write_report(results_df, atr_df, dual, ev_tbl, datasets)

    print(f"Saved markdown report → {RESULTS_MD}")
    print("\nDone.")


def _df_to_md(df: pd.DataFrame) -> str:
    """Render a DataFrame as a Markdown table without tabulate."""
    cols = list(df.columns)
    # build string rows
    str_rows = [cols]
    for _, row in df.iterrows():
        str_rows.append([str(row[c]) for c in cols])
    # column widths
    widths = [max(len(r[i]) for r in str_rows) for i in range(len(cols))]
    def fmt_row(r):
        return "| " + " | ".join(r[i].ljust(widths[i]) for i in range(len(cols))) + " |"
    sep = "| " + " | ".join("-" * widths[i] for i in range(len(cols))) + " |"
    lines = [fmt_row(str_rows[0]), sep] + [fmt_row(r) for r in str_rows[1:]]
    return "\n".join(lines)


def _write_report(results_df: pd.DataFrame, atr_df: pd.DataFrame,
                  dual: dict, ev_tbl: str, datasets: dict):
    """Write comprehensive markdown report."""
    run_date = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    lines = [
        "# AutoBTC Backtest v2 — Comprehensive Report",
        f"_Generated: {run_date}_",
        "",
        "## Dataset Summary",
        "",
    ]

    for label, df in datasets.items():
        ts_start = datetime.fromtimestamp(df["timestamp"].iloc[0], tz=timezone.utc).strftime("%Y-%m-%d")
        ts_end   = datetime.fromtimestamp(df["timestamp"].iloc[-1], tz=timezone.utc).strftime("%Y-%m-%d")
        lines.append(f"- **{label}**: {len(df)} candles, {ts_start} → {ts_end}")

    lines += [
        "",
        "## Strategy Definitions",
        "",
        "| ID | Name | Description |",
        "|----|------|-------------|",
        "| A  | BB_STOCHRSI       | BB(20,2.25) + StochRSI <20/>80 — current baseline |",
        "| B  | SMA5_05           | Price vs SMA5, ±0.5% threshold |",
        "| C  | EMA5_05           | Price vs EMA5, ±0.5% |",
        "| D  | TEMA21_05         | Price vs TEMA21, ±0.5% |",
        "| E  | HMA14_05          | Price vs HMA14, ±0.5% |",
        "| F  | VWAP_05           | Price vs daily VWAP, ±0.5% |",
        "| G  | VWAP_03           | Price vs daily VWAP, ±0.3% |",
        "| H  | BB_STOCHRSI_VOL   | BB+StochRSI + volume spike (>1.3x MA20) |",
        "| I  | BB_STOCHRSI_VWAP  | BB+StochRSI AND correct side of VWAP |",
        "| J  | SMA5_BB_UNION     | SMA5_05 OR BB_STOCHRSI (either fires) |",
        "| K  | SMA5_EMA5_AGREE   | SMA5 AND EMA5 agree direction |",
        "| L  | TRIPLE_AGREE      | SMA5 + EMA5 + VWAP all agree |",
        "| M  | BB_LOOSE          | BB(20,2.0) + StochRSI (relaxed) |",
        "| N  | BB_LOOSE_SMA5     | BB(20,2.0) OR SMA5_05 (max trades) |",
        "| O  | ATR_FILTER        | BB_STOCHRSI, ATR filter 50-200 |",
        "",
        "## Backtest Results — Binance 15m (entry@0.55, fee=2%)",
        "",
    ]

    bn15_055 = (
        results_df[
            (results_df["dataset"] == "binance_15m") &
            (results_df["entry_price"] == 0.55)
        ]
        .sort_values("ev_per_trade", ascending=False)
        [["strategy", "n", "wins", "losses", "wr", "ev_per_trade", "trades_per_day"]]
    )
    lines.append(_df_to_md(bn15_055.reset_index(drop=True)))

    lines += [
        "",
        "## Backtest Results — Binance 5m (entry@0.55, fee=2%)",
        "",
    ]
    bn5_055 = (
        results_df[
            (results_df["dataset"] == "binance_5m") &
            (results_df["entry_price"] == 0.55)
        ]
        .sort_values("ev_per_trade", ascending=False)
        [["strategy", "n", "wins", "losses", "wr", "ev_per_trade", "trades_per_day"]]
    )
    lines.append(_df_to_md(bn5_055.reset_index(drop=True)))

    # Bitstamp (out-of-sample)
    if "bitstamp_15m" in results_df["dataset"].values:
        lines += [
            "",
            "## Out-of-Sample: Bitstamp 15m (entry@0.55)",
            "",
        ]
        bs15_055 = (
            results_df[
                (results_df["dataset"] == "bitstamp_15m") &
                (results_df["entry_price"] == 0.55)
            ]
            .sort_values("ev_per_trade", ascending=False)
            [["strategy", "n", "wins", "losses", "wr", "ev_per_trade", "trades_per_day"]]
        )
        lines.append(_df_to_md(bs15_055.reset_index(drop=True)))

    lines += [
        "",
        "## ATR Range Optimization (BB+StochRSI, Binance 15m)",
        "",
        _df_to_md(atr_df.reset_index(drop=True)),
        "",
        "## Dual-Timeframe Analysis (Binance BB+StochRSI)",
        "",
        f"| Mode       | WR      | N trades |",
        f"|------------|---------|----------|",
        f"| 15m only   | {dual['15m_only']['wr']:.1%}  | {dual['15m_only']['n']} |",
        f"| 5m only    | {dual['5m_only']['wr']:.1%}  | {dual['5m_only']['n']} |",
        f"| Dual TF    | {dual['dual_tf']['wr']:.1%}  | {dual['dual_tf']['n']} |",
        "",
        "Dual TF = 15m signal confirmed by 5m signal in same direction within same 15m window.",
        "",
        "## EV Simulation Table (Binance 15m, stake=$3 per trade)",
        "",
        "```",
        ev_tbl,
        "```",
        "",
        "## Entry Price EV Sensitivity (Top 3 strategies, Binance 15m)",
        "",
    ]

    # Entry price sensitivity table
    top3 = (
        results_df[
            (results_df["dataset"] == "binance_15m") &
            (results_df["entry_price"] == 0.55)
        ]
        .sort_values("ev_per_trade", ascending=False)
        ["strategy"]
        .head(3)
        .tolist()
    )

    ep_rows = []
    for ep in [0.45, 0.50, 0.55, 0.60, 0.65]:
        sub = results_df[
            (results_df["dataset"] == "binance_15m") &
            (results_df["entry_price"] == ep) &
            (results_df["strategy"].isin(top3))
        ][["strategy", "entry_price", "wr", "ev_per_trade", "n"]]
        ep_rows.append(sub)

    if ep_rows:
        ep_df = pd.concat(ep_rows).pivot_table(
            index="strategy", columns="entry_price", values="ev_per_trade"
        ).reset_index()
        ep_df.columns = [str(c) for c in ep_df.columns]
        ep_df = ep_df.round(4)
        lines.append(_df_to_md(ep_df.reset_index(drop=True)))

    lines += [
        "",
        "## Key Findings",
        "",
        "1. Signal logic uses `.shift(1)` — no lookahead bias.",
        "2. Outcome = next candle direction (close[t+1] vs close[t]).",
        "3. EV formula: `wr * (1-entry) - (1-wr) * entry - fee * entry` (fee=2%).",
        "4. Bitstamp data is out-of-sample validation (different exchange).",
        "5. Dual-TF confirmation filters for higher-conviction entries.",
        "",
    ]

    with open(RESULTS_MD, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


if __name__ == "__main__":
    main()
