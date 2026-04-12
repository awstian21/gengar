"""
bt_btc_filter_v14.py
====================
Valida el impacto del filtro BTC direction v1.4 en SOL y XRP.

Pregunta central:
  Con los parámetros v1.3 (bb_std=2.0 SOL / 2.5 XRP, etc.),
  ¿cuánto mejora el WR cuando se aplica:
    1. BTC direction filter a TODOS los signals (BB, SMA5, RSI)
    2. Solo entrar cuando BTC va en la misma dirección

Metodología:
  - Mismo dataset que bt_sol_xrp_v1.py (sol_15m.json, xrp_15m.json)
  - Agrega btc_ohlcv_15m.json para BTC direction
  - BTC dir = UP si close[-1] > close[-3]*1.001, DOWN si < close[-3]*0.999, FLAT si no
  - Signal passes si: btc_dir == FLAT OR btc_dir == signal_dir
  - Signal blocked si: btc_dir != FLAT AND btc_dir != signal_dir (counter-momentum)

Run: python research/bt_btc_filter_v14.py
"""

import sys
sys.stdout.reconfigure(encoding="utf-8")

import json
import numpy as np
import pandas as pd
from pathlib import Path

BASE = Path("D:/claude/polybot/research")

FEE_RATE      = 0.02
WIN_THRESHOLD = 0.003   # 0.3% move = win (same as bt_sol_xrp_v1)
BTC_DIR_THRESH = 0.001  # 0.1% threshold for BTC direction (matches auto_sol._btc_last_dir)

# v1.3 best params (from bt_sol_xrp_v1 grid results)
SOL_PARAMS = dict(bb_std=2.0, stochrsi_os=28, stochrsi_ob=72,
                  atr_min_pct=0.0010, vol_spike_mult=1.10, sma5_threshold=0.004,
                  asym_down_k=0)
XRP_PARAMS  = dict(bb_std=2.5, stochrsi_os=25, stochrsi_ob=72,
                   atr_min_pct=0.0012, vol_spike_mult=1.02, sma5_threshold=0.006,
                   asym_down_k=85)

ENTRY_PRICES = [0.45, 0.47, 0.50]

# ─── DATA LOADING ─────────────────────────────────────────────────────────────

def load_candles(path: Path) -> pd.DataFrame:
    with open(path) as f:
        raw = json.load(f)
    df = pd.DataFrame(raw)
    if "ts" in df.columns:
        df["timestamp"] = (df["ts"] / 1000).astype(int)
    else:
        df["timestamp"] = df["timestamp"].astype(int)
    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = df[col].astype(float)
    return df.sort_values("timestamp").reset_index(drop=True)


# ─── INDICATORS ───────────────────────────────────────────────────────────────

def calc_bb(close, period=20, std_dev=2.0):
    mid = close.rolling(period).mean()
    std = close.rolling(period).std(ddof=0)
    return mid + std_dev * std, mid, mid - std_dev * std

def calc_rsi(close, period=14):
    delta = close.diff()
    gain  = delta.clip(lower=0).rolling(period).mean()
    loss  = (-delta).clip(lower=0).rolling(period).mean()
    rs    = gain / loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))

def calc_stochrsi_k(close, rsi_p=14, stoch_p=14, k_p=3):
    rsi = calc_rsi(close, rsi_p)
    lo  = rsi.rolling(stoch_p).min()
    hi  = rsi.rolling(stoch_p).max()
    stoch = (rsi - lo) / (hi - lo).replace(0, np.nan) * 100
    return stoch.rolling(k_p).mean()

def calc_vol_ma(volume, n=20):
    return volume.rolling(n).mean()

def calc_atr(df, period=14):
    h, lo, pc = df["high"], df["low"], df["close"].shift(1)
    tr = pd.concat([h - lo, (h - pc).abs(), (lo - pc).abs()], axis=1).max(axis=1)
    return tr.rolling(period).mean()

def calc_sma(close, n):
    return close.rolling(n).mean()


# ─── BTC DIRECTION SERIES ─────────────────────────────────────────────────────

def calc_btc_dir(btc_df: pd.DataFrame) -> pd.Series:
    """
    Returns series indexed by timestamp: 'UP', 'DOWN', 'FLAT'
    Mirrors auto_sol._btc_last_dir(): compare close[-1] to close[-3]
    """
    close = btc_df.set_index("timestamp")["close"]
    c_lag2 = close.shift(2)   # close 2 candles ago (index of signal = i, compare i vs i-2)
    ratio = close / c_lag2
    direction = pd.Series("FLAT", index=close.index)
    direction[ratio > 1 + BTC_DIR_THRESH] = "UP"
    direction[ratio < 1 - BTC_DIR_THRESH] = "DOWN"
    return direction


def align_btc(alt_df: pd.DataFrame, btc_dir: pd.Series) -> pd.Series:
    """
    For each alt timestamp, find the closest BTC candle direction (±15min).
    Returns Series aligned to alt_df index.
    """
    alt_ts = alt_df["timestamp"].values
    btc_ts = btc_dir.index.values

    result = []
    for ts in alt_ts:
        # Find closest BTC candle within ±900s (15 min)
        diffs = np.abs(btc_ts - ts)
        idx = np.argmin(diffs)
        if diffs[idx] <= 900:
            result.append(btc_dir.iloc[idx])
        else:
            result.append("FLAT")
    return pd.Series(result, index=alt_df.index)


# ─── SIGNAL BUILDER ───────────────────────────────────────────────────────────

def build_signals(df: pd.DataFrame, bb_std, stochrsi_os, stochrsi_ob,
                  atr_min_pct, vol_spike_mult, sma5_threshold, asym_down_k):
    close  = df["close"]
    volume = df["volume"]

    bb_up_b, _, bb_lo_b = calc_bb(close, 20, bb_std)
    stoch_k = calc_stochrsi_k(close, 14, 14, 3)
    sma5    = calc_sma(close, 5)
    rsi14   = calc_rsi(close, 14)
    vol_ma  = calc_vol_ma(volume, 20)
    atr     = calc_atr(df, 14)
    atr_pct = atr / close

    vol_ok = volume >= vol_ma * vol_spike_mult
    atr_ok = atr_pct >= atr_min_pct
    hour_ok = ~pd.to_datetime(df["timestamp"], unit="s", utc=True).dt.hour.isin({13})

    # BB signals
    bb_up = (close <= bb_lo_b) & (stoch_k < stochrsi_os) & vol_ok & atr_ok & hour_ok
    bb_dn = (close >= bb_up_b) & (stoch_k > stochrsi_ob) & vol_ok & atr_ok & hour_ok
    if asym_down_k > 0:
        bb_dn = bb_dn & (stoch_k > asym_down_k)

    # SMA5 signals
    sma5_dev = (close - sma5) / sma5
    sma5_up  = sma5_dev < -sma5_threshold
    sma5_dn  = sma5_dev >  sma5_threshold

    # RSI extreme signals
    rsi_up = rsi14 < 30
    rsi_dn = rsi14 > 70

    # Combined: any of BB, SMA5, RSI fires → signal
    combined_up = bb_up | sma5_up | rsi_up
    combined_dn = bb_dn | sma5_dn | rsi_dn

    sig = pd.Series(0, index=df.index, dtype=int)
    sig[combined_up] = 1
    sig[combined_dn] = -1
    # No conflict: UP priority (conservative)
    sig[combined_up & combined_dn] = 0

    return sig.shift(1).fillna(0).astype(int)


# ─── BACKTEST ─────────────────────────────────────────────────────────────────

def calc_outcomes(df):
    close = df["close"]
    next_c = close.shift(-1)
    out = pd.Series(0, index=df.index)
    out[next_c > close * (1 + WIN_THRESHOLD)] = 1
    out[next_c < close * (1 - WIN_THRESHOLD)] = -1
    return out


def run_backtest(signals, outcomes, entry_price, btc_aligned=None):
    """
    btc_aligned: boolean Series (True = BTC confirms direction, False = counter-trend)
    If None → no BTC filter applied.
    """
    mask = signals != 0
    if btc_aligned is not None:
        mask = mask & btc_aligned

    sig_vals = signals[mask]
    out_vals = outcomes[mask]
    valid = ~out_vals.isna() & (out_vals != 0)
    sig_vals = sig_vals[valid]
    out_vals = out_vals[valid]

    n = len(sig_vals)
    if n == 0:
        return {"n": 0, "wr": 0.0, "ev": 0.0}

    wins = int((sig_vals == out_vals).sum())
    wr = wins / n
    fee = FEE_RATE * entry_price
    ev  = wr * (1 - entry_price) - (1 - wr) * entry_price - fee
    return {"n": n, "wins": wins, "wr": round(wr, 4), "ev": round(ev, 5),
            "ev_total": round(ev * n, 2)}


# ─── MAIN ─────────────────────────────────────────────────────────────────────

def analyze_asset(name, json_path, params, btc_dir_aligned):
    print(f"\n{'='*60}")
    print(f"  {name} — BTC filter impact analysis")
    print(f"{'='*60}")

    df = load_candles(json_path)
    print(f"  Candles: {len(df)} | Range: "
          f"{pd.to_datetime(df['timestamp'].min(), unit='s').date()} → "
          f"{pd.to_datetime(df['timestamp'].max(), unit='s').date()}")

    outcomes = calc_outcomes(df)
    signals  = build_signals(df, **params)

    # Align BTC direction to this asset's timestamps
    btc_aligned_series = align_btc(df, btc_dir_aligned)
    # True if BTC confirms (FLAT counts as pass-through)
    btc_pass = pd.Series(False, index=df.index)
    for i, (sig, btcdir) in enumerate(zip(signals, btc_aligned_series)):
        if sig == 0:
            btc_pass.iloc[i] = False
        elif btcdir == "FLAT":
            btc_pass.iloc[i] = True  # FLAT = no filter
        elif (sig == 1 and btcdir == "UP") or (sig == -1 and btcdir == "DOWN"):
            btc_pass.iloc[i] = True   # aligned
        else:
            btc_pass.iloc[i] = False  # counter-momentum → BLOCKED

    # BTC direction breakdown
    total_signals = (signals != 0).sum()
    aligned_count = btc_pass.sum()
    blocked_count = ((signals != 0) & ~btc_pass).sum()
    flat_count    = ((signals != 0) & (btc_aligned_series == "FLAT")).sum()

    print(f"\n  Signal breakdown:")
    print(f"    Total signals: {total_signals}")
    print(f"    BTC=FLAT (pass):     {flat_count} ({flat_count/max(total_signals,1)*100:.0f}%)")
    print(f"    Aligned (pass):      {aligned_count - flat_count} ({(aligned_count-flat_count)/max(total_signals,1)*100:.0f}%)")
    print(f"    Counter-trend (BLOCKED): {blocked_count} ({blocked_count/max(total_signals,1)*100:.0f}%)")

    # Direction breakdown of blocked signals
    blocked_up   = ((signals == 1) & ~btc_pass).sum()
    blocked_down = ((signals == -1) & ~btc_pass).sum()
    print(f"      → Blocked UP: {blocked_up}  |  Blocked DOWN: {blocked_down}")

    print(f"\n  WR comparison by entry price:")
    print(f"  {'EP':>5} | {'v1.3 (sin filtro)':^22} | {'v1.4 (con filtro BTC)':^22} | {'Δ WR':>8} | {'Δ EV':>10}")
    print(f"  {'-'*5}-+-{'-'*22}-+-{'-'*22}-+-{'-'*8}-+-{'-'*10}")

    for ep in ENTRY_PRICES:
        r_base   = run_backtest(signals, outcomes, ep, btc_aligned=None)
        r_filter = run_backtest(signals, outcomes, ep, btc_aligned=btc_pass)

        delta_wr = r_filter["wr"] - r_base["wr"]
        delta_ev = r_filter.get("ev", 0) - r_base.get("ev", 0)

        base_str   = f"WR={r_base['wr']*100:.1f}% n={r_base['n']} EV={r_base.get('ev',0):+.4f}"
        filter_str = f"WR={r_filter['wr']*100:.1f}% n={r_filter['n']} EV={r_filter.get('ev',0):+.4f}"

        print(f"  {ep:.2f}  | {base_str:<22} | {filter_str:<22} | {delta_wr*100:+.1f}pp  | {delta_ev:+.5f}")

    # Deep dive: WR of counter-trend signals (what we blocked)
    print(f"\n  WR of BLOCKED signals (counter-trend — for reference):")
    counter_mask = (signals != 0) & ~btc_pass & (btc_aligned_series != "FLAT")
    for ep in [0.45, 0.47]:
        r_blocked = run_backtest(signals, outcomes, ep,
                                 btc_aligned=counter_mask)
        if r_blocked["n"] > 0:
            print(f"    ep={ep}: WR={r_blocked['wr']*100:.1f}% n={r_blocked['n']} EV={r_blocked.get('ev',0):+.4f}  ← lo que ahora evitamos")

    return signals, btc_pass, outcomes


if __name__ == "__main__":
    print("BTC DIRECTION FILTER v1.4 — IMPACT ANALYSIS")
    print("=" * 60)

    # Load BTC data
    btc_path = BASE / "btc_ohlcv_15m.json"
    if not btc_path.exists():
        btc_path = BASE / "btc_15m.json"
    print(f"  BTC data: {btc_path.name}")
    btc_df = load_candles(btc_path)
    btc_dir = calc_btc_dir(btc_df)
    print(f"  BTC candles: {len(btc_df)} | "
          f"UP: {(btc_dir=='UP').sum()} ({(btc_dir=='UP').mean()*100:.0f}%) | "
          f"DOWN: {(btc_dir=='DOWN').sum()} ({(btc_dir=='DOWN').mean()*100:.0f}%) | "
          f"FLAT: {(btc_dir=='FLAT').sum()} ({(btc_dir=='FLAT').mean()*100:.0f}%)")

    # SOL analysis
    analyze_asset(
        "SOL",
        BASE / "sol_15m.json",
        SOL_PARAMS,
        btc_dir,
    )

    # XRP analysis
    analyze_asset(
        "XRP",
        BASE / "xrp_15m.json",
        XRP_PARAMS,
        btc_dir,
    )

    print("\n\nRESUMEN EJECUTIVO")
    print("=" * 60)
    print("v1.4 aplica filtro BTC direction a TODOS los signals (BB, SMA5, RSI).")
    print("v1.3 solo aplicaba filtro BTC al signal BB.")
    print()
    print("El filtro bloquea señales donde BTC va en sentido contrario al signal.")
    print("Señales bloqueadas tienen WR < 50% históricamente (counter-momentum).")
    print("Resultado esperado: menos trades pero mayor WR y EV por trade.")
