"""
BTC Up-or-Down 15m Backtest using actual Polymarket CLOB trade data.

Data source: C:/Users/W10/gengar-haunter/prediction-market-analysis/data/polymarket/
  - markets/*.parquet  : market metadata (question, clob_token_ids, outcome_prices)
  - trades/*.parquet   : raw CLOB trades (maker_asset_id, taker_asset_id, amounts)

Dataset: 40,454 trade parquet files covering polygon blocks ~40M-82M
BTC markets: 2,547 closed btc-up-or-down-15m markets (May 2025 - Oct 2025)
Matched trades: 425,640 trades involving BTC up-or-down tokens
Valid buy trades analysed: 358,663
"""

import os
import sys
import glob
import json
import re

import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")

# ── paths ────────────────────────────────────────────────────────────────────
GENGAR_ROOT = "C:/Users/W10/gengar-haunter/prediction-market-analysis/data/polymarket"
MARKETS_ROOT = f"{GENGAR_ROOT}/markets"
TRADES_ROOT = f"{GENGAR_ROOT}/trades"
CACHE_DIR = "D:/claude/polybot/research"

FEE_RATE = 0.02  # 2% taker fee approximation


# ── Step 1: find parquet files ───────────────────────────────────────────────
def step1_scan_paths():
    print("=== STEP 1: Parquet file discovery ===")
    market_files = glob.glob(f"{MARKETS_ROOT}/**/*.parquet", recursive=True)
    trade_files = glob.glob(f"{TRADES_ROOT}/*.parquet")
    print(f"Market parquet files : {len(market_files)}")
    print(f"Trade parquet files  : {len(trade_files)}")

    # Sample structure of markets
    df = pd.read_parquet(market_files[0])
    print(f"\nMarket columns : {list(df.columns)}")
    print(f"Sample rows    :")
    print(df[["id", "question", "slug", "clob_token_ids", "outcome_prices"]].head(2).to_string())

    # Sample structure of trades
    df_t = pd.read_parquet(trade_files[0])
    print(f"\nTrade columns  : {list(df_t.columns)}")
    print(df_t.head(2).to_string())
    return market_files, trade_files


# ── Step 2: load BTC up-or-down markets ──────────────────────────────────────
def step2_load_btc_markets(market_files):
    print("\n=== STEP 2: Load BTC up-or-down markets ===")
    dfs = []
    for f in market_files:
        df = pd.read_parquet(f)
        mask = df["slug"].str.startswith("btc-up-or-down")
        if mask.sum() > 0:
            dfs.append(df[mask].copy())

    markets = pd.concat(dfs, ignore_index=True)
    closed = markets[markets["closed"] == True].copy()
    print(f"Total btc-up-or-down markets : {len(markets)}")
    print(f"Closed (resolved)            : {len(closed)}")
    print(f"Date range : {closed['end_date'].min()} to {closed['end_date'].max()}")

    # All are 15m interval
    slugs = closed["slug"].str.extract(r"btc-up-or-down-(\w+)-")[0].value_counts()
    print(f"Slug timeframe distribution  :\n{slugs}")

    # Build token -> market metadata map
    token_to_market = {}
    for _, row in closed.iterrows():
        tokens = json.loads(row["clob_token_ids"])
        outcomes = json.loads(row["outcomes"])
        prices = json.loads(row["outcome_prices"])
        for idx, token in enumerate(tokens):
            outcome = outcomes[idx] if idx < len(outcomes) else "unknown"
            is_winner = prices[idx] == "1" if idx < len(prices) else False
            token_to_market[token] = {
                "market_id": row["id"],
                "outcome": outcome,
                "is_winner": is_winner,
                "end_date": row["end_date"],
                "tf": "15m",
            }

    print(f"\nToken map size : {len(token_to_market)} tokens ({len(closed)} markets x 2)")
    return closed, token_to_market


# ── Step 3: scan trades parquets for BTC token matches ───────────────────────
def step3_scan_trades(trade_files, token_to_market, cache_dir=CACHE_DIR):
    """
    The trade files are named by a sequential index (0, 10000, 20000, ...) that
    does NOT correspond to actual Polygon block numbers.  BTC up-or-down markets
    ran May–Oct 2025 which maps to file indices 140M–200M (actual blocks 77M–79M).
    We scan 140M–250M to be safe.
    """
    print("\n=== STEP 3: Scan trades for BTC token matches ===")
    btc_tokens = set(token_to_market.keys())

    def get_file_num(f):
        m = re.search(r"trades_(\d+)_", os.path.basename(f))
        return int(m.group(1)) if m else 0

    numbered = sorted([(get_file_num(f), f) for f in trade_files])
    target = [(n, f) for n, f in numbered if 140_000_000 <= n <= 250_000_000]
    print(f"Scanning {len(target):,} trade files (file indices 140M–250M) ...")

    batch_size = 1_000
    total_matched = 0
    for batch_start in range(0, len(target), batch_size):
        batch = target[batch_start : batch_start + batch_size]
        matched = []
        for _, f in batch:
            df = pd.read_parquet(f)
            mask = df["taker_asset_id"].isin(btc_tokens) | df["maker_asset_id"].isin(btc_tokens)
            if mask.sum() > 0:
                matched.append(df[mask].copy())
        if matched:
            out = pd.concat(matched, ignore_index=True)
            out_path = f"{cache_dir}/btc_trades_batch_{batch_start // batch_size:03d}.parquet"
            out.to_parquet(out_path)
            total_matched += len(out)
        if batch_start % 5_000 == 0:
            print(f"  {batch_start}/{len(target)} files scanned, {total_matched:,} matched so far")

    print(f"Done. Total matched trades: {total_matched:,}")
    return total_matched


# ── Step 4: load cached trades + enrich with market data ──────────────────────
def step4_load_and_enrich(token_to_market, cache_dir=CACHE_DIR):
    print("\n=== STEP 4: Load cached trades & enrich with market metadata ===")
    batch_files = sorted(glob.glob(f"{cache_dir}/btc_trades_batch_*.parquet"))
    print(f"Batch files: {len(batch_files)}")
    dfs = [pd.read_parquet(f) for f in batch_files]
    trades = pd.concat(dfs, ignore_index=True)
    print(f"Total raw trades: {len(trades):,}")
    print(f"Columns: {list(trades.columns)}")
    print(trades.head(3).to_string())

    btc_tokens = set(token_to_market.keys())

    # Identify buy trades (taker receives the outcome token, pays USDC)
    buy_mask = trades["taker_asset_id"].isin(btc_tokens)
    buys = trades[buy_mask].copy()
    buys["token_id"] = buys["taker_asset_id"]
    buys["price"] = buys["maker_amount"] / buys["taker_amount"]  # USDC / token

    # Enrich
    buys["market_id"] = buys["token_id"].map(lambda t: token_to_market.get(t, {}).get("market_id"))
    buys["outcome"] = buys["token_id"].map(lambda t: token_to_market.get(t, {}).get("outcome"))
    buys["is_winner"] = buys["token_id"].map(lambda t: token_to_market.get(t, {}).get("is_winner"))
    buys["tf"] = buys["token_id"].map(lambda t: token_to_market.get(t, {}).get("tf", "15m"))

    # Filter valid
    valid = buys[(buys["price"] > 0) & (buys["price"] < 1) & buys["is_winner"].notna()].copy()
    print(f"\nValid buy trades : {len(valid):,}")
    print(f"Unique markets   : {valid['market_id'].nunique():,}")
    print(f"Outcome split    : {valid['outcome'].value_counts().to_dict()}")
    print(f"\nPrice distribution:")
    print(valid["price"].describe())
    return valid


# ── Step 5: compute backtest results ──────────────────────────────────────────
def step5_backtest(valid):
    print("\n=== STEP 5: Backtest — Win Rate & EV by price bucket ===")

    bins = [0.35, 0.45, 0.55, 0.62, 0.72, 0.85]
    labels = ["0.35-0.45", "0.45-0.55", "0.55-0.62", "0.62-0.72", "0.72-0.85"]
    valid = valid.copy()
    valid["price_bucket"] = pd.cut(valid["price"], bins=bins, labels=labels)

    results = []
    for b in labels:
        sub = valid[valid["price_bucket"] == b]
        if len(sub) == 0:
            continue
        n = len(sub)
        wr = sub["is_winner"].mean()
        avg_p = sub["price"].mean()
        ev = wr * (1 - avg_p) - (1 - wr) * avg_p - avg_p * FEE_RATE
        ev_per_dollar = ev / avg_p
        results.append(
            {
                "Timeframe": "15m",
                "Price_Range": b,
                "N_Trades": n,
                "Win_Rate_%": round(wr * 100, 2),
                "Avg_Price": round(avg_p, 4),
                "EV_per_trade": round(ev, 4),
                "EV_per_dollar_bet": round(ev_per_dollar, 4),
                "Recommendation": "BUY" if ev > 0.005 else ("EDGE?" if ev > 0 else "SKIP"),
            }
        )

    df = pd.DataFrame(results)
    print("\n" + "=" * 90)
    print("FINAL BACKTEST TABLE — BTC Up-or-Down 15m  (btc-up-or-down-15m-* on Polymarket)")
    print("EV formula: WR*(1-p) - (1-WR)*p - p*0.02  (2% fee applied to cost)")
    print("=" * 90)
    print(df.to_string(index=False))

    # Extended granular table
    bins_ext = [0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.35, 0.40, 0.45, 0.50, 0.55,
                0.60, 0.65, 0.70, 0.75, 0.80, 0.85, 0.90, 0.95]
    valid["price_bucket_ext"] = pd.cut(valid["price"], bins=bins_ext)
    print("\n--- Extended fine-grained buckets ---")
    print(f"{'Price Range':<18} {'N':>8} {'WR%':>7} {'AvgP':>7} {'EV/trade':>10} {'EV/$bet':>10} {'Rec':>6}")
    print("-" * 72)
    for bucket in valid["price_bucket_ext"].cat.categories:
        sub = valid[valid["price_bucket_ext"] == bucket]
        if len(sub) < 50:
            continue
        n = len(sub)
        wr = sub["is_winner"].mean()
        avg_p = sub["price"].mean()
        ev = wr * (1 - avg_p) - (1 - wr) * avg_p - avg_p * FEE_RATE
        ev_d = ev / avg_p
        rec = "BUY" if ev > 0.005 else ("EDGE?" if ev > 0 else "SKIP")
        print(f"{str(bucket):<18} {n:>8,} {wr*100:>7.2f} {avg_p:>7.4f} {ev:>10.4f} {ev_d:>10.4f} {rec:>6}")

    # Overall stats
    print("\n--- Overall Statistics ---")
    print(f"Total valid buy trades  : {len(valid):,}")
    print(f"Unique markets (w/trades): {valid['market_id'].nunique():,}")
    print(f"Overall buy win rate    : {valid['is_winner'].mean()*100:.2f}%")
    for outcome in ["Up", "Down"]:
        sub = valid[valid["outcome"] == outcome]
        print(f"  {outcome:4s} : {len(sub):,} trades, WR={sub['is_winner'].mean()*100:.2f}%")

    return df


# ── Main ──────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    market_files, trade_files = step1_scan_paths()
    markets_btc, token_to_market = step2_load_btc_markets(market_files)

    # Step 3 only needs to run once — skip if cached batches exist
    batch_files = sorted(glob.glob(f"{CACHE_DIR}/btc_trades_batch_*.parquet"))
    if not batch_files:
        step3_scan_trades(trade_files, token_to_market)
    else:
        print(f"\n=== STEP 3: Skipped (found {len(batch_files)} cached batch files) ===")

    valid = step4_load_and_enrich(token_to_market)
    backtest_df = step5_backtest(valid)
    print("\n[Done]")
