"""
Backtest: Intraday Momentum Strategy on Gold (GC=F) for Polymarket Up/Down.

Strategy: If GC=F return vs previous close is > X% at 11AM ET → buy UP token.
          If < -X% → buy DOWN token.
          WIN = direction was correct at end of day.

Compares against auto_stocks thresholds (QQQ: 0.5%, WR=95%).
"""

import sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import numpy as np
import pandas as pd
import yfinance as yf
from datetime import datetime, timezone

TICKER       = "GC=F"
PERIOD       = "2y"
INTERVAL     = "1h"
SIGNAL_HOUR  = 11          # 11AM ET
THRESHOLDS   = [0.003, 0.005, 0.008, 0.010, 0.015]  # 0.3%, 0.5%, 0.8%, 1.0%, 1.5%
BREAKEVEN_WR = 0.561       # Polymarket break-even (56.1%)
Z_THRESHOLD  = 2.0         # Statistical significance

print("=" * 65)
print(f"  Gold (GC=F) Intraday Momentum Backtest")
print(f"  Strategy: 11AM ET signal vs prev close → UP/DOWN Polymarket")
print(f"  Period: {PERIOD} | Interval: {INTERVAL}")
print("=" * 65)

# ── Download Data ─────────────────────────────────────────────────────────────
print(f"\nDownloading {TICKER} {PERIOD} {INTERVAL} data...")
raw = yf.download(TICKER, period=PERIOD, interval=INTERVAL,
                  auto_adjust=True, progress=False)

if isinstance(raw.columns, pd.MultiIndex):
    raw.columns = raw.columns.droplevel(1)

if len(raw) < 20:
    print("ERROR: Not enough data downloaded.")
    sys.exit(1)

# Convert to ET timezone
if raw.index.tz is None:
    raw.index = raw.index.tz_localize("UTC")
raw.index = raw.index.tz_convert("America/New_York")

raw["date"] = raw.index.date
raw["hour"] = raw.index.hour

trading_days = sorted(raw["date"].unique())
print(f"Total bars: {len(raw)} | Trading days: {len(trading_days)}")
print(f"Date range: {trading_days[0]} to {trading_days[-1]}")

# ── Build Per-Day Dataset ─────────────────────────────────────────────────────
records = []

for i in range(1, len(trading_days)):
    today    = trading_days[i]
    prev_day = trading_days[i - 1]

    prev_bars  = raw[raw["date"] == prev_day]
    today_bars = raw[raw["date"] == today]

    if len(prev_bars) == 0 or len(today_bars) == 0:
        continue

    # Previous close = last bar of previous trading day
    prev_close = prev_bars["Close"].iloc[-1]
    if pd.isna(prev_close) or prev_close <= 0:
        continue

    # End-of-day close = last bar of current day
    eod_close = today_bars["Close"].iloc[-1]
    if pd.isna(eod_close) or eod_close <= 0:
        continue

    # 11AM ET bar: find bar at hour == 11 (or next available after 11)
    signal_bars = today_bars[today_bars["hour"] >= SIGNAL_HOUR]
    if len(signal_bars) == 0:
        continue

    # Use first bar at or after 11AM
    signal_bar  = signal_bars.iloc[0]
    signal_price = signal_bar["Close"]
    if pd.isna(signal_price) or signal_price <= 0:
        continue

    # Calculate returns
    ret_11am = (signal_price / prev_close) - 1    # return at 11AM
    ret_eod  = (eod_close   / prev_close) - 1     # return at EOD

    records.append({
        "date":        today,
        "prev_close":  float(prev_close),
        "price_11am":  float(signal_price),
        "price_eod":   float(eod_close),
        "ret_11am":    float(ret_11am),
        "ret_eod":     float(ret_eod),
    })

df = pd.DataFrame(records)
print(f"\nUsable trading days (with 11AM + EOD data): {len(df)}")

if len(df) < 10:
    print("ERROR: Not enough usable days.")
    sys.exit(1)

# ── Return Distribution ───────────────────────────────────────────────────────
print("\n--- Return Distribution at 11AM ET ---")
pcts = [1, 5, 10, 25, 50, 75, 90, 95, 99]
quantiles = np.percentile(df["ret_11am"].abs() * 100, pcts)
for p, q in zip(pcts, quantiles):
    print(f"  P{p:2d}: {q:.3f}%")

print(f"\n  Mean |ret|: {df['ret_11am'].abs().mean()*100:.3f}%")
print(f"  Std  |ret|: {df['ret_11am'].abs().std()*100:.3f}%")
print(f"  Days with |ret| > 0.5%: {(df['ret_11am'].abs() > 0.005).sum()} "
      f"({(df['ret_11am'].abs() > 0.005).mean()*100:.1f}%)")

# ── Backtest by Threshold ─────────────────────────────────────────────────────
print("\n--- Backtest Results by Threshold ---")
print(f"{'Threshold':>10} {'N_signals':>9} {'N_up':>6} {'N_down':>7} "
      f"{'WR':>7} {'Z-score':>8} {'Signif':>8}")
print("-" * 65)

results = []

for thr in THRESHOLDS:
    # Filter days where |ret_11am| >= threshold
    mask   = df["ret_11am"].abs() >= thr
    subset = df[mask].copy()
    n      = len(subset)
    if n == 0:
        print(f"  {thr*100:.1f}%      no signals")
        continue

    n_up   = (subset["ret_11am"] > 0).sum()
    n_down = (subset["ret_11am"] < 0).sum()

    # Determine direction and WIN/LOSS
    # UP signal: ret_11am > thr → WIN if EOD > prev_close (ret_eod > 0)
    # DOWN signal: ret_11am < -thr → WIN if EOD < prev_close (ret_eod < 0)
    subset["direction"] = np.where(subset["ret_11am"] > 0, "UP", "DOWN")
    subset["win"] = np.where(
        subset["direction"] == "UP",
        subset["ret_eod"] > 0,
        subset["ret_eod"] < 0
    )

    wins = subset["win"].sum()
    wr   = wins / n

    # Z-score: one-sided test vs BREAKEVEN_WR (H0: WR = break-even)
    # z = (p_hat - p0) / sqrt(p0*(1-p0)/n)
    p0 = BREAKEVEN_WR
    z  = (wr - p0) / np.sqrt(p0 * (1 - p0) / n)

    significant = "**" if z >= Z_THRESHOLD else "  "
    results.append({
        "threshold": thr,
        "n":         n,
        "n_up":      n_up,
        "n_down":    n_down,
        "wins":      wins,
        "wr":        wr,
        "z":         z,
    })

    print(f"  {thr*100:.1f}%     {n:6d}    {n_up:5d}   {n_down:6d}   "
          f"{wr*100:6.2f}%  {z:7.2f}  {significant}")

# ── Optimal Threshold ─────────────────────────────────────────────────────────
if results:
    # Best = highest Z-score with WR above break-even
    significant_results = [r for r in results if r["z"] >= Z_THRESHOLD]
    all_by_wr = sorted(results, key=lambda x: x["wr"], reverse=True)
    all_by_z  = sorted(results, key=lambda x: x["z"],  reverse=True)

    print("\n--- Optimal Threshold Analysis ---")
    if significant_results:
        best_wr = max(significant_results, key=lambda x: x["wr"])
        best_z  = max(significant_results, key=lambda x: x["z"])
        best_n  = max(significant_results, key=lambda x: x["n"])

        print(f"  Best WR (with Z>2): threshold={best_wr['threshold']*100:.1f}% "
              f"WR={best_wr['wr']*100:.2f}% Z={best_wr['z']:.2f} n={best_wr['n']}")
        print(f"  Best Z  (with Z>2): threshold={best_z['threshold']*100:.1f}% "
              f"WR={best_z['wr']*100:.2f}% Z={best_z['z']:.2f} n={best_z['n']}")
        print(f"  Best N  (with Z>2): threshold={best_n['threshold']*100:.1f}% "
              f"WR={best_n['wr']*100:.2f}% Z={best_n['z']:.2f} n={best_n['n']}")
    else:
        print("  No threshold achieved statistical significance (Z >= 2.0)")
        best_z = all_by_z[0]
        print(f"  Best Z overall: threshold={best_z['threshold']*100:.1f}% "
              f"WR={best_z['wr']*100:.2f}% Z={best_z['z']:.2f} n={best_z['n']}")

# ── Comparison vs auto_stocks ─────────────────────────────────────────────────
print("\n--- Comparison vs auto_stocks (QQQ) ---")
print(f"{'Asset':>10} {'Threshold':>10} {'WR':>7} {'Z-score':>8} {'Signif':>8}")
print("-" * 50)
print(f"  {'QQQ':>8}      0.5%    95.52%   17.20   **")
print(f"  {'NVDA':>8}      0.5%    92.38%   17.10   **")

# Gold results at 0.5%
gold_05 = next((r for r in results if abs(r["threshold"] - 0.005) < 1e-6), None)
if gold_05:
    sig = "**" if gold_05["z"] >= Z_THRESHOLD else "  "
    print(f"  {'GC=F':>8}      0.5%    {gold_05['wr']*100:.2f}%   {gold_05['z']:.2f}   {sig}")

# Gold results at 0.8%
gold_08 = next((r for r in results if abs(r["threshold"] - 0.008) < 1e-6), None)
if gold_08:
    sig = "**" if gold_08["z"] >= Z_THRESHOLD else "  "
    print(f"  {'GC=F':>8}      0.8%    {gold_08['wr']*100:.2f}%   {gold_08['z']:.2f}   {sig}")

# ── Recommendation ────────────────────────────────────────────────────────────
print("\n--- Recommendation ---")
if results:
    best = max(results, key=lambda x: x["z"])
    stat_sig = best["z"] >= Z_THRESHOLD
    if stat_sig:
        print(f"  EDGE FOUND: GC=F has statistically significant momentum")
        print(f"  Recommended threshold: {best['threshold']*100:.1f}%")
        print(f"  Expected WR: {best['wr']*100:.1f}% (vs break-even 56.1%)")
        print(f"  Z-score: {best['z']:.2f} (> 2.0 required)")
        print(f"  Signals per 2y: {best['n']} ({best['n']/(len(trading_days)/252):.0f}/year avg)")
        print(f"  Verdict: DEPLOYABLE — edge comparable to auto_oil (0.8% thr)")
    else:
        print(f"  NO SIGNIFICANT EDGE: Best Z={best['z']:.2f} < 2.0 required")
        print(f"  Best WR: {best['wr']*100:.1f}% at {best['threshold']*100:.1f}% threshold")
        print(f"  Verdict: DO NOT DEPLOY — insufficient statistical evidence")
        print(f"  Note: GC=F may need different hours or a different signal logic")

# ── Per-Direction Breakdown at Best Threshold ─────────────────────────────────
if results:
    best = max(results, key=lambda x: x["z"])
    thr  = best["threshold"]
    mask = df["ret_11am"].abs() >= thr
    sub  = df[mask].copy()
    sub["direction"] = np.where(sub["ret_11am"] > 0, "UP", "DOWN")
    sub["win"] = np.where(
        sub["direction"] == "UP",
        sub["ret_eod"] > 0,
        sub["ret_eod"] < 0
    )

    up_df   = sub[sub["direction"] == "UP"]
    down_df = sub[sub["direction"] == "DOWN"]

    print(f"\n--- Direction Breakdown at {thr*100:.1f}% threshold ---")
    if len(up_df) > 0:
        wr_up = up_df["win"].mean()
        print(f"  UP   signals: n={len(up_df):4d} WR={wr_up*100:.2f}%")
    if len(down_df) > 0:
        wr_dn = down_df["win"].mean()
        print(f"  DOWN signals: n={len(down_df):4d} WR={wr_dn*100:.2f}%")

    # Show worst/best months
    sub["month"] = pd.to_datetime(sub["date"]).dt.to_period("M")
    monthly = sub.groupby("month")["win"].agg(["mean", "count"]).reset_index()
    monthly.columns = ["month", "wr", "n"]
    monthly = monthly[monthly["n"] >= 3]
    if len(monthly) > 0:
        worst = monthly.loc[monthly["wr"].idxmin()]
        best_m = monthly.loc[monthly["wr"].idxmax()]
        print(f"\n  Best  month: {best_m['month']}  WR={best_m['wr']*100:.0f}% (n={best_m['n']:.0f})")
        print(f"  Worst month: {worst['month']}  WR={worst['wr']*100:.0f}% (n={worst['n']:.0f})")

print("\n" + "=" * 65)
print("  Backtest complete.")
print("=" * 65)
