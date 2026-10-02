"""
Backtest: Intraday Momentum Strategy on WTI Crude Oil (CL=F) for Polymarket Up/Down.

Strategy mirrors auto_oil.py exactly:
  - Prev close = last bar in 4-6PM ET window of previous trading day
    (close_bars = prev_bars[prev_bars["hour"].isin([16, 17, 18])])
  - Signal = CL=F return vs prev_close at 11AM ET
  - If |ret| >= threshold AND ret > 0  → buy UP token
  - If |ret| >= threshold AND ret < 0  → buy DOWN token
  - WIN = EOD direction matches signal direction
  - EOD = last bar of current trading day

Comparison targets:
  - Gold  (GC=F): WR=98.5% @ 0.8% threshold
  - QQQ:          WR=95.5% @ 0.5% threshold
  - NVDA:         WR=92.4% @ 0.5% threshold
"""

import sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import numpy as np
import pandas as pd
import yfinance as yf
from datetime import datetime, timezone

TICKER       = "CL=F"
PERIOD       = "2y"
INTERVAL     = "1h"
SIGNAL_HOUR  = 11           # 11AM ET (first bar at or after this hour)
CLOSE_HOURS  = [16, 17, 18] # 4-6PM ET — auto_oil.py reference close window
THRESHOLDS   = [0.003, 0.005, 0.008, 0.010, 0.015, 0.020]  # 0.3%-2.0%
BREAKEVEN_WR = 0.561        # Polymarket break-even at $0.60 entry
Z_THRESHOLD  = 2.0          # Statistical significance cutoff
ENTRY_PRICE  = 0.60         # Typical Polymarket entry price for EV calc

print("=" * 70)
print(f"  WTI Crude Oil (CL=F) Intraday Momentum Backtest")
print(f"  Strategy: 11AM ET signal vs prev 4-6PM ET close → Polymarket UP/DOWN")
print(f"  Period: {PERIOD} | Interval: {INTERVAL}")
print(f"  Mirrors: auto_oil.py (threshold=0.8%, signal_hour=11AM ET)")
print("=" * 70)

# ── Download Data ──────────────────────────────────────────────────────────────
print(f"\nDownloading {TICKER} {PERIOD} {INTERVAL} data...")
raw = yf.download(TICKER, period=PERIOD, interval=INTERVAL,
                  auto_adjust=True, progress=False)

if isinstance(raw.columns, pd.MultiIndex):
    raw.columns = raw.columns.droplevel(1)

if len(raw) < 20:
    print("ERROR: Not enough data downloaded.")
    sys.exit(1)

# Convert to ET timezone (same as auto_oil.py)
if raw.index.tz is None:
    raw.index = raw.index.tz_localize("UTC")
raw.index = raw.index.tz_convert("America/New_York")

raw["date"] = raw.index.date
raw["hour"] = raw.index.hour

trading_days = sorted(raw["date"].unique())
print(f"Total bars: {len(raw)} | Trading days: {len(trading_days)}")
print(f"Date range: {trading_days[0]} to {trading_days[-1]}")

# ── Build Per-Day Dataset (mirrors auto_oil.py _get_wti_signal logic) ─────────
records = []

for i in range(1, len(trading_days)):
    today    = trading_days[i]
    prev_day = trading_days[i - 1]

    prev_bars  = raw[raw["date"] == prev_day]
    today_bars = raw[raw["date"] == today]

    if len(prev_bars) == 0 or len(today_bars) == 0:
        continue

    # ── Previous close: prefer 4-6PM ET bars (EXACT auto_oil.py logic) ────────
    close_bars = prev_bars[prev_bars["hour"].isin(CLOSE_HOURS)]
    if len(close_bars) > 0:
        prev_close = float(close_bars["Close"].iloc[-1])
    else:
        prev_close = float(prev_bars["Close"].iloc[-1])

    if pd.isna(prev_close) or prev_close <= 0:
        continue

    # ── End-of-day close = last bar of current day ─────────────────────────────
    eod_close = float(today_bars["Close"].iloc[-1])
    if pd.isna(eod_close) or eod_close <= 0:
        continue

    # ── 11AM ET signal bar: first bar at or after 11AM ─────────────────────────
    signal_bars = today_bars[today_bars["hour"] >= SIGNAL_HOUR]
    if len(signal_bars) == 0:
        continue

    signal_bar   = signal_bars.iloc[0]
    signal_price = float(signal_bar["Close"])
    signal_time  = signal_bar.name  # actual timestamp

    if pd.isna(signal_price) or signal_price <= 0:
        continue

    # ── Calculate returns ──────────────────────────────────────────────────────
    ret_11am = (signal_price / prev_close) - 1    # return at 11AM vs prev close
    ret_eod  = (eod_close   / prev_close) - 1     # return at EOD vs prev close

    # Day of week and month for analysis
    dow   = pd.Timestamp(today).day_of_week   # 0=Mon, 2=Wed, 4=Fri
    month = pd.Timestamp(today).month

    records.append({
        "date":         today,
        "dow":          dow,
        "month":        month,
        "prev_close":   prev_close,
        "price_11am":   signal_price,
        "price_eod":    eod_close,
        "ret_11am":     ret_11am,
        "ret_eod":      ret_eod,
        "had_4pm_ref":  len(close_bars) > 0,
    })

df = pd.DataFrame(records)
print(f"\nUsable trading days (with 11AM + EOD data): {len(df)}")
print(f"Days with 4-6PM ET reference close: {df['had_4pm_ref'].sum()} "
      f"({df['had_4pm_ref'].mean()*100:.1f}%)")

if len(df) < 10:
    print("ERROR: Not enough usable days.")
    sys.exit(1)

# ── Return Distribution at 11AM ET ────────────────────────────────────────────
print("\n--- Return Distribution at 11AM ET (vs prev 4-6PM close) ---")
pcts = [1, 5, 10, 25, 50, 75, 90, 95, 99]
quantiles = np.percentile(df["ret_11am"].abs() * 100, pcts)
for p, q in zip(pcts, quantiles):
    print(f"  P{p:2d}: {q:.3f}%")

print(f"\n  Mean |ret|: {df['ret_11am'].abs().mean()*100:.3f}%")
print(f"  Std  |ret|: {df['ret_11am'].abs().std()*100:.3f}%")
for thr_display in [0.3, 0.5, 0.8, 1.0, 1.5, 2.0]:
    pct_above = (df["ret_11am"].abs() > thr_display/100).mean() * 100
    n_above   = (df["ret_11am"].abs() > thr_display/100).sum()
    print(f"  Days with |ret| > {thr_display:.1f}%: {n_above} ({pct_above:.1f}%)")

print(f"\n  Intraday volatility context:")
print(f"  Typical daily range WTI: {df['ret_11am'].abs().median()*100:.2f}% median at 11AM")
up_pct   = (df["ret_11am"] > 0).mean() * 100
down_pct = (df["ret_11am"] < 0).mean() * 100
print(f"  UP at 11AM: {up_pct:.1f}% | DOWN at 11AM: {down_pct:.1f}% (base rates)")

# ── Backtest by Threshold ──────────────────────────────────────────────────────
print("\n--- Backtest Results by Threshold ---")
print(f"{'Threshold':>10} {'N_sigs':>8} {'N_up':>6} {'N_down':>7} "
      f"{'WR':>7} {'Z-score':>8} {'Signif':>8} {'EV@0.60':>9}")
print("-" * 72)

results = []

for thr in THRESHOLDS:
    mask   = df["ret_11am"].abs() >= thr
    subset = df[mask].copy()
    n      = len(subset)
    if n == 0:
        print(f"  {thr*100:.1f}%      no signals")
        continue

    n_up   = (subset["ret_11am"] > 0).sum()
    n_down = (subset["ret_11am"] < 0).sum()

    # Direction assignment + WIN determination
    subset = subset.copy()
    subset["direction"] = np.where(subset["ret_11am"] > 0, "UP", "DOWN")
    subset["win"] = np.where(
        subset["direction"] == "UP",
        subset["ret_eod"] > 0,
        subset["ret_eod"] < 0
    )

    wins = subset["win"].sum()
    wr   = wins / n

    # Z-score vs break-even (H0: WR = 56.1%)
    p0 = BREAKEVEN_WR
    z  = (wr - p0) / np.sqrt(p0 * (1 - p0) / n)

    # EV per trade at $0.60 entry
    # EV = WR*(1-price) - (1-WR)*price  per $1 risked
    ev = (wr * (1 - ENTRY_PRICE) - (1 - wr) * ENTRY_PRICE)

    significant = "**" if z >= Z_THRESHOLD else "  "
    results.append({
        "threshold": thr,
        "n":         n,
        "n_up":      int(n_up),
        "n_down":    int(n_down),
        "wins":      int(wins),
        "wr":        wr,
        "z":         z,
        "ev":        ev,
        "subset":    subset,
    })

    print(f"  {thr*100:.1f}%     {n:6d}    {n_up:5d}   {n_down:6d}   "
          f"{wr*100:6.2f}%  {z:7.2f}  {significant}   {ev:+.4f}")

# ── Optimal Threshold Analysis ─────────────────────────────────────────────────
print("\n--- Optimal Threshold Analysis ---")
if results:
    significant_results = [r for r in results if r["z"] >= Z_THRESHOLD]
    all_by_wr = sorted(results, key=lambda x: x["wr"], reverse=True)
    all_by_z  = sorted(results, key=lambda x: x["z"], reverse=True)

    if significant_results:
        best_wr = max(significant_results, key=lambda x: x["wr"])
        best_z  = max(significant_results, key=lambda x: x["z"])
        best_n  = max(significant_results, key=lambda x: x["n"])

        print(f"  Best WR (Z>2): threshold={best_wr['threshold']*100:.1f}%  "
              f"WR={best_wr['wr']*100:.2f}%  Z={best_wr['z']:.2f}  n={best_wr['n']}")
        print(f"  Best Z  (Z>2): threshold={best_z['threshold']*100:.1f}%  "
              f"WR={best_z['wr']*100:.2f}%  Z={best_z['z']:.2f}  n={best_z['n']}")
        print(f"  Best N  (Z>2): threshold={best_n['threshold']*100:.1f}%  "
              f"WR={best_n['wr']*100:.2f}%  Z={best_n['z']:.2f}  n={best_n['n']}")
    else:
        print("  WARNING: No threshold achieved statistical significance (Z >= 2.0)")
        best_z = all_by_z[0]
        print(f"  Best Z overall: threshold={best_z['threshold']*100:.1f}%  "
              f"WR={best_z['wr']*100:.2f}%  Z={best_z['z']:.2f}  n={best_z['n']}")

# ── UP vs DOWN Directional Bias Analysis ──────────────────────────────────────
print("\n--- Directional Bias Analysis (auto_oil.py threshold = 0.8%) ---")
thr_auto = 0.008
r_auto = next((r for r in results if abs(r["threshold"] - thr_auto) < 1e-7), None)

if r_auto:
    sub = r_auto["subset"]
    up_df   = sub[sub["direction"] == "UP"].copy()
    down_df = sub[sub["direction"] == "DOWN"].copy()

    print(f"\n  At {thr_auto*100:.1f}% threshold (auto_oil.py default):")
    if len(up_df) > 0:
        wr_up = up_df["win"].mean()
        z_up  = (wr_up - BREAKEVEN_WR) / np.sqrt(BREAKEVEN_WR * (1-BREAKEVEN_WR) / len(up_df))
        ev_up = wr_up * (1-ENTRY_PRICE) - (1-wr_up) * ENTRY_PRICE
        sig_up = "** SIGNIFICANT" if z_up >= Z_THRESHOLD else "  not significant"
        print(f"  UP   signals: n={len(up_df):4d}  WR={wr_up*100:.2f}%  Z={z_up:.2f}  EV={ev_up:+.4f}  {sig_up}")
    if len(down_df) > 0:
        wr_dn = down_df["win"].mean()
        z_dn  = (wr_dn - BREAKEVEN_WR) / np.sqrt(BREAKEVEN_WR * (1-BREAKEVEN_WR) / len(down_df))
        ev_dn = wr_dn * (1-ENTRY_PRICE) - (1-wr_dn) * ENTRY_PRICE
        sig_dn = "** SIGNIFICANT" if z_dn >= Z_THRESHOLD else "  not significant"
        print(f"  DOWN signals: n={len(down_df):4d}  WR={wr_dn*100:.2f}%  Z={z_dn:.2f}  EV={ev_dn:+.4f}  {sig_dn}")

    if len(up_df) > 0 and len(down_df) > 0:
        bias_diff = wr_up - wr_dn if len(up_df) > 0 and len(down_df) > 0 else 0
        print(f"\n  Directional bias: UP WR - DOWN WR = {bias_diff:+.2%}")
        if abs(bias_diff) > 0.05:
            dom = "UP" if bias_diff > 0 else "DOWN"
            print(f"  Note: {dom} signals appear stronger — possible bullish/bearish WTI bias in dataset")
        else:
            print(f"  Note: No significant directional bias (symmetric edge)")
else:
    print(f"  0.8% threshold not found in results")

# ── Full directional analysis for all thresholds ───────────────────────────────
print("\n--- UP vs DOWN Win Rates by Threshold ---")
print(f"{'Threshold':>10} {'WR_UP':>8} {'Z_UP':>7} {'WR_DN':>8} {'Z_DN':>7} {'Bias':>8}")
print("-" * 58)
for r in results:
    sub = r["subset"]
    up_df   = sub[sub["direction"] == "UP"]
    down_df = sub[sub["direction"] == "DOWN"]
    if len(up_df) > 0 and len(down_df) > 0:
        wr_up = up_df["win"].mean()
        wr_dn = down_df["win"].mean()
        z_up  = (wr_up - BREAKEVEN_WR) / np.sqrt(BREAKEVEN_WR * (1-BREAKEVEN_WR) / len(up_df))
        z_dn  = (wr_dn - BREAKEVEN_WR) / np.sqrt(BREAKEVEN_WR * (1-BREAKEVEN_WR) / len(down_df))
        bias  = wr_up - wr_dn
        print(f"  {r['threshold']*100:.1f}%  {wr_up*100:7.2f}%  {z_up:6.2f}  {wr_dn*100:7.2f}%  {z_dn:6.2f}  {bias:+.3f}")
    elif len(up_df) > 0:
        wr_up = up_df["win"].mean()
        z_up  = (wr_up - BREAKEVEN_WR) / np.sqrt(BREAKEVEN_WR * (1-BREAKEVEN_WR) / len(up_df))
        print(f"  {r['threshold']*100:.1f}%  {wr_up*100:7.2f}%  {z_up:6.2f}     N/A      N/A     N/A")
    elif len(down_df) > 0:
        wr_dn = down_df["win"].mean()
        z_dn  = (wr_dn - BREAKEVEN_WR) / np.sqrt(BREAKEVEN_WR * (1-BREAKEVEN_WR) / len(down_df))
        print(f"  {r['threshold']*100:.1f}%     N/A      N/A  {wr_dn*100:7.2f}%  {z_dn:6.2f}     N/A")

# ── Day of Week Analysis (EIA Wednesday Effect) ────────────────────────────────
print("\n--- Day-of-Week Analysis (EIA Wednesday Effect) ---")
print(f"  (EIA Petroleum Status Report: Wednesdays 10:30AM ET)")
print(f"  Using threshold = 0.8% (auto_oil.py default)\n")

DOW_NAMES = {0: "Monday", 1: "Tuesday", 2: "Wednesday", 3: "Thursday", 4: "Friday"}

if r_auto:
    sub = r_auto["subset"].copy()
    print(f"  {'Day':>12} {'N_sigs':>8} {'WR':>8} {'Z-score':>9} {'Note':>20}")
    print(f"  " + "-" * 62)
    for dow_n in range(5):
        day_df = sub[sub["dow"] == dow_n]
        if len(day_df) == 0:
            continue
        wr_d = day_df["win"].mean()
        z_d  = (wr_d - BREAKEVEN_WR) / np.sqrt(BREAKEVEN_WR * (1-BREAKEVEN_WR) / len(day_df)) if len(day_df) > 1 else 0
        note = "<-- EIA REPORT" if dow_n == 2 else ""
        sig  = "**" if z_d >= Z_THRESHOLD else "  "
        print(f"  {DOW_NAMES[dow_n]:>12} {len(day_df):>8}  {wr_d*100:7.2f}%  {z_d:7.2f} {sig}  {note}")

    # Also show all-threshold Wednesday analysis
    print(f"\n  Wednesday EIA Effect — All Thresholds:")
    print(f"  {'Threshold':>10} {'N_wed':>7} {'WR_wed':>8} {'WR_other':>9} {'Diff':>8}")
    print("  " + "-" * 48)
    for r in results:
        sub_r = r["subset"].copy()
        wed_df   = sub_r[sub_r["dow"] == 2]
        other_df = sub_r[sub_r["dow"] != 2]
        if len(wed_df) == 0:
            continue
        wr_wed   = wed_df["win"].mean()
        wr_other = other_df["win"].mean() if len(other_df) > 0 else 0
        diff     = wr_wed - wr_other
        print(f"  {r['threshold']*100:.1f}%  {len(wed_df):>7}  {wr_wed*100:7.2f}%  {wr_other*100:8.2f}%  {diff:+.3f}")

# ── Monthly Seasonality Analysis ───────────────────────────────────────────────
print("\n--- Monthly Seasonality Analysis ---")
print(f"  (Using threshold = 0.8% | auto_oil.py default)\n")

MONTH_NAMES = {
    1:"Jan", 2:"Feb", 3:"Mar", 4:"Apr", 5:"May", 6:"Jun",
    7:"Jul", 8:"Aug", 9:"Sep", 10:"Oct", 11:"Nov", 12:"Dec"
}

if r_auto:
    sub = r_auto["subset"].copy()
    monthly_results = []
    print(f"  {'Month':>6} {'N_sigs':>8} {'WR':>8} {'Z-score':>9}")
    print(f"  " + "-" * 38)
    for mon in range(1, 13):
        mon_df = sub[sub["month"] == mon]
        if len(mon_df) == 0:
            continue
        wr_m = mon_df["win"].mean()
        z_m  = (wr_m - BREAKEVEN_WR) / np.sqrt(BREAKEVEN_WR * (1-BREAKEVEN_WR) / len(mon_df)) if len(mon_df) > 1 else 0
        sig  = "**" if z_m >= Z_THRESHOLD else "  "
        monthly_results.append({"month": mon, "n": len(mon_df), "wr": wr_m, "z": z_m})
        print(f"  {MONTH_NAMES[mon]:>6} {len(mon_df):>8}  {wr_m*100:7.2f}%  {z_m:7.2f} {sig}")

    if monthly_results:
        best_month  = max(monthly_results, key=lambda x: x["wr"])
        worst_month = min(monthly_results, key=lambda x: x["wr"])
        print(f"\n  Best  month: {MONTH_NAMES[best_month['month']]}  "
              f"WR={best_month['wr']*100:.1f}%  Z={best_month['z']:.2f}  n={best_month['n']}")
        print(f"  Worst month: {MONTH_NAMES[worst_month['month']]}  "
              f"WR={worst_month['wr']*100:.1f}%  Z={worst_month['z']:.2f}  n={worst_month['n']}")

# ── EV Analysis ───────────────────────────────────────────────────────────────
print("\n--- Expected Value (EV) Analysis at $0.60 Polymarket Entry ---")
print(f"  EV = WR*(1-price) - (1-WR)*price  |  break-even WR = 56.1%\n")
print(f"  {'Threshold':>10} {'WR':>8} {'EV/trade':>10} {'EV per $100':>12} {'Annual EV*':>12}")
print(f"  " + "-" * 62)

# Estimate annual signals assuming ~252 trading days/year, 2y = 504 days
total_days = len(trading_days)
years = total_days / 252.0

for r in results:
    ann_sigs = r["n"] / years if years > 0 else 0
    ev_per_trade = r["ev"]
    # EV per $100 deployed: $100 / $0.60 entry × EV per unit
    # More precisely: if you bet $1 at price=0.60 → risk $0.60, gain $0.40 if WIN
    # EV per $1 bet (USDC) = WR*(1/price - 1) - (1-WR)  = WR/price - 1
    ev_per_dollar = r["wr"] / ENTRY_PRICE - 1
    ev_per_100    = ev_per_dollar * 100

    # Annual EV assuming stake=$2/trade (auto_oil MAX_STAKE) × signals/year
    annual_ev = ann_sigs * r["ev"] * 2.0  # $2 stake per trade × net EV fraction

    print(f"  {r['threshold']*100:.1f}%  {r['wr']*100:7.2f}%  {ev_per_trade:+.4f}     {ev_per_100:+8.2f}%   "
          f"${annual_ev:+7.2f}/yr")

print(f"\n  * Annual EV assumes $2/trade stake (auto_oil MAX_STAKE) and constant frequency")

# ── Comparison vs Gold and Stocks ─────────────────────────────────────────────
print("\n--- Comparison vs Gold (GC=F) and Stocks (auto_stocks) ---")
print(f"  {'Asset':>10} {'Threshold':>10} {'WR':>8} {'Z-score':>9} {'Signif':>9} {'Note'}")
print(f"  " + "-" * 72)
print(f"  {'QQQ':>10}      0.5%   95.52%    17.20   **        auto_stocks benchmark")
print(f"  {'NVDA':>10}      0.5%   92.38%    17.10   **        auto_stocks v2")
print(f"  {'GC=F':>10}      0.8%   98.50%      N/A   **        Gold backtest result")
print(f"  {'GC=F':>10}      0.5%   96.XX%      N/A   **        Gold backtest result")
print(f"  " + "-" * 72)

for thr_check in [0.005, 0.008, 0.010, 0.015]:
    r_check = next((r for r in results if abs(r["threshold"] - thr_check) < 1e-7), None)
    if r_check:
        sig = "**" if r_check["z"] >= Z_THRESHOLD else "  "
        print(f"  {'CL=F (Oil)':>10}      {thr_check*100:.1f}%   {r_check['wr']*100:.2f}%    {r_check['z']:5.2f}   {sig}")

# ── Rolling 6-month Win Rate (Stability Check) ────────────────────────────────
print("\n--- Rolling Win Rate Stability (6-month windows at 0.8% threshold) ---")
if r_auto and len(r_auto["subset"]) > 20:
    sub = r_auto["subset"].copy()
    sub["date"] = pd.to_datetime(sub["date"])
    sub_sorted  = sub.sort_values("date")

    # Build 6-month rolling windows
    sub_sorted["period"] = sub_sorted["date"].dt.to_period("Q")  # quarterly
    quarterly = sub_sorted.groupby("period")["win"].agg(["mean", "count"]).reset_index()
    quarterly.columns = ["quarter", "wr", "n"]
    quarterly = quarterly[quarterly["n"] >= 3]

    if len(quarterly) > 0:
        print(f"  {'Quarter':>10} {'N_sigs':>8} {'WR':>8} {'Above_BE':>10}")
        print(f"  " + "-" * 42)
        for _, row in quarterly.iterrows():
            above_be = "YES" if row["wr"] > BREAKEVEN_WR else "NO"
            print(f"  {str(row['quarter']):>10} {row['n']:>8}  {row['wr']*100:7.2f}%  {above_be:>10}")

        be_rate = (quarterly["wr"] > BREAKEVEN_WR).mean()
        print(f"\n  Quarters above break-even: {(quarterly['wr'] > BREAKEVEN_WR).sum()}/{len(quarterly)} "
              f"({be_rate*100:.0f}%)")
        min_wr = quarterly["wr"].min()
        max_wr = quarterly["wr"].max()
        print(f"  WR range across quarters: {min_wr*100:.1f}% — {max_wr*100:.1f}%")
        if min_wr > BREAKEVEN_WR:
            print(f"  STABLE: All quarters above break-even")
        else:
            bad_q = quarterly[quarterly["wr"] <= BREAKEVEN_WR]
            print(f"  UNSTABLE: {len(bad_q)} quarter(s) below break-even")

# ── Overall Assessment and Recommendation ─────────────────────────────────────
print("\n" + "=" * 70)
print("  BACKTEST ASSESSMENT — WTI Crude Oil (CL=F)")
print("=" * 70)

if results:
    best        = max(results, key=lambda x: x["z"])
    auto_result = next((r for r in results if abs(r["threshold"] - 0.008) < 1e-7), None)
    stat_sig    = best["z"] >= Z_THRESHOLD
    auto_sig    = auto_result["z"] >= Z_THRESHOLD if auto_result else False

    print(f"\n  Auto_oil.py uses threshold = 0.8% | estimated WR = 85% (comment)")

    if auto_result:
        wr_auto = auto_result["wr"]
        z_auto  = auto_result["z"]
        ev_auto = auto_result["ev"]

        print(f"\n  ACTUAL backtest at 0.8% threshold:")
        print(f"    N signals:  {auto_result['n']} over {total_days} days ({total_days/252:.1f} years)")
        print(f"    Win Rate:   {wr_auto*100:.2f}%")
        print(f"    Z-score:    {z_auto:.2f} ({'SIGNIFICANT' if auto_sig else 'NOT significant'} vs {Z_THRESHOLD})")
        print(f"    EV/trade:   {ev_auto:+.4f} at ${ENTRY_PRICE:.2f} entry")

        if wr_auto > 0.85:
            print(f"    vs estimate: {wr_auto*100:.2f}% EXCEEDS auto_oil.py 85% estimate")
        elif wr_auto > 0.75:
            print(f"    vs estimate: {wr_auto*100:.2f}% CLOSE to auto_oil.py 85% estimate")
        elif wr_auto > 0.65:
            print(f"    vs estimate: {wr_auto*100:.2f}% BELOW auto_oil.py 85% estimate")
        else:
            print(f"    vs estimate: {wr_auto*100:.2f}% WELL BELOW auto_oil.py 85% estimate — re-evaluate")

    print(f"\n  Best threshold overall:")
    print(f"    Threshold:  {best['threshold']*100:.1f}%")
    print(f"    Win Rate:   {best['wr']*100:.2f}%")
    print(f"    Z-score:    {best['z']:.2f}")
    print(f"    N signals:  {best['n']}")

    print(f"\n  Comparison context:")
    print(f"    Gold   (GC=F)  @ 0.8%: WR=98.5% (very high — unusual)")
    print(f"    Stocks (QQQ)   @ 0.5%: WR=95.5%")
    print(f"    Oil    (CL=F)  @ 0.8%: WR={auto_result['wr']*100:.2f}%" if auto_result else "")
    print(f"    Break-even:             WR=56.1% (at $0.60 Polymarket entry)")

    # Final verdict
    print(f"\n  VERDICT:")
    if auto_sig and auto_result and auto_result["wr"] > 0.70:
        print(f"    KEEP auto_oil.py AS-IS — statistically significant edge at 0.8%")
        print(f"    Edge is real (Z={z_auto:.2f} > 2.0) with WR={auto_result['wr']*100:.1f}%")
        if auto_result["wr"] < 0.85:
            print(f"    NOTE: Actual WR ({auto_result['wr']*100:.1f}%) < estimated (85%) — consider")
            print(f"    updating WR_ESTIMATE in auto_oil.py for correct Kelly sizing")
        if best["threshold"] != 0.008:
            print(f"    OPTIONAL: Threshold {best['threshold']*100:.1f}% shows Z={best['z']:.2f} "
                  f"(better Z, WR={best['wr']*100:.1f}%)")
    elif stat_sig and best["z"] >= Z_THRESHOLD:
        diff_thr = best["threshold"] - 0.008
        direction_txt = "higher" if diff_thr > 0 else "lower"
        print(f"    ADJUST threshold from 0.8% to {best['threshold']*100:.1f}% "
              f"({direction_txt} — better edge)")
        print(f"    Z={best['z']:.2f} > 2.0 | WR={best['wr']*100:.1f}%")
    else:
        print(f"    CAUTION: Edge not clearly significant. Best Z={best['z']:.2f}")
        if best["wr"] > BREAKEVEN_WR:
            print(f"    WR={best['wr']*100:.1f}% above break-even but Z={best['z']:.2f} borderline")
            print(f"    Reduce stake. Run more data (>2y) to confirm edge.")
        else:
            print(f"    DISABLE auto_oil.py — no demonstrated edge above break-even")

print("\n" + "=" * 70)
print("  Backtest complete.")
print("=" * 70)
