"""
bt_altcoins_v2.py — Grid-search backtest for SOL, ETH, XRP mean-reversion strategies.

Loads parquet files, simulates current strategy signals, then grid-searches
additional filters to maximize win rate (adjusted for sample size).

Results saved to bt_altcoins_v2_results.json
"""

import sys
import io
import json
import math
import itertools
import logging
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    stream=sys.stdout
)
log = logging.getLogger(__name__)

OUT_DIR = Path("D:/claude/polybot/research")
RESULTS_PATH = OUT_DIR / "bt_altcoins_v2_results.json"

FEE_RATE = 0.02
STAKE = 10.0  # normalized stake

# ─── Asset Strategy Configs (current live params) ─────────────────────────

ASSET_CONFIGS = {
    "SOL": {
        "bb_std": 2.00,
        "stochrsi_os": 28,
        "stochrsi_ob": 72,
        "atr_min_pct": 0.0010,
        "vol_spike": 1.10,
        "sma5_threshold": 0.004,
        "excluded_hours": [0, 1, 9, 10, 18, 22, 23],
        "max_entry_price": 0.47,
        "asym_down_k": None,  # no asymmetry filter for SOL
    },
    "ETH": {
        "bb_std": 1.80,
        "stochrsi_os": 30,
        "stochrsi_ob": 75,
        "atr_min_pct": 0.0006,
        "vol_spike": 1.10,
        "sma5_threshold": 0.005,
        "excluded_hours": [6, 8, 10, 17, 20, 21],
        "max_entry_price": 0.52,
        "asym_down_k": None,
    },
    "XRP": {
        "bb_std": 2.50,
        "stochrsi_os": 25,
        "stochrsi_ob": 72,
        "atr_min_pct": 0.0012,
        "vol_spike": 1.02,
        "sma5_threshold": 0.006,
        "excluded_hours": [0, 5, 10, 11],
        "max_entry_price": 0.47,
        "asym_down_k": 85,  # DOWN signal only if K > 85
    },
}

# ─── Signal Generator ──────────────────────────────────────────────────────

def generate_signals(df: pd.DataFrame, cfg: dict, asset: str) -> pd.DataFrame:
    """
    Generate UP/DOWN signals based on current strategy parameters.
    Returns rows where signals fire (before additional grid filters).
    """
    # Only Binance rows for signal generation (primary source)
    if "source" in df.columns:
        df_b = df[df["source"] == "binance"].copy()
    else:
        df_b = df.copy()

    df_b = df_b.sort_values("ts_ms").reset_index(drop=True)

    # Base signal conditions
    excl = set(cfg["excluded_hours"])

    # Ensure required columns exist
    required = ["bb_upper", "bb_lower", "stochrsi_k", "atr_pct", "vol_ratio",
                "sma5_dev", "hour_utc", "close", "rsi14", "stochrsi_d", "bb_pct"]
    missing = [c for c in required if c not in df_b.columns]
    if missing:
        log.warning(f"Missing columns: {missing}")
        return pd.DataFrame()

    # Entry price simulation: use 0.50 as neutral assumption for backtest
    # (we don't filter by max_entry_price in the backtest — we analyze signal quality
    # independently. The live bot applies this filter at order time.)
    SIMULATED_EP = 0.50

    # UP signal: price <= BB_lower AND StochRSI_K < OS
    up_cond = (
        (df_b["close"] <= df_b["bb_lower"]) &
        (df_b["stochrsi_k"] < cfg["stochrsi_os"]) &
        (df_b["atr_pct"] >= cfg["atr_min_pct"]) &
        (df_b["vol_ratio"] >= cfg["vol_spike"]) &
        (df_b["sma5_dev"] >= cfg["sma5_threshold"]) &
        (~df_b["hour_utc"].isin(excl))
    )

    # DOWN signal: price >= BB_upper AND StochRSI_K > OB
    down_cond = (
        (df_b["close"] >= df_b["bb_upper"]) &
        (df_b["stochrsi_k"] > cfg["stochrsi_ob"]) &
        (df_b["atr_pct"] >= cfg["atr_min_pct"]) &
        (df_b["vol_ratio"] >= cfg["vol_spike"]) &
        (df_b["sma5_dev"] >= cfg["sma5_threshold"]) &
        (~df_b["hour_utc"].isin(excl))
    )

    # XRP asymmetry: DOWN only if StochRSI_K > 85
    if cfg.get("asym_down_k") is not None:
        down_cond = down_cond & (df_b["stochrsi_k"] > cfg["asym_down_k"])

    # Apply valid indicator data guard
    valid = (
        df_b["bb_upper"].notna() &
        df_b["stochrsi_k"].notna() &
        df_b["atr_pct"].notna() &
        df_b["vol_ratio"].notna() &
        df_b["sma5_dev"].notna() &
        df_b["rsi14"].notna()
    )
    up_cond   = up_cond   & valid
    down_cond = down_cond & valid

    # Compute next-candle outcome
    # Shift close by -1 to get next close
    df_b["next_close"] = df_b["close"].shift(-1)

    # Assign signals
    df_b["signal"] = None
    df_b.loc[up_cond,   "signal"] = "UP"
    df_b.loc[down_cond, "signal"] = "DOWN"
    # If both fire (unlikely), prefer UP
    df_b.loc[up_cond & down_cond, "signal"] = "UP"

    sigs = df_b[df_b["signal"].notna() & df_b["next_close"].notna()].copy()

    # Outcome
    sigs["outcome"] = "LOSS"
    up_win   = (sigs["signal"] == "UP")   & (sigs["next_close"] > sigs["close"])
    down_win = (sigs["signal"] == "DOWN") & (sigs["next_close"] < sigs["close"])
    sigs.loc[up_win | down_win, "outcome"] = "WIN"

    # PnL: with simulated ep=0.50
    ep = SIMULATED_EP
    pnl_win  = STAKE * (1.0 / ep - 1.0) * (1.0 - FEE_RATE)  # = 10*(2-1)*0.98 = 9.8
    pnl_loss = -STAKE
    sigs["pnl"] = np.where(sigs["outcome"] == "WIN", pnl_win, pnl_loss)

    log.info(f"  {asset} base signals: {len(sigs)} trades "
             f"(UP={len(sigs[sigs['signal']=='UP'])}, DOWN={len(sigs[sigs['signal']=='DOWN'])})")

    return sigs


# ─── WR Analysis Helpers ──────────────────────────────────────────────────

def compute_stats(sigs: pd.DataFrame) -> dict:
    """Compute WR, n, avg_pnl, sharpe, score."""
    n = len(sigs)
    if n == 0:
        return {"n": 0, "wr": 0.0, "avg_pnl": 0.0, "sharpe": 0.0, "score": 0.0}
    wins = (sigs["outcome"] == "WIN").sum()
    wr = wins / n
    avg_pnl = sigs["pnl"].mean()
    std_pnl = sigs["pnl"].std()
    sharpe = (avg_pnl / std_pnl * math.sqrt(n)) if std_pnl > 0 else 0.0
    # Score: WR * sqrt(n), adjusted for small samples
    score = wr * math.sqrt(n)
    return {"n": n, "wr": round(wr, 4), "avg_pnl": round(avg_pnl, 4),
            "sharpe": round(sharpe, 4), "score": round(score, 4)}


def hour_wr_analysis(sigs: pd.DataFrame) -> dict:
    """Per-hour WR analysis."""
    result = {}
    for h in range(24):
        sub = sigs[sigs["hour_utc"] == h]
        if len(sub) >= 3:
            wr = (sub["outcome"] == "WIN").mean()
            result[h] = {"n": len(sub), "wr": round(wr, 4)}
    return result


def dow_wr_analysis(sigs: pd.DataFrame) -> dict:
    """Per-day-of-week WR analysis."""
    days = {0: "Mon", 1: "Tue", 2: "Wed", 3: "Thu", 4: "Fri", 5: "Sat", 6: "Sun"}
    result = {}
    for d in range(7):
        sub = sigs[sigs["day_of_week"] == d]
        if len(sub) >= 3:
            wr = (sub["outcome"] == "WIN").mean()
            result[days[d]] = {"dow": d, "n": len(sub), "wr": round(wr, 4)}
    return result


# ─── Grid Search ──────────────────────────────────────────────────────────

def grid_search(sigs: pd.DataFrame, asset: str, cfg: dict) -> list[dict]:
    """
    Search over additional filter combinations to maximize WR*sqrt(n).
    Returns top 10 parameter combinations.
    """
    if len(sigs) == 0:
        return []

    # Grid parameters
    bb_pct_thresholds  = [0.0, 0.05, 0.10, 0.15]
    rsi_up_max_list    = [40, 45, 50, 55]    # for UP signals: RSI < threshold
    rsi_down_min_list  = [45, 50, 55, 60, 65]  # for DOWN signals: RSI > threshold
    vol_ratio_list     = [1.0, 1.05, 1.10, 1.15, 1.20, 1.25, 1.30]
    # StochRSI D confirmation: for UP, require K < D * factor (momentum building)
    stochrsi_d_confirm = [False, True]

    current_excl_hours = set(cfg["excluded_hours"])

    # Compute per-hour stats to find additional hours to exclude
    hw = hour_wr_analysis(sigs)
    bad_hours_candidates = [h for h, v in hw.items()
                            if v["wr"] < 0.48 and h not in current_excl_hours and v["n"] >= 5]

    # Day-of-week analysis
    dw = dow_wr_analysis(sigs)
    bad_days_candidates = [v["dow"] for d, v in dw.items()
                           if v["wr"] < 0.48 and v["n"] >= 5]
    # Consider subsets: no extra days, worst 1 day, worst 2 days
    bad_days_subsets = [set()]
    if bad_days_candidates:
        bad_days_sorted = sorted(bad_days_candidates,
                                  key=lambda d: dw[{0:"Mon",1:"Tue",2:"Wed",3:"Thu",4:"Fri",5:"Sat",6:"Sun"}[d]]["wr"])
        if len(bad_days_sorted) >= 1:
            bad_days_subsets.append({bad_days_sorted[0]})
        if len(bad_days_sorted) >= 2:
            bad_days_subsets.append({bad_days_sorted[0], bad_days_sorted[1]})

    # Additional hour exclusion subsets
    # sort by WR ascending, take worst 1 or worst 2
    bad_hours_sorted = sorted(bad_hours_candidates, key=lambda h: hw[h]["wr"])
    extra_hour_subsets = [set()]
    if len(bad_hours_sorted) >= 1:
        extra_hour_subsets.append({bad_hours_sorted[0]})
    if len(bad_hours_sorted) >= 2:
        extra_hour_subsets.append({bad_hours_sorted[0], bad_hours_sorted[1]})

    results = []

    total_combinations = (len(bb_pct_thresholds) * len(rsi_up_max_list) *
                          len(rsi_down_min_list) * len(vol_ratio_list) *
                          len(stochrsi_d_confirm) * len(bad_days_subsets) *
                          len(extra_hour_subsets))
    log.info(f"  Grid search: {total_combinations} combinations for {asset}")

    for (bb_pct_thr, rsi_up_max, rsi_down_min,
         vol_thr, d_confirm, bad_days, extra_hours) in itertools.product(
        bb_pct_thresholds, rsi_up_max_list, rsi_down_min_list,
        vol_ratio_list, stochrsi_d_confirm, bad_days_subsets, extra_hour_subsets
    ):
        filtered = sigs.copy()

        # BB pct threshold: UP must be in outer 0-bb_pct_thr (very low bb_pct)
        # DOWN must be in outer (1-bb_pct_thr)-1 (very high bb_pct)
        if bb_pct_thr > 0:
            up_bb   = (filtered["signal"] == "UP")   & (filtered["bb_pct"] <= bb_pct_thr)
            down_bb = (filtered["signal"] == "DOWN") & (filtered["bb_pct"] >= (1.0 - bb_pct_thr))
            other   = ~(filtered["signal"].isin(["UP", "DOWN"]))
            filtered = filtered[up_bb | down_bb | other]

        # RSI filter
        up_rsi_ok   = (filtered["signal"] == "UP")   & (filtered["rsi14"] < rsi_up_max)
        down_rsi_ok = (filtered["signal"] == "DOWN") & (filtered["rsi14"] > rsi_down_min)
        filtered = filtered[up_rsi_ok | down_rsi_ok]

        # Volume tightening
        if vol_thr > (cfg["vol_spike"] + 0.001):
            filtered = filtered[filtered["vol_ratio"] >= vol_thr]

        # StochRSI D confirmation
        if d_confirm:
            # For UP: K < D (K is below D, momentum has room to recover)
            up_d_ok   = (filtered["signal"] == "UP")   & (filtered["stochrsi_k"] < filtered["stochrsi_d"])
            # For DOWN: K > D (K is above D, overbought momentum confirmed)
            down_d_ok = (filtered["signal"] == "DOWN") & (filtered["stochrsi_k"] > filtered["stochrsi_d"])
            filtered  = filtered[up_d_ok | down_d_ok]

        # Additional hour exclusion
        if extra_hours:
            all_excl = current_excl_hours | extra_hours
            filtered = filtered[~filtered["hour_utc"].isin(all_excl)]

        # Day-of-week exclusion
        if bad_days:
            filtered = filtered[~filtered["day_of_week"].isin(bad_days)]

        stats = compute_stats(filtered)
        if stats["n"] < 5:
            continue

        params = {
            "bb_pct_thr": bb_pct_thr,
            "rsi_up_max": rsi_up_max,
            "rsi_down_min": rsi_down_min,
            "vol_ratio_thr": vol_thr,
            "stochrsi_d_confirm": d_confirm,
            "extra_excl_hours": sorted(list(extra_hours)),
            "excl_days": sorted(list(bad_days)),
        }
        results.append({**params, **stats})

    # Sort by score descending
    results.sort(key=lambda x: x["score"], reverse=True)
    return results[:10]


# ─── Main ─────────────────────────────────────────────────────────────────

def load_parquet(path: str) -> pd.DataFrame:
    """Load parquet file."""
    try:
        df = pd.read_parquet(path)
        log.info(f"Loaded {path}: {len(df)} rows")
        return df
    except Exception as e:
        log.error(f"Failed to load {path}: {e}")
        return pd.DataFrame()


def analyze_asset(asset: str) -> dict:
    """Full analysis pipeline for one asset."""
    log.info(f"\n{'='*60}")
    log.info(f"ANALYZING {asset}")
    log.info(f"{'='*60}")

    path_15m = str(OUT_DIR / f"{asset.lower()}_ohlcv_15m.parquet")
    df = load_parquet(path_15m)
    if df.empty:
        return {"error": f"No data for {asset}"}

    cfg = ASSET_CONFIGS[asset]

    # Generate base signals
    sigs = generate_signals(df, cfg, asset)
    if sigs.empty:
        return {"error": f"No signals for {asset}"}

    # Baseline stats
    baseline = compute_stats(sigs)
    log.info(f"  {asset} baseline: n={baseline['n']}, WR={baseline['wr']:.1%}, "
             f"avg_pnl=${baseline['avg_pnl']:.4f}, score={baseline['score']:.2f}")

    # Per-signal-type breakdown
    up_sigs   = sigs[sigs["signal"] == "UP"]
    down_sigs = sigs[sigs["signal"] == "DOWN"]
    up_stats   = compute_stats(up_sigs)
    down_stats = compute_stats(down_sigs)
    log.info(f"  UP signals:   n={up_stats['n']}, WR={up_stats['wr']:.1%}")
    log.info(f"  DOWN signals: n={down_stats['n']}, WR={down_stats['wr']:.1%}")

    # Hour-by-hour WR
    hw = hour_wr_analysis(sigs)
    hw_str = [(h, "{:.0%}(n={})".format(v["wr"], v["n"])) for h, v in sorted(hw.items())]
    log.info(f"  Hour WR (n>=5): {hw_str}")

    # Day-of-week WR
    dw = dow_wr_analysis(sigs)
    dw_str = [(d, "{:.0%}(n={})".format(v["wr"], v["n"])) for d, v in dw.items()]
    log.info(f"  DoW WR: {dw_str}")

    # Grid search
    top10 = grid_search(sigs, asset, cfg)
    if top10:
        best = top10[0]
        log.info(f"\n  {asset} BEST params: {best}")
        log.info(f"  WR improvement: {baseline['wr']:.1%} -> {best['wr']:.1%} "
                 f"(+{(best['wr']-baseline['wr'])*100:.1f}pp), n={best['n']}")

    return {
        "asset": asset,
        "baseline": baseline,
        "up_signals": up_stats,
        "down_signals": down_stats,
        "hour_wr": {str(k): v for k, v in hw.items()},
        "dow_wr": dw,
        "top10_grid": top10,
    }


def main():
    log.info("Starting bt_altcoins_v2.py backtest")

    # Verify parquet files exist
    for asset in ["SOL", "ETH", "XRP"]:
        p = OUT_DIR / f"{asset.lower()}_ohlcv_15m.parquet"
        if not p.exists():
            log.error(f"Missing: {p}")
            log.error("Run build_alt_parquet.py first!")
            sys.exit(1)

    all_results = {}

    for asset in ["SOL", "ETH", "XRP"]:
        result = analyze_asset(asset)
        all_results[asset] = result

    # Save results
    with open(RESULTS_PATH, "w", encoding="utf-8") as f:
        json.dump(all_results, f, indent=2, default=str)

    log.info(f"\nResults saved to {RESULTS_PATH}")

    # Print summary
    log.info("\n" + "="*60)
    log.info("SUMMARY")
    log.info("="*60)
    for asset, result in all_results.items():
        if "error" in result:
            log.info(f"{asset}: ERROR — {result['error']}")
            continue
        b = result["baseline"]
        t = result["top10_grid"]
        if t:
            best = t[0]
            log.info(
                f"{asset}: baseline WR={b['wr']:.1%}(n={b['n']}) "
                f"-> best WR={best['wr']:.1%}(n={best['n']}) "
                f"score={best['score']:.2f} | "
                f"rsi_up<{best['rsi_up_max']}, rsi_dn>{best['rsi_down_min']}, "
                f"vol>={best['vol_ratio_thr']}, bb_pct<={best['bb_pct_thr']}"
            )
        else:
            log.info(f"{asset}: baseline WR={b['wr']:.1%}(n={b['n']}), no improvements found")

    log.info("Done.")


if __name__ == "__main__":
    main()
