#!/usr/bin/env python
"""Analyze swisstony's actual trading pattern from parquet + find top sports leaders."""
import sys
sys.stdout.reconfigure(encoding="utf-8")

import json
import numpy as np
import pandas as pd
from pathlib import Path

BT_FILE = Path(r"D:\claude\polybot\research\bt_joined_6mo.parquet")

# Known leaders from copy_trader.py
LEADERS = {
    "rank97":     "0x5eeb2911bf927d7ded5fccf150293105ef7e01b2",
    "swisstony":  "0x204f72f35326db932158cba6adff0b9a1da95e14",
    "rank450":    "0x50e9c0d387c3889eb457d0d0071fcd258e055efe",
}

def classify(title):
    t = (title or "").lower()
    if any(k in t for k in ["bitcoin", "btc", "ethereum", "eth", "crypto", "solana", "sol", "xrp", "doge"]):
        if "up or down" in t or "by 12" in t or "hourly" in t or "5 min" in t:
            return "crypto_5m"
        return "crypto_long"
    if any(k in t for k in ["goal", "score", "win", "vs ", " vs.", "match", "game", "cup", "league",
                             "btts", "both teams", "over", "under", "o/u"]):
        return "sports"
    if any(k in t for k in ["president", "election", "republican", "democrat"]):
        return "politics"
    if any(k in t for k in ["war", "ceasefire", "treaty", "iran", "russia", "ukraine"]):
        return "geopolitics"
    return "other"


def main():
    df = pd.read_parquet(BT_FILE)
    print(f"Total joined trades: {len(df):,}")
    df["category"] = df["question"].apply(classify)
    sports = df[(df["category"] == "sports") & (df["is_buy"])].copy()
    print(f"Sports BUY trades: {len(sports):,}")
    print()

    # =====================================================
    # Part 1: Check if known leaders appear in the window
    # =====================================================
    print("=" * 80)
    print("KNOWN LEADER ACTIVITY IN WINDOW")
    print("=" * 80)
    for name, addr in LEADERS.items():
        mask = df["taker"].str.lower() == addr.lower()
        sub = df[mask]
        if len(sub) == 0:
            print(f"  {name:<12} ({addr[:10]}...): NO TRADES IN WINDOW")
            continue
        sports_sub = sub[sub["category"] == "sports"]
        print(f"  {name:<12}: {len(sub):>5} trades ({len(sports_sub)} sports)")
        if len(sports_sub) > 0:
            print(f"    Sports WR: {sports_sub['won'].mean():.1%}")
            print(f"    Sports avg price: ${sports_sub['price'].mean():.2f}")
            print(f"    Sports avg size: ${sports_sub['usdc'].mean():.0f}")
            print(f"    Sports total PnL: ${sports_sub['pnl_net'].sum():+.0f}")
            print(f"    Sports EV/trade: ${sports_sub['pnl_net'].mean():+.2f}")

    print()

    # =====================================================
    # Part 2: Find ALL profitable sports traders in window
    # =====================================================
    print("=" * 80)
    print("TOP SPORTS TRADERS BY PnL (min 20 sports trades)")
    print("=" * 80)
    grp = sports.groupby("taker").agg(
        trades=("price", "size"),
        wr=("won", "mean"),
        pnl=("pnl_net", "sum"),
        avg_price=("price", "mean"),
        avg_size=("usdc", "mean"),
        total_volume=("usdc", "sum"),
    ).reset_index()
    grp = grp[grp["trades"] >= 20]
    grp["ev_per_trade"] = grp["pnl"] / grp["trades"]
    grp = grp.sort_values("pnl", ascending=False)

    print(f"Total unique sports traders (20+ trades): {len(grp):,}")
    print()
    print("TOP 20 by total PnL:")
    top = grp.head(20)
    for _, row in top.iterrows():
        print(f"  {row['taker'][:10]}... n={row['trades']:>4}  WR={row['wr']:.0%}  EV=${row['ev_per_trade']:+.1f}  PnL=${row['pnl']:+,.0f}  avg_p=${row['avg_price']:.2f}  avg_sz=${row['avg_size']:.0f}")

    print()
    print("TOP 20 by EV/trade (min 50 trades):")
    ev_grp = grp[grp["trades"] >= 50].sort_values("ev_per_trade", ascending=False).head(20)
    for _, row in ev_grp.iterrows():
        print(f"  {row['taker'][:10]}... n={row['trades']:>4}  WR={row['wr']:.0%}  EV=${row['ev_per_trade']:+.1f}  avg_p=${row['avg_price']:.2f}")

    # =====================================================
    # Part 3: What price bucket do winners prefer?
    # =====================================================
    print()
    print("=" * 80)
    print("PRICE PREFERENCE OF TOP PROFITABLE SPORTS TRADERS")
    print("=" * 80)
    top_takers = set(top["taker"].tolist())
    top_trades = sports[sports["taker"].isin(top_takers)]
    print(f"Top 20 traders combined: n={len(top_trades):,}")
    print()
    for lo in np.arange(0.40, 0.95, 0.05):
        hi = lo + 0.05
        sub = top_trades[(top_trades["price"] >= lo) & (top_trades["price"] < hi)]
        if len(sub) < 20:
            continue
        print(f"  [{lo:.2f}, {hi:.2f}) n={len(sub):>4}  WR={sub['won'].mean():.1%}  EV=${sub['pnl_net'].mean():+.2f}")

    # =====================================================
    # Part 4: Size distribution (whale vs informed)
    # =====================================================
    print()
    print("=" * 80)
    print("SIZE PROFILE OF WINNERS")
    print("=" * 80)
    for size_lo, size_hi in [(0, 10), (10, 50), (50, 200), (200, 1000), (1000, 5000), (5000, 1e9)]:
        sub = top_trades[(top_trades["usdc"] >= size_lo) & (top_trades["usdc"] < size_hi)]
        if len(sub) < 10:
            continue
        print(f"  ${size_lo:>5}-${size_hi if size_hi < 1e8 else '∞':<5}  n={len(sub):>4}  WR={sub['won'].mean():.1%}  EV=${sub['pnl_net'].mean():+.2f}")

    # =====================================================
    # Part 5: Session-level stats for backtest design
    # =====================================================
    print()
    print("=" * 80)
    print("TRADES PER DAY ESTIMATE (for capacity planning)")
    print("=" * 80)
    days_in_window = 23   # Oct 28 - Nov 20 2024
    total_sports_buys = len(sports)
    top_volume_trades = len(top_trades)
    print(f"Total sports buys in window: {total_sports_buys:,}")
    print(f"Days in window: {days_in_window}")
    print(f"Sports buys per day (universe): {total_sports_buys/days_in_window:,.0f}")
    print(f"Top-20-trader sports trades per day: {top_volume_trades/days_in_window:,.0f}")

    # Current bot filter frequency
    bot_filter = sports[(sports["price"] >= 0.65) & (sports["price"] < 0.88) & (sports["usdc"] < 500)]
    print(f"Bot filter [0.65-0.88, <$500] per day: {len(bot_filter)/days_in_window:,.0f}")

    # Golden bucket
    golden = sports[(sports["price"] >= 0.75) & (sports["price"] < 0.80) & (sports["usdc"] < 500)]
    print(f"Golden [0.75-0.80] per day: {len(golden)/days_in_window:,.0f}")

    # Save top traders
    grp.head(50).to_csv(r"D:\claude\polybot\research\top_sports_traders.csv", index=False)
    print()
    print("[OK] Top 50 sports traders saved to top_sports_traders.csv")


if __name__ == "__main__":
    main()
