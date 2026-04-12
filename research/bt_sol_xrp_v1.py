"""
bt_sol_xrp_v1.py
================
Parameter grid backtest for SOL and XRP Polymarket mean-reversion strategy.

Data: Binance 15m OHLCV (sol_15m.json, xrp_15m.json) — 5000 candles each
Outcome: next-candle close moved in signal direction by >= 0.3% (binary)
Entry prices tested: [0.45, 0.50, 0.52, 0.55]
Fee: 2% of entry_price

Run from D:\\claude\\polybot:
    python research/bt_sol_xrp_v1.py
"""

import sys
sys.stdout.reconfigure(encoding="utf-8")

import json
import math
import numpy as np
import pandas as pd
from itertools import product
from pathlib import Path

BASE = Path("D:/claude/polybot/research")
SOL_JSON = BASE / "sol_15m.json"
XRP_JSON = BASE / "xrp_15m.json"

FEE_RATE = 0.02
WIN_THRESHOLD = 0.003  # 0.3% move in signal direction = win
ENTRY_PRICES = [0.45, 0.50, 0.52, 0.55]
MIN_TRADES = 30


# ---------------------------------------------------------------------------
# DATA LOADING
# ---------------------------------------------------------------------------

def load_data(path: Path) -> pd.DataFrame:
    with open(path) as f:
        raw = json.load(f)
    df = pd.DataFrame(raw)
    # Handle both 'ts' and 'timestamp' keys
    if "ts" in df.columns:
        df["timestamp"] = (df["ts"] / 1000).astype(int)  # ms -> s
    else:
        df["timestamp"] = df["timestamp"].astype(int)
    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = df[col].astype(float)
    df = df.sort_values("timestamp").reset_index(drop=True)
    # Add UTC hour column
    df["hour_utc"] = pd.to_datetime(df["timestamp"], unit="s", utc=True).dt.hour
    return df


# ---------------------------------------------------------------------------
# INDICATOR CALCULATIONS (pandas-vectorized, no lookahead via shift)
# ---------------------------------------------------------------------------

def calc_bb(close: pd.Series, period: int = 20, std_dev: float = 2.0):
    mid = close.rolling(period).mean()
    std = close.rolling(period).std(ddof=0)
    return mid + std_dev * std, mid, mid - std_dev * std


def calc_rsi_series(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = (-delta).clip(lower=0)
    avg_gain = gain.rolling(period).mean()
    avg_loss = loss.rolling(period).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def calc_stochrsi_k(close: pd.Series, rsi_p: int = 14, stoch_p: int = 14, k_p: int = 3) -> pd.Series:
    rsi = calc_rsi_series(close, rsi_p)
    rsi_min = rsi.rolling(stoch_p).min()
    rsi_max = rsi.rolling(stoch_p).max()
    denom = (rsi_max - rsi_min).replace(0, np.nan)
    stoch = (rsi - rsi_min) / denom * 100
    return stoch.rolling(k_p).mean()


def calc_sma(close: pd.Series, n: int) -> pd.Series:
    return close.rolling(n).mean()


def calc_ema(close: pd.Series, n: int) -> pd.Series:
    return close.ewm(span=n, adjust=False).mean()


def calc_tema(close: pd.Series, n: int) -> pd.Series:
    e1 = calc_ema(close, n)
    e2 = calc_ema(e1, n)
    e3 = calc_ema(e2, n)
    return 3 * e1 - 3 * e2 + e3


def calc_vol_ma(volume: pd.Series, n: int = 20) -> pd.Series:
    return volume.rolling(n).mean()


def calc_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    h = df["high"]
    lo = df["low"]
    pc = df["close"].shift(1)
    tr = pd.concat([h - lo, (h - pc).abs(), (lo - pc).abs()], axis=1).max(axis=1)
    return tr.rolling(period).mean()


# ---------------------------------------------------------------------------
# OUTCOME CALCULATION
# ---------------------------------------------------------------------------

def calc_outcomes(df: pd.DataFrame) -> pd.Series:
    """
    For each candle i: direction = sign(close[i+1] - close[i]).
    outcome[i] = +1 if close[i+1] > close[i]*1.003, -1 if < close[i]*0.997, 0 otherwise.
    Shifted: outcome at index i reflects what happens AFTER candle i closes.
    """
    close = df["close"]
    next_close = close.shift(-1)
    outcome = pd.Series(0, index=df.index)
    outcome[next_close > close * (1 + WIN_THRESHOLD)] = 1
    outcome[next_close < close * (1 - WIN_THRESHOLD)] = -1
    return outcome


# ---------------------------------------------------------------------------
# BACKTEST ENGINE
# ---------------------------------------------------------------------------

def run_backtest(
    signals: pd.Series,       # +1 = UP signal, -1 = DOWN signal, 0 = no signal
    outcomes: pd.Series,      # +1 = price went up, -1 = went down
    entry_price: float = 0.50,
) -> dict:
    """
    For each signal, check if outcome matches direction.
    Win: signal direction == outcome (both +1 or both -1).
    EV = wr*(1-entry) - (1-wr)*entry - fee*entry
    """
    mask = signals != 0
    sig_vals = signals[mask]
    out_vals = outcomes[mask]

    # Drop last row where outcome is NaN (no next candle)
    valid = ~out_vals.isna() & (out_vals != 0)
    sig_vals = sig_vals[valid]
    out_vals = out_vals[valid]

    n = len(sig_vals)
    if n == 0:
        return {"n": 0, "wins": 0, "losses": 0, "wr": 0.0,
                "ev_per_trade": 0.0, "ev_total": 0.0, "entry_price": entry_price}

    wins = int((sig_vals == out_vals).sum())
    losses = n - wins
    wr = wins / n
    fee = FEE_RATE * entry_price
    ev = wr * (1 - entry_price) - (1 - wr) * entry_price - fee

    return {
        "n": n, "wins": wins, "losses": losses,
        "wr": round(wr, 4),
        "ev_per_trade": round(ev, 5),
        "ev_total": round(ev * n, 3),
        "entry_price": entry_price,
    }


# ---------------------------------------------------------------------------
# SIGNAL BUILDER — all params configurable
# ---------------------------------------------------------------------------

def build_signals(
    df: pd.DataFrame,
    bb_std: float = 2.3,
    stochrsi_os: int = 28,
    stochrsi_ob: int = 72,
    atr_min_pct: float = 0.0015,
    vol_spike_mult: float = 1.05,
    sma5_threshold: float = 0.005,
    use_tema21_gate: bool = False,
    use_session_filter: bool = False,
    use_triple_agree: bool = False,
    asym_down_k: int = 85,          # XRP only — min K for DOWN signals; 0 = disabled
) -> pd.Series:
    """
    Build BB+StochRSI mean-reversion signal series.
    Signal is generated on the CLOSED candle (uses data[i-1]) via shift(1).
    Returns +1 (UP), -1 (DOWN), 0 (no signal).
    """
    close = df["close"]
    volume = df["volume"]

    # --- Indicators (computed on all data, shift applied last) ---
    bb_upper, bb_mid, bb_lower = calc_bb(close, 20, bb_std)
    stoch_k = calc_stochrsi_k(close, 14, 14, 3)
    sma5 = calc_sma(close, 5)
    rsi14 = calc_rsi_series(close, 14)
    vol_ma = calc_vol_ma(volume, 20)
    atr = calc_atr(df, 14)
    atr_pct = atr / close

    # TEMA21 gate (optional)
    tema21 = calc_tema(close, 21) if use_tema21_gate else None

    # --- Raw BB signal ---
    bb_up_raw = (close <= bb_lower) & (stoch_k < stochrsi_os)
    bb_dn_raw = (close >= bb_upper) & (stoch_k > stochrsi_ob)

    # Asymmetric DOWN filter (XRP: only allow DOWN if K > asym_down_k)
    if asym_down_k > 0:
        bb_dn_raw = bb_dn_raw & (stoch_k > asym_down_k)

    # Volume filter
    vol_ok = volume >= vol_ma * vol_spike_mult

    # ATR filter
    atr_ok = atr_pct >= atr_min_pct

    # SMA5 signal
    sma5_dev = (close - sma5) / sma5
    sma5_up_raw = sma5_dev < -sma5_threshold
    sma5_dn_raw = sma5_dev > sma5_threshold

    # RSI extremes
    rsi_up_raw = rsi14 < 30
    rsi_dn_raw = rsi14 > 70

    # --- Session filter ---
    if use_session_filter:
        excluded_hours = {0, 1, 2, 13, 22, 23}
        hour_ok = ~df["hour_utc"].isin(excluded_hours)
    else:
        excluded_hours = {13}
        hour_ok = ~df["hour_utc"].isin(excluded_hours)

    # --- Core signal (BB + vol + ATR + hour) ---
    sig_up = bb_up_raw & vol_ok & atr_ok & hour_ok
    sig_dn = bb_dn_raw & vol_ok & atr_ok & hour_ok

    # --- TEMA21 gate ---
    if use_tema21_gate and tema21 is not None:
        sig_up = sig_up & (close < tema21)   # UP only if price below TEMA21
        sig_dn = sig_dn & (close > tema21)   # DOWN only if price above TEMA21

    # --- Triple-agree boost (require 2+ of BB, SMA5, RSI agree) ---
    if use_triple_agree:
        # Count agreements in UP direction
        up_count = bb_up_raw.astype(int) + sma5_up_raw.astype(int) + rsi_up_raw.astype(int)
        dn_count = bb_dn_raw.astype(int) + sma5_dn_raw.astype(int) + rsi_dn_raw.astype(int)
        sig_up = sig_up & (up_count >= 2)
        sig_dn = sig_dn & (dn_count >= 2)

    # --- Compose final signal ---
    sig_raw = pd.Series(0, index=df.index, dtype=int)
    sig_raw[sig_up] = 1
    sig_raw[sig_dn] = -1

    # Shift by 1 to avoid lookahead (signal at i uses data from i-1)
    return sig_raw.shift(1).fillna(0).astype(int)


# ---------------------------------------------------------------------------
# GRID SEARCH
# ---------------------------------------------------------------------------

def grid_search_sol(df: pd.DataFrame) -> pd.DataFrame:
    """Full parameter grid for SOL."""
    outcomes = calc_outcomes(df)

    BB_STDS         = [2.0, 2.2, 2.3, 2.5]
    STOCHRSI_OS     = [25, 28, 30]
    STOCHRSI_OB     = [70, 72, 75]
    ATR_MIN_PCTS    = [0.0010, 0.0015, 0.0020]
    VOL_SPIKE_MULTS = [1.00, 1.02, 1.05, 1.10]
    SMA5_THRESHOLDS = [0.004, 0.005, 0.006]
    TEMA_GATES      = [False, True]
    SESSION_FILTERS = [False, True]
    TRIPLE_AGREES   = [False, True]

    total = (len(BB_STDS) * len(STOCHRSI_OS) * len(STOCHRSI_OB) *
             len(ATR_MIN_PCTS) * len(VOL_SPIKE_MULTS) * len(SMA5_THRESHOLDS) *
             len(TEMA_GATES) * len(SESSION_FILTERS) * len(TRIPLE_AGREES))
    print(f"  SOL: testing {total} param combos x {len(ENTRY_PRICES)} entry prices...")

    rows = []
    count = 0
    for bb_std, os, ob, atr_pct, vol_mult, sma5_t, tema, sess, triple in product(
        BB_STDS, STOCHRSI_OS, STOCHRSI_OB, ATR_MIN_PCTS,
        VOL_SPIKE_MULTS, SMA5_THRESHOLDS, TEMA_GATES, SESSION_FILTERS, TRIPLE_AGREES
    ):
        count += 1
        if count % 500 == 0:
            print(f"    ... {count}/{total}")

        sig = build_signals(
            df,
            bb_std=bb_std,
            stochrsi_os=os,
            stochrsi_ob=ob,
            atr_min_pct=atr_pct,
            vol_spike_mult=vol_mult,
            sma5_threshold=sma5_t,
            use_tema21_gate=tema,
            use_session_filter=sess,
            use_triple_agree=triple,
            asym_down_k=0,  # SOL: no asymmetric filter
        )

        for ep in ENTRY_PRICES:
            res = run_backtest(sig, outcomes, ep)
            if res["n"] >= MIN_TRADES:
                rows.append({
                    "asset": "SOL",
                    "bb_std": bb_std, "os": os, "ob": ob,
                    "atr_min_pct": atr_pct, "vol_mult": vol_mult,
                    "sma5_t": sma5_t,
                    "tema_gate": tema, "sess_filter": sess, "triple_agree": triple,
                    "asym_down_k": 0,
                    "entry_price": ep,
                    "n": res["n"], "wins": res["wins"], "losses": res["losses"],
                    "wr": res["wr"],
                    "ev_per_trade": res["ev_per_trade"],
                    "ev_total": res["ev_total"],
                })

    return pd.DataFrame(rows)


def grid_search_xrp(df: pd.DataFrame) -> pd.DataFrame:
    """Full parameter grid for XRP (includes asym_down_k)."""
    outcomes = calc_outcomes(df)

    BB_STDS         = [2.0, 2.2, 2.3, 2.5]
    STOCHRSI_OS     = [25, 28, 30]
    STOCHRSI_OB     = [70, 72, 75]
    ATR_MIN_PCTS    = [0.0008, 0.0012, 0.0015]
    VOL_SPIKE_MULTS = [1.00, 1.02, 1.05, 1.10]
    SMA5_THRESHOLDS = [0.004, 0.005, 0.006]
    TEMA_GATES      = [False, True]
    SESSION_FILTERS = [False, True]
    TRIPLE_AGREES   = [False, True]
    ASYM_DOWN_KS    = [72, 78, 80, 85]

    total = (len(BB_STDS) * len(STOCHRSI_OS) * len(STOCHRSI_OB) *
             len(ATR_MIN_PCTS) * len(VOL_SPIKE_MULTS) * len(SMA5_THRESHOLDS) *
             len(TEMA_GATES) * len(SESSION_FILTERS) * len(TRIPLE_AGREES) *
             len(ASYM_DOWN_KS))
    print(f"  XRP: testing {total} param combos x {len(ENTRY_PRICES)} entry prices...")

    rows = []
    count = 0
    for bb_std, os, ob, atr_pct, vol_mult, sma5_t, tema, sess, triple, asym_k in product(
        BB_STDS, STOCHRSI_OS, STOCHRSI_OB, ATR_MIN_PCTS,
        VOL_SPIKE_MULTS, SMA5_THRESHOLDS, TEMA_GATES, SESSION_FILTERS, TRIPLE_AGREES,
        ASYM_DOWN_KS
    ):
        count += 1
        if count % 2000 == 0:
            print(f"    ... {count}/{total}")

        sig = build_signals(
            df,
            bb_std=bb_std,
            stochrsi_os=os,
            stochrsi_ob=ob,
            atr_min_pct=atr_pct,
            vol_spike_mult=vol_mult,
            sma5_threshold=sma5_t,
            use_tema21_gate=tema,
            use_session_filter=sess,
            use_triple_agree=triple,
            asym_down_k=asym_k,
        )

        for ep in ENTRY_PRICES:
            res = run_backtest(sig, outcomes, ep)
            if res["n"] >= MIN_TRADES:
                rows.append({
                    "asset": "XRP",
                    "bb_std": bb_std, "os": os, "ob": ob,
                    "atr_min_pct": atr_pct, "vol_mult": vol_mult,
                    "sma5_t": sma5_t,
                    "tema_gate": tema, "sess_filter": sess, "triple_agree": triple,
                    "asym_down_k": asym_k,
                    "entry_price": ep,
                    "n": res["n"], "wins": res["wins"], "losses": res["losses"],
                    "wr": res["wr"],
                    "ev_per_trade": res["ev_per_trade"],
                    "ev_total": res["ev_total"],
                })

    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# ANALYSIS
# ---------------------------------------------------------------------------

def print_top(df: pd.DataFrame, asset: str, ep: float = 0.50, top_n: int = 20):
    """Print top combos by EV at a given entry price."""
    sub = df[(df["asset"] == asset) & (df["entry_price"] == ep)].copy()
    if sub.empty:
        print(f"  No results for {asset} @ ep={ep}")
        return
    sub = sub.sort_values("ev_per_trade", ascending=False).head(top_n)
    print(f"\n{'='*80}")
    print(f"  TOP {top_n} {asset} params @ entry_price={ep} (min {MIN_TRADES} trades)")
    print(f"{'='*80}")
    cols = ["bb_std", "os", "ob", "atr_min_pct", "vol_mult", "sma5_t",
            "tema_gate", "sess_filter", "triple_agree", "asym_down_k",
            "n", "wr", "ev_per_trade", "ev_total"]
    if asset == "SOL":
        cols = [c for c in cols if c != "asym_down_k"]
    print(sub[cols].to_string(index=False))


def analyze_feature_impact(df: pd.DataFrame, asset: str, ep: float = 0.50):
    """Show marginal impact of TEMA gate, session filter, triple-agree."""
    sub = df[(df["asset"] == asset) & (df["entry_price"] == ep)].copy()
    if sub.empty:
        return

    print(f"\n--- {asset} Feature Impact @ ep={ep} ---")
    for feat, col in [("TEMA21 gate", "tema_gate"),
                      ("Session filter", "sess_filter"),
                      ("Triple agree", "triple_agree")]:
        g = sub.groupby(col)["ev_per_trade"].mean()
        if len(g) == 2:
            delta = g[True] - g[False]
            print(f"  {feat:20s}: OFF={g[False]:.5f}  ON={g[True]:.5f}  delta={delta:+.5f}"
                  f"  ({'HELPS' if delta > 0 else 'HURTS'})")


def pick_best_params(df: pd.DataFrame, asset: str, ep: float = 0.50) -> dict:
    """Return the single best param combo for an asset at given entry_price."""
    sub = df[(df["asset"] == asset) & (df["entry_price"] == ep)].copy()
    if sub.empty:
        return {}
    best = sub.sort_values("ev_per_trade", ascending=False).iloc[0]
    return best.to_dict()


def compare_vs_baseline(df: pd.DataFrame, asset: str, ep: float = 0.50):
    """Compare best new params vs current production params (baseline)."""
    sub = df[(df["asset"] == asset) & (df["entry_price"] == ep)].copy()
    if sub.empty:
        return

    # Current production params (v1.2)
    if asset == "SOL":
        base = sub[
            (sub["bb_std"] == 2.3) & (sub["os"] == 28) & (sub["ob"] == 72) &
            (sub["atr_min_pct"] == 0.0015) & (sub["vol_mult"] == 1.05) &
            (sub["sma5_t"] == 0.005) &
            (~sub["tema_gate"]) & (~sub["sess_filter"]) & (~sub["triple_agree"])
        ]
    else:  # XRP
        base = sub[
            (sub["bb_std"] == 2.3) & (sub["os"] == 30) & (sub["ob"] == 72) &
            (sub["atr_min_pct"] == 0.0012) & (sub["vol_mult"] == 1.00) &
            (sub["sma5_t"] == 0.005) &
            (~sub["tema_gate"]) & (~sub["sess_filter"]) & (~sub["triple_agree"]) &
            (sub["asym_down_k"] == 85)
        ]

    best = sub.sort_values("ev_per_trade", ascending=False).iloc[0]

    print(f"\n--- {asset} @ ep={ep}: Baseline vs Best ---")
    if not base.empty:
        b = base.iloc[0]
        print(f"  Baseline: n={b['n']}, WR={b['wr']:.4f}, EV={b['ev_per_trade']:.5f}")
    else:
        print(f"  Baseline: (not in grid or < {MIN_TRADES} trades)")
    print(f"  Best:     n={best['n']}, WR={best['wr']:.4f}, EV={best['ev_per_trade']:.5f}")
    if not base.empty:
        print(f"  Delta WR: {best['wr'] - b['wr']:+.4f}  Delta EV: {best['ev_per_trade'] - b['ev_per_trade']:+.5f}")


# ---------------------------------------------------------------------------
# MAIN
# ---------------------------------------------------------------------------

def main():
    print("="*80)
    print("  bt_sol_xrp_v1.py — Parameter Grid Backtest")
    print("="*80)

    # Load data
    print("\nLoading data...")
    df_sol = load_data(SOL_JSON)
    df_xrp = load_data(XRP_JSON)
    print(f"  SOL: {len(df_sol)} candles")
    print(f"  XRP: {len(df_xrp)} candles")

    # --- SOL Grid ---
    print("\n[SOL] Running grid search...")
    df_sol_results = grid_search_sol(df_sol)
    print(f"  SOL: {len(df_sol_results)} valid param/ep combos found")

    # --- XRP Grid ---
    print("\n[XRP] Running grid search...")
    df_xrp_results = grid_search_xrp(df_xrp)
    print(f"  XRP: {len(df_xrp_results)} valid param/ep combos found")

    # Combine and save
    all_results = pd.concat([df_sol_results, df_xrp_results], ignore_index=True)
    out_csv = BASE / "bt_sol_xrp_v1_results.csv"
    all_results.to_csv(out_csv, index=False)
    print(f"\nResults saved: {out_csv}")

    # --- Analysis ---
    for asset, df_r in [("SOL", df_sol_results), ("XRP", df_xrp_results)]:
        if df_r.empty:
            print(f"\nWARNING: No results for {asset}")
            continue

        print_top(df_r, asset, ep=0.50, top_n=20)
        analyze_feature_impact(df_r, asset, ep=0.50)
        compare_vs_baseline(df_r, asset, ep=0.50)

    # --- Best params summary ---
    print("\n" + "="*80)
    print("  BEST PARAMS SUMMARY")
    print("="*80)
    for asset, df_r in [("SOL", df_sol_results), ("XRP", df_xrp_results)]:
        best = pick_best_params(df_r, asset, ep=0.50)
        if best:
            print(f"\n  {asset} best @ ep=0.50:")
            for k, v in best.items():
                if k not in ("asset", "entry_price", "wins", "losses", "ev_total"):
                    print(f"    {k:20s} = {v}")

    # --- Extra: show WR breakdown by direction ---
    print("\n" + "="*80)
    print("  SIGNAL DIRECTION ANALYSIS (best params @ ep=0.50)")
    print("="*80)
    for asset, df_asset, df_r in [
        ("SOL", df_sol, df_sol_results),
        ("XRP", df_xrp, df_xrp_results),
    ]:
        if df_r.empty:
            continue
        best = pick_best_params(df_r, asset, ep=0.50)
        if not best:
            continue

        sig = build_signals(
            df_asset,
            bb_std=best["bb_std"],
            stochrsi_os=int(best["os"]),
            stochrsi_ob=int(best["ob"]),
            atr_min_pct=best["atr_min_pct"],
            vol_spike_mult=best["vol_mult"],
            sma5_threshold=best["sma5_t"],
            use_tema21_gate=bool(best["tema_gate"]),
            use_session_filter=bool(best["sess_filter"]),
            use_triple_agree=bool(best["triple_agree"]),
            asym_down_k=int(best["asym_down_k"]),
        )
        outcomes = calc_outcomes(df_asset)

        # UP signals
        mask_up = sig == 1
        n_up = mask_up.sum()
        out_up = outcomes[mask_up & (outcomes != 0)]
        wr_up = (out_up == 1).sum() / len(out_up) if len(out_up) > 0 else 0.0

        # DOWN signals
        mask_dn = sig == -1
        n_dn = mask_dn.sum()
        out_dn = outcomes[mask_dn & (outcomes != 0)]
        wr_dn = (out_dn == -1).sum() / len(out_dn) if len(out_dn) > 0 else 0.0

        print(f"\n  {asset}: UP signals={n_up} WR={wr_up:.4f} | "
              f"DOWN signals={n_dn} WR={wr_dn:.4f} | total={n_up+n_dn}")

    print("\nDone.")


if __name__ == "__main__":
    main()
