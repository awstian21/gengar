#!/usr/bin/env python
"""Deep dive on the joined backtest dataset."""
import sys
sys.stdout.reconfigure(encoding="utf-8")

import json
import numpy as np
import pandas as pd
from pathlib import Path

BT_FILE = Path(r"D:\claude\polybot\research\bt_joined_6mo.parquet")

def classify(title):
    t = (title or "").lower()
    if any(k in t for k in ["bitcoin", "btc", "ethereum", "eth", "crypto", "solana", "sol", "xrp", "doge"]):
        if "up or down" in t or "by 12" in t or "hourly" in t or "5 min" in t:
            return "crypto_5m"
        return "crypto_long"
    if any(k in t for k in ["goal", "score", "win", "vs ", " vs.", "match", "game", "cup", "league"]):
        return "sports"
    if any(k in t for k in ["president", "election", "republican", "democrat", "will trump", "will biden"]):
        return "politics"
    if any(k in t for k in ["war", "ceasefire", "treaty", "military", "nuclear", "iran", "russia"]):
        return "geopolitics"
    return "other"


def main():
    df = pd.read_parquet(BT_FILE)
    df = df[df["is_buy"]].copy()
    df["category"] = df["question"].apply(classify)
    print(f"Loaded {len(df):,} BUY trades")
    print()

    # === Price × Category matrix ===
    print("=" * 80)
    print("PRICE × CATEGORY EV MATRIX (buys only)")
    print("=" * 80)
    bins = [(0.40, 0.55), (0.55, 0.65), (0.65, 0.75), (0.75, 0.85), (0.85, 0.90), (0.90, 0.95)]
    header = f"{'category':<15}" + "".join(f"{f'[{a:.2f},{b:.2f})':>15}" for a, b in bins)
    print(header)
    for cat in ["sports", "crypto_long", "crypto_5m", "politics", "geopolitics", "other"]:
        sub = df[df["category"] == cat]
        row = f"{cat:<15}"
        for a, b in bins:
            cell = sub[(sub["price"] >= a) & (sub["price"] < b)]
            if len(cell) < 30:
                row += f"{'--':>15}"
            else:
                ev = cell["pnl_net"].mean()
                wr = cell["won"].mean()
                n = len(cell)
                row += f"{f'{ev:+.2f}({wr:.0%})':>15}"
        print(row)

    print()
    print("Row counts per bucket:")
    for cat in ["sports", "crypto_long", "crypto_5m", "politics", "geopolitics", "other"]:
        sub = df[df["category"] == cat]
        row = f"{cat:<15}"
        for a, b in bins:
            cell = sub[(sub["price"] >= a) & (sub["price"] < b)]
            row += f"{len(cell):>15,}"
        print(row)

    # === Sports deep dive ===
    print()
    print("=" * 80)
    print("SPORTS: price sweep 0.05 steps")
    print("=" * 80)
    sports = df[df["category"] == "sports"]
    for lo in np.arange(0.40, 0.95, 0.05):
        hi = lo + 0.05
        sub = sports[(sports["price"] >= lo) & (sports["price"] < hi)]
        if len(sub) < 30:
            continue
        print(f"  [{lo:.2f}, {hi:.2f}) n={len(sub):>6,}  WR={sub['won'].mean():.1%}  EV={sub['pnl_net'].mean():+.3f}  PnL_tot={sub['pnl_net'].sum():>+10,.0f}")

    # === Whale × price matrix ===
    print()
    print("=" * 80)
    print("WHALE × PRICE MATRIX (buys only)")
    print("=" * 80)
    size_bins = [(0, 5), (5, 25), (25, 100), (100, 500), (500, 2500), (2500, 1e9)]
    price_bins = [(0.40, 0.55), (0.55, 0.65), (0.65, 0.75), (0.75, 0.85), (0.85, 0.95)]
    header = f"{'size':<15}" + "".join(f"{f'[{a:.2f},{b:.2f})':>15}" for a, b in price_bins)
    print(header)
    for sa, sb in size_bins:
        sub_s = df[(df["usdc"] >= sa) & (df["usdc"] < sb)]
        row = f"${sa:.0f}-${sb:.0f}".ljust(15)
        for pa, pb in price_bins:
            cell = sub_s[(sub_s["price"] >= pa) & (sub_s["price"] < pb)]
            if len(cell) < 30:
                row += f"{'--':>15}"
            else:
                ev = cell["pnl_net"].mean()
                row += f"{f'{ev:+.2f}':>15}"
        print(row)

    # === Best combined filter ===
    print()
    print("=" * 80)
    print("BEST COMBINED FILTER (non-whale [<$500] + mid-price)")
    print("=" * 80)
    best = df[(df["usdc"] < 500) & (df["price"] >= 0.65) & (df["price"] < 0.88)]
    print(f"Filter: usdc<$500, price in [0.65, 0.88), BUYS only")
    print(f"  n={len(best):,}")
    print(f"  WR={best['won'].mean():.1%}")
    print(f"  EV/trade={best['pnl_net'].mean():+.3f}")
    print(f"  Total PnL={best['pnl_net'].sum():+,.0f}")
    print(f"  Avg size=${best['usdc'].mean():.1f}")

    # Alternative: tighter range
    alt = df[(df["usdc"] < 500) & (df["price"] >= 0.75) & (df["price"] < 0.88)]
    print()
    print(f"Filter: usdc<$500, price in [0.75, 0.88), BUYS only")
    print(f"  n={len(alt):,}")
    print(f"  WR={alt['won'].mean():.1%}")
    print(f"  EV/trade={alt['pnl_net'].mean():+.3f}")
    print(f"  Total PnL={alt['pnl_net'].sum():+,.0f}")

    # Sports-only with filter
    sports_filtered = sports[(sports["usdc"] < 500) & (sports["price"] >= 0.65) & (sports["price"] < 0.88)]
    print()
    print(f"Sports-only: usdc<$500, price in [0.65, 0.88)")
    print(f"  n={len(sports_filtered):,}")
    print(f"  WR={sports_filtered['won'].mean():.1%}")
    print(f"  EV/trade={sports_filtered['pnl_net'].mean():+.3f}")
    print(f"  Total PnL={sports_filtered['pnl_net'].sum():+,.0f}")


if __name__ == "__main__":
    main()
