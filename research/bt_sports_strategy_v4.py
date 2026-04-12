#!/usr/bin/env python
"""
SPORTS LEADER SNIPER v4 (SLS-v4) — Strategy design + backtest.

Thesis: Follow the top-proven sports profit extractors from the parquet,
with two distinct paths based on each leader's observed price preference:

  PATH A — Underdog specialist (avg_price < 0.45)
  PATH B — Favorite specialist  (avg_price >= 0.55)

Entry: when ANY top-50 leader enters a sports market with size >= $50, we
copy if price falls in their specialized range.

Validation: out-of-sample within the parquet (top-50 identified on first half,
tested on second half to avoid lookahead bias).
"""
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
        return "crypto"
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
    df["category"] = df["question"].apply(classify)
    sports = df[(df["category"] == "sports") & (df["is_buy"])].copy()
    sports = sports.sort_values("block").reset_index(drop=True)
    print(f"Total sports BUY trades: {len(sports):,}")

    # =====================================================
    # Out-of-sample split: first 50% to identify leaders,
    # second 50% to test the strategy
    # =====================================================
    split_block = sports["block"].median()
    train = sports[sports["block"] <= split_block].copy()
    test  = sports[sports["block"] >  split_block].copy()
    print(f"Train window: {len(train):,} | Test window: {len(test):,}")
    print(f"Split block: {split_block:,.0f}")
    print()

    # =====================================================
    # Identify top-50 leaders on TRAIN ONLY (no lookahead)
    # =====================================================
    print("=" * 80)
    print("STEP 1: Identify top-50 sports leaders on TRAIN set")
    print("=" * 80)
    MIN_TRAIN_TRADES = 15
    leaders = train.groupby("taker").agg(
        trades=("price", "size"),
        wr=("won", "mean"),
        pnl=("pnl_net", "sum"),
        avg_price=("price", "mean"),
        avg_size=("usdc", "mean"),
        median_size=("usdc", "median"),
    ).reset_index()
    leaders = leaders[leaders["trades"] >= MIN_TRAIN_TRADES].copy()
    leaders["ev_per_trade"] = leaders["pnl"] / leaders["trades"]

    # Only keep profitable leaders (EV > $5/trade, at least some real edge)
    leaders = leaders[leaders["ev_per_trade"] > 5.0].copy()

    # Categorize: underdog vs favorite specialist
    leaders["style"] = leaders["avg_price"].apply(
        lambda p: "underdog" if p < 0.45 else ("favorite" if p >= 0.55 else "balanced")
    )
    leaders = leaders.sort_values("pnl", ascending=False).head(50)
    print(f"Selected {len(leaders)} profitable leaders")
    print()
    print("Style distribution:")
    print(leaders["style"].value_counts().to_string())
    print()
    print("Top 10 underdog specialists:")
    print(leaders[leaders["style"] == "underdog"].head(10)[["taker", "trades", "wr", "avg_price", "ev_per_trade", "pnl"]].to_string(index=False))
    print()
    print("Top 10 favorite specialists:")
    print(leaders[leaders["style"] == "favorite"].head(10)[["taker", "trades", "wr", "avg_price", "ev_per_trade", "pnl"]].to_string(index=False))

    # Build lookup: taker -> style
    leader_map = dict(zip(leaders["taker"], leaders["style"]))

    # =====================================================
    # STEP 2: Apply SLS-v4 strategy on TEST set
    # =====================================================
    print()
    print("=" * 80)
    print("STEP 2: Apply SLS-v4 strategy on TEST set (out-of-sample)")
    print("=" * 80)

    test["leader_style"] = test["taker"].map(leader_map)
    copies = test[test["leader_style"].notna()].copy()
    print(f"Leader-matched trades in TEST: {len(copies):,}")

    # PATH A: underdog leader buying at [0.15, 0.50)
    path_a_mask = (
        (copies["leader_style"] == "underdog") &
        (copies["price"] >= 0.15) &
        (copies["price"] < 0.50) &
        (copies["usdc"] >= 50)
    )
    path_a = copies[path_a_mask]

    # PATH B: favorite leader buying at [0.65, 0.90)
    path_b_mask = (
        (copies["leader_style"] == "favorite") &
        (copies["price"] >= 0.65) &
        (copies["price"] < 0.90) &
        (copies["usdc"] >= 50)
    )
    path_b = copies[path_b_mask]

    # PATH C: balanced leader in either range
    path_c_mask = (
        (copies["leader_style"] == "balanced") &
        (copies["price"] >= 0.55) &
        (copies["price"] < 0.85) &
        (copies["usdc"] >= 50)
    )
    path_c = copies[path_c_mask]

    def summarize(name, sub):
        if len(sub) == 0:
            print(f"  {name}: no trades")
            return
        n = len(sub)
        wr = sub["won"].mean()
        ev = sub["pnl_net"].mean()
        tot = sub["pnl_net"].sum()
        avg_size = sub["usdc"].mean()
        avg_price = sub["price"].mean()
        print(f"  {name:<8} n={n:>5}  WR={wr:.1%}  EV=${ev:+.2f}  PnL=${tot:+,.0f}  avg_p={avg_price:.2f}  avg_sz=${avg_size:.0f}")

    print()
    print("PATH results (TEST set only):")
    summarize("PATH A", path_a)
    summarize("PATH B", path_b)
    summarize("PATH C", path_c)

    all_paths = pd.concat([path_a, path_b, path_c])
    summarize("COMBINED", all_paths)

    # Compare to baseline: current bot filter (no leader filter)
    baseline = test[(test["price"] >= 0.65) & (test["price"] < 0.88) & (test["usdc"] < 500)]
    print()
    print("BASELINE: current bot filter (no leader filter)")
    summarize("BASELINE", baseline)

    # Compare to "all top-50 leaders without price filter"
    leader_only = test[test["leader_style"].notna()]
    print()
    print("LEADER_ONLY: top-50 without price filter")
    summarize("LEADER", leader_only)

    # =====================================================
    # STEP 3: Simulation with realistic copy constraints
    # =====================================================
    print()
    print("=" * 80)
    print("STEP 3: Simulated capital deployment (4% per trade, $64 bankroll)")
    print("=" * 80)

    BANKROLL = 64.0
    MAX_PER_TRADE = 0.04 * BANKROLL   # $2.56 max
    MAX_POSITIONS = 3

    # Scale each path to our max size
    def simulate(sub, name):
        if len(sub) == 0:
            return
        # Our sizing: min(leader_size * 0.05, $2.56) — we copy with 5% of leader size capped
        our_sizes = np.minimum(sub["usdc"] * 0.05, MAX_PER_TRADE)
        our_sizes = np.maximum(our_sizes, 0.30)   # min $0.30
        leader_pnl_pct = sub["pnl_net"] / sub["usdc"].replace(0, 1)
        our_pnl = leader_pnl_pct * our_sizes
        n = len(sub)
        wr = sub["won"].mean()
        our_ev = our_pnl.mean()
        our_total = our_pnl.sum()
        our_roi = our_total / (our_sizes.sum() or 1)
        print(f"  {name:<10} n={n:>5}  WR={wr:.1%}  our_EV=${our_ev:+.3f}  our_PnL=${our_total:+.0f}  ROI={our_roi*100:+.1f}%")

    simulate(path_a, "PATH A")
    simulate(path_b, "PATH B")
    simulate(path_c, "PATH C")
    simulate(all_paths, "COMBINED")
    simulate(baseline, "BASELINE")

    # =====================================================
    # STEP 4: Daily frequency estimate
    # =====================================================
    print()
    print("=" * 80)
    print("STEP 4: Daily entry frequency")
    print("=" * 80)
    days_in_test = 12   # half of 23-day window
    print(f"TEST window: ~{days_in_test} days")
    print()
    print(f"  PATH A (underdog leader + price): {len(path_a)/days_in_test:>6,.0f}/day")
    print(f"  PATH B (favorite leader + price): {len(path_b)/days_in_test:>6,.0f}/day")
    print(f"  PATH C (balanced leader):          {len(path_c)/days_in_test:>6,.0f}/day")
    print(f"  COMBINED SLS-v4:                   {len(all_paths)/days_in_test:>6,.0f}/day")
    print(f"  BASELINE (current bot):            {len(baseline)/days_in_test:>6,.0f}/day")

    # After dedup: at most 1 copy per market per day
    all_paths_dedup = all_paths.drop_duplicates(subset=["token_id"], keep="first")
    print(f"  SLS-v4 deduped (1 per token):     {len(all_paths_dedup)/days_in_test:>6,.0f}/day")

    # With max 3 positions concurrent and avg hold 2 hours, ~36 positions/day max
    print()
    print(f"  Max positions/day at 3 concurrent × 2h hold = ~36/day")
    print(f"  Capacity ratio SLS-v4: {len(all_paths_dedup)/days_in_test / 36:.1f}x capacity")

    # =====================================================
    # STEP 5: Expected monthly P&L projection
    # =====================================================
    print()
    print("=" * 80)
    print("STEP 5: Monthly P&L projection (30 days)")
    print("=" * 80)
    if len(all_paths) > 0:
        our_ev = (all_paths["pnl_net"] / all_paths["usdc"].replace(0, 1) *
                  np.minimum(all_paths["usdc"] * 0.05, MAX_PER_TRADE)).mean()
        trades_per_day = min(len(all_paths_dedup) / days_in_test, 36)
        monthly_ev = our_ev * trades_per_day * 30
        print(f"  Avg EV per our copy: ${our_ev:+.3f}")
        print(f"  Trades per day (capped 36): {trades_per_day:.1f}")
        print(f"  Monthly PnL estimate: ${monthly_ev:+.2f}")
        print(f"  Monthly ROI on $64 bankroll: {monthly_ev/64*100:+.1f}%")

    # Save leader list for copy_trader integration
    out = Path(r"D:\claude\polybot\research\sls_v4_leaders.csv")
    leaders.to_csv(out, index=False)
    print(f"\n[OK] Saved SLS-v4 leader list to {out}")


if __name__ == "__main__":
    main()
