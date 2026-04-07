"""
Part 4 (corrected): Whale Analysis with proper field parsing
"""
import json
import numpy as np
import pandas as pd
from collections import defaultdict
import sys
import io
import re
import datetime

if sys.stdout.encoding != 'utf-8':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

WALLETS = {
    "0x2d8b401d2f0e6937afebf18e19e11ca568a5260a": "btc_r8",
    "0x3a847382ad6fff9be1db4e073fd9b869f6884d44": "btc_r18",
    "0xeebde7a0e019a63e6b476eb425505b7b3e6eba30": "btc_r23",
    "0x476639d9845d7a0261cb005dae6473f089ff5a03": "btc_r46",
    "0x674887d1ac838099a48b629dff53f25b7b87ee08": "btc_r56",
    "0xa3d043b2da34f58045c6485d3f89b798b2b0ec04": "btc_r60",
    "0xd4253cf046d1e7080c2bab443737710d55a9c0e4": "btc_r83",
    "0xda8f19a077db26a7c640bd5055e0a750665f83d9": "btc_r105",
    "0x927f7694de44d19a72bce76254e628d1c141d215": "btc_r122",
    "0x28b976aa1ca37a46bb5be373bac7677d3dda531f": "btc_r169",
    "0x45bc74efa620b45c02308acaecdff1f7c06f978b": "btc_new1",
    "0xb6e9b13eff71f87342e8baeff56ae2afb3b53008": "btc_altsi",
    "0xb066420c951615bbda3cee4092b6c06b1a1ca0d7": "btc_b066",
    "0x1f3426a0283b25c59ef710d47957d3ca2fdf00f7": "btc_notabot",
    "0x7347d3291b321d2ee8d43d24aff244e7fb8c3d35": "btc_new3",
    "0xe9076a87c5ed90ef16e6fe6529c943baeca0cff6": "btc_new4",
    "0x5be33060fb3f9bd11e339dc51a16970876b6a082": "btc_minmin",
    "0x8d1d5d1c6041b13fc708b5d9f668070e1724ed4a": "btc_certova",
    "0xde74ffac7666be86da5126e0a1094b03932a0ef0": "btc_de74",
}

# Load saved activities
with open("D:/claude/polybot/research/whale_raw_activities.json") as f:
    raw_data = json.load(f)

def is_btc_market(activity):
    slug = activity.get("slug", "").lower()
    title = activity.get("title", "").lower()
    return "btc-updown" in slug or ("bitcoin" in title and ("up or down" in title or "higher" in title))

def get_market_type(activity):
    slug = activity.get("slug", "").lower()
    if "-5m-" in slug:
        return "5m"
    elif "-15m-" in slug:
        return "15m"
    elif "-4h-" in slug:
        return "4h"
    elif "-1h-" in slug:
        return "1h"
    else:
        return "other"

def get_direction(activity):
    """Get the bet direction: Up or Down"""
    outcome = activity.get("outcome", "")
    if isinstance(outcome, str):
        outcome_lower = outcome.lower()
        if outcome_lower in ["up", "yes", "higher"]:
            return "UP"
        elif outcome_lower in ["down", "no", "lower"]:
            return "DOWN"
    # Fall back to outcomeIndex: 0 usually = first option (Up/Yes)
    idx = activity.get("outcomeIndex", -1)
    if idx == 0:
        return "UP"
    elif idx == 1:
        return "DOWN"
    return "UNKNOWN"

# Now we need to determine WIN/LOSS
# The API doesn't give us resolution directly for each trade
# But we can look at SELL activities: if they sold at a higher price than they bought, they won
# Or if they bought YES and final redemption happened at 1.0, they won

def analyze_wallet_v2(alias, activities):
    # Filter to BTC trades only (not ETH, etc)
    btc_acts = [a for a in activities if is_btc_market(a)]

    if not btc_acts:
        return None

    # Group by market (slug = one specific market instance)
    markets = defaultdict(list)
    for a in btc_acts:
        slug = a.get("slug", "unknown")
        markets[slug].append(a)

    mkt_type_counts = defaultdict(int)
    direction_counts = defaultdict(int)
    prices = []
    hours = []
    usdc_sizes = []

    # Track win/loss by looking at BUY vs SELL pairs within same market
    won_count = 0
    lost_count = 0
    unknown_count = 0

    market_stats = []

    for slug, mkt_acts in markets.items():
        mkt_type = get_market_type(mkt_acts[0])
        mkt_type_counts[mkt_type] += 1

        buys = [a for a in mkt_acts if a.get("side", "").upper() == "BUY"]
        sells = [a for a in mkt_acts if a.get("side", "").upper() == "SELL"]

        if buys:
            avg_buy_price = np.mean([float(a.get("price", 0.5)) for a in buys])
            total_buy_usdc = sum([float(a.get("usdcSize", 0)) for a in buys])
            direction = get_direction(buys[0])
            direction_counts[direction] += 1

            # Infer win/loss from sell price
            if sells:
                avg_sell_price = np.mean([float(a.get("price", 0.5)) for a in sells])
                if avg_sell_price > avg_buy_price:
                    won_count += 1
                else:
                    lost_count += 1
            else:
                # No sell = held to resolution
                # We can try to infer: if they bought at very high price (>0.9), likely won
                # If at very low price (<0.1), hard to tell
                unknown_count += 1

            prices.append(avg_buy_price)
            usdc_sizes.append(total_buy_usdc)

            # Timestamp
            ts = buys[0].get("timestamp", 0)
            if ts:
                dt = datetime.datetime.fromtimestamp(int(ts))
                hours.append(dt.hour)

            market_stats.append({
                "slug": slug,
                "mkt_type": mkt_type,
                "direction": direction,
                "avg_buy_price": avg_buy_price,
                "total_usdc": total_buy_usdc,
                "n_buys": len(buys),
                "n_sells": len(sells),
                "hour": hours[-1] if hours else -1,
            })

    # Calculate win rate from sell-based inference
    n_with_outcome = won_count + lost_count
    win_rate_inferred = won_count / n_with_outcome if n_with_outcome > 0 else None

    result = {
        "alias": alias,
        "total_activities": len(activities),
        "btc_activities": len(btc_acts),
        "unique_btc_markets": len(markets),
        "mkt_type_5m": mkt_type_counts.get("5m", 0),
        "mkt_type_15m": mkt_type_counts.get("15m", 0),
        "mkt_type_4h": mkt_type_counts.get("4h", 0),
        "mkt_type_other": mkt_type_counts.get("other", 0),
        "dir_UP": direction_counts.get("UP", 0),
        "dir_DOWN": direction_counts.get("DOWN", 0),
        "avg_buy_price": np.mean(prices) if prices else 0,
        "median_buy_price": np.median(prices) if prices else 0,
        "avg_position_usdc": np.mean(usdc_sizes) if usdc_sizes else 0,
        "avg_hour_utc": np.mean(hours) if hours else -1,
        "peak_hours": sorted(pd.Series(hours).value_counts().head(3).index.tolist()) if hours else [],
        "win_count_inferred": won_count,
        "loss_count_inferred": lost_count,
        "unknown_count": unknown_count,
        "win_rate_inferred": win_rate_inferred,
        "market_stats": market_stats,
    }

    return result

print("="*80)
print("WHALE WALLET ANALYSIS v2 (Corrected)")
print("="*80)

all_results = []
for wallet_addr, alias in WALLETS.items():
    if alias in raw_data:
        activities = raw_data[alias]
        # Load full data from file
        result = analyze_wallet_v2(alias, activities)
        if result:
            all_results.append(result)

# ============================================================
# DISPLAY RESULTS
# ============================================================

print(f"\n{'Alias':<15} {'Total':>6} {'BTC':>5} {'Mkts':>5} {'5m':>4} {'15m':>5} {'4h':>4} {'UP%':>5} {'AvgP':>7} {'MedP':>7} {'AvgUSDC':>8}")
print("-"*85)
for r in all_results:
    total_dir = r["dir_UP"] + r["dir_DOWN"]
    up_pct = r["dir_UP"] / total_dir * 100 if total_dir > 0 else 0
    print(f"{r['alias']:<15} {r['total_activities']:>6} {r['btc_activities']:>5} "
          f"{r['unique_btc_markets']:>5} {r['mkt_type_5m']:>4} {r['mkt_type_15m']:>5} "
          f"{r['mkt_type_4h']:>4} {up_pct:>4.0f}% "
          f"{r['avg_buy_price']:>7.3f} {r['median_buy_price']:>7.3f} {r['avg_position_usdc']:>8.2f}")

print("\n--- WIN RATE (Inferred from BUY/SELL pairs) ---")
print(f"{'Alias':<15} {'W/L Inferred':>15} {'Win Rate':>10} {'N Unknown':>12} {'Interpretation'}")
print("-"*70)
for r in all_results:
    wr = r["win_rate_inferred"]
    w = r["win_count_inferred"]
    l = r["loss_count_inferred"]
    u = r["unknown_count"]
    if wr is not None and (w + l) >= 5:
        interp = "PROFITABLE" if wr > 0.55 else ("LOSING" if wr < 0.45 else "MARGINAL")
        print(f"{r['alias']:<15} {w}/{l} = {w+l:>4} pairs {wr*100:>8.1f}% {u:>10}   {interp}")
    else:
        print(f"{r['alias']:<15} {w}/{l} = {w+l:>4} pairs {'N/A':>8}  {u:>10}   (insufficient data)")

print("\n--- MARKET TYPE PREFERENCE ---")
for r in all_results:
    total_typed = r["mkt_type_5m"] + r["mkt_type_15m"] + r["mkt_type_4h"]
    if total_typed > 0:
        p5m = r["mkt_type_5m"] / total_typed * 100
        p15m = r["mkt_type_15m"] / total_typed * 100
        p4h = r["mkt_type_4h"] / total_typed * 100
        preferred = "5min" if r["mkt_type_5m"] > r["mkt_type_15m"] else "15min"
        print(f"  {r['alias']:<15}: 5m={p5m:.0f}%, 15m={p15m:.0f}%, 4h={p4h:.0f}% [prefers {preferred}]")

print("\n--- PEAK TRADING HOURS (UTC) ---")
for r in all_results:
    if r.get("avg_hour_utc", -1) >= 0:
        print(f"  {r['alias']:<15}: avg={r['avg_hour_utc']:.1f}h, peak={r['peak_hours']}")

print("\n--- ENTRY PRICE ANALYSIS ---")
for r in all_results:
    mstats = r.get("market_stats", [])
    if not mstats:
        continue
    prices = [m["avg_buy_price"] for m in mstats]
    pct_below_45 = np.mean([p < 0.45 for p in prices]) * 100
    pct_45_55 = np.mean([0.45 <= p <= 0.55 for p in prices]) * 100
    pct_above_55 = np.mean([p > 0.55 for p in prices]) * 100

    style = "DEEP VALUE" if pct_below_45 > 40 else ("FAIR VALUE" if pct_45_55 > 40 else "HIGH PRICED")
    print(f"  {r['alias']:<15}: <45%={pct_below_45:.0f}%, 45-55%={pct_45_55:.0f}%, >55%={pct_above_55:.0f}% [{style}]")

# ============================================================
# AGGREGATE PATTERNS
# ============================================================
print("\n" + "="*80)
print("AGGREGATE WHALE INSIGHTS")
print("="*80)

# All prices pooled
all_prices = []
all_hours = []
all_dirs = []
all_5m = 0
all_15m = 0
all_4h = 0

for r in all_results:
    mstats = r.get("market_stats", [])
    for m in mstats:
        all_prices.append(m["avg_buy_price"])
        if m["hour"] >= 0:
            all_hours.append(m["hour"])
        all_dirs.append(m["direction"])
    all_5m += r["mkt_type_5m"]
    all_15m += r["mkt_type_15m"]
    all_4h += r["mkt_type_4h"]

total_mkts = all_5m + all_15m + all_4h
print(f"\nMarket Type Distribution:")
print(f"  5min: {all_5m} ({all_5m/total_mkts*100:.1f}%)")
print(f"  15min: {all_15m} ({all_15m/total_mkts*100:.1f}%)")
print(f"  4h: {all_4h} ({all_4h/total_mkts*100:.1f}%)")

print(f"\nEntry Price Distribution (pooled):")
print(f"  Mean: ${np.mean(all_prices):.3f}")
print(f"  Median: ${np.median(all_prices):.3f}")
print(f"  % < $0.40: {np.mean([p < 0.40 for p in all_prices])*100:.1f}%")
print(f"  % $0.40-$0.60: {np.mean([0.40 <= p <= 0.60 for p in all_prices])*100:.1f}%")
print(f"  % > $0.60: {np.mean([p > 0.60 for p in all_prices])*100:.1f}%")

print(f"\nDirection Preference (pooled):")
up_count = all_dirs.count("UP")
down_count = all_dirs.count("DOWN")
total_d = up_count + down_count
print(f"  UP bets: {up_count} ({up_count/total_d*100:.1f}%)")
print(f"  DOWN bets: {down_count} ({down_count/total_d*100:.1f}%)")

print(f"\nTrading Hours (UTC, pooled):")
if all_hours:
    hour_series = pd.Series(all_hours)
    top_hours = hour_series.value_counts().head(5)
    print(f"  Mean hour: {np.mean(all_hours):.1f}h UTC")
    print(f"  Top 5 hours: {list(top_hours.index)}")
    for h, cnt in top_hours.items():
        print(f"    {h:02d}:00 UTC = {cnt} trades ({cnt/len(all_hours)*100:.1f}%)")

# Price preference vs timing: do whales enter early (fair price) or late (biased price)?
print(f"\nPrice by Entry Type:")
below_40 = [m for r in all_results for m in r.get("market_stats", []) if m["avg_buy_price"] < 0.40]
above_60 = [m for r in all_results for m in r.get("market_stats", []) if m["avg_buy_price"] > 0.60]
fair_range = [m for r in all_results for m in r.get("market_stats", []) if 0.40 <= m["avg_buy_price"] <= 0.60]
print(f"  Deep value (<$0.40): {len(below_40)} entries — these are likely 'lock' bets with high conviction")
print(f"  Fair value ($0.40-$0.60): {len(fair_range)} entries — standard entries")
print(f"  Expensive (>$0.60): {len(above_60)} entries — already-moved markets")

# Save results
with open("D:/claude/polybot/research/whale_analysis_v2.json", "w") as f:
    # Remove detailed market_stats to keep file size manageable
    slim_results = [{k: v for k, v in r.items() if k != "market_stats"} for r in all_results]
    json.dump(slim_results, f, indent=2, default=str)

print("\nResults saved to D:/claude/polybot/research/whale_analysis_v2.json")
