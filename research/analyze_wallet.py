#!/usr/bin/env python3
"""Wallet analysis script for 0x2005d16a84ceefa912d4e380cd32e7ff827875ea"""
import json
import sys
import urllib.request
from datetime import datetime, timezone
from collections import defaultdict, Counter
import statistics

WALLET = "0x2005d16a84ceefa912d4e380cd32e7ff827875ea"

def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))

print("Fetching data...", flush=True)

# Fetch value/PnL
value_data = fetch(f"https://data-api.polymarket.com/value?user={WALLET}")
print(f"Portfolio value: ${value_data[0]['value']:,.2f}" if value_data else "Value: N/A")

# Fetch positions
positions_data = fetch(f"https://data-api.polymarket.com/positions?user={WALLET}")
print(f"Open positions: {len(positions_data)}", flush=True)

# Fetch activity
activity_data = fetch(f"https://data-api.polymarket.com/activity?user={WALLET}&limit=1000")
print(f"Activity records: {len(activity_data)}", flush=True)

# Filter trades only
trades = [r for r in activity_data if r.get("type") == "TRADE"]
print(f"Trade records: {len(trades)}", flush=True)

if not trades:
    print("No trades found.")
    sys.exit(1)

# ---- BASIC STATS ----
print("\n=== BASIC STATS ===")
print(f"Fields: {list(trades[0].keys())}")

# Timestamps
timestamps = [t["timestamp"] for t in trades]
oldest = datetime.fromtimestamp(min(timestamps), tz=timezone.utc)
newest = datetime.fromtimestamp(max(timestamps), tz=timezone.utc)
print(f"Date range: {oldest.strftime('%Y-%m-%d')} to {newest.strftime('%Y-%m-%d')}")

# USDC sizes (cost basis of each trade)
usdc_sizes = [t.get("usdcSize", 0) for t in trades]
print(f"Avg trade USDC size: ${statistics.mean(usdc_sizes):.2f}")
print(f"Median trade USDC size: ${statistics.median(usdc_sizes):.2f}")
print(f"Min/Max: ${min(usdc_sizes):.2f} / ${max(usdc_sizes):.2f}")
print(f"Total USDC spent (buys): ${sum(u for u,t in zip(usdc_sizes, trades) if t.get('side')=='BUY'):,.2f}")

# Prices
prices = [t.get("price", 0) for t in trades]
print(f"Avg entry price: ${statistics.mean(prices):.3f}")
print(f"Median price: ${statistics.median(prices):.3f}")

# Sides
sides = Counter(t.get("side") for t in trades)
print(f"BUY/SELL split: {sides}")

# Outcomes (YES/NO)
outcomes = Counter(t.get("outcome") for t in trades)
print(f"Outcome distribution: {dict(outcomes)}")

# ---- CATEGORY DETECTION ----
print("\n=== MARKET CATEGORIES ===")
# Identify categories from titles/slugs
sports_keywords = ["nba", "nfl", "mlb", "nhl", "soccer", "football", "tennis", "wta", "atp", "ufc", "mma",
                   "champions", "premier", "serie", "bundesliga", "ligue", "laliga", "la liga", "copa",
                   "world cup", "euro", "olympic", "f1", "formula", "nascar", "golf", "pga", "cricket",
                   "rugby", "boxing", "match", "game", "championship", "league", "cup", "draw",
                   "nba", "ncaa", "wnba"]
crypto_keywords = ["bitcoin", "btc", "eth", "ethereum", "crypto", "defi", "sol", "solana", "xrp", "bnb",
                   "doge", "pepe", "coinbase", "binance", "bybit", "altcoin", "token"]
politics_keywords = ["president", "election", "trump", "biden", "senate", "congress", "democrat", "republican",
                     "white house", "supreme court", "vote", "policy", "tariff", "fed", "federal reserve"]
culture_keywords = ["oscar", "emmy", "grammy", "award", "celebrity", "tv show", "movie", "film"]

def categorize(title):
    t = title.lower()
    if any(k in t for k in sports_keywords):
        return "sports"
    if any(k in t for k in crypto_keywords):
        return "crypto"
    if any(k in t for k in politics_keywords):
        return "politics"
    if any(k in t for k in culture_keywords):
        return "culture"
    return "other"

# Group by market (conditionId)
markets = defaultdict(list)
for t in trades:
    markets[t.get("conditionId")].append(t)

print(f"Unique markets traded: {len(markets)}")

# Categorize each market
market_categories = {}
for cid, ts in markets.items():
    title = ts[0].get("title", "")
    market_categories[cid] = categorize(title)

cat_counts = Counter(market_categories.values())
print(f"Markets by category: {dict(cat_counts)}")

# Trades by category
trade_cats = Counter(market_categories[t.get("conditionId")] for t in trades)
print(f"Trades by category: {dict(trade_cats)}")

# Sports sub-categorization
sports_markets = [(cid, ts[0].get("title","")) for cid, ts in markets.items()
                   if market_categories[cid] == "sports"]
print(f"\nSports markets sample ({min(10,len(sports_markets))}):")
for cid, title in sports_markets[:10]:
    print(f"  - {title}")

# ---- TIMING ANALYSIS ----
print("\n=== TIMING ANALYSIS ===")
hour_counts = Counter(datetime.fromtimestamp(t["timestamp"], tz=timezone.utc).hour for t in trades)
print("Trades by UTC hour (top 5):")
for hour, count in sorted(hour_counts.items(), key=lambda x: -x[1])[:8]:
    print(f"  {hour:02d}:00 UTC — {count} trades")

# ---- WIN RATE ANALYSIS ----
print("\n=== WIN RATE ANALYSIS ===")
# For completed markets: we need to identify wins vs losses
# A BUY is a win if the outcome they bought resolved YES (price goes to 1.0)
# We check positions data for realized PnL

# From positions: get realized PnL per condition
pos_by_cond = {}
for p in positions_data:
    cid = p.get("conditionId")
    if cid:
        pos_by_cond[cid] = p

# Positions with realized PnL
completed_positions = [p for p in positions_data if p.get("realizedPnl", 0) != 0 or p.get("cashPnl", 0) != 0]
print(f"Positions with PnL data: {len(positions_data)}")
print(f"Positions with realized PnL != 0: {len([p for p in positions_data if p.get('realizedPnl', 0) != 0])}")

# Analyze current positions
total_cash_pnl = sum(p.get("cashPnl", 0) for p in positions_data)
total_realized_pnl = sum(p.get("realizedPnl", 0) for p in positions_data)
print(f"Total unrealized PnL (open positions): ${total_cash_pnl:,.2f}")
print(f"Total realized PnL (from positions endpoint): ${total_realized_pnl:,.2f}")

# Portfolio value breakdown
total_current_value = sum(p.get("currentValue", 0) for p in positions_data)
total_initial_value = sum(p.get("initialValue", 0) for p in positions_data)
print(f"Open positions total current value: ${total_current_value:,.2f}")
print(f"Open positions total initial value: ${total_initial_value:,.2f}")

# Sample positions
print("\nSample positions (top 5 by current value):")
sorted_pos = sorted(positions_data, key=lambda p: p.get("currentValue",0), reverse=True)
for p in sorted_pos[:5]:
    print(f"  {p.get('title','?')[:60]} | outcome:{p.get('outcome')} | "
          f"size:{p.get('size',0):.0f} | avgPx:{p.get('avgPrice',0):.3f} | "
          f"curPx:{p.get('curPrice',0):.3f} | cashPnl:${p.get('cashPnl',0):,.0f} | "
          f"realPnl:${p.get('realizedPnl',0):,.0f}")

# ---- TRADE SIZE DISTRIBUTION ----
print("\n=== TRADE SIZE DISTRIBUTION ===")
buy_trades = [t for t in trades if t.get("side") == "BUY"]
sell_trades = [t for t in trades if t.get("side") == "SELL"]
buy_usdc = [t.get("usdcSize", 0) for t in buy_trades]
if buy_usdc:
    print(f"BUY trades: {len(buy_trades)}")
    print(f"  Avg USDC per buy: ${statistics.mean(buy_usdc):.2f}")
    print(f"  Median: ${statistics.median(buy_usdc):.2f}")
    buckets = {"<$1": 0, "$1-5": 0, "$5-25": 0, "$25-100": 0, "$100-500": 0, ">$500": 0}
    for u in buy_usdc:
        if u < 1: buckets["<$1"] += 1
        elif u < 5: buckets["$1-5"] += 1
        elif u < 25: buckets["$5-25"] += 1
        elif u < 100: buckets["$25-100"] += 1
        elif u < 500: buckets["$100-500"] += 1
        else: buckets[">$500"] += 1
    print(f"  Size distribution: {buckets}")

# ---- MARKET CONCENTRATION ----
print("\n=== MARKET CONCENTRATION ===")
market_usdc = defaultdict(float)
for t in trades:
    if t.get("side") == "BUY":
        market_usdc[t.get("conditionId")] += t.get("usdcSize", 0)

# top markets by spend
top_markets = sorted(market_usdc.items(), key=lambda x: -x[1])[:15]
print("Top 15 markets by USDC spent (BUY):")
for cid, usdc in top_markets:
    ts = markets.get(cid, [{}])
    title = ts[0].get("title", "?") if ts else "?"
    cat = market_categories.get(cid, "?")
    print(f"  ${usdc:,.0f} | [{cat}] {title[:70]}")

# ---- RECENT ACTIVITY (30d and 7d) ----
print("\n=== RECENT ACTIVITY ===")
now_ts = max(timestamps)
day30_ts = now_ts - 30*86400
day7_ts = now_ts - 7*86400

trades_30d = [t for t in trades if t.get("timestamp", 0) >= day30_ts]
trades_7d = [t for t in trades if t.get("timestamp", 0) >= day7_ts]
buys_30d = [t for t in trades_30d if t.get("side") == "BUY"]
buys_7d = [t for t in trades_7d if t.get("side") == "BUY"]

print(f"Trades last 30d: {len(trades_30d)} (buys: {len(buys_30d)})")
print(f"Trades last 7d: {len(trades_7d)} (buys: {len(buys_7d)})")
if buys_30d:
    print(f"USDC spent last 30d: ${sum(t.get('usdcSize',0) for t in buys_30d):,.2f}")
if buys_7d:
    print(f"USDC spent last 7d: ${sum(t.get('usdcSize',0) for t in buys_7d):,.2f}")

# ---- PRICE RANGE ANALYSIS ----
print("\n=== ENTRY PRICE ANALYSIS ===")
buy_prices = [t.get("price", 0) for t in buy_trades]
if buy_prices:
    buckets_px = {"<0.40": 0, "0.40-0.65": 0, "0.65-0.85": 0, "0.85-0.95": 0, ">0.95": 0}
    for p in buy_prices:
        if p < 0.40: buckets_px["<0.40"] += 1
        elif p < 0.65: buckets_px["0.40-0.65"] += 1
        elif p < 0.85: buckets_px["0.65-0.85"] += 1
        elif p < 0.95: buckets_px["0.85-0.95"] += 1
        else: buckets_px[">0.95"] += 1
    print(f"Entry price distribution: {buckets_px}")

# ---- SPORTS DEEP DIVE ----
print("\n=== SPORTS DEEP DIVE ===")
sports_trades = [t for t in trades if market_categories.get(t.get("conditionId")) == "sports"]
sports_buys = [t for t in sports_trades if t.get("side") == "BUY"]
if sports_buys:
    sports_usdc = [t.get("usdcSize", 0) for t in sports_buys]
    sports_prices = [t.get("price", 0) for t in sports_buys]
    print(f"Sports buy trades: {len(sports_buys)}")
    print(f"Avg sports trade size: ${statistics.mean(sports_usdc):.2f}")
    print(f"Avg sports entry price: ${statistics.mean(sports_prices):.3f}")

    # YES vs NO in sports
    sports_outcomes = Counter(t.get("outcome") for t in sports_buys)
    print(f"Sports outcome bias (BUY): {dict(sports_outcomes)}")

# ---- PROFIT ESTIMATE FROM TRADES CLOSED ----
print("\n=== ESTIMATED WIN RATE FROM POSITIONS ===")
# Positions with significant realized PnL indicate closed trades
winning_pos = [p for p in positions_data if p.get("realizedPnl", 0) > 0]
losing_pos = [p for p in positions_data if p.get("realizedPnl", 0) < 0]
print(f"Positions with positive realized PnL: {len(winning_pos)}")
print(f"Positions with negative realized PnL: {len(losing_pos)}")

# Current open positions by price (near 1 = winning, near 0 = losing)
winning_open = [p for p in positions_data if p.get("curPrice", 0.5) > 0.80 and p.get("currentValue", 0) > 100]
losing_open = [p for p in positions_data if p.get("curPrice", 0.5) < 0.20 and p.get("initialValue", 0) > 100]
print(f"Open positions likely winning (curPrice>0.80, val>$100): {len(winning_open)}")
print(f"Open positions likely losing (curPrice<0.20, val>$100): {len(losing_open)}")

print("\n=== PSEUDONYM AND PROFILE ===")
if trades:
    t = trades[0]
    print(f"Name: {t.get('name', 'N/A')}")
    print(f"Pseudonym: {t.get('pseudonym', 'N/A')}")
    print(f"Bio: {t.get('bio', 'N/A')}")

print("\n=== ALL DONE ===")
