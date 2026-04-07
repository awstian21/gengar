"""
Part 4: Whale Wallet Analysis on Polymarket BTC Markets
Fetches activity data for all 19 whale wallets
"""
import requests
import json
import time
import numpy as np
import pandas as pd
from collections import defaultdict
import sys
import io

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

BASE_URL = "https://data-api.polymarket.com/activity"

def fetch_wallet_activity(wallet_addr, limit=500):
    """Fetch trading activity for a wallet"""
    all_activities = []
    offset = 0

    while True:
        params = {
            "user": wallet_addr,
            "limit": limit,
            "offset": offset,
        }
        try:
            r = requests.get(BASE_URL, params=params, timeout=30)
            r.raise_for_status()
            data = r.json()

            if not data or len(data) == 0:
                break

            all_activities.extend(data)

            if len(data) < limit:
                break

            offset += limit
            time.sleep(0.3)

            # Cap at 2000 records per wallet to avoid too much data
            if len(all_activities) >= 2000:
                break

        except Exception as e:
            print(f"  Error fetching {wallet_addr[:10]}: {e}")
            break

    return all_activities

def is_btc_market(activity):
    """Check if activity is related to BTC Up/Down market"""
    title = activity.get("title", "").lower()
    question = activity.get("question", "").lower()

    btc_keywords = ["btc", "bitcoin"]
    time_keywords = ["5 min", "5min", "15 min", "15min", "higher", "lower", "up", "down"]

    text = f"{title} {question}"

    is_btc = any(kw in text for kw in btc_keywords)
    is_directional = any(kw in text for kw in time_keywords)

    return is_btc and is_directional

def classify_market_type(activity):
    """Classify as 5min or 15min market"""
    title = activity.get("title", "").lower()
    question = activity.get("question", "").lower()
    text = f"{title} {question}"

    if "5 min" in text or "5min" in text or "5-min" in text:
        return "5m"
    elif "15 min" in text or "15min" in text or "15-min" in text:
        return "15m"
    else:
        return "other"

def analyze_wallet(wallet_addr, alias, activities):
    """Analyze trading patterns for a single wallet"""
    if not activities:
        return None

    # Filter to BTC directional markets
    btc_activities = [a for a in activities if is_btc_market(a)]

    results = {
        "wallet": wallet_addr,
        "alias": alias,
        "total_activities": len(activities),
        "btc_activities": len(btc_activities),
    }

    if len(btc_activities) == 0:
        return results

    # Analyze BTC trades
    prices = []
    directions = []
    hours = []
    mkt_types = []
    outcomes = []

    for a in btc_activities:
        # Price
        price = a.get("price", a.get("usdcSize", 0))
        if isinstance(price, str):
            try:
                price = float(price)
            except:
                price = 0.5

        # Direction (YES/NO)
        outcome_col = a.get("outcome", a.get("side", ""))
        direction = str(outcome_col).upper()

        # Size
        size = a.get("size", 0)
        if isinstance(size, str):
            try:
                size = float(size)
            except:
                size = 0

        # Timestamp / hour
        ts = a.get("timestamp", a.get("createdAt", 0))
        if ts:
            try:
                import datetime
                if isinstance(ts, (int, float)):
                    dt = datetime.datetime.fromtimestamp(ts)
                else:
                    dt = datetime.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
                hour = dt.hour
            except:
                hour = -1
        else:
            hour = -1

        # Market type
        mkt_type = classify_market_type(a)

        prices.append(price)
        directions.append(direction)
        hours.append(hour)
        mkt_types.append(mkt_type)

        # Try to get P&L info
        # Check various fields
        won = None
        if "won" in a:
            won = bool(a["won"])
        elif "redeemable" in a:
            won = float(a.get("redeemable", 0)) > 0
        elif "profit" in a:
            won = float(a.get("profit", 0)) > 0
        outcomes.append(won)

    results["avg_price"] = np.mean(prices) if prices else 0
    results["min_price"] = np.min(prices) if prices else 0
    results["max_price"] = np.max(prices) if prices else 0

    # Direction preference
    yes_count = directions.count("YES")
    no_count = directions.count("NO")
    total_dir = yes_count + no_count
    results["pct_yes"] = yes_count / total_dir if total_dir > 0 else 0
    results["pct_no"] = no_count / total_dir if total_dir > 0 else 0

    # Market type preference
    m_types = pd.Series(mkt_types)
    results["pct_5m"] = (m_types == "5m").mean()
    results["pct_15m"] = (m_types == "15m").mean()

    # Hour analysis
    valid_hours = [h for h in hours if h >= 0]
    if valid_hours:
        results["avg_hour_utc"] = np.mean(valid_hours)
        results["most_active_hour"] = pd.Series(valid_hours).value_counts().index[0]
        results["peak_hours"] = sorted(pd.Series(valid_hours).value_counts().head(3).index.tolist())
    else:
        results["avg_hour_utc"] = -1
        results["most_active_hour"] = -1
        results["peak_hours"] = []

    # Win rate (where we have data)
    known_outcomes = [o for o in outcomes if o is not None]
    if known_outcomes:
        results["win_rate"] = np.mean(known_outcomes)
        results["n_with_outcome"] = len(known_outcomes)
    else:
        results["win_rate"] = None
        results["n_with_outcome"] = 0

    # Price distribution: are they entry low (contrarian) or high (momentum)?
    if prices:
        results["pct_below_0.5"] = np.mean([p < 0.5 for p in prices])
        results["pct_above_0.5"] = np.mean([p > 0.5 for p in prices])
        results["pct_between_0.4_0.6"] = np.mean([0.4 <= p <= 0.6 for p in prices])

    return results

# ============================================================
# MAIN EXECUTION
# ============================================================
print("="*80)
print("WHALE WALLET ANALYSIS")
print("="*80)
print(f"Analyzing {len(WALLETS)} wallets...")
print()

all_wallet_results = []
all_activities_raw = {}

for wallet_addr, alias in WALLETS.items():
    print(f"  Fetching {alias} ({wallet_addr[:10]}...)...")
    activities = fetch_wallet_activity(wallet_addr)
    print(f"    Got {len(activities)} activities")

    all_activities_raw[alias] = activities
    result = analyze_wallet(wallet_addr, alias, activities)
    if result:
        all_wallet_results.append(result)
    time.sleep(0.5)

print()
print("="*80)
print("WHALE ANALYSIS RESULTS")
print("="*80)

# Summary table
print(f"\n{'Alias':<15} {'Total':>7} {'BTC':>5} {'Avg Price':>10} {'YES%':>6} {'5m%':>5} {'15m%':>6} {'Peak Hours':<20}")
print("-"*80)

for r in all_wallet_results:
    if r.get("btc_activities", 0) > 0:
        peak_h = str(r.get("peak_hours", []))
        print(f"{r['alias']:<15} {r['total_activities']:>7} {r['btc_activities']:>5} "
              f"{r['avg_price']:>10.3f} {r.get('pct_yes', 0)*100:>5.1f}% "
              f"{r.get('pct_5m', 0)*100:>4.1f}% {r.get('pct_15m', 0)*100:>5.1f}% "
              f"{peak_h:<20}")

# Win rate analysis
print("\n--- WIN RATE ANALYSIS (wallets with outcome data) ---")
win_rate_data = [(r["alias"], r["win_rate"], r["n_with_outcome"]) for r in all_wallet_results
                 if r.get("win_rate") is not None and r.get("n_with_outcome", 0) > 0]
if win_rate_data:
    for alias, wr, n in sorted(win_rate_data, key=lambda x: -x[1]):
        print(f"  {alias}: WR={wr*100:.1f}% (N={n})")
else:
    print("  No win rate data available from API (outcome field not present)")

# Price preference analysis
print("\n--- PRICE ENTRY PATTERNS ---")
for r in all_wallet_results:
    if r.get("btc_activities", 0) >= 10:
        below50 = r.get("pct_below_0.5", 0)
        above50 = r.get("pct_above_0.5", 0)
        style = "CONTRARIAN" if below50 > 0.6 else ("MOMENTUM" if above50 > 0.6 else "BALANCED")
        print(f"  {r['alias']}: {below50*100:.0f}% below $0.50, {above50*100:.0f}% above $0.50 [{style}]")

# Hour analysis
print("\n--- TRADING HOURS (UTC) ---")
for r in all_wallet_results:
    if r.get("btc_activities", 0) >= 5:
        avg_h = r.get("avg_hour_utc", -1)
        peak = r.get("most_active_hour", -1)
        if avg_h >= 0:
            print(f"  {r['alias']}: avg={avg_h:.1f}h UTC, peak={peak}h UTC")

# Market type preference
print("\n--- MARKET TYPE PREFERENCE ---")
for r in all_wallet_results:
    if r.get("btc_activities", 0) >= 5:
        p5m = r.get("pct_5m", 0) * 100
        p15m = r.get("pct_15m", 0) * 100
        preferred = "5min" if p5m > p15m else "15min"
        print(f"  {r['alias']}: {p5m:.0f}% 5min, {p15m:.0f}% 15min [prefers {preferred}]")

# Aggregate stats
print("\n--- AGGREGATE PATTERNS ACROSS ALL WHALES ---")
all_avg_prices = [r["avg_price"] for r in all_wallet_results if r.get("btc_activities", 0) >= 5]
all_pct_yes = [r.get("pct_yes", 0) for r in all_wallet_results if r.get("btc_activities", 0) >= 5]
all_pct_5m = [r.get("pct_5m", 0) for r in all_wallet_results if r.get("btc_activities", 0) >= 5]
all_hours = [r.get("avg_hour_utc", -1) for r in all_wallet_results if r.get("avg_hour_utc", -1) >= 0]

if all_avg_prices:
    print(f"  Avg entry price across wallets: ${np.mean(all_avg_prices):.3f}")
    print(f"  Range: ${np.min(all_avg_prices):.3f} - ${np.max(all_avg_prices):.3f}")
if all_pct_yes:
    print(f"  Overall YES preference: {np.mean(all_pct_yes)*100:.1f}%")
if all_pct_5m:
    print(f"  5min market preference: {np.mean(all_pct_5m)*100:.1f}%")
if all_hours:
    print(f"  Most active UTC hours: avg={np.mean(all_hours):.1f}h")

# Save raw data
with open("D:/claude/polybot/research/whale_raw_activities.json", "w") as f:
    # Limit data size
    summary_data = {alias: acts[:100] for alias, acts in all_activities_raw.items()}
    json.dump(summary_data, f, indent=2, default=str)

# Save analysis results
with open("D:/claude/polybot/research/whale_analysis_results.json", "w") as f:
    json.dump(all_wallet_results, f, indent=2, default=str)

print("\nWhale analysis data saved!")
print(f"  D:/claude/polybot/research/whale_raw_activities.json")
print(f"  D:/claude/polybot/research/whale_analysis_results.json")
