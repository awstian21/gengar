"""
sports_price_wr_backtest.py

Statistical Backtest: Sports Market Win Rate by Price Bucket
===========================================================
Fetches closed sports markets from Gamma API, maps token IDs to the
100M-trade parquet dataset, then calculates win rate (YES resolution rate)
for trades entered in each price bucket.

Price buckets:
  0.10-0.30  heavy underdog (price dropped a lot, cheap)
  0.30-0.50  moderate underdog
  0.50-0.65  slight favorite
  0.65-0.90  current GENGAR trading zone

Resolution logic:
  - outcomePrices[0] > 0.95  => YES won  (token 0 = YES token)
  - outcomePrices[0] < 0.05  => NO won
"""

import sys
import io
import os
import glob
import json
import time
import urllib.request
import urllib.error
from collections import defaultdict

import pandas as pd
import numpy as np

# ── Windows UTF-8 fix ──────────────────────────────────────────────────────────
if sys.platform == "win32":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

# ── Configuration ──────────────────────────────────────────────────────────────
PARQUET_DIR = r"C:/Users/W10/gengar-haunter/prediction-market-analysis/data/polymarket/trades"
GAMMA_BASE  = "https://gamma-api.polymarket.com"

# Fetch up to N*200 events (max batches)
MAX_EVENTS_BATCHES = 20        # 20 * 200 = 4000 events ceiling
EVENTS_LIMIT       = 200       # per request

# Sample 1 in STEP parquet files to stay fast while being statistically sound
# 40454 total files; step=40 → ~1011 files → ~10M trades
PARQUET_STEP = 40

# Price buckets to analyse
PRICE_BUCKETS = [
    (0.10, 0.30, "0.10-0.30  (heavy underdog / dropped token)"),
    (0.30, 0.50, "0.30-0.50  (moderate underdog)"),
    (0.50, 0.65, "0.50-0.65  (slight favorite)"),
    (0.65, 0.90, "0.65-0.90  (GENGAR trading zone)"),
]

USDC_DECIMALS = 1_000_000  # USDC = 6 decimals on-chain

# ── Helpers ────────────────────────────────────────────────────────────────────

def fetch_json(url: str, retries: int = 3, delay: float = 1.5):
    headers = {"User-Agent": "Mozilla/5.0 sports-backtest/1.0"}
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(delay * (attempt + 1))
            elif attempt == retries - 1:
                raise
        except Exception:
            if attempt == retries - 1:
                raise
            time.sleep(delay)
    return None


def parse_outcome_prices(raw):
    """Return list of floats from JSON string or list."""
    try:
        if isinstance(raw, str):
            raw = json.loads(raw)
        return [float(p) for p in raw]
    except Exception:
        return []


def parse_token_ids(raw):
    """Return list of token ID strings."""
    try:
        if isinstance(raw, str):
            raw = json.loads(raw)
        return [str(t) for t in raw]
    except Exception:
        return []


# ── Step 1: Fetch sports markets from Gamma API ────────────────────────────────

print("=" * 70)
print("STEP 1: Fetching closed sports markets from Gamma API")
print("=" * 70)

# token_id -> resolved_yes (True/False)
sports_token_resolution: dict[str, bool] = {}

total_markets = 0
resolved_markets = 0
offset = 0

for batch_num in range(MAX_EVENTS_BATCHES):
    url = (
        f"{GAMMA_BASE}/events"
        f"?closed=true&category=Sports"
        f"&limit={EVENTS_LIMIT}&offset={offset}"
    )
    try:
        events = fetch_json(url)
    except Exception as ex:
        print(f"  WARNING: fetch failed at offset {offset}: {ex}")
        break

    if not events:
        break

    for event in events:
        for market in event.get("markets", []):
            total_markets += 1
            op = parse_outcome_prices(market.get("outcomePrices", "[]"))
            tokens = parse_token_ids(market.get("clobTokenIds", "[]"))

            if not op or not tokens:
                continue

            # Require clear resolution (close to 0 or 1)
            yes_price = op[0] if len(op) > 0 else 0.5
            if yes_price > 0.95:
                resolved_yes = True
            elif yes_price < 0.05:
                resolved_yes = False
            else:
                continue  # ambiguous / not fully resolved

            resolved_markets += 1
            # YES token is index 0
            yes_token = tokens[0]
            sports_token_resolution[yes_token] = resolved_yes

    print(
        f"  Batch {batch_num+1:2d} | offset={offset:5d} | "
        f"events={len(events):3d} | sports tokens so far: {len(sports_token_resolution)}"
    )
    offset += EVENTS_LIMIT
    if len(events) < EVENTS_LIMIT:
        break

    time.sleep(0.3)  # be polite

print(f"\nTotal markets scanned : {total_markets:,}")
print(f"Resolved markets found: {resolved_markets:,}")
print(f"Unique YES tokens     : {len(sports_token_resolution):,}")
yes_count = sum(1 for v in sports_token_resolution.values() if v)
no_count  = sum(1 for v in sports_token_resolution.values() if not v)
print(f"  YES won: {yes_count:,}  |  NO won: {no_count:,}")

if not sports_token_resolution:
    print("ERROR: No sports markets found. Exiting.")
    sys.exit(1)

# ── Step 2: Load parquet sample and match token IDs ───────────────────────────

print("\n" + "=" * 70)
print("STEP 2: Loading parquet trade sample")
print("=" * 70)

all_files = sorted(glob.glob(PARQUET_DIR + "/*.parquet"))
sample_files = all_files[::PARQUET_STEP]
print(f"Total parquet files  : {len(all_files):,}")
print(f"Sample (step={PARQUET_STEP})       : {len(sample_files):,} files")

sports_token_set = set(sports_token_resolution.keys())

# Accumulators: bucket_lo -> list of resolved_yes booleans (per trade)
bucket_trades: dict[float, list] = {lo: [] for lo, hi, _ in PRICE_BUCKETS}

# Also track raw stats
total_parquet_trades = 0
sports_trades_found  = 0

COLS = ["maker_asset_id", "taker_asset_id", "maker_amount", "taker_amount"]

for i, fpath in enumerate(sample_files):
    if i % 100 == 0 and i > 0:
        print(f"  [{i}/{len(sample_files)}] sports trades so far: {sports_trades_found:,}")
    try:
        df = pd.read_parquet(fpath, columns=COLS)
    except Exception:
        continue

    total_parquet_trades += len(df)

    # BUY = maker spent USDC (maker_asset_id == '0') to receive token
    buys = df[df["maker_asset_id"] == "0"].copy()
    if buys.empty:
        continue

    # Token bought is taker_asset_id
    # Filter to sports tokens only
    buys = buys[buys["taker_asset_id"].isin(sports_token_set)]
    if buys.empty:
        continue

    # Calculate price = USDC_paid / tokens_received
    buys["price"] = buys["maker_amount"] / buys["taker_amount"].replace(0, np.nan)
    buys = buys.dropna(subset=["price"])
    # Sanity check: price must be 0 < p < 1
    buys = buys[(buys["price"] > 0.001) & (buys["price"] < 0.999)]

    for _, row in buys.iterrows():
        token_id = row["taker_asset_id"]
        price    = row["price"]
        resolved_yes = sports_token_resolution.get(token_id)
        if resolved_yes is None:
            continue

        sports_trades_found += 1
        for lo, hi, _ in PRICE_BUCKETS:
            if lo <= price < hi:
                bucket_trades[lo].append(resolved_yes)
                break

print(f"\nTotal parquet trades scanned   : {total_parquet_trades:,}")
print(f"Sports market buy-trades found : {sports_trades_found:,}")

# ── Step 3: Calculate win rates ───────────────────────────────────────────────

print("\n" + "=" * 70)
print("STEP 3: Win Rate by Price Bucket")
print("=" * 70)
print()

header = f"{'Price Bucket':<35} {'Trades':>8} {'YES wins':>9} {'WR %':>8}  {'95% CI'}"
print(header)
print("-" * 78)

results = []
for lo, hi, label in PRICE_BUCKETS:
    trades_list = bucket_trades[lo]
    n = len(trades_list)
    if n == 0:
        print(f"{label:<35} {'0':>8}  {'n/a':>8}  {'n/a':>8}  n/a")
        results.append((label, 0, 0, None, None, None))
        continue

    yes_wins = sum(1 for x in trades_list if x)
    wr = yes_wins / n
    # Wilson score interval (95% CI)
    z = 1.96
    denom = 1 + z**2 / n
    centre = (wr + z**2 / (2 * n)) / denom
    margin = z * np.sqrt(wr * (1 - wr) / n + z**2 / (4 * n**2)) / denom
    ci_lo = max(0, centre - margin)
    ci_hi = min(1, centre + margin)

    print(
        f"{label:<35} {n:>8,}  {yes_wins:>8,}  {wr*100:>7.1f}%"
        f"  [{ci_lo*100:.1f}% – {ci_hi*100:.1f}%]"
    )
    results.append((label, n, yes_wins, wr, ci_lo, ci_hi))

print()
print("=" * 70)
print("INTERPRETATION")
print("=" * 70)

# Key comparison
bucket_010_030 = next((r for r in results if "0.10-0.30" in r[0]), None)
bucket_065_090 = next((r for r in results if "0.65-0.90" in r[0]), None)

if bucket_010_030 and bucket_010_030[3] is not None:
    wr_low  = bucket_010_030[3]
    n_low   = bucket_010_030[1]
    print(f"\n  0.10-0.30 range  WR = {wr_low*100:.1f}%  (n={n_low:,})")
    if wr_low > 0.5:
        print("  => Tokens bought cheaply (0.10-0.30) WIN majority of the time.")
        print("     This suggests low-price tokens are undervalued by the market.")
    else:
        print("  => Tokens bought cheaply (0.10-0.30) LOSE majority of the time.")
        print("     Low price reflects correctly priced long shots.")

if bucket_065_090 and bucket_065_090[3] is not None:
    wr_high = bucket_065_090[3]
    n_high  = bucket_065_090[1]
    print(f"\n  0.65-0.90 range  WR = {wr_high*100:.1f}%  (n={n_high:,})")
    if wr_high > 0.65:
        print("  => Tokens bought near 0.65-0.90 WIN consistently (>65%).")
        print("     GENGAR zone shows positive EV at current price filter.")
    else:
        print("  => Tokens bought at 0.65-0.90 win less than implied probability.")
        print("     May indicate overpriced favorites in sports markets.")

if bucket_010_030 and bucket_065_090 and bucket_010_030[3] and bucket_065_090[3]:
    diff = bucket_065_090[3] - bucket_010_030[3]
    print(f"\n  WR difference (0.65-0.90 minus 0.10-0.30) = {diff*100:+.1f} pp")
    if diff > 0.10:
        print("  => STRONG evidence: higher entry price -> higher win rate.")
        print("     GENGAR zone (0.65-0.90) is SIGNIFICANTLY better than cheap buys.")
    elif diff > 0:
        print("  => Modest edge: higher entry price has slightly higher WR.")
    else:
        print("  => Cheap tokens actually WIN MORE than expensive entries.")
        print("     Contrarian / value strategy may have merit.")

print()
print("NOTES:")
print(f"  - Based on {sports_trades_found:,} buy trades across {len(sports_token_resolution):,} sports markets")
print(f"  - Parquet sample: {len(sample_files):,} files (1 in {PARQUET_STEP} of {len(all_files):,} total)")
print(f"  - 'WIN' = YES token resolved to 1.0 (outcome_prices[0] > 0.95)")
print(f"  - Price = USDC paid / YES tokens received")
print("=" * 70)
