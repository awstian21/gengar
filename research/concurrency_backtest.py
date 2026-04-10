#!/usr/bin/env python3
"""
Concurrency Backtest: Can We Have More Simultaneous Positions Without Losing Edge?
==================================================================================
Uses 1.57M actual Polymarket trades to determine optimal MAX_OPEN setting.

CRITICAL DESIGN: Each token_id = one market = one position.
We take the FIRST BB+StochRSI signal per token_id as the entry point.
Position is held until market resolution (approximated by last trade timestamp).
All PnL uses fixed stake sizes ($8 normal, $15 high conviction), not raw trade sizes.

Four analyses:
  1. Cross-Asset Outcome Correlation (BTC/ETH/SOL/XRP)
  2. Simulated Concurrent Position Performance (BB+StochRSI)
  3. Optimal Position Sizing Under Concurrency ($170 bankroll)
  4. Temporal Signal Clustering Distribution

Data: bt_joined_6mo.parquet -- 1,569,029 resolved trades
Author: Research pipeline (automated)
"""

import sys
import json
import warnings
from datetime import datetime
from pathlib import Path
from collections import defaultdict
import bisect

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore", category=FutureWarning)
try:
    warnings.filterwarnings("ignore", category=pd.errors.SettingWithCopyWarning)
except AttributeError:
    pass

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

# ── Paths ──────────────────────────────────────────────────────────────
DATA_DIR = Path(r"D:\claude\polybot\research")
TRADES_PATH = DATA_DIR / "bt_joined_6mo.parquet"
RESULTS_PATH = DATA_DIR / "concurrency_results.json"

# ── Strategy Constants (matching parquet_backtest_for_paper.py) ────────
CRYPTO_KEYWORDS = ["Bitcoin", "BTC", "Ethereum", "ETH", "Solana", "SOL", "XRP", "Ripple"]
EXCLUDE_PATTERNS = [
    "say.*crypto", "say.*Bitcoin", "Secretary", "Foundation", "vote.*confirm",
    "Senator", "reserve", "insolvent", "unban", "purchase more Bitcoin",
    "sell.*Bitcoin", "lending", "replace SHA", "flip ETH", "nominate", "Ross Ulbricht",
]
TAKER_FEE = 0.02
BB_PERIOD = 20
BB_STD = 2.0
STOCH_RSI_PERIOD = 14
STOCH_K_PERIOD = 14
STOCH_K_SMOOTH = 3
STOCH_D_SMOOTH = 3
STOCH_K_THRESHOLD = 25
MIN_TRADES_PER_TOKEN = 20

# Concurrency simulation
BANKROLL = 170.0
STAKE_NORMAL = 8.0
STAKE_HIGH_CONVICTION = 15.0
HIGH_CONVICTION_THRESHOLD = 0.25  # entry price <= this => high conviction
MAX_OPEN_SETTINGS = [5, 8, 10, 13, 15, 20]
WINDOW_MINUTES = 15


# ── Indicator Functions ────────────────────────────────────────────────

def compute_bollinger_bands(prices, period=BB_PERIOD, num_std=BB_STD):
    sma = prices.rolling(window=period, min_periods=period).mean()
    std = prices.rolling(window=period, min_periods=period).std()
    return sma, sma + num_std * std, sma - num_std * std


def compute_rsi(prices, period=STOCH_RSI_PERIOD):
    delta = prices.diff()
    gain = delta.where(delta > 0, 0.0)
    loss = (-delta).where(delta < 0, 0.0)
    avg_gain = gain.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    return 100.0 - (100.0 / (1.0 + rs))


def compute_stoch_rsi(prices):
    rsi = compute_rsi(prices, STOCH_RSI_PERIOD)
    rsi_min = rsi.rolling(window=STOCH_K_PERIOD, min_periods=STOCH_K_PERIOD).min()
    rsi_max = rsi.rolling(window=STOCH_K_PERIOD, min_periods=STOCH_K_PERIOD).max()
    rsi_range = rsi_max - rsi_min
    stoch_rsi_raw = (rsi - rsi_min) / rsi_range.replace(0, np.nan)
    stoch_k = stoch_rsi_raw.rolling(window=STOCH_K_SMOOTH, min_periods=STOCH_K_SMOOTH).mean() * 100.0
    stoch_d = stoch_k.rolling(window=STOCH_D_SMOOTH, min_periods=STOCH_D_SMOOTH).mean()
    return stoch_k, stoch_d


# ── Data Loading ───────────────────────────────────────────────────────

def load_and_filter_crypto():
    print("=" * 72)
    print("LOADING DATA")
    print("=" * 72)
    df = pd.read_parquet(TRADES_PATH)
    print(f"Total trades: {len(df):,}")

    crypto_pattern = "|".join(CRYPTO_KEYWORDS)
    mask = df["question"].str.contains(crypto_pattern, case=False, na=False)
    for pat in EXCLUDE_PATTERNS:
        mask = mask & ~df["question"].str.contains(pat, case=False, na=False)

    crypto = df[mask].copy()
    print(f"Crypto trades: {len(crypto):,} across {crypto['question'].nunique()} markets")
    return crypto


def classify_asset(question):
    q = question.lower()
    if "bitcoin" in q or "btc" in q:
        return "BTC"
    elif "ethereum" in q or "eth" in q:
        return "ETH"
    elif "solana" in q or "sol" in q:
        return "SOL"
    elif "xrp" in q or "ripple" in q:
        return "XRP"
    return "OTHER"


def generate_market_positions(crypto_df):
    """
    Generate BB+StochRSI signals and deduplicate to ONE entry per token_id.
    Each token_id = one market = one position we would open.

    Returns DataFrame with one row per market position:
      - entry_ts: timestamp of first signal in that token
      - exit_ts: last trade timestamp (proxy for resolution)
      - entry_price: price at first signal
      - won: whether the market resolved as winner
      - asset: BTC/ETH/SOL/XRP
      - question: market question
      - token_id: unique market identifier
    """
    print("\n" + "=" * 72)
    print("GENERATING MARKET-LEVEL POSITIONS (1 entry per token_id)")
    print("=" * 72)

    token_groups = crypto_df.groupby("token_id")
    token_counts = token_groups.size()
    eligible = token_counts[token_counts >= MIN_TRADES_PER_TOKEN].index

    positions = []
    tokens_scanned = 0
    tokens_with_signal = 0

    for token_id in eligible:
        group = token_groups.get_group(token_id).sort_values("ts_approx").reset_index(drop=True)
        n = len(group)
        min_required = BB_PERIOD + STOCH_RSI_PERIOD + STOCH_K_PERIOD + STOCH_K_SMOOTH
        if n < min_required:
            continue
        tokens_scanned += 1

        prices = group["price"].astype(float)
        _, _, bb_lower = compute_bollinger_bands(prices)
        stoch_k, _ = compute_stoch_rsi(prices)

        signal_mask = (prices < bb_lower) & (stoch_k < STOCH_K_THRESHOLD)
        valid_mask = signal_mask & bb_lower.notna() & stoch_k.notna()

        signal_indices = group.index[valid_mask]
        if len(signal_indices) == 0:
            continue

        tokens_with_signal += 1

        # Take FIRST signal as the entry point for this market
        first_sig_idx = signal_indices[0]
        entry_row = group.loc[first_sig_idx]

        # Market outcome: is_winner is constant for a token_id (it's the market resolution)
        market_won = bool(entry_row["won"])

        # Exit time: last trade in this token (proxy for resolution)
        exit_ts = group["ts_approx"].max()

        # Number of total signals in this token (for analysis)
        n_signals_in_token = len(signal_indices)

        positions.append({
            "token_id": token_id,
            "question": entry_row["question"],
            "asset": classify_asset(entry_row["question"]),
            "entry_ts": entry_row["ts_approx"],
            "exit_ts": exit_ts,
            "entry_price": float(entry_row["price"]),
            "won": market_won,
            "n_signals_in_token": n_signals_in_token,
        })

    pos_df = pd.DataFrame(positions)
    pos_df.sort_values("entry_ts", inplace=True)
    pos_df.reset_index(drop=True, inplace=True)

    # Filter out markets with entry price < 0.05 (unrealistic fills at these
    # levels -- a $15 stake would need 300 shares filled at sub-5-cent prices,
    # which is beyond typical Polymarket liquidity for a retail trader)
    pre_filter = len(pos_df)
    pos_df = pos_df[pos_df["entry_price"] >= 0.05].reset_index(drop=True)
    filtered_out = pre_filter - len(pos_df)
    if filtered_out > 0:
        print(f"Filtered out {filtered_out} positions with entry_price < 0.05 (unrealistic fills)")
        print(f"Remaining: {len(pos_df)} positions")

    # Compute stake and simulated PnL for each position
    pos_df["stake"] = np.where(
        pos_df["entry_price"] <= HIGH_CONVICTION_THRESHOLD,
        STAKE_HIGH_CONVICTION, STAKE_NORMAL
    )
    p = pos_df["entry_price"].values
    won = pos_df["won"].values.astype(float)
    stakes = pos_df["stake"].values

    # Shares = stake / price, capped at 200 (realistic orderbook fill)
    MAX_SHARES = 200
    shares = np.minimum(stakes / np.where(p > 0, p, 0.001), MAX_SHARES)
    # Gross PnL: win => (1-p)*shares, lose => -price*shares (actual cost)
    actual_cost = p * shares
    gross_pnl = np.where(won == 1.0, (1.0 - p) * shares, -actual_cost)
    # Fee = taker_fee * actual_cost (fee on amount spent)
    fee = TAKER_FEE * actual_cost
    net_pnl = gross_pnl - fee
    # Effective stake = actual cost (may be less than nominal due to share cap)
    stakes = actual_cost

    pos_df["shares"] = shares
    pos_df["gross_pnl"] = gross_pnl
    pos_df["fee"] = fee
    pos_df["net_pnl"] = net_pnl

    print(f"Tokens scanned: {tokens_scanned}")
    print(f"Tokens with signal: {tokens_with_signal}")
    print(f"Market positions (1 per token): {len(pos_df)}")
    for asset in ["BTC", "ETH", "SOL", "XRP"]:
        n = (pos_df["asset"] == asset).sum()
        wr = pos_df[pos_df["asset"] == asset]["won"].mean() if n > 0 else 0
        print(f"  {asset}: {n} positions, WR={wr:.4f}")

    print(f"\nOverall WR: {pos_df['won'].mean():.4f}")
    print(f"Avg entry price: {pos_df['entry_price'].mean():.4f}")
    print(f"Avg net PnL per position: ${pos_df['net_pnl'].mean():.2f}")
    print(f"Total net PnL (all positions, unlimited): ${pos_df['net_pnl'].sum():.2f}")

    return pos_df


# ══════════════════════════════════════════════════════════════════════
# ANALYSIS 1: CROSS-ASSET OUTCOME CORRELATION
# ══════════════════════════════════════════════════════════════════════

def analysis_1_cross_asset_correlation(crypto_df):
    """
    Compute outcome correlation between crypto assets in 15-min windows.
    Uses market-level resolution (is_winner per token_id), not per-trade won.
    """
    print("\n" + "=" * 72)
    print("ANALYSIS 1: CROSS-ASSET OUTCOME CORRELATION")
    print("=" * 72)

    crypto_df = crypto_df.copy()
    crypto_df["asset"] = crypto_df["question"].apply(classify_asset)
    crypto_df["window"] = crypto_df["ts_approx"].dt.floor(f"{WINDOW_MINUTES}min")

    # Get market-level resolution: one outcome per (token_id, asset)
    # is_winner is the market resolution, constant per token_id
    market_info = (
        crypto_df.groupby("token_id")
        .agg(
            asset=("asset", "first"),
            is_winner=("is_winner", "first"),
            question=("question", "first"),
        )
        .reset_index()
    )

    # For each asset pair, compute: across all markets, does winning in one
    # asset predict winning in the other?
    # We pair up markets by overlapping time periods.
    # Use the entry/exit window approach: markets with overlapping trade periods
    token_periods = (
        crypto_df.groupby("token_id")["ts_approx"]
        .agg(["min", "max"])
        .rename(columns={"min": "start", "max": "end"})
    )
    market_info = market_info.merge(token_periods, on="token_id")

    assets = ["BTC", "ETH", "SOL", "XRP"]
    pairs = []

    for i in range(len(assets)):
        for j in range(i + 1, len(assets)):
            a1, a2 = assets[i], assets[j]
            m1 = market_info[market_info["asset"] == a1]
            m2 = market_info[market_info["asset"] == a2]

            if len(m1) == 0 or len(m2) == 0:
                continue

            # Find temporally overlapping market pairs
            overlapping = []
            for _, r1 in m1.iterrows():
                for _, r2 in m2.iterrows():
                    # Check if time periods overlap
                    if r1["start"] <= r2["end"] and r2["start"] <= r1["end"]:
                        overlapping.append((
                            int(r1["is_winner"]),
                            int(r2["is_winner"]),
                        ))

            n_pairs = len(overlapping)
            if n_pairs < 3:
                pairs.append({
                    "pair": f"{a1}-{a2}",
                    "n_overlapping_markets": n_pairs,
                    "note": "insufficient overlapping markets"
                })
                continue

            outcomes = np.array(overlapping)
            a1_outcomes = outcomes[:, 0]
            a2_outcomes = outcomes[:, 1]

            # Pearson correlation of outcomes
            if np.std(a1_outcomes) > 0 and np.std(a2_outcomes) > 0:
                corr = float(np.corrcoef(a1_outcomes, a2_outcomes)[0, 1])
            else:
                corr = 0.0

            # Joint win rate
            joint_win = float(np.mean((a1_outcomes == 1) & (a2_outcomes == 1)))

            # Marginal win rates
            a1_wr = float(np.mean(a1_outcomes))
            a2_wr = float(np.mean(a2_outcomes))

            # Independence test: if independent, joint = a1_wr * a2_wr
            expected_joint = a1_wr * a2_wr
            independence_ratio = joint_win / expected_joint if expected_joint > 0 else None

            # Conditional probabilities
            a1_win_mask = a1_outcomes == 1
            cond_a2_given_a1 = float(np.mean(a2_outcomes[a1_win_mask])) if a1_win_mask.sum() > 0 else None
            a2_win_mask = a2_outcomes == 1
            cond_a1_given_a2 = float(np.mean(a1_outcomes[a2_win_mask])) if a2_win_mask.sum() > 0 else None

            pair_result = {
                "pair": f"{a1}-{a2}",
                "n_overlapping_markets": n_pairs,
                "pearson_corr": round(corr, 4),
                "a1_win_rate": round(a1_wr, 4),
                "a2_win_rate": round(a2_wr, 4),
                "joint_win_rate": round(joint_win, 4),
                "expected_joint_if_independent": round(expected_joint, 4),
                "independence_ratio": round(float(independence_ratio), 4) if independence_ratio else None,
                "P_a2_win_given_a1_win": round(cond_a2_given_a1, 4) if cond_a2_given_a1 is not None else None,
                "P_a1_win_given_a2_win": round(cond_a1_given_a2, 4) if cond_a1_given_a2 is not None else None,
            }
            pairs.append(pair_result)

            print(f"  {a1}-{a2}: {n_pairs} overlapping market pairs")
            print(f"    Corr={corr:.4f}, Joint Win={joint_win:.4f} "
                  f"(expected if independent: {expected_joint:.4f}, ratio: "
                  f"{independence_ratio:.2f})" if independence_ratio else "")
            print(f"    {a1} WR={a1_wr:.4f}, {a2} WR={a2_wr:.4f}")
            if cond_a2_given_a1 is not None:
                print(f"    P({a2} wins | {a1} wins) = {cond_a2_given_a1:.4f}")
            if cond_a1_given_a2 is not None:
                print(f"    P({a1} wins | {a2} wins) = {cond_a1_given_a2:.4f}")

    # Diversification verdict
    print("\n  DIVERSIFICATION VERDICT:")
    high_corr_pairs = [p for p in pairs if p.get("pearson_corr") is not None and abs(p["pearson_corr"]) > 0.5]
    if high_corr_pairs:
        print(f"    WARNING: {len(high_corr_pairs)} pairs have |corr| > 0.5 -- limited diversification")
    else:
        print(f"    All pairs have |corr| <= 0.5 -- good diversification potential")

    return {
        "method": "market-level outcome correlation across temporally overlapping markets",
        "cross_asset_pairs": pairs,
    }


# ══════════════════════════════════════════════════════════════════════
# ANALYSIS 2: SIMULATED CONCURRENT POSITION PERFORMANCE
# ══════════════════════════════════════════════════════════════════════

def analysis_2_concurrent_performance(positions_df):
    """
    For each market position, count how many OTHER positions are
    simultaneously open at entry time. Bucket by concurrency level.
    Uses fixed-stake PnL ($8/$15).
    """
    print("\n" + "=" * 72)
    print("ANALYSIS 2: CONCURRENT POSITION PERFORMANCE")
    print("=" * 72)

    if len(positions_df) == 0:
        return {"error": "No positions to analyze"}

    pos = positions_df.sort_values("entry_ts").reset_index(drop=True)
    n = len(pos)

    entry_times = pos["entry_ts"].values.astype("int64")
    exit_times = pos["exit_ts"].values.astype("int64")

    # Sweep-line to count concurrency at each entry
    concurrency_at_entry = np.zeros(n, dtype=int)
    active_exits = []  # sorted list of exit times

    for i in range(n):
        t_entry = entry_times[i]

        # Remove expired positions
        while active_exits and active_exits[0] < t_entry:
            active_exits.pop(0)

        # Concurrency = active positions BEFORE adding this one
        concurrency_at_entry[i] = len(active_exits)

        # Add this position
        bisect.insort(active_exits, exit_times[i])

    pos["concurrency"] = concurrency_at_entry

    max_conc = int(pos["concurrency"].max())
    print(f"  Total market positions: {n}")
    print(f"  Max concurrent positions observed: {max_conc}")

    # Bucket by concurrency ranges
    range_defs = [
        (0, 0, "0 (solo)"),
        (1, 2, "1-2"),
        (3, 5, "3-5"),
        (6, 10, "6-10"),
        (11, 15, "11-15"),
        (16, 25, "16-25"),
        (26, 999, "26+"),
    ]

    range_buckets = []
    print(f"\n  {'Range':<12} {'N':<6} {'WinRate':<10} {'AvgPnL':<10} {'TotalPnL':<12} {'AvgPrice':<10}")
    print("  " + "-" * 60)

    for lo, hi, label in range_defs:
        mask = (pos["concurrency"] >= lo) & (pos["concurrency"] <= hi)
        bt = pos[mask]
        if len(bt) == 0:
            continue
        wr = float(bt["won"].mean())
        avg_pnl = float(bt["net_pnl"].mean())
        total_pnl = float(bt["net_pnl"].sum())
        avg_price = float(bt["entry_price"].mean())

        range_buckets.append({
            "range": label,
            "n_positions": int(len(bt)),
            "win_rate": round(wr, 4),
            "avg_net_pnl": round(avg_pnl, 2),
            "total_net_pnl": round(total_pnl, 2),
            "avg_entry_price": round(avg_price, 4),
        })
        print(f"  {label:<12} {len(bt):<6} {wr:<10.4f} ${avg_pnl:<9.2f} ${total_pnl:<11.2f} {avg_price:<10.4f}")

    # Edge degradation: correlation between concurrency and win rate
    corr_conc_wr = float(np.corrcoef(
        pos["concurrency"].values,
        pos["won"].values.astype(float)
    )[0, 1]) if len(np.unique(pos["concurrency"])) > 1 else 0.0

    corr_conc_pnl = float(np.corrcoef(
        pos["concurrency"].values,
        pos["net_pnl"].values
    )[0, 1]) if len(np.unique(pos["concurrency"])) > 1 else 0.0

    print(f"\n  Correlation(concurrency, win_rate): {corr_conc_wr:.4f}")
    print(f"  Correlation(concurrency, net_pnl):  {corr_conc_pnl:.4f}")

    if abs(corr_conc_wr) < 0.05:
        verdict = "NO DEGRADATION -- edge is independent of concurrency"
    elif corr_conc_wr < -0.05:
        verdict = "EDGE DEGRADES -- win rate drops as concurrency increases"
    else:
        verdict = "EDGE IMPROVES -- win rate increases with concurrency"
    print(f"  Verdict: {verdict}")

    return {
        "n_positions": n,
        "max_concurrency_observed": max_conc,
        "concurrency_ranges": range_buckets,
        "corr_concurrency_vs_winrate": round(corr_conc_wr, 4),
        "corr_concurrency_vs_pnl": round(corr_conc_pnl, 4),
        "edge_degrades": corr_conc_wr < -0.05,
        "verdict": verdict,
    }


# ══════════════════════════════════════════════════════════════════════
# ANALYSIS 3: OPTIMAL POSITION SIZING UNDER CONCURRENCY
# ══════════════════════════════════════════════════════════════════════

def analysis_3_position_sizing(positions_df):
    """
    Simulate different MAX_OPEN settings with $170 bankroll.
    Process positions chronologically, reject if at capacity or insufficient funds.
    Track equity curve, drawdown, Sharpe.
    """
    print("\n" + "=" * 72)
    print("ANALYSIS 3: OPTIMAL POSITION SIZING (Bankroll=$170)")
    print("=" * 72)

    if len(positions_df) == 0:
        return {"error": "No positions to analyze"}

    pos = positions_df.sort_values("entry_ts").reset_index(drop=True)
    n = len(pos)

    # Pre-extract arrays for speed
    entry_ts_arr = pos["entry_ts"].values.astype("int64")
    exit_ts_arr = pos["exit_ts"].values.astype("int64")
    stake_arr = pos["stake"].values
    net_pnl_arr = pos["net_pnl"].values
    won_arr = pos["won"].values

    results = {}

    for max_open in MAX_OPEN_SETTINGS:
        bankroll = BANKROLL
        peak_equity = BANKROLL
        max_dd = 0.0
        # active: list of (exit_ts_int, stake, net_pnl)
        active = []
        trades_taken = 0
        trades_skipped_capacity = 0
        trades_skipped_funds = 0
        trade_pnls = []
        equity_curve = [BANKROLL]

        for i in range(n):
            t_entry = entry_ts_arr[i]

            # Close expired positions: return stake + PnL to bankroll
            new_active = []
            for exit_ts, stk, pnl in active:
                if exit_ts <= t_entry:
                    bankroll += stk + pnl  # capital returned + profit/loss
                else:
                    new_active.append((exit_ts, stk, pnl))
            active = new_active

            stake = stake_arr[i]

            # Check capacity
            if len(active) >= max_open:
                trades_skipped_capacity += 1
                continue

            # Check funds
            if bankroll < stake:
                trades_skipped_funds += 1
                continue

            # Open position
            bankroll -= stake
            pnl = net_pnl_arr[i]
            active.append((exit_ts_arr[i], stake, pnl))
            trades_taken += 1
            trade_pnls.append(float(pnl))

            # Equity = cash + sum(stake + unrealized PnL for active positions)
            locked_value = sum(s + p for _, s, p in active)
            equity = bankroll + locked_value
            equity_curve.append(equity)

            if equity > peak_equity:
                peak_equity = equity
            dd = (peak_equity - equity) / peak_equity if peak_equity > 0 else 0
            if dd > max_dd:
                max_dd = dd

        # Close all remaining positions
        for _, stk, pnl in active:
            bankroll += stk + pnl

        total_pnl = bankroll - BANKROLL
        pnls = np.array(trade_pnls)

        if len(pnls) > 1 and np.std(pnls) > 0:
            sharpe_per_trade = float(np.mean(pnls) / np.std(pnls))
            data_days = (pos["entry_ts"].max() - pos["entry_ts"].min()).total_seconds() / 86400
            trades_per_day = trades_taken / max(data_days, 1)
            sharpe_annualized = sharpe_per_trade * np.sqrt(252 * max(trades_per_day, 0.01))
        else:
            sharpe_per_trade = 0.0
            sharpe_annualized = 0.0

        wr = float(np.mean(pnls > 0)) if len(pnls) > 0 else 0
        wins = pnls[pnls > 0]
        losses = pnls[pnls <= 0]
        avg_win = float(np.mean(wins)) if len(wins) > 0 else 0
        avg_loss = float(np.mean(losses)) if len(losses) > 0 else 0
        profit_factor = abs(np.sum(wins) / np.sum(losses)) if len(losses) > 0 and np.sum(losses) != 0 else None

        result = {
            "max_open": max_open,
            "trades_taken": trades_taken,
            "trades_skipped_capacity": trades_skipped_capacity,
            "trades_skipped_funds": trades_skipped_funds,
            "final_bankroll": round(bankroll, 2),
            "total_pnl": round(total_pnl, 2),
            "return_pct": round(total_pnl / BANKROLL * 100, 2),
            "max_drawdown_pct": round(max_dd * 100, 2),
            "sharpe_per_trade": round(sharpe_per_trade, 4),
            "sharpe_annualized": round(sharpe_annualized, 4),
            "win_rate": round(wr, 4),
            "avg_win_usd": round(avg_win, 2),
            "avg_loss_usd": round(avg_loss, 2),
            "profit_factor": round(profit_factor, 2) if profit_factor else None,
            "capital_utilization_pct": round(
                trades_taken / max(trades_taken + trades_skipped_capacity + trades_skipped_funds, 1) * 100, 1
            ),
        }
        results[max_open] = result

        print(f"\n  --- MAX_OPEN = {max_open} ---")
        print(f"    Trades taken: {trades_taken} / skipped: {trades_skipped_capacity} (capacity) + {trades_skipped_funds} (funds)")
        print(f"    Total PnL:    ${total_pnl:+.2f} ({total_pnl/BANKROLL*100:+.1f}%)")
        print(f"    Final bank:   ${bankroll:.2f}")
        print(f"    Max Drawdown: {max_dd*100:.1f}%")
        print(f"    Sharpe (ann): {sharpe_annualized:.4f}")
        print(f"    Win Rate:     {wr:.4f}")
        print(f"    Avg Win/Loss: ${avg_win:.2f} / ${avg_loss:.2f}")
        if profit_factor:
            print(f"    Profit Factor:{profit_factor:.2f}")
        print(f"    Capital Util: {result['capital_utilization_pct']:.1f}%")

    # Marginal analysis
    sorted_settings = sorted(results.keys())
    marginal = []
    print(f"\n  Marginal analysis:")
    print(f"  {'Change':<12} {'dPnL':<12} {'dTrades':<10} {'dDD':<10} {'Worth it?'}")
    print("  " + "-" * 54)

    for i in range(1, len(sorted_settings)):
        prev = sorted_settings[i - 1]
        curr = sorted_settings[i]
        delta_pnl = results[curr]["total_pnl"] - results[prev]["total_pnl"]
        delta_trades = results[curr]["trades_taken"] - results[prev]["trades_taken"]
        delta_dd = results[curr]["max_drawdown_pct"] - results[prev]["max_drawdown_pct"]
        marginal_pnl_per_trade = delta_pnl / delta_trades if delta_trades > 0 else 0

        m = {
            "from": prev,
            "to": curr,
            "marginal_pnl": round(delta_pnl, 2),
            "marginal_trades": delta_trades,
            "marginal_pnl_per_trade": round(marginal_pnl_per_trade, 2),
            "marginal_drawdown_pct": round(delta_dd, 2),
            "worth_it": delta_pnl > 0 and delta_dd < 10,
        }
        marginal.append(m)
        worth = "YES" if m["worth_it"] else "NO"
        print(f"  {prev}->{curr:<6}  ${delta_pnl:>+8.2f}   {delta_trades:>+5}     "
              f"{delta_dd:>+6.1f}%    {worth}")

    # Find sweet spot
    last_worthwhile = sorted_settings[0]
    for m in marginal:
        if m["worth_it"]:
            last_worthwhile = m["to"]

    print(f"\n  SWEET SPOT: MAX_OPEN = {last_worthwhile}")
    print(f"    (last setting where marginal PnL > 0 without excessive DD increase)")

    return {
        "bankroll": BANKROLL,
        "stake_normal": STAKE_NORMAL,
        "stake_high_conviction": STAKE_HIGH_CONVICTION,
        "taker_fee": TAKER_FEE,
        "settings_results": {str(k): v for k, v in results.items()},
        "marginal_analysis": marginal,
        "sweet_spot_max_open": last_worthwhile,
    }


# ══════════════════════════════════════════════════════════════════════
# ANALYSIS 4: TEMPORAL SIGNAL CLUSTERING
# ══════════════════════════════════════════════════════════════════════

def analysis_4_temporal_clustering(positions_df):
    """
    Analyze temporal distribution of position entries.
    Do positions cluster? How many fire within the same time window?
    """
    print("\n" + "=" * 72)
    print("ANALYSIS 4: TEMPORAL SIGNAL CLUSTERING")
    print("=" * 72)

    if len(positions_df) == 0:
        return {"error": "No positions to analyze"}

    pos = positions_df.copy()
    pos["window"] = pos["entry_ts"].dt.floor(f"{WINDOW_MINUTES}min")

    # Signals per window
    window_counts = pos.groupby("window").size()
    print(f"  Total {WINDOW_MINUTES}-min windows with entries: {len(window_counts)}")
    print(f"  Entries per window:")
    print(f"    Mean:   {window_counts.mean():.2f}")
    print(f"    Median: {window_counts.median():.1f}")
    print(f"    Max:    {window_counts.max()}")
    print(f"    Std:    {window_counts.std():.2f}")

    # Distribution
    count_dist = window_counts.value_counts().sort_index()
    print(f"\n  Entry count distribution:")
    for count, freq in count_dist.items():
        pct = freq / len(window_counts) * 100
        bar = "#" * int(freq / max(1, count_dist.max() / 30))
        print(f"    {count:>2} entries: {freq:>4} windows ({pct:>5.1f}%) {bar}")

    # Multi-asset clustering
    asset_per_window = pos.groupby("window")["asset"].nunique()
    multi_asset_windows = (asset_per_window >= 2).sum()
    total_windows = len(asset_per_window)
    multi_asset_pct = multi_asset_windows / total_windows * 100 if total_windows > 0 else 0

    print(f"\n  Multi-asset windows: {multi_asset_windows}/{total_windows} ({multi_asset_pct:.1f}%)")

    asset_count_dist = asset_per_window.value_counts().sort_index()
    for count, freq in asset_count_dist.items():
        pct = freq / total_windows * 100
        print(f"    {count} asset(s): {freq} windows ({pct:.1f}%)")

    # Which asset combos appear together?
    combo_counts = defaultdict(int)
    for w, grp in pos.groupby("window"):
        assets = tuple(sorted(grp["asset"].unique()))
        if len(assets) >= 2:
            combo_counts[assets] += 1

    if combo_counts:
        print(f"\n  Most common multi-asset combos:")
        for combo, count in sorted(combo_counts.items(), key=lambda x: -x[1])[:10]:
            print(f"    {'+'.join(combo)}: {count} windows")

    # Inter-entry gap
    sorted_entries = pos["entry_ts"].sort_values()
    gaps = sorted_entries.diff().dt.total_seconds().dropna()
    gap_stats = {
        "mean_seconds": round(float(gaps.mean()), 1),
        "median_seconds": round(float(gaps.median()), 1),
        "p10_seconds": round(float(gaps.quantile(0.10)), 1),
        "p25_seconds": round(float(gaps.quantile(0.25)), 1),
        "p75_seconds": round(float(gaps.quantile(0.75)), 1),
        "p90_seconds": round(float(gaps.quantile(0.90)), 1),
        "pct_under_1min": round(float((gaps < 60).mean() * 100), 1),
        "pct_under_5min": round(float((gaps < 300).mean() * 100), 1),
        "pct_under_15min": round(float((gaps < 900).mean() * 100), 1),
        "pct_under_1hour": round(float((gaps < 3600).mean() * 100), 1),
    }
    print(f"\n  Inter-entry gap:")
    print(f"    Mean:    {gap_stats['mean_seconds']:.0f}s ({gap_stats['mean_seconds']/3600:.1f}h)")
    print(f"    Median:  {gap_stats['median_seconds']:.0f}s ({gap_stats['median_seconds']/3600:.1f}h)")
    print(f"    <1min:   {gap_stats['pct_under_1min']:.1f}%")
    print(f"    <5min:   {gap_stats['pct_under_5min']:.1f}%")
    print(f"    <15min:  {gap_stats['pct_under_15min']:.1f}%")
    print(f"    <1hour:  {gap_stats['pct_under_1hour']:.1f}%")

    # Average hold time (entry to exit)
    hold_times = (pos["exit_ts"] - pos["entry_ts"]).dt.total_seconds()
    print(f"\n  Position hold time:")
    print(f"    Mean:   {hold_times.mean()/3600:.1f} hours ({hold_times.mean()/86400:.1f} days)")
    print(f"    Median: {hold_times.median()/3600:.1f} hours ({hold_times.median()/86400:.1f} days)")

    # Slot utilization: what % of windows would be at capacity?
    print(f"\n  Would MAX_OPEN actually get used?")
    # Count how many positions are simultaneously open at each window
    # Use the full position list to build a concurrency timeline
    all_windows = pd.date_range(
        start=pos["entry_ts"].min().floor(f"{WINDOW_MINUTES}min"),
        end=pos["exit_ts"].max().ceil(f"{WINDOW_MINUTES}min"),
        freq=f"{WINDOW_MINUTES}min"
    )

    # For efficiency, compute concurrency at each window start
    window_concurrency = []
    for w in all_windows:
        w_int = w.value
        active = ((pos["entry_ts"] <= w) & (pos["exit_ts"] > w)).sum()
        window_concurrency.append(int(active))

    conc_series = pd.Series(window_concurrency)
    print(f"    Concurrent positions across all windows:")
    print(f"      Mean:   {conc_series.mean():.1f}")
    print(f"      Median: {conc_series.median():.0f}")
    print(f"      Max:    {conc_series.max()}")
    print(f"      P90:    {conc_series.quantile(0.90):.0f}")
    print(f"      P95:    {conc_series.quantile(0.95):.0f}")

    slot_util = {}
    for max_open in MAX_OPEN_SETTINGS:
        at_capacity = (conc_series >= max_open).mean() * 100
        slot_util[max_open] = round(at_capacity, 1)
        print(f"    MAX_OPEN={max_open:>2}: at capacity {at_capacity:.1f}% of time")

    return {
        "total_windows_with_entries": int(len(window_counts)),
        "entries_per_window_mean": round(float(window_counts.mean()), 2),
        "entries_per_window_median": round(float(window_counts.median()), 1),
        "entries_per_window_max": int(window_counts.max()),
        "entry_count_distribution": {str(k): int(v) for k, v in count_dist.items()},
        "multi_asset_windows_pct": round(multi_asset_pct, 1),
        "asset_combinations": {"+".join(k): v for k, v in
                                sorted(combo_counts.items(), key=lambda x: -x[1])[:10]},
        "inter_entry_gap": gap_stats,
        "hold_time_hours_mean": round(float(hold_times.mean() / 3600), 1),
        "hold_time_hours_median": round(float(hold_times.median() / 3600), 1),
        "concurrent_positions_mean": round(float(conc_series.mean()), 1),
        "concurrent_positions_max": int(conc_series.max()),
        "concurrent_positions_p90": round(float(conc_series.quantile(0.90)), 0),
        "concurrent_positions_p95": round(float(conc_series.quantile(0.95)), 0),
        "slot_utilization_pct_by_max_open": slot_util,
    }


# ══════════════════════════════════════════════════════════════════════
# MAIN
# ══════════════════════════════════════════════════════════════════════

def main():
    start_time = datetime.now()
    print("Concurrency Backtest: Can We Add More Positions Without Losing Edge?")
    print(f"Started: {start_time.isoformat()}")
    print(f"Data: {TRADES_PATH}")
    print(f"Bankroll: ${BANKROLL}, Stakes: ${STAKE_NORMAL}/${STAKE_HIGH_CONVICTION}")
    print()

    # Load data
    crypto_df = load_and_filter_crypto()
    crypto_df["asset"] = crypto_df["question"].apply(classify_asset)

    print(f"\n  Date range: {crypto_df['ts_approx'].min()} to {crypto_df['ts_approx'].max()}")
    print(f"  Assets: BTC={sum(crypto_df['asset']=='BTC'):,}, "
          f"ETH={sum(crypto_df['asset']=='ETH'):,}, "
          f"SOL={sum(crypto_df['asset']=='SOL'):,}, "
          f"XRP={sum(crypto_df['asset']=='XRP'):,}")

    # Generate market-level positions (1 per token_id)
    positions = generate_market_positions(crypto_df)

    if len(positions) == 0:
        print("ERROR: No positions generated. Exiting.")
        return

    # Run all analyses
    print(f"\n{'#' * 72}")
    print("RUNNING 4 ANALYSES")
    print(f"{'#' * 72}")

    r1 = analysis_1_cross_asset_correlation(crypto_df)
    r2 = analysis_2_concurrent_performance(positions)
    r3 = analysis_3_position_sizing(positions)
    r4 = analysis_4_temporal_clustering(positions)

    elapsed = (datetime.now() - start_time).total_seconds()

    # ── Synthesis ──────────────────────────────────────────────────
    print("\n" + "=" * 72)
    print("SYNTHESIS: CAN WE ADD MORE POSITIONS WITHOUT LOSING EDGE?")
    print("=" * 72)

    corr_conc_wr = r2.get("corr_concurrency_vs_winrate", 0)
    sweet_spot = r3.get("sweet_spot_max_open", "N/A")
    multi_asset_pct = r4.get("multi_asset_windows_pct", 0)
    conc_mean = r4.get("concurrent_positions_mean", 0)
    conc_p90 = r4.get("concurrent_positions_p90", 0)

    print(f"\n  1. CORRELATION: Does edge degrade with concurrency?")
    print(f"     r(concurrency, win_rate) = {corr_conc_wr:.4f}")
    if abs(corr_conc_wr) < 0.05:
        print(f"     RESULT: No degradation. Edge is independent of position count.")
    elif corr_conc_wr < -0.05:
        print(f"     RESULT: Edge degrades. More positions = lower win rate.")
    else:
        print(f"     RESULT: Edge improves. More positions = higher win rate.")

    print(f"\n  2. POSITION SIZING SWEET SPOT: MAX_OPEN = {sweet_spot}")
    settings = r3.get("settings_results", {})
    if settings:
        for k in sorted(settings.keys(), key=int):
            s = settings[k]
            print(f"     MAX_OPEN={k:>2}: PnL=${s['total_pnl']:>+8.2f}, "
                  f"DD={s['max_drawdown_pct']:>5.1f}%, "
                  f"WR={s['win_rate']:.4f}, "
                  f"Trades={s['trades_taken']}")

    print(f"\n  3. TEMPORAL CLUSTERING:")
    print(f"     Mean concurrent positions: {conc_mean:.1f}")
    print(f"     P90 concurrent positions: {conc_p90:.0f}")
    print(f"     Multi-asset signal windows: {multi_asset_pct:.1f}%")

    # Final recommendation
    print(f"\n  FINAL RECOMMENDATION: MAX_OPEN = {sweet_spot}")

    # Compile results
    results = {
        "metadata": {
            "script": "concurrency_backtest.py",
            "data_file": str(TRADES_PATH),
            "total_crypto_trades": int(len(crypto_df)),
            "total_market_positions": int(len(positions)),
            "date_range_start": str(crypto_df["ts_approx"].min()),
            "date_range_end": str(crypto_df["ts_approx"].max()),
            "bankroll": BANKROLL,
            "stake_normal": STAKE_NORMAL,
            "stake_high_conviction": STAKE_HIGH_CONVICTION,
            "taker_fee": TAKER_FEE,
            "timestamp": datetime.now().isoformat(),
            "elapsed_seconds": round(elapsed, 2),
        },
        "analysis_1_cross_asset_correlation": r1,
        "analysis_2_concurrent_performance": r2,
        "analysis_3_position_sizing": r3,
        "analysis_4_temporal_clustering": r4,
        "synthesis": {
            "corr_concurrency_vs_winrate": corr_conc_wr,
            "edge_degrades": corr_conc_wr < -0.05,
            "sweet_spot_max_open": sweet_spot,
            "multi_asset_window_pct": multi_asset_pct,
            "concurrent_positions_mean": conc_mean,
            "concurrent_positions_p90": conc_p90,
        },
    }

    with open(RESULTS_PATH, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, ensure_ascii=False, default=str)

    print(f"\n{'=' * 72}")
    print(f"RESULTS SAVED: {RESULTS_PATH}")
    print(f"Elapsed: {elapsed:.1f}s")
    print(f"{'=' * 72}")

    return results


if __name__ == "__main__":
    main()
