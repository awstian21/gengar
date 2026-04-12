#!/usr/bin/env python
"""
Backtest using parquet data from gengar-haunter (6+ months) + journal.

Purpose: Validate Polybot strategies on a real, statistically significant
dataset rather than the 33-trade journal.

Data source:
  - D:/claude/gengar-haunter/.../polymarket/trades/  (40,454 files, 404M trades)
  - D:/claude/polybot/research/resolved_markets.parquet  (376,901 resolved markets)
  - D:/claude/polybot/logs/journal.jsonl  (33 real trades)

Strategy filters to validate:
  1. MIN_COPY_PRICE sweep (0.40, 0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80)
  2. Market type filter (sports vs crypto vs politics vs other)
  3. Whale filter (trade size > X)
  4. Draw exclusion (draw markets with price > 0.68)
"""
import sys
import os
import glob
import json
import gzip
from dataclasses import dataclass, field
from pathlib import Path
from datetime import datetime

import pandas as pd
import numpy as np

sys.stdout.reconfigure(encoding="utf-8")

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
GENGAR_TRADES = Path(r"D:\claude\gengar-haunter\gengar-haunter\prediction-market-analysis\data\polymarket\trades")
RESOLVED_MKTS = Path(r"D:\claude\polybot\research\resolved_markets.parquet")
JOURNAL_PATH  = Path(r"D:\claude\polybot\logs\journal.jsonl")

# 6-month window = blocks 60M to 70M (~10M blocks = ~243 days Polygon)
BLOCK_START = 60_000_000
BLOCK_END   = 70_000_000
SAMPLE_EVERY_N_FILES = 5  # 1000/5 = 200 files to process

# Strategy constants (mirrors copy_trader.py)
TAKER_FEE = 0.020
GAS_PER_TRADE = 0.02  # USDC average gas on Polygon


# ---------------------------------------------------------------------------
# Step 1: Load resolved markets and build token -> resolution lookup
# ---------------------------------------------------------------------------
def load_resolved_markets():
    """Return DataFrame with columns: token_id, outcome_is_yes, question, end_date."""
    mkts = pd.read_parquet(RESOLVED_MKTS)
    print(f"[MKTS] Loaded {len(mkts):,} resolved markets")

    rows = []
    for _, row in mkts.iterrows():
        try:
            outcomes = json.loads(row["outcomes"])
            prices   = json.loads(row["outcome_prices"])
            token_ids = json.loads(row["clob_token_ids"])
        except Exception:
            continue

        if len(outcomes) != 2 or len(prices) != 2 or len(token_ids) != 2:
            continue

        try:
            p0, p1 = float(prices[0]), float(prices[1])
        except Exception:
            continue

        # Identify winning outcome
        if p0 == 1.0 and p1 == 0.0:
            winner_idx = 0
        elif p0 == 0.0 and p1 == 1.0:
            winner_idx = 1
        else:
            continue

        for i, (out, tok) in enumerate(zip(outcomes, token_ids)):
            if not tok or tok == "0":
                continue
            rows.append({
                "token_id": tok,
                "outcome_name": out,
                "is_winner":   (i == winner_idx),
                "question":    row["question"],
                "end_date":    row["end_date"],
                "volume":      row["volume"],
            })

    df = pd.DataFrame(rows)
    print(f"[MKTS] Built token lookup: {len(df):,} tokens")
    print(f"[MKTS] Winner tokens: {df['is_winner'].sum():,}")
    return df


# ---------------------------------------------------------------------------
# Step 2: Process raw trades in a block range
# ---------------------------------------------------------------------------
def process_trades_window():
    """Process raw trade parquets in [BLOCK_START, BLOCK_END] window.

    Returns DataFrame with: block, ts_approx, maker, taker, token_id, price,
                            shares, usdc, is_buy
    """
    files = sorted(glob.glob(str(GENGAR_TRADES / "trades_*.parquet")))

    # Parse block ranges from filenames: trades_60000000_60010000.parquet
    def parse_range(f):
        name = os.path.basename(f).replace("trades_", "").replace(".parquet", "")
        a, b = name.split("_")
        return int(a), int(b)

    in_window = [(f, parse_range(f)) for f in files]
    in_window = [(f, r) for f, r in in_window if r[0] >= BLOCK_START and r[1] <= BLOCK_END]
    print(f"[TRADES] Found {len(in_window):,} files in window {BLOCK_START:,}-{BLOCK_END:,}")

    # Sample every Nth file
    sampled = in_window[::SAMPLE_EVERY_N_FILES]
    print(f"[TRADES] Sampling every {SAMPLE_EVERY_N_FILES} -> {len(sampled):,} files")

    frames = []
    for i, (f, (ba, bb)) in enumerate(sampled):
        try:
            df = pd.read_parquet(f)
        except Exception as e:
            continue
        if df.empty:
            continue

        # Compute price / shares / usdc from amounts
        # If maker_asset_id == 0: maker provides USDC (selling usdc for shares)
        #   maker_amount = USDC in 1e6, taker_amount = shares in 1e6
        #   From TAKER perspective: taker is selling shares, receiving USDC
        #   price = maker_amount / taker_amount (USDC per share)
        # If taker_asset_id == 0: taker provides USDC, receives shares
        #   taker_amount = USDC, maker_amount = shares
        #   Taker is BUYING shares
        #   price = taker_amount / maker_amount
        m_usdc = df["maker_asset_id"].astype(str) == "0"
        t_usdc = df["taker_asset_id"].astype(str) == "0"

        price = pd.Series(np.nan, index=df.index)
        shares = pd.Series(np.nan, index=df.index)
        usdc = pd.Series(np.nan, index=df.index)
        token_id = pd.Series("", index=df.index)
        is_buy = pd.Series(False, index=df.index)

        # Case A: maker gave USDC, taker gave shares -> taker is SELLING shares
        mask_a = m_usdc & ~t_usdc
        if mask_a.any():
            mu = df.loc[mask_a, "maker_amount"].astype(float)
            tu = df.loc[mask_a, "taker_amount"].astype(float)
            valid = (mu > 0) & (tu > 0)
            price.loc[mask_a[mask_a].index[valid]]  = (mu[valid] / tu[valid])
            usdc.loc[mask_a[mask_a].index[valid]]   = mu[valid] / 1e6
            shares.loc[mask_a[mask_a].index[valid]] = tu[valid] / 1e6
            token_id.loc[mask_a] = df.loc[mask_a, "taker_asset_id"].astype(str)
            is_buy.loc[mask_a] = False  # taker perspective: sell

        # Case B: taker gave USDC, maker gave shares -> taker is BUYING shares
        mask_b = t_usdc & ~m_usdc
        if mask_b.any():
            tu = df.loc[mask_b, "taker_amount"].astype(float)
            mu = df.loc[mask_b, "maker_amount"].astype(float)
            valid = (tu > 0) & (mu > 0)
            price.loc[mask_b[mask_b].index[valid]]  = (tu[valid] / mu[valid])
            usdc.loc[mask_b[mask_b].index[valid]]   = tu[valid] / 1e6
            shares.loc[mask_b[mask_b].index[valid]] = mu[valid] / 1e6
            token_id.loc[mask_b] = df.loc[mask_b, "maker_asset_id"].astype(str)
            is_buy.loc[mask_b] = True  # taker perspective: buy

        sub = pd.DataFrame({
            "block":    df["block_number"],
            "taker":    df["taker"],
            "maker":    df["maker"],
            "token_id": token_id,
            "price":    price,
            "shares":   shares,
            "usdc":     usdc,
            "is_buy":   is_buy,
        })
        sub = sub.dropna(subset=["price", "token_id"])
        sub = sub[(sub["price"] > 0.001) & (sub["price"] < 0.999)]
        sub = sub[sub["usdc"] >= 0.5]  # ignore dust
        sub = sub[sub["token_id"] != ""]

        if not sub.empty:
            frames.append(sub)

        if (i + 1) % 50 == 0:
            print(f"[TRADES] processed {i+1}/{len(sampled)} files, trades_so_far={sum(len(x) for x in frames):,}")

    if not frames:
        return pd.DataFrame()

    all_trades = pd.concat(frames, ignore_index=True)
    print(f"[TRADES] Total processed: {len(all_trades):,}")

    # Convert block to approximate timestamp (Polygon ~2.1s per block, genesis ~2020-05-30)
    genesis = pd.Timestamp("2020-05-30")
    all_trades["ts_approx"] = genesis + pd.to_timedelta(all_trades["block"] * 2.1, unit="s")
    print(f"[TRADES] Approx date range: {all_trades['ts_approx'].min()} -> {all_trades['ts_approx'].max()}")

    return all_trades


# ---------------------------------------------------------------------------
# Step 3: Join trades with markets to compute PnL
# ---------------------------------------------------------------------------
def join_compute_pnl(trades_df, markets_df):
    """Join trades with resolved markets to compute won/pnl.

    For a BUY of token T at price P:
      - If T is the winner: pnl = shares * 1.0 - usdc  (each share pays $1)
      - If T is the loser:  pnl = -usdc
    """
    merged = trades_df.merge(
        markets_df[["token_id", "is_winner", "question", "volume"]],
        on="token_id",
        how="inner",
    )
    print(f"[JOIN] Trades matched to resolved markets: {len(merged):,} / {len(trades_df):,}")

    # Compute pnl (taker perspective, buys only for now)
    # Taker BUY of token: pays usdc, receives shares
    #   pnl_gross = shares - usdc if token wins else -usdc
    # Taker SELL of token: receives usdc, gives up shares
    #   pnl_gross = usdc - shares if token wins (sold potential $1) else +usdc
    is_buy = merged["is_buy"]
    is_winner = merged["is_winner"]

    pnl_buy_win   = merged["shares"] - merged["usdc"]
    pnl_buy_loss  = -merged["usdc"]
    pnl_sell_win  = merged["usdc"] - merged["shares"]
    pnl_sell_loss = merged["usdc"]

    merged["pnl_gross"] = np.where(
        is_buy,
        np.where(is_winner, pnl_buy_win, pnl_buy_loss),
        np.where(is_winner, pnl_sell_win, pnl_sell_loss),
    )
    # Apply taker fee on buys (from polybot perspective, we pay fee on entry)
    merged["fee_cost"] = merged["usdc"] * TAKER_FEE
    merged["pnl_net"]  = merged["pnl_gross"] - merged["fee_cost"] - GAS_PER_TRADE

    merged["won"] = (is_buy & is_winner) | (~is_buy & ~is_winner)
    return merged


# ---------------------------------------------------------------------------
# Step 4: Categorize markets by type
# ---------------------------------------------------------------------------
def classify_market(title):
    t = title.lower() if isinstance(title, str) else ""
    if any(k in t for k in ["bitcoin", "btc", "ethereum", "eth", "crypto", "solana", "sol", "xrp", "doge", "price"]):
        if "up or down" in t or "by 12" in t or "hourly" in t:
            return "crypto_5m"
        return "crypto_long"
    if any(k in t for k in ["goal", "score", "win", "vs ", " vs.", "match", "game", "cup", "league"]):
        return "sports"
    if any(k in t for k in ["president", "election", "republican", "democrat", "will trump", "will biden"]):
        return "politics"
    if any(k in t for k in ["war", "ceasefire", "treaty", "military", "nuclear"]):
        return "geopolitics"
    return "other"


# ---------------------------------------------------------------------------
# Step 5: Strategy backtests
# ---------------------------------------------------------------------------
def backtest_min_price_sweep(df, buys_only=True):
    """Sweep MIN_COPY_PRICE from 0.40 to 0.85 in 0.05 steps."""
    if buys_only:
        df = df[df["is_buy"]].copy()
    results = []
    thresholds = np.arange(0.40, 0.90, 0.05)
    for mt in thresholds:
        for Mt in [mt + 0.20, 0.90, 0.95]:
            sub = df[(df["price"] >= mt) & (df["price"] <= Mt)]
            if len(sub) < 100:
                continue
            n = len(sub)
            wr = sub["won"].mean()
            pnl_sum = sub["pnl_net"].sum()
            ev = sub["pnl_net"].mean()
            roi = pnl_sum / sub["usdc"].sum() if sub["usdc"].sum() > 0 else 0
            results.append({
                "min_price": round(mt, 2),
                "max_price": round(Mt, 2),
                "n": n,
                "wr": round(wr, 4),
                "ev_per_trade": round(ev, 4),
                "pnl_total": round(pnl_sum, 2),
                "roi": round(roi, 4),
            })
    return pd.DataFrame(results)


def backtest_by_category(df):
    df = df[df["is_buy"]].copy()
    df["category"] = df["question"].apply(classify_market)
    results = []
    for cat, sub in df.groupby("category"):
        if len(sub) < 50:
            continue
        results.append({
            "category": cat,
            "n": len(sub),
            "wr": round(sub["won"].mean(), 4),
            "ev_per_trade": round(sub["pnl_net"].mean(), 4),
            "pnl_total": round(sub["pnl_net"].sum(), 2),
            "avg_price": round(sub["price"].mean(), 3),
            "avg_size": round(sub["usdc"].mean(), 2),
        })
    return pd.DataFrame(results).sort_values("pnl_total", ascending=False)


def backtest_whale_filter(df):
    """Test if trading only when whales (large takers) enter works."""
    df = df[df["is_buy"]].copy()
    whale_thresholds = [10, 50, 100, 500, 1000, 5000]
    results = []
    for th in whale_thresholds:
        sub = df[df["usdc"] >= th]
        if len(sub) < 50:
            continue
        results.append({
            "min_usdc": th,
            "n": len(sub),
            "wr": round(sub["won"].mean(), 4),
            "ev_per_trade": round(sub["pnl_net"].mean(), 4),
            "median_price": round(sub["price"].median(), 3),
            "pnl_total": round(sub["pnl_net"].sum(), 2),
        })
    return pd.DataFrame(results)


def backtest_taker_performance(df, min_trades=20):
    """Identify takers (potential leaders) with WR > 60%."""
    df = df[df["is_buy"]].copy()
    grp = df.groupby("taker").agg(
        trades=("price", "size"),
        wr=("won", "mean"),
        pnl=("pnl_net", "sum"),
        avg_price=("price", "mean"),
    ).reset_index()
    grp = grp[grp["trades"] >= min_trades]
    grp = grp.sort_values("pnl", ascending=False)
    return grp.head(30)


# ---------------------------------------------------------------------------
# Step 6: Journal backtest (same metrics for comparison)
# ---------------------------------------------------------------------------
def backtest_journal():
    if not JOURNAL_PATH.exists():
        print(f"[JRN] Journal not found at {JOURNAL_PATH}")
        return None
    rows = []
    with open(JOURNAL_PATH, "r", encoding="utf-8") as f:
        for line in f:
            try:
                rows.append(json.loads(line))
            except Exception:
                continue
    if not rows:
        return None
    jdf = pd.DataFrame(rows)
    print(f"[JRN] Loaded {len(jdf)} journal entries")
    if "entry_price" in jdf.columns:
        jdf["price"] = jdf["entry_price"]
    if "pnl" in jdf.columns:
        jdf["pnl_net"] = jdf["pnl"]
    if "won" not in jdf.columns and "pnl" in jdf.columns:
        jdf["won"] = jdf["pnl"] > 0

    # MIN_COPY_PRICE sweep on journal
    results = []
    for mt in np.arange(0.40, 0.85, 0.05):
        sub = jdf[jdf["price"] >= mt]
        if len(sub) == 0:
            continue
        results.append({
            "min_price": round(mt, 2),
            "n": len(sub),
            "wr": round(sub["won"].mean(), 4),
            "pnl_sum": round(sub["pnl_net"].sum(), 2),
            "ev": round(sub["pnl_net"].mean(), 4),
        })
    return pd.DataFrame(results)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    print("=" * 80)
    print("POLYBOT PARQUET BACKTEST (6+ months + journal)")
    print("=" * 80)

    print("\n[1/6] Loading resolved markets...")
    mkts = load_resolved_markets()

    print("\n[2/6] Processing trades from gengar-haunter...")
    trades = process_trades_window()

    print(f"\n[3/6] Joining trades with markets...")
    joined = join_compute_pnl(trades, mkts)

    # Save joined dataset
    out = Path(r"D:\claude\polybot\research\bt_joined_6mo.parquet")
    joined.to_parquet(out)
    print(f"[3/6] Saved joined dataset to {out} ({len(joined):,} rows)")

    print("\n[4/6] MIN_COPY_PRICE sweep (buys only)...")
    df_sweep = backtest_min_price_sweep(joined)
    print(df_sweep.to_string(index=False))

    print("\n[5/6] Performance by market category...")
    df_cat = backtest_by_category(joined)
    print(df_cat.to_string(index=False))

    print("\n[6/6] Whale filter analysis...")
    df_whale = backtest_whale_filter(joined)
    print(df_whale.to_string(index=False))

    print("\n[JRN] Journal backtest for comparison...")
    df_jrn = backtest_journal()
    if df_jrn is not None:
        print(df_jrn.to_string(index=False))

    # Save all results
    results_path = Path(r"D:\claude\polybot\research\bt_results_6mo.txt")
    with open(results_path, "w", encoding="utf-8") as f:
        f.write("=" * 80 + "\n")
        f.write("POLYBOT PARQUET BACKTEST RESULTS\n")
        f.write("=" * 80 + "\n\n")
        f.write(f"Data window: blocks {BLOCK_START:,}-{BLOCK_END:,}\n")
        f.write(f"Approx: ~8 months\n")
        f.write(f"Total processed trades: {len(joined):,}\n")
        f.write(f"Unique takers: {joined['taker'].nunique():,}\n")
        f.write(f"Approx date range: {joined['ts_approx'].min() if 'ts_approx' in joined else 'N/A'} -> {joined['ts_approx'].max() if 'ts_approx' in joined else 'N/A'}\n\n")

        f.write("MIN_COPY_PRICE sweep:\n")
        f.write(df_sweep.to_string(index=False) + "\n\n")

        f.write("By category:\n")
        f.write(df_cat.to_string(index=False) + "\n\n")

        f.write("Whale filter:\n")
        f.write(df_whale.to_string(index=False) + "\n\n")

        if df_jrn is not None:
            f.write("Journal (33 trades):\n")
            f.write(df_jrn.to_string(index=False) + "\n")

    print(f"\n[OK] Results saved to {results_path}")


if __name__ == "__main__":
    main()
