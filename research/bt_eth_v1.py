"""
bt_eth_v1.py
============
Parameter grid backtest for ETH Polymarket mean-reversion strategy.

Data: eth_15m.json — 5000 candles (2026-02-16 → 2026-04-10)
Outcome: next-candle close moved in signal direction by >= 0.3% (binary)
Entry prices tested: [0.45, 0.50, 0.52, 0.55]
Fee: 2% of entry_price

NO asymmetric filter — ETH does not show the GARCH asymmetry that XRP has.
Symmetric thresholds for UP and DOWN signals.

Run from D:\\claude\\polybot:
    python research/bt_eth_v1.py
"""

import sys
sys.stdout.reconfigure(encoding="utf-8")

import json
import math
import numpy as np
import pandas as pd
from itertools import product
from pathlib import Path

BASE     = Path("D:/claude/polybot/research")
ETH_JSON = BASE / "eth_15m.json"

FEE_RATE      = 0.02
WIN_THRESHOLD = 0.003   # 0.3% move in signal direction = win
ENTRY_PRICES  = [0.45, 0.50, 0.52, 0.55]
MIN_TRADES    = 30


# ---------------------------------------------------------------------------
# DATA LOADING
# ---------------------------------------------------------------------------

def load_data(path: Path) -> pd.DataFrame:
    with open(path) as f:
        raw = json.load(f)
    df = pd.DataFrame(raw)
    if "ts" in df.columns:
        df["timestamp"] = (df["ts"] / 1000).astype(int)
    else:
        df["timestamp"] = df["timestamp"].astype(int)
    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = df[col].astype(float)
    df = df.sort_values("timestamp").reset_index(drop=True)
    df["hour_utc"] = pd.to_datetime(df["timestamp"], unit="s", utc=True).dt.hour
    return df


# ---------------------------------------------------------------------------
# INDICATORS
# ---------------------------------------------------------------------------

def calc_bb(close: pd.Series, period: int = 20, std_dev: float = 2.0):
    mid = close.rolling(period).mean()
    std = close.rolling(period).std(ddof=0)
    return mid + std_dev * std, mid, mid - std_dev * std


def calc_rsi_series(close: pd.Series, period: int = 14) -> pd.Series:
    delta    = close.diff()
    gain     = delta.clip(lower=0)
    loss     = (-delta).clip(lower=0)
    avg_gain = gain.rolling(period).mean()
    avg_loss = loss.rolling(period).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def calc_stochrsi_k(close: pd.Series, rsi_p: int = 14, stoch_p: int = 14,
                    k_p: int = 3) -> pd.Series:
    rsi     = calc_rsi_series(close, rsi_p)
    rsi_min = rsi.rolling(stoch_p).min()
    rsi_max = rsi.rolling(stoch_p).max()
    denom   = (rsi_max - rsi_min).replace(0, np.nan)
    stoch   = (rsi - rsi_min) / denom * 100
    return stoch.rolling(k_p).mean()


def calc_sma(close: pd.Series, n: int) -> pd.Series:
    return close.rolling(n).mean()


def calc_vol_ma(volume: pd.Series, n: int = 20) -> pd.Series:
    return volume.rolling(n).mean()


def calc_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    h  = df["high"]
    lo = df["low"]
    pc = df["close"].shift(1)
    tr = pd.concat([h - lo, (h - pc).abs(), (lo - pc).abs()], axis=1).max(axis=1)
    return tr.rolling(period).mean()


# ---------------------------------------------------------------------------
# OUTCOME
# ---------------------------------------------------------------------------

def calc_outcomes(df: pd.DataFrame) -> pd.Series:
    close      = df["close"]
    next_close = close.shift(-1)
    outcome    = pd.Series(0, index=df.index)
    outcome[next_close > close * (1 + WIN_THRESHOLD)] =  1
    outcome[next_close < close * (1 - WIN_THRESHOLD)] = -1
    return outcome


# ---------------------------------------------------------------------------
# BACKTEST ENGINE
# ---------------------------------------------------------------------------

def run_backtest(signals: pd.Series, outcomes: pd.Series,
                 entry_price: float = 0.50) -> dict:
    mask     = signals != 0
    sig_vals = signals[mask]
    out_vals = outcomes[mask]

    valid    = ~out_vals.isna() & (out_vals != 0)
    sig_vals = sig_vals[valid]
    out_vals = out_vals[valid]

    n = len(sig_vals)
    if n == 0:
        return {"n": 0, "wins": 0, "losses": 0, "wr": 0.0,
                "ev_per_trade": 0.0, "ev_total": 0.0, "entry_price": entry_price}

    wins    = int((sig_vals == out_vals).sum())
    losses  = n - wins
    wr      = wins / n
    fee     = FEE_RATE * entry_price
    ev      = wr * (1 - entry_price) - (1 - wr) * entry_price - fee

    return {
        "n": n, "wins": wins, "losses": losses,
        "wr": round(wr, 4),
        "ev_per_trade": round(ev, 5),
        "ev_total": round(ev * n, 3),
        "entry_price": entry_price,
    }


# ---------------------------------------------------------------------------
# SIGNAL BUILDER
# ---------------------------------------------------------------------------

def build_signals(
    df: pd.DataFrame,
    bb_std: float          = 2.0,
    stochrsi_os: int       = 30,
    stochrsi_ob: int       = 70,
    atr_min_pct: float     = 0.0008,
    vol_spike_mult: float  = 1.00,
    sma5_threshold: float  = 0.004,
    use_tema21_gate: bool  = False,
    use_session_filter: bool = False,
    use_triple_agree: bool = False,
) -> pd.Series:
    """
    BB+StochRSI mean-reversion signal — symmetric (no asymmetric DOWN filter).
    Signal at index i uses data[i-1] via shift(1).
    Returns +1 (UP), -1 (DOWN), 0 (no signal).
    """
    close  = df["close"]
    volume = df["volume"]

    bb_upper, bb_mid, bb_lower = calc_bb(close, 20, bb_std)
    stoch_k  = calc_stochrsi_k(close, 14, 14, 3)
    sma5     = calc_sma(close, 5)
    rsi14    = calc_rsi_series(close, 14)
    vol_ma   = calc_vol_ma(volume, 20)
    atr      = calc_atr(df, 14)
    atr_pct  = atr / close

    if use_tema21_gate:
        e1    = close.ewm(span=21, adjust=False).mean()
        e2    = e1.ewm(span=21, adjust=False).mean()
        e3    = e2.ewm(span=21, adjust=False).mean()
        tema21 = 3 * e1 - 3 * e2 + e3
    else:
        tema21 = None

    # Raw BB signals — symmetric
    bb_up_raw = (close <= bb_lower) & (stoch_k < stochrsi_os)
    bb_dn_raw = (close >= bb_upper) & (stoch_k > stochrsi_ob)

    vol_ok  = volume >= vol_ma * vol_spike_mult
    atr_ok  = atr_pct >= atr_min_pct

    sma5_dev    = (close - sma5) / sma5
    sma5_up_raw = sma5_dev < -sma5_threshold
    sma5_dn_raw = sma5_dev >  sma5_threshold

    rsi_up_raw = rsi14 < 30
    rsi_dn_raw = rsi14 > 70

    if use_session_filter:
        excluded_hours = {0, 1, 2, 13, 22, 23}
    else:
        excluded_hours = {13}
    hour_ok = ~df["hour_utc"].isin(excluded_hours)

    sig_up = bb_up_raw & vol_ok & atr_ok & hour_ok
    sig_dn = bb_dn_raw & vol_ok & atr_ok & hour_ok

    if use_tema21_gate and tema21 is not None:
        sig_up = sig_up & (close < tema21)
        sig_dn = sig_dn & (close > tema21)

    if use_triple_agree:
        up_count = bb_up_raw.astype(int) + sma5_up_raw.astype(int) + rsi_up_raw.astype(int)
        dn_count = bb_dn_raw.astype(int) + sma5_dn_raw.astype(int) + rsi_dn_raw.astype(int)
        sig_up   = sig_up & (up_count >= 2)
        sig_dn   = sig_dn & (dn_count >= 2)

    sig_raw          = pd.Series(0, index=df.index, dtype=int)
    sig_raw[sig_up]  =  1
    sig_raw[sig_dn]  = -1

    return sig_raw.shift(1).fillna(0).astype(int)


# ---------------------------------------------------------------------------
# GRID SEARCH
# ---------------------------------------------------------------------------

def grid_search_eth(df: pd.DataFrame) -> pd.DataFrame:
    """Full parameter grid for ETH (symmetric — no asym_down_k)."""
    outcomes = calc_outcomes(df)

    BB_STDS         = [1.8, 2.0, 2.2, 2.5]
    STOCHRSI_OS     = [25, 28, 30, 35]
    STOCHRSI_OB     = [65, 70, 72, 75]
    ATR_MIN_PCTS    = [0.0006, 0.0008, 0.0010, 0.0012]
    VOL_SPIKE_MULTS = [1.00, 1.02, 1.05, 1.10]
    SMA5_THRESHOLDS = [0.003, 0.004, 0.005]
    TEMA_GATES      = [False, True]
    SESSION_FILTERS = [False, True]
    TRIPLE_AGREES   = [False, True]

    total = (len(BB_STDS) * len(STOCHRSI_OS) * len(STOCHRSI_OB) *
             len(ATR_MIN_PCTS) * len(VOL_SPIKE_MULTS) * len(SMA5_THRESHOLDS) *
             len(TEMA_GATES) * len(SESSION_FILTERS) * len(TRIPLE_AGREES))
    print(f"  ETH: testing {total} param combos x {len(ENTRY_PRICES)} entry prices...")

    rows  = []
    count = 0
    for bb_std, os, ob, atr_pct, vol_mult, sma5_t, tema, sess, triple in product(
        BB_STDS, STOCHRSI_OS, STOCHRSI_OB, ATR_MIN_PCTS,
        VOL_SPIKE_MULTS, SMA5_THRESHOLDS, TEMA_GATES, SESSION_FILTERS, TRIPLE_AGREES
    ):
        count += 1
        if count % 1000 == 0:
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
        )

        for ep in ENTRY_PRICES:
            res = run_backtest(sig, outcomes, ep)
            if res["n"] >= MIN_TRADES:
                rows.append({
                    "asset": "ETH",
                    "bb_std": bb_std, "os": os, "ob": ob,
                    "atr_min_pct": atr_pct, "vol_mult": vol_mult,
                    "sma5_t": sma5_t,
                    "tema_gate": tema, "sess_filter": sess, "triple_agree": triple,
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

def print_top(df: pd.DataFrame, ep: float = 0.50, top_n: int = 20):
    sub = df[df["entry_price"] == ep].copy()
    if sub.empty:
        print(f"  No results for ETH @ ep={ep}")
        return
    sub = sub.sort_values("ev_per_trade", ascending=False).head(top_n)
    print(f"\n{'='*80}")
    print(f"  TOP {top_n} ETH params @ entry_price={ep} (min {MIN_TRADES} trades)")
    print(f"{'='*80}")
    cols = ["bb_std", "os", "ob", "atr_min_pct", "vol_mult", "sma5_t",
            "tema_gate", "sess_filter", "triple_agree",
            "n", "wr", "ev_per_trade", "ev_total"]
    print(sub[cols].to_string(index=False))


def analyze_feature_impact(df: pd.DataFrame, ep: float = 0.50):
    sub = df[df["entry_price"] == ep].copy()
    if sub.empty:
        return
    print(f"\n--- ETH Feature Impact @ ep={ep} ---")
    for feat, col in [("TEMA21 gate", "tema_gate"),
                      ("Session filter", "sess_filter"),
                      ("Triple agree", "triple_agree")]:
        g = sub.groupby(col)["ev_per_trade"].mean()
        if len(g) == 2:
            delta = g[True] - g[False]
            print(f"  {feat:20s}: OFF={g[False]:.5f}  ON={g[True]:.5f}  "
                  f"delta={delta:+.5f}  ({'HELPS' if delta > 0 else 'HURTS'})")


def pick_best_params(df: pd.DataFrame, ep: float = 0.50) -> dict:
    sub = df[df["entry_price"] == ep].copy()
    if sub.empty:
        return {}
    best = sub.sort_values("ev_per_trade", ascending=False).iloc[0]
    return best.to_dict()


# ---------------------------------------------------------------------------
# MAIN
# ---------------------------------------------------------------------------

def main():
    print("="*80)
    print("  bt_eth_v1.py — ETH Parameter Grid Backtest")
    print("="*80)

    print("\nLoading ETH data...")
    df_eth = load_data(ETH_JSON)
    print(f"  ETH: {len(df_eth)} candles")

    print("\n[ETH] Running grid search...")
    df_results = grid_search_eth(df_eth)
    print(f"  ETH: {len(df_results)} valid param/ep combos found")

    out_csv = BASE / "bt_eth_v1_results.csv"
    df_results.to_csv(out_csv, index=False)
    print(f"\nResults saved: {out_csv}")

    if df_results.empty:
        print("\nWARNING: No results found!")
        return

    # Top params at each entry price
    for ep in ENTRY_PRICES:
        print_top(df_results, ep=ep, top_n=10)

    analyze_feature_impact(df_results, ep=0.50)

    # Best params summary
    print("\n" + "="*80)
    print("  BEST PARAMS SUMMARY")
    print("="*80)
    for ep in [0.45, 0.50, 0.52, 0.55]:
        best = pick_best_params(df_results, ep=ep)
        if best:
            print(f"\n  ETH best @ ep={ep}:")
            for k, v in best.items():
                if k not in ("asset", "entry_price", "wins", "losses", "ev_total"):
                    print(f"    {k:20s} = {v}")

    # Direction analysis with best params @ ep=0.50
    print("\n" + "="*80)
    print("  SIGNAL DIRECTION ANALYSIS (best params @ ep=0.50)")
    print("="*80)
    best = pick_best_params(df_results, ep=0.50)
    if best:
        sig = build_signals(
            df_eth,
            bb_std=best["bb_std"],
            stochrsi_os=int(best["os"]),
            stochrsi_ob=int(best["ob"]),
            atr_min_pct=best["atr_min_pct"],
            vol_spike_mult=best["vol_mult"],
            sma5_threshold=best["sma5_t"],
            use_tema21_gate=bool(best["tema_gate"]),
            use_session_filter=bool(best["sess_filter"]),
            use_triple_agree=bool(best["triple_agree"]),
        )
        outcomes = calc_outcomes(df_eth)

        mask_up = sig ==  1
        n_up    = mask_up.sum()
        out_up  = outcomes[mask_up & (outcomes != 0)]
        wr_up   = (out_up == 1).sum() / len(out_up) if len(out_up) > 0 else 0.0

        mask_dn = sig == -1
        n_dn    = mask_dn.sum()
        out_dn  = outcomes[mask_dn & (outcomes != 0)]
        wr_dn   = (out_dn == -1).sum() / len(out_dn) if len(out_dn) > 0 else 0.0

        print(f"\n  ETH: UP signals={n_up} WR={wr_up:.4f} | "
              f"DOWN signals={n_dn} WR={wr_dn:.4f} | total={n_up+n_dn}")

    print("\nDone.")


if __name__ == "__main__":
    main()
