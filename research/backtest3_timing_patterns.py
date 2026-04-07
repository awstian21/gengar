"""
Backtest 3: Timing and Streak Patterns (MiroFish scenario proxy)
Are there time-of-day or streak patterns in BTC markets that give edge?

Key data facts:
- maker_asset_id = '0' = USDC buy trades (buying outcome tokens)
- price = maker_amount / taker_amount = cents per token
- Tokens priced >0.5 = YES side; <0.5 = NO side
- Resolution proxy: last traded price per token (>0.5 = resolved YES)
"""

import sys
sys.stdout.reconfigure(encoding="utf-8")
import numpy as np
import pandas as pd
import warnings
warnings.filterwarnings("ignore")

OUTPUT_PATH = "D:/claude/polybot/research/backtest_timing_patterns.txt"
output = []

def log(msg=""):
    print(msg)
    output.append(str(msg))

log("=" * 60)
log("BACKTEST 3: Timing and Streak Patterns (MiroFish proxy)")
log("=" * 60)

# ── 1. Load data ──────────────────────────────────────────────
log("\n[1] Loading and preparing data...")
df = pd.read_parquet("D:/claude/polybot/research/btc_updown_raw_trades.parquet")
log(f"    Total trades: {len(df):,}")

# Filter to USDC buy trades
buys = df[df["maker_asset_id"] == "0"].copy()
buys["trade_size_usdc"] = buys["maker_amount"] / 1e6
buys["price"] = buys["maker_amount"] / buys["taker_amount"].replace(0, np.nan)
buys = buys[buys["price"].notna() & (buys["price"] > 0.001) & (buys["price"] < 1.0)].copy()

# Time proxy from block_number
BLOCKS_PER_HOUR = 1800
block_min = buys["block_number"].min()
buys["block_offset"] = buys["block_number"] - block_min
buys["hour_utc"] = (buys["block_offset"] // BLOCKS_PER_HOUR) % 24
buys["day_num"]  = buys["block_offset"] // (BLOCKS_PER_HOUR * 24)

# YES side
buys["is_yes_buy"] = (buys["price"] > 0.5).astype(float)
buys["is_large"] = (buys["trade_size_usdc"] > 50).astype(float)

log(f"    USDC buy trades: {len(buys):,}")
log(f"    Block range -> approx {buys['day_num'].max()+1} days, {buys['hour_utc'].nunique()} hours/day covered")

# ── 2. Resolution proxy ───────────────────────────────────────
log("\n[2] Computing resolution proxy per token...")

# Last traded price per token = resolution proxy
last_price_per_token = (
    buys.sort_values("block_number")
    .groupby("taker_asset_id")["price"]
    .last()
    .reset_index()
    .rename(columns={"price": "last_price"})
)
last_price_per_token["resolved_yes"] = (last_price_per_token["last_price"] > 0.5).astype(float)
buys = buys.merge(last_price_per_token[["taker_asset_id", "resolved_yes"]], on="taker_asset_id", how="left")

yes_tokens_resolved = set(last_price_per_token[last_price_per_token["resolved_yes"] == 1]["taker_asset_id"])
log(f"    YES tokens (resolved): {len(yes_tokens_resolved):,}")
log(f"    NO tokens (resolved):  {(last_price_per_token['resolved_yes'] == 0).sum():,}")
log(f"    Overall YES resolution rate: {buys['resolved_yes'].mean():.4f}")

# ── 3. By-hour analysis ───────────────────────────────────────
log("\n[3] Hourly volume and trade patterns...")

hour_stats = (
    buys.groupby("hour_utc")
    .agg(
        total_volume=("trade_size_usdc", "sum"),
        n_trades=("trade_size_usdc", "count"),
        n_large_trades=("is_large", "sum"),
        avg_trade_size=("trade_size_usdc", "mean"),
        n_unique_markets=("taker_asset_id", "nunique"),
        yes_vol_frac=("is_yes_buy", "mean"),
        yes_resolution=("resolved_yes", "mean"),
    )
    .reset_index()
)
hour_stats["large_trade_frac"] = hour_stats["n_large_trades"] / hour_stats["n_trades"]

log(f"    {'Hour':>5} {'Vol($)':>12} {'Trades':>8} {'LargeFrac':>10} {'AvgSize($)':>11} {'YesFrac':>8} {'YesRes%':>8}")
for _, row in hour_stats.iterrows():
    log(f"    {row['hour_utc']:>5.0f} {row['total_volume']:>12,.0f} {row['n_trades']:>8,.0f} {row['large_trade_frac']:>10.3f} {row['avg_trade_size']:>11.2f} {row['yes_vol_frac']:>8.3f} {row['yes_resolution']*100:>7.1f}%")

# ── 4. Hot windows: hours where large trades cluster ──────────
log("\n[4] Identifying 'hot windows' (hours with above-median large-trade fraction)...")

median_large_frac = hour_stats["large_trade_frac"].median()
hot_hours = hour_stats[hour_stats["large_trade_frac"] > median_large_frac]["hour_utc"].tolist()
cold_hours = hour_stats[hour_stats["large_trade_frac"] <= median_large_frac]["hour_utc"].tolist()
log(f"    Median large-trade fraction: {median_large_frac:.3f}")
log(f"    Hot hours (above median): {sorted(hot_hours)}")
log(f"    Cold hours (at/below median): {sorted(cold_hours)}")

# ── 5. Do large trades in hot windows predict YES resolution? ──
log("\n[5] Do large trades in hot windows predict YES resolution more than cold windows?")

hot_large = buys[(buys["hour_utc"].isin(hot_hours)) & (buys["is_large"] == 1)]
cold_large = buys[(buys["hour_utc"].isin(cold_hours)) & (buys["is_large"] == 1)]
hot_small = buys[(buys["hour_utc"].isin(hot_hours)) & (buys["is_large"] == 0)]
cold_small = buys[(buys["hour_utc"].isin(cold_hours)) & (buys["is_large"] == 0)]
all_trades = buys

log(f"    Baseline (all trades) YES res:     {all_trades['resolved_yes'].mean():.4f} (n={len(all_trades):,})")
log(f"    Large trades in HOT hours YES res: {hot_large['resolved_yes'].mean():.4f} (n={len(hot_large):,})")
log(f"    Large trades in COLD hours YES res:{cold_large['resolved_yes'].mean():.4f} (n={len(cold_large):,})")
log(f"    Small trades in HOT hours YES res: {hot_small['resolved_yes'].mean():.4f} (n={len(hot_small):,})")
log(f"    Small trades in COLD hours YES res:{cold_small['resolved_yes'].mean():.4f} (n={len(cold_small):,})")

# Best 3 hot hours
log("\n    Top 5 hours by large-trade frequency (and YES resolution in those hours):")
top5_large = hour_stats.nlargest(5, "large_trade_frac")
for _, row in top5_large.iterrows():
    h = int(row["hour_utc"])
    h_large = buys[(buys["hour_utc"] == h) & (buys["is_large"] == 1)]
    yes_res_large = h_large["resolved_yes"].mean() if len(h_large) > 0 else np.nan
    log(f"    Hour {h:02d} UTC: large_frac={row['large_trade_frac']:.3f}, n_large={row['n_large_trades']:.0f}, YES_res_when_large={yes_res_large:.4f}")

# ── 6. YES volume autocorrelation hour H -> H+1 ───────────────
log("\n[6] Autocorrelation: does YES volume fraction in hour H predict H+1?")

# Aggregate by (day_num, hour_utc)
hour_day = (
    buys.groupby(["day_num", "hour_utc"])
    .agg(
        yes_vol=("is_yes_buy", lambda x: (x * buys.loc[x.index, "trade_size_usdc"]).sum()),
        total_vol=("trade_size_usdc", "sum"),
        yes_frac=("is_yes_buy", "mean"),
        n_large=("is_large", "sum"),
        n_trades=("is_large", "count"),
    )
    .reset_index()
)
hour_day["sentiment"] = hour_day["yes_vol"] / hour_day["total_vol"].replace(0, np.nan)
hour_day = hour_day.sort_values(["day_num", "hour_utc"]).reset_index(drop=True)

# Next-hour sentiment
hour_day["next_sentiment"] = hour_day.groupby("day_num")["sentiment"].shift(-1)
hour_day_valid = hour_day.dropna(subset=["sentiment", "next_sentiment"])

# Autocorrelation
corr_sent = hour_day_valid["sentiment"].corr(hour_day_valid["next_sentiment"])
log(f"    Lag-1 hour autocorr (sentiment): {corr_sent:.4f}")

# Accuracy: does sentiment > 0.5 predict next hour sentiment > 0.5?
if len(hour_day_valid) > 0:
    hour_day_valid = hour_day_valid.copy()
    hour_day_valid["pred_bull"] = (hour_day_valid["sentiment"] > 0.5).astype(float)
    hour_day_valid["actual_bull"] = (hour_day_valid["next_sentiment"] > 0.5).astype(float)
    hour_acc = (hour_day_valid["pred_bull"] == hour_day_valid["actual_bull"]).mean()
    log(f"    Hourly direction accuracy (sentiment momentum): {hour_acc:.4f} ({hour_acc*100:.2f}%)")

# Lag 2-4 autocorrelations
for lag in [2, 3, 4]:
    hour_day[f"lag{lag}_sentiment"] = hour_day.groupby("day_num")["sentiment"].shift(lag)
    lag_valid = hour_day.dropna(subset=["sentiment", f"lag{lag}_sentiment"])
    if len(lag_valid) > 5:
        corr = lag_valid["sentiment"].corr(lag_valid[f"lag{lag}_sentiment"])
        log(f"    Lag-{lag} hour autocorr (sentiment): {corr:.4f}")

# ── 7. Streak analysis ────────────────────────────────────────
log("\n[7] Streak patterns: consecutive bullish/bearish hours...")

# For each day, find runs of same direction
hour_day_sorted = hour_day.sort_values(["day_num", "hour_utc"]).copy()
hour_day_sorted["bull_hour"] = (hour_day_sorted["sentiment"] > 0.5).astype(int)
hour_day_sorted = hour_day_sorted.dropna(subset=["bull_hour"])

# Compute run lengths
bull = hour_day_sorted["bull_hour"].values
run_lengths = []
current_run = 1
current_dir = bull[0] if len(bull) > 0 else 0
for i in range(1, len(bull)):
    if bull[i] == current_dir:
        current_run += 1
    else:
        run_lengths.append((current_dir, current_run))
        current_dir = bull[i]
        current_run = 1
if len(bull) > 0:
    run_lengths.append((current_dir, current_run))

run_df = pd.DataFrame(run_lengths, columns=["direction", "length"])
log(f"    Total runs identified: {len(run_df):,}")
log(f"    Avg bullish run length: {run_df[run_df['direction']==1]['length'].mean():.2f} hours")
log(f"    Avg bearish run length: {run_df[run_df['direction']==0]['length'].mean():.2f} hours")
log(f"    Max bullish run:  {run_df[run_df['direction']==1]['length'].max():.0f} hours")
log(f"    Max bearish run:  {run_df[run_df['direction']==0]['length'].max():.0f} hours")

# Does a long bullish streak predict next-hour being bullish?
log("\n    After N consecutive bullish hours, prob next hour is also bullish:")
hour_day_sorted["next_bull"] = hour_day_sorted.groupby("day_num")["bull_hour"].shift(-1)
for streak_len in [1, 2, 3, 4]:
    # Find hours that follow a streak of 'streak_len' bullish hours
    # Use cumsum trick
    series = hour_day_sorted["bull_hour"].values
    next_b  = hour_day_sorted["next_bull"].values
    streak_continues = 0
    streak_total = 0
    run_count = 0
    for i in range(streak_len - 1, len(series) - 1):
        if all(series[i - j] == 1 for j in range(streak_len)):
            run_count += 1
            if not np.isnan(next_b[i]):
                streak_total += 1
                streak_continues += int(next_b[i] == 1)
    prob = streak_continues / streak_total if streak_total > 0 else np.nan
    log(f"    After {streak_len} bullish hours: n={streak_total}, P(next bullish)={prob:.4f} ({prob*100:.2f}%)")

# ── 8. Best entry windows ─────────────────────────────────────
log("\n[8] Best hours for large-trade signals (YES resolution rate for large trades):")

hour_large_res = []
for h in range(24):
    h_large = buys[(buys["hour_utc"] == h) & (buys["is_large"] == 1)]
    if len(h_large) >= 10:
        yes_res = h_large["resolved_yes"].mean()
        n = len(h_large)
        vol = h_large["trade_size_usdc"].sum()
        hour_large_res.append({"hour": h, "n_large": n, "volume": vol, "yes_res": yes_res})

hour_large_df = pd.DataFrame(hour_large_res)
if len(hour_large_df) > 0:
    hour_large_df = hour_large_df.sort_values("yes_res", ascending=False)
    log(f"    {'Hour':>5} {'N_Large':>8} {'Volume($)':>12} {'YES_res%':>10}")
    for _, row in hour_large_df.head(10).iterrows():
        log(f"    {row['hour']:>5.0f} {row['n_large']:>8.0f} {row['volume']:>12,.0f} {row['yes_res']*100:>9.1f}%")

# ── 9. Day-of-week patterns ───────────────────────────────────
log("\n[9] Day-of-week volume and signal patterns:")
dow_stats = (
    buys.groupby(hour_day_sorted["day_num"] % 7 if False else (buys["day_num"] % 7))
    .agg(
        n_trades=("trade_size_usdc", "count"),
        n_large=("is_large", "sum"),
        total_vol=("trade_size_usdc", "sum"),
        yes_res=("resolved_yes", "mean"),
    )
    .reset_index()
    .rename(columns={"day_num": "day_of_week"})
)
days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
for _, row in dow_stats.iterrows():
    dow = int(row["day_of_week"])
    day_name = days[dow] if dow < 7 else f"D{dow}"
    log(f"    {day_name}: trades={row['n_trades']:,}, large={row['n_large']:.0f}, vol=${row['total_vol']:,.0f}, YES_res={row['yes_res']:.4f}")

# ── 10. Summary ───────────────────────────────────────────────
log("\n[10] Summary & Recommendations:")
log(f"    Dataset: {len(buys):,} USDC buy trades over ~{buys['day_num'].max()+1} days")
log(f"    Hot hours (above-median large-trade activity): {sorted(hot_hours)}")

# Best and worst hours overall
best_hour = hour_stats.loc[hour_stats["yes_resolution"].idxmax(), "hour_utc"]
worst_hour = hour_stats.loc[hour_stats["yes_resolution"].idxmin(), "hour_utc"]
log(f"    Best YES resolution hour:  {int(best_hour):02d} UTC ({hour_stats[hour_stats['hour_utc']==best_hour]['yes_resolution'].values[0]*100:.1f}%)")
log(f"    Worst YES resolution hour: {int(worst_hour):02d} UTC ({hour_stats[hour_stats['hour_utc']==worst_hour]['yes_resolution'].values[0]*100:.1f}%)")
log(f"    Lag-1 hour sentiment autocorr: {corr_sent:.4f}")
log(f"    Hourly direction momentum accuracy: {hour_acc:.4f} ({hour_acc*100:.2f}%)")

if hour_acc > 0.60:
    log("    FINDING: Strong hourly sentiment persistence (>60% accuracy)")
    log("    RECOMMENDATION: Trade with hourly momentum; double down when streak >= 2 hours")
elif hour_acc > 0.55:
    log("    FINDING: Moderate hourly sentiment persistence (55-60% accuracy)")
    log("    RECOMMENDATION: Use hour-of-day + momentum as secondary filter")
else:
    log("    FINDING: Weak hourly persistence")
    log("    RECOMMENDATION: Focus on specific hot hours rather than streak following")

log("\n" + "=" * 60)
log("END BACKTEST 3")
log("=" * 60)

with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
    f.write("\n".join(output))

print(f"\nSaved to {OUTPUT_PATH}")
