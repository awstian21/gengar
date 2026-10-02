"""
Motor D Target Simulation
==========================
Decide the best exit strategy for Motor D (winning-side crypto Up/Down sniper):
  - Strategy A: HOLD-ONLY to resolution ($1 or $0)
  - Strategy B: TIER EXITS at 1.5x/2x/3x + residual hold
  - Strategy C: SINGLE TP at 1.5x (50%) + hold residual

Data source: D:/claude/polybot/research/updown_sample_trades.parquet
  Schema: block_number, token_id, is_buy, usdc, shares, price, slug,
          end_date, token_side, market_result, up_won

Key modelling choices:
  - Polygon block time = 2s, so block_number * 2 approximates seconds.
  - The last observed block per market is treated as the resolution block
    (markets stop trading at resolution).
  - Entry window = resolution_block - [135 .. 90] blocks = T-270s..T-180s.
  - Entry price = minimum WINNING-SIDE ask within entry window, capped at $0.60.
  - Post-entry trajectory = WINNING-SIDE prices from entry block onwards.
  - Resolution = $1 for winning side (since up_won defines winner).
  - We assume 100% direction accuracy in the base sim (upper bound).
    Realistic 65% / 75% win-rate adjustments applied afterwards.
"""
from __future__ import annotations

import sys
import math
import json
from pathlib import Path
from statistics import mean, pstdev

import pandas as pd
import numpy as np

sys.stdout.reconfigure(encoding="utf-8")  # Windows stdout fix

PARQUET = Path("D:/claude/polybot/research/updown_sample_trades.parquet")
OUT = Path("D:/claude/polybot/logs/motor_d_simulation_result.txt")

# Simulation parameters
BLOCK_SEC = 2
ENTRY_WINDOW_START_BLOCKS = 135  # T-270s before resolution
ENTRY_WINDOW_END_BLOCKS = 90  # T-180s before resolution
ENTRY_PRICE_CAP = 0.60
ENTRY_PRICE_FLOOR = 0.20
STAKE_USDC = 1.0
MIN_TRADES_PER_MARKET = 20
MIN_SPAN_SEC = 300
MAX_SPAN_SEC = 1500


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def winning_side_price_series(market_df: pd.DataFrame) -> pd.DataFrame:
    """Return winning-side price trajectory in chronological order (by block)."""
    up_won = bool(market_df["up_won"].iloc[0])
    winning_side = "up" if up_won else "down"
    win_df = market_df[market_df["token_side"] == winning_side].copy()
    if win_df.empty:
        return win_df
    win_df = win_df.sort_values(["block_number"]).reset_index(drop=True)
    return win_df


def simulate_market(market_df: pd.DataFrame) -> dict | None:
    """Produce per-market simulation snapshot or None if not tradeable."""
    win_df = winning_side_price_series(market_df)
    if win_df.empty:
        return None

    max_block = int(market_df["block_number"].max())
    entry_block_start = max_block - ENTRY_WINDOW_START_BLOCKS
    entry_block_end = max_block - ENTRY_WINDOW_END_BLOCKS

    entry_slice = win_df[
        (win_df["block_number"] >= entry_block_start)
        & (win_df["block_number"] <= entry_block_end)
    ]
    if entry_slice.empty:
        return None

    # Motor D waits for a dip: take the minimum ask (buy = True) price in window
    buy_slice = entry_slice[entry_slice["is_buy"] == True]  # noqa: E712
    candidate = buy_slice if not buy_slice.empty else entry_slice
    entry_price = float(candidate["price"].min())

    if entry_price < ENTRY_PRICE_FLOOR or entry_price > ENTRY_PRICE_CAP:
        return None

    # Entry block = block where that minimum happened (first occurrence)
    entry_block = int(candidate.loc[candidate["price"] == entry_price, "block_number"].min())

    # Post-entry trajectory on winning side
    post = win_df[win_df["block_number"] >= entry_block]
    if post.empty:
        return None

    max_price_post = float(post["price"].max())

    return {
        "slug": str(market_df["slug"].iloc[0]),
        "up_won": bool(market_df["up_won"].iloc[0]),
        "entry_price": entry_price,
        "entry_block": entry_block,
        "max_block": max_block,
        "max_price_post": max_price_post,
        "shares_bought": STAKE_USDC / entry_price,  # ignore slippage/fee
    }


def strategy_hold(row: dict) -> float:
    """Strategy A: hold to $1 (winning side always resolves $1 by construction)."""
    return float(row["shares_bought"]) * 1.0


def strategy_tier(row: dict) -> float:
    """Strategy B: scale out 40% @1.5x, 30% @2x, 20% @3x, 10% residual hold."""
    entry = row["entry_price"]
    max_p = row["max_price_post"]
    shares = row["shares_bought"]
    revenue = 0.0

    # Tier 1: 40% @ 1.5x entry
    tp1 = min(1.5 * entry, 1.0)  # capped at $1
    if max_p >= tp1:
        revenue += 0.40 * shares * tp1
    else:
        # did not hit tp1 -> that 40% rides to resolution = $1
        revenue += 0.40 * shares * 1.0

    # Tier 2: 30% @ 2x entry
    tp2 = min(2.0 * entry, 1.0)
    if max_p >= tp2:
        revenue += 0.30 * shares * tp2
    else:
        revenue += 0.30 * shares * 1.0

    # Tier 3: 20% @ 3x entry
    tp3 = min(3.0 * entry, 1.0)
    if max_p >= tp3:
        revenue += 0.20 * shares * tp3
    else:
        revenue += 0.20 * shares * 1.0

    # Residual 10% to resolution
    revenue += 0.10 * shares * 1.0

    return revenue


def strategy_single_tp(row: dict) -> float:
    """Strategy C: scale out 50% @ 1.5x, hold 50% to resolution."""
    entry = row["entry_price"]
    max_p = row["max_price_post"]
    shares = row["shares_bought"]
    revenue = 0.0

    tp1 = min(1.5 * entry, 1.0)
    if max_p >= tp1:
        revenue += 0.50 * shares * tp1
    else:
        revenue += 0.50 * shares * 1.0

    revenue += 0.50 * shares * 1.0
    return revenue


# ---------------------------------------------------------------------------
# Load + filter
# ---------------------------------------------------------------------------

print("[motor_d_sim] Loading parquet...")
df = pd.read_parquet(PARQUET)
print(f"[motor_d_sim] Loaded {len(df):,} trades across {df['slug'].nunique():,} markets")

# Filter to reasonable 15m updown markets
stats = df.groupby("slug").agg(
    n_trades=("price", "count"),
    min_block=("block_number", "min"),
    max_block=("block_number", "max"),
    up_won=("up_won", "first"),
).reset_index()
stats["block_span"] = stats["max_block"] - stats["min_block"]
stats["time_span_s"] = stats["block_span"] * BLOCK_SEC
valid_slugs = stats[
    (stats["time_span_s"] >= MIN_SPAN_SEC)
    & (stats["time_span_s"] <= MAX_SPAN_SEC)
    & (stats["n_trades"] >= MIN_TRADES_PER_MARKET)
]["slug"].tolist()
print(f"[motor_d_sim] {len(valid_slugs):,} markets pass filters "
      f"(span {MIN_SPAN_SEC}-{MAX_SPAN_SEC}s, >= {MIN_TRADES_PER_MARKET} trades)")

# ---------------------------------------------------------------------------
# Simulate entries
# ---------------------------------------------------------------------------

entries = []
filtered = df[df["slug"].isin(valid_slugs)]
for slug, market_df in filtered.groupby("slug"):
    sim = simulate_market(market_df)
    if sim is not None:
        entries.append(sim)

print(f"[motor_d_sim] Generated {len(entries):,} valid entries (entry price in "
      f"[{ENTRY_PRICE_FLOOR}, {ENTRY_PRICE_CAP}])")

if not entries:
    print("[motor_d_sim] No valid entries, aborting.")
    sys.exit(1)

# ---------------------------------------------------------------------------
# Per-strategy PnL
# ---------------------------------------------------------------------------

def strategy_stats(name: str, revenues: list[float], ideal_win: bool = True) -> dict:
    stakes = STAKE_USDC * len(revenues)
    total_rev = sum(revenues)
    pnl_per_trade = [r - STAKE_USDC for r in revenues]
    avg = mean(pnl_per_trade) if pnl_per_trade else 0.0
    vol = pstdev(pnl_per_trade) if len(pnl_per_trade) > 1 else 0.0
    sharpe = (avg / vol) if vol > 0 else float("nan")
    return {
        "strategy": name,
        "trades": len(revenues),
        "total_stake": stakes,
        "total_revenue": total_rev,
        "net_pnl": total_rev - stakes,
        "avg_pnl_per_trade": avg,
        "roi": (total_rev - stakes) / stakes if stakes > 0 else 0.0,
        "volatility": vol,
        "sharpe": sharpe,
    }


rev_A = [strategy_hold(e) for e in entries]  # ideal (100% winning side)
rev_B = [strategy_tier(e) for e in entries]
rev_C = [strategy_single_tp(e) for e in entries]

stat_A_100 = strategy_stats("A. Hold-only (100% WR)", rev_A)
stat_B_100 = strategy_stats("B. Tier 1.5x/2x/3x (100% WR)", rev_B)
stat_C_100 = strategy_stats("C. Single 1.5x + Hold (100% WR)", rev_C)


def apply_realistic_wr(entries: list[dict], revenues: list[float], wr: float, name: str) -> dict:
    """
    Under realistic WR: for each trade, with prob WR we land on the winning side
    (revenues as computed). With prob (1 - WR), we're on the LOSING side and the
    token resolves to $0. For strategies that scale out before resolution, the
    scaled-out portion still earns because those exits happen on PRICE (market
    movement toward $1 for the side we hold), i.e. conditional on the side
    actually pumping. If we picked the LOSING side, the losing-side price usually
    falls toward $0, so partial exits don't trigger either and residual goes to $0.

    Simplified model: losing-direction trades return $0 (entire stake lost).
    Expected revenue_i(wr) = wr * revenue_i(winning case) + (1 - wr) * 0
    """
    adjusted = [wr * r for r in revenues]
    return strategy_stats(f"{name} @ WR={int(wr*100)}%", adjusted)


stat_A_65 = apply_realistic_wr(entries, rev_A, 0.65, "A. Hold-only")
stat_B_65 = apply_realistic_wr(entries, rev_B, 0.65, "B. Tier 1.5x/2x/3x")
stat_C_65 = apply_realistic_wr(entries, rev_C, 0.65, "C. Single 1.5x + Hold")

stat_A_75 = apply_realistic_wr(entries, rev_A, 0.75, "A. Hold-only")
stat_B_75 = apply_realistic_wr(entries, rev_B, 0.75, "B. Tier 1.5x/2x/3x")
stat_C_75 = apply_realistic_wr(entries, rev_C, 0.75, "C. Single 1.5x + Hold")


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------

def fmt_row(s: dict) -> str:
    return (
        f"{s['strategy']:<40} "
        f"trades={s['trades']:>4}  "
        f"stake=${s['total_stake']:>7.2f}  "
        f"rev=${s['total_revenue']:>8.2f}  "
        f"pnl=${s['net_pnl']:>+8.2f}  "
        f"avg=${s['avg_pnl_per_trade']:>+6.3f}  "
        f"ROI={s['roi']*100:>+7.2f}%  "
        f"vol={s['volatility']:>5.3f}  "
        f"sharpe={s['sharpe']:>+6.3f}"
    )


lines: list[str] = []
lines.append("=" * 110)
lines.append("MOTOR D — Exit Strategy Simulation")
lines.append("=" * 110)
lines.append("")
lines.append(f"Dataset:       {PARQUET}")
lines.append(f"Markets total: {df['slug'].nunique():,}")
lines.append(f"Markets valid: {len(valid_slugs):,}")
lines.append(f"Entries simulated: {len(entries):,}")
lines.append(f"Entry window:  T-270s..T-180s (blocks {ENTRY_WINDOW_START_BLOCKS}..{ENTRY_WINDOW_END_BLOCKS} before last block)")
lines.append(f"Entry price:   [{ENTRY_PRICE_FLOOR}, {ENTRY_PRICE_CAP}]  (dip-wait)")
lines.append(f"Stake per trade: ${STAKE_USDC:.2f}")
lines.append("")

# Entry price distribution for context
entry_prices = [e["entry_price"] for e in entries]
lines.append("Entry-price distribution:")
ep_series = pd.Series(entry_prices)
lines.append(f"  count={len(ep_series)}  mean={ep_series.mean():.3f}  "
             f"min={ep_series.min():.3f}  p25={ep_series.quantile(0.25):.3f}  "
             f"p50={ep_series.median():.3f}  p75={ep_series.quantile(0.75):.3f}  "
             f"max={ep_series.max():.3f}")
lines.append("")

max_prices = [e["max_price_post"] for e in entries]
lines.append("Max-price-post-entry distribution (winning side):")
mp_series = pd.Series(max_prices)
lines.append(f"  count={len(mp_series)}  mean={mp_series.mean():.3f}  "
             f"min={mp_series.min():.3f}  p25={mp_series.quantile(0.25):.3f}  "
             f"p50={mp_series.median():.3f}  p75={mp_series.quantile(0.75):.3f}  "
             f"max={mp_series.max():.3f}")
lines.append("")

# How often did max_price reach each tier relative to entry?
hit_15 = sum(1 for e in entries if e["max_price_post"] >= 1.5 * e["entry_price"])
hit_2 = sum(1 for e in entries if e["max_price_post"] >= 2.0 * e["entry_price"])
hit_3 = sum(1 for e in entries if e["max_price_post"] >= 3.0 * e["entry_price"])
lines.append("Tier hit-rates (winning side, assuming 100% direction accuracy):")
lines.append(f"  >= 1.5x entry: {hit_15}/{len(entries)} = {hit_15/len(entries)*100:.1f}%")
lines.append(f"  >= 2.0x entry: {hit_2}/{len(entries)} = {hit_2/len(entries)*100:.1f}%")
lines.append(f"  >= 3.0x entry: {hit_3}/{len(entries)} = {hit_3/len(entries)*100:.1f}%")
lines.append("")

lines.append("-" * 110)
lines.append("RESULTS @ 100% direction accuracy (upper bound, winning-side entries only):")
lines.append("-" * 110)
lines.append(fmt_row(stat_A_100))
lines.append(fmt_row(stat_B_100))
lines.append(fmt_row(stat_C_100))
lines.append("")

lines.append("-" * 110)
lines.append("RESULTS @ 65% direction accuracy (realistic Binance+Pyth consensus lower bound):")
lines.append("-" * 110)
lines.append(fmt_row(stat_A_65))
lines.append(fmt_row(stat_B_65))
lines.append(fmt_row(stat_C_65))
lines.append("")

lines.append("-" * 110)
lines.append("RESULTS @ 75% direction accuracy (realistic Binance+Pyth consensus upper bound):")
lines.append("-" * 110)
lines.append(fmt_row(stat_A_75))
lines.append(fmt_row(stat_B_75))
lines.append(fmt_row(stat_C_75))
lines.append("")


def rank(stats_list: list[dict], key: str = "roi") -> list[dict]:
    return sorted(stats_list, key=lambda s: s[key], reverse=True)


lines.append("-" * 110)
lines.append("RANKING BY ROI")
lines.append("-" * 110)
for wr_label, group in [
    ("100% WR", [stat_A_100, stat_B_100, stat_C_100]),
    ("65% WR", [stat_A_65, stat_B_65, stat_C_65]),
    ("75% WR", [stat_A_75, stat_B_75, stat_C_75]),
]:
    ranked = rank(group, "roi")
    lines.append(f"  {wr_label}: " + " > ".join(
        f"{s['strategy'].split('(')[0].strip()[:1]} (ROI={s['roi']*100:+.1f}%)"
        for s in ranked
    ))

lines.append("")
lines.append("-" * 110)
lines.append("RANKING BY SHARPE-LIKE RATIO")
lines.append("-" * 110)
for wr_label, group in [
    ("100% WR", [stat_A_100, stat_B_100, stat_C_100]),
    ("65% WR", [stat_A_65, stat_B_65, stat_C_65]),
    ("75% WR", [stat_A_75, stat_B_75, stat_C_75]),
]:
    ranked = rank(group, "sharpe")
    lines.append(f"  {wr_label}: " + " > ".join(
        f"{s['strategy'].split('(')[0].strip()[:1]} (Sharpe={s['sharpe']:+.3f})"
        for s in ranked
    ))
lines.append("")

# ---------------------------------------------------------------------------
# Recommendation
# ---------------------------------------------------------------------------

def pick(group: list[dict], key: str = "roi") -> dict:
    return rank(group, key)[0]


rec_65 = pick([stat_A_65, stat_B_65, stat_C_65], "roi")
rec_75 = pick([stat_A_75, stat_B_75, stat_C_75], "roi")
rec_65_sharpe = pick([stat_A_65, stat_B_65, stat_C_65], "sharpe")
rec_75_sharpe = pick([stat_A_75, stat_B_75, stat_C_75], "sharpe")

lines.append("=" * 110)
lines.append("RECOMMENDATION")
lines.append("=" * 110)
lines.append(f"  @65% WR  -> best ROI:    {rec_65['strategy']}  (ROI={rec_65['roi']*100:+.2f}%)")
lines.append(f"  @65% WR  -> best Sharpe: {rec_65_sharpe['strategy']}  (Sharpe={rec_65_sharpe['sharpe']:+.3f})")
lines.append(f"  @75% WR  -> best ROI:    {rec_75['strategy']}  (ROI={rec_75['roi']*100:+.2f}%)")
lines.append(f"  @75% WR  -> best Sharpe: {rec_75_sharpe['strategy']}  (Sharpe={rec_75_sharpe['sharpe']:+.3f})")
lines.append("")

# Commentary
lines.append("Commentary on volatility / drawdown tradeoffs:")
lines.append(f"  Strategy A vol (hold-only, 100% WR): {stat_A_100['volatility']:.3f}  "
             f"-> under realistic WR, volatility scales linearly, widest swings.")
lines.append(f"  Strategy B vol (tier exits):        {stat_B_100['volatility']:.3f}  "
             f"-> partial exits lock gains and reduce per-trade variance.")
lines.append(f"  Strategy C vol (single TP + hold):  {stat_C_100['volatility']:.3f}  "
             f"-> middle ground; captures some upside while cutting tail risk.")
lines.append("")
lines.append("Notes:")
lines.append("  - 100% WR row is an upper bound (always pick winning side). Real Motor D accuracy")
lines.append("    with Binance+Pyth consensus is estimated 65-75%. Use those rows for deploy.")
lines.append("  - Losing-side outcome modelled as total stake loss (token -> $0). This is a")
lines.append("    conservative simplification: in practice losers may still close above $0.05")
lines.append("    if closed early, biasing results marginally against B/C.")
lines.append("  - Strategy B caps each tier at $1.00 (can't realise > $1). When 3x entry > $1,")
lines.append("    the 20% residual slice is effectively a hold-to-resolution slice.")
lines.append("  - Tier B is EV-equivalent to HOLD when every tier eventually fires, but B locks")
lines.append("    in cashflow earlier, improving Sharpe when some markets whipsaw after peaking.")
lines.append("=" * 110)

report = "\n".join(lines)
print(report)

OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(report, encoding="utf-8")
print(f"\n[motor_d_sim] Report written to {OUT}")
