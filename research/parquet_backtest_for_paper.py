#!/usr/bin/env python3
"""
BB+StochRSI Mean-Reversion Backtest on Real Polymarket Trade Data
=================================================================
Academic backtest using 1.57M actual Polymarket trades from parquet.
Focuses on crypto price-target binary markets (Bitcoin, Ethereum,
Solana, XRP) and simulates the BB+StochRSI mean-reversion strategy.

Author: Research pipeline (automated)
Data:   bt_joined_6mo.parquet  — 1,569,029 resolved trades
        resolved_markets.parquet — 376,901 market metadata
"""

import sys
import os
import json
import warnings
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

# Suppress pandas warnings for clean output
warnings.filterwarnings("ignore", category=FutureWarning)
try:
    warnings.filterwarnings("ignore", category=pd.errors.SettingWithCopyWarning)
except AttributeError:
    pass  # older pandas versions

# Windows stdout encoding fix
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

# ── Paths ───────────────────────────────────────────────────────────
DATA_DIR = Path(r"D:\claude\polybot\research")
TRADES_PATH = DATA_DIR / "bt_joined_6mo.parquet"
MARKETS_PATH = DATA_DIR / "resolved_markets.parquet"
RESULTS_PATH = DATA_DIR / "parquet_backtest_results.json"

# ── Constants ───────────────────────────────────────────────────────
CRYPTO_KEYWORDS = ["Bitcoin", "BTC", "Ethereum", "ETH", "Solana", "SOL", "XRP", "Ripple"]
UPDOWN_KEYWORD = "Up or Down"
TAKER_FEE = 0.02          # 2% taker fee on Polymarket
BB_PERIOD = 20             # Bollinger Bands lookback
BB_STD = 2.0               # Bollinger Bands std dev multiplier
STOCH_RSI_PERIOD = 14      # RSI period
STOCH_K_PERIOD = 14        # Stochastic %K smoothing window for RSI
STOCH_K_SMOOTH = 3         # %K SMA smoothing
STOCH_D_SMOOTH = 3         # %D SMA smoothing
STOCH_K_THRESHOLD = 25     # Oversold threshold for %K
MIN_TRADES_PER_TOKEN = 20  # Minimum trades to compute indicators

PRICE_BUCKETS = [
    (0.00, 0.10), (0.10, 0.20), (0.20, 0.30), (0.30, 0.40), (0.40, 0.50),
    (0.50, 0.60), (0.60, 0.70), (0.70, 0.80), (0.80, 0.90), (0.90, 1.00),
]


def load_data():
    """Load and validate both parquet files."""
    print("=" * 72)
    print("LOADING DATA")
    print("=" * 72)

    df_trades = pd.read_parquet(TRADES_PATH)
    print(f"Trades loaded: {len(df_trades):,} rows, {df_trades['question'].nunique()} unique markets")

    df_markets = pd.read_parquet(MARKETS_PATH)
    print(f"Markets loaded: {len(df_markets):,} rows")

    return df_trades, df_markets


def filter_crypto_trades(df):
    """
    Filter crypto price-target markets from the trades dataset.

    The trades dataset contains crypto markets phrased as:
      - "Bitcoin above $X on date?"
      - "Will Bitcoin reach $X by date?"
      - "Will Bitcoin dip to $X by date?"
      - "Bitcoin all time high by date?"
      - Etc.

    These are all binary crypto price markets suitable for
    mean-reversion analysis.
    """
    crypto_pattern = "|".join(CRYPTO_KEYWORDS)
    mask = df["question"].str.contains(crypto_pattern, case=False, na=False)

    # Exclude non-price markets (political mentions of crypto names)
    exclude_patterns = [
        "say.*crypto",
        "say.*Bitcoin",
        "Secretary",
        "Foundation",
        "vote.*confirm",
        "Senator",
        "reserve",       # policy markets
        "insolvent",
        "unban",
        "purchase more Bitcoin",  # corporate action, not price
        "sell.*Bitcoin",
        "lending",
        "replace SHA",
        "flip ETH",
        "nominate",
        "Ross Ulbricht",
    ]
    for pat in exclude_patterns:
        mask = mask & ~df["question"].str.contains(pat, case=False, na=False)

    crypto_df = df[mask].copy()
    print(f"\nCrypto price markets: {len(crypto_df):,} trades across "
          f"{crypto_df['question'].nunique()} unique markets")
    return crypto_df


def filter_updown_resolved(df_markets):
    """Filter crypto Up/Down markets from resolved_markets."""
    crypto_pattern = "|".join(CRYPTO_KEYWORDS)
    mask = (
        df_markets["question"].str.contains(crypto_pattern, case=False, na=False)
        & df_markets["question"].str.contains(UPDOWN_KEYWORD, case=False, na=False)
    )
    return df_markets[mask].copy()


# ── Indicator Functions ─────────────────────────────────────────────

def compute_bollinger_bands(prices, period=BB_PERIOD, num_std=BB_STD):
    """Compute Bollinger Bands on a price series."""
    sma = prices.rolling(window=period, min_periods=period).mean()
    std = prices.rolling(window=period, min_periods=period).std()
    upper = sma + num_std * std
    lower = sma - num_std * std
    return sma, upper, lower


def compute_rsi(prices, period=STOCH_RSI_PERIOD):
    """Compute RSI using exponential moving average (Wilder's smoothing)."""
    delta = prices.diff()
    gain = delta.where(delta > 0, 0.0)
    loss = (-delta).where(delta < 0, 0.0)

    avg_gain = gain.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()

    rs = avg_gain / avg_loss.replace(0, np.nan)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    return rsi


def compute_stoch_rsi(prices, rsi_period=STOCH_RSI_PERIOD,
                       stoch_period=STOCH_K_PERIOD,
                       k_smooth=STOCH_K_SMOOTH,
                       d_smooth=STOCH_D_SMOOTH):
    """
    Compute Stochastic RSI.
    StochRSI = (RSI - min(RSI, N)) / (max(RSI, N) - min(RSI, N))
    %K = SMA(StochRSI, k_smooth) * 100
    %D = SMA(%K, d_smooth)
    """
    rsi = compute_rsi(prices, rsi_period)

    rsi_min = rsi.rolling(window=stoch_period, min_periods=stoch_period).min()
    rsi_max = rsi.rolling(window=stoch_period, min_periods=stoch_period).max()

    rsi_range = rsi_max - rsi_min
    stoch_rsi_raw = (rsi - rsi_min) / rsi_range.replace(0, np.nan)

    stoch_k = stoch_rsi_raw.rolling(window=k_smooth, min_periods=k_smooth).mean() * 100.0
    stoch_d = stoch_k.rolling(window=d_smooth, min_periods=d_smooth).mean()

    return stoch_k, stoch_d


# ── Analysis Functions ──────────────────────────────────────────────

def analyze_price_buckets(crypto_df):
    """Compute win rate and PnL by entry price bucket."""
    print("\n" + "=" * 72)
    print("SECTION 1: PRICE BUCKET ANALYSIS")
    print("=" * 72)

    results = []
    for lo, hi in PRICE_BUCKETS:
        if hi == 1.00:
            mask = (crypto_df["price"] >= lo) & (crypto_df["price"] <= hi)
        else:
            mask = (crypto_df["price"] >= lo) & (crypto_df["price"] < hi)
        bucket = crypto_df[mask]
        n = len(bucket)
        if n == 0:
            results.append({
                "bucket": f"{lo:.2f}-{hi:.2f}",
                "n_trades": 0, "win_rate": None,
                "avg_pnl_gross": None, "avg_pnl_net": None,
                "expected_linear_pnl": None, "binary_asymmetry": None,
            })
            continue

        wr = bucket["won"].mean()
        avg_pnl_gross = bucket["pnl_gross"].mean()
        avg_pnl_net = bucket["pnl_net"].mean()
        mid = (lo + hi) / 2.0

        # On a linear venue, expected PnL for buying at mid is 0 (fair price).
        # On a binary market, buying YES at price p:
        #   E[PnL] = p_win * (1-p) - (1-p_win) * p   (per share, before fees)
        # If market is efficient, p_win = p, so E[PnL] = 0.
        # Binary asymmetry = actual avg_pnl_gross vs 0.
        expected_linear = 0.0
        binary_asymmetry = avg_pnl_gross - expected_linear

        results.append({
            "bucket": f"{lo:.2f}-{hi:.2f}",
            "n_trades": int(n),
            "win_rate": round(float(wr), 4),
            "avg_pnl_gross": round(float(avg_pnl_gross), 4),
            "avg_pnl_net": round(float(avg_pnl_net), 4),
            "expected_linear_pnl": expected_linear,
            "binary_asymmetry": round(float(binary_asymmetry), 4),
        })

        print(f"  [{lo:.2f}-{hi:.2f}]  n={n:>7,}  WR={wr:.2%}  "
              f"avg_pnl_gross={avg_pnl_gross:+.4f}  avg_pnl_net={avg_pnl_net:+.4f}  "
              f"asymmetry={binary_asymmetry:+.4f}")

    return results


def compute_binary_payoff_asymmetry(crypto_df):
    """
    Detailed binary payoff asymmetry analysis.

    In binary markets, buying YES at price p pays (1-p) if win, loses p if lose.
    The payoff is inherently asymmetric: cheap options have high payoff but low
    probability, and vice versa.

    We measure how actual trader PnL deviates from the efficient-market
    expectation at each price level.
    """
    print("\n" + "=" * 72)
    print("SECTION 2: BINARY PAYOFF ASYMMETRY")
    print("=" * 72)

    # For each trade, compute expected PnL under efficient market hypothesis
    p = crypto_df["price"].values
    won = crypto_df["won"].values.astype(float)
    shares = crypto_df["shares"].values

    # Actual gross PnL per share
    actual_pnl_per_share = np.where(won == 1.0, (1.0 - p), -p)

    # Expected PnL per share if market is efficient (E[PnL] = 0)
    # Deviation = actual mean PnL per share in each bucket
    bucket_edges = np.arange(0, 1.05, 0.05)
    bucket_labels = [f"{bucket_edges[i]:.2f}-{bucket_edges[i+1]:.2f}"
                     for i in range(len(bucket_edges)-1)]

    asymmetry_detail = []
    for i in range(len(bucket_edges) - 1):
        lo, hi = bucket_edges[i], bucket_edges[i + 1]
        if i == len(bucket_edges) - 2:
            mask = (p >= lo) & (p <= hi)
        else:
            mask = (p >= lo) & (p < hi)

        if mask.sum() == 0:
            continue

        bucket_actual = actual_pnl_per_share[mask]
        bucket_won = won[mask]
        bucket_p = p[mask]

        mean_pnl = float(np.mean(bucket_actual))
        wr = float(np.mean(bucket_won))
        implied_prob = float(np.mean(bucket_p))

        # Calibration: is win rate = implied probability?
        calibration_gap = wr - implied_prob

        asymmetry_detail.append({
            "bucket": bucket_labels[i],
            "n": int(mask.sum()),
            "mean_entry_price": round(implied_prob, 4),
            "actual_win_rate": round(wr, 4),
            "calibration_gap": round(calibration_gap, 4),
            "mean_pnl_per_share": round(mean_pnl, 6),
        })

        print(f"  [{bucket_labels[i]}]  n={mask.sum():>6}  "
              f"E[p]={implied_prob:.3f}  WR={wr:.3f}  "
              f"gap={calibration_gap:+.4f}  pnl/sh={mean_pnl:+.6f}")

    # Overall calibration
    overall_wr = float(np.mean(won))
    overall_implied = float(np.mean(p))
    overall_gap = overall_wr - overall_implied
    print(f"\n  Overall: WR={overall_wr:.4f}  implied={overall_implied:.4f}  "
          f"calibration_gap={overall_gap:+.4f}")

    return {
        "fine_grained_buckets": asymmetry_detail,
        "overall_win_rate": round(overall_wr, 4),
        "overall_implied_prob": round(overall_implied, 4),
        "overall_calibration_gap": round(overall_gap, 4),
    }


def run_bb_stochrsi_backtest(crypto_df):
    """
    Simulate BB+StochRSI mean-reversion strategy on actual trade data.

    For each token_id with sufficient trades:
    1. Sort trades by ts_approx to get chronological price series
    2. Compute BB(20) and StochRSI(14,14,3,3) on trade prices
    3. Generate BUY signals when price < lower_band AND stoch_k < 25
    4. Check if market resolved as winner for signal entries
    5. Compute PnL with 2% taker fee
    """
    print("\n" + "=" * 72)
    print("SECTION 3: BB+StochRSI STRATEGY BACKTEST")
    print("=" * 72)

    # Group by token_id
    token_groups = crypto_df.groupby("token_id")
    token_counts = token_groups.size()
    eligible_tokens = token_counts[token_counts >= MIN_TRADES_PER_TOKEN].index
    print(f"Tokens with >= {MIN_TRADES_PER_TOKEN} trades: {len(eligible_tokens)} "
          f"/ {len(token_counts)} total")

    all_signals = []
    all_baseline = []
    tokens_processed = 0
    tokens_with_signals = 0

    for token_id in eligible_tokens:
        group = token_groups.get_group(token_id).sort_values("ts_approx").reset_index(drop=True)
        n_trades = len(group)

        # Need enough data for indicators
        min_required = BB_PERIOD + STOCH_RSI_PERIOD + STOCH_K_PERIOD + STOCH_K_SMOOTH
        if n_trades < min_required:
            continue

        prices = group["price"].astype(float)

        # Compute Bollinger Bands
        bb_mid, bb_upper, bb_lower = compute_bollinger_bands(prices, BB_PERIOD, BB_STD)

        # Compute StochRSI
        stoch_k, stoch_d = compute_stoch_rsi(
            prices, STOCH_RSI_PERIOD, STOCH_K_PERIOD, STOCH_K_SMOOTH, STOCH_D_SMOOTH
        )

        # Generate BUY signals: price < lower_band AND stoch_k < threshold
        signal_mask = (prices < bb_lower) & (stoch_k < STOCH_K_THRESHOLD)

        # Remove NaN positions (where indicators aren't yet computed)
        valid_mask = signal_mask & bb_lower.notna() & stoch_k.notna()

        signal_trades = group[valid_mask]
        baseline_trades = group[bb_lower.notna() & stoch_k.notna()]

        if len(signal_trades) > 0:
            tokens_with_signals += 1

        all_signals.append(signal_trades)
        all_baseline.append(baseline_trades)
        tokens_processed += 1

    print(f"Tokens processed: {tokens_processed}")
    print(f"Tokens with at least 1 signal: {tokens_with_signals}")

    # Concatenate all signals and baseline
    signals_df = pd.concat(all_signals, ignore_index=True) if all_signals else pd.DataFrame()
    baseline_df = pd.concat(all_baseline, ignore_index=True) if all_baseline else pd.DataFrame()

    print(f"Total signal entries: {len(signals_df):,}")
    print(f"Total baseline entries (indicator-valid): {len(baseline_df):,}")

    if len(signals_df) == 0:
        print("WARNING: No signals generated. Returning empty results.")
        return {
            "strategy_signals": 0,
            "strategy_wr": None,
            "baseline_wr": None,
            "note": "No BB+StochRSI signals generated with current parameters",
        }

    # ── Strategy performance ────────────────────────────────────────
    strat_wr = float(signals_df["won"].mean())
    baseline_wr = float(baseline_df["won"].mean())
    all_wr = float(crypto_df["won"].mean())

    # PnL computation
    # For buy trades: pnl_gross = (1 - price) * shares if won, else -price * shares
    # Fee = taker_fee * price * shares (on entry)
    # We use the dataset's own pnl columns where available
    strat_avg_pnl_gross = float(signals_df["pnl_gross"].mean())
    strat_avg_pnl_net = float(signals_df["pnl_net"].mean())
    strat_total_pnl_net = float(signals_df["pnl_net"].sum())
    strat_total_usdc = float(signals_df["usdc"].sum())

    baseline_avg_pnl_net = float(baseline_df["pnl_net"].mean())
    baseline_total_pnl_net = float(baseline_df["pnl_net"].sum())

    # Simulated PnL with our own 2% fee model
    sig_p = signals_df["price"].values
    sig_won = signals_df["won"].values.astype(float)
    sig_shares = signals_df["shares"].values

    sim_gross = np.where(sig_won == 1.0, (1.0 - sig_p) * sig_shares, -sig_p * sig_shares)
    sim_fee = TAKER_FEE * sig_p * sig_shares
    sim_net = sim_gross - sim_fee

    sim_total_net = float(np.sum(sim_net))
    sim_avg_net = float(np.mean(sim_net))

    # ── Buy-and-hold comparison ─────────────────────────────────────
    # Buy-and-hold: buy every trade in baseline
    bh_p = baseline_df["price"].values
    bh_won = baseline_df["won"].values.astype(float)
    bh_shares = baseline_df["shares"].values
    bh_gross = np.where(bh_won == 1.0, (1.0 - bh_p) * bh_shares, -bh_p * bh_shares)
    bh_fee = TAKER_FEE * bh_p * bh_shares
    bh_net = bh_gross - bh_fee
    bh_total_net = float(np.sum(bh_net))
    bh_avg_net = float(np.mean(bh_net))

    # ── Statistical significance ────────────────────────────────────
    n_strat = len(signals_df)
    n_baseline = len(baseline_df)

    # Z-test for proportions (strategy WR vs baseline WR)
    p_hat = (strat_wr * n_strat + baseline_wr * n_baseline) / (n_strat + n_baseline)
    if p_hat > 0 and p_hat < 1 and n_strat > 0 and n_baseline > 0:
        se = np.sqrt(p_hat * (1 - p_hat) * (1.0 / n_strat + 1.0 / n_baseline))
        z_score_wr = (strat_wr - baseline_wr) / se if se > 0 else 0.0
    else:
        z_score_wr = 0.0

    # Z-test for mean PnL (strategy vs baseline)
    if n_strat > 1 and n_baseline > 1:
        strat_pnl_std = float(signals_df["pnl_net"].std())
        baseline_pnl_std = float(baseline_df["pnl_net"].std())
        se_pnl = np.sqrt(
            (strat_pnl_std ** 2 / n_strat) + (baseline_pnl_std ** 2 / n_baseline)
        )
        z_score_pnl = (strat_avg_pnl_net - baseline_avg_pnl_net) / se_pnl if se_pnl > 0 else 0.0
    else:
        z_score_pnl = 0.0

    # ── Strategy entry price distribution ───────────────────────────
    strat_price_buckets = []
    for lo, hi in PRICE_BUCKETS:
        if hi == 1.00:
            m = (signals_df["price"] >= lo) & (signals_df["price"] <= hi)
        else:
            m = (signals_df["price"] >= lo) & (signals_df["price"] < hi)
        bucket_sig = signals_df[m]
        if len(bucket_sig) > 0:
            strat_price_buckets.append({
                "bucket": f"{lo:.2f}-{hi:.2f}",
                "n": int(len(bucket_sig)),
                "wr": round(float(bucket_sig["won"].mean()), 4),
                "avg_pnl_net": round(float(bucket_sig["pnl_net"].mean()), 4),
            })

    # ── Print results ───────────────────────────────────────────────
    print(f"\n  {'Metric':<35} {'Strategy':>12} {'Baseline':>12} {'All Crypto':>12}")
    print("  " + "-" * 72)
    print(f"  {'Win Rate':<35} {strat_wr:>12.4f} {baseline_wr:>12.4f} {all_wr:>12.4f}")
    print(f"  {'N trades':<35} {n_strat:>12,} {n_baseline:>12,} {len(crypto_df):>12,}")
    print(f"  {'Avg PnL (net, dataset)':<35} {strat_avg_pnl_net:>12.4f} {baseline_avg_pnl_net:>12.4f}")
    print(f"  {'Total PnL (net, dataset)':<35} {strat_total_pnl_net:>12.2f} {baseline_total_pnl_net:>12.2f}")
    print(f"  {'Avg PnL (simulated 2% fee)':<35} {sim_avg_net:>12.4f} {bh_avg_net:>12.4f}")
    print(f"  {'Total PnL (simulated 2% fee)':<35} {sim_total_net:>12.2f} {bh_total_net:>12.2f}")
    print(f"  {'Avg Entry Price':<35} {float(signals_df['price'].mean()):>12.4f} {float(baseline_df['price'].mean()):>12.4f}")
    print(f"\n  Z-score (WR, strategy vs baseline): {z_score_wr:+.4f}")
    print(f"  Z-score (PnL, strategy vs baseline): {z_score_pnl:+.4f}")
    sig_level = "p<0.01" if abs(z_score_wr) > 2.576 else \
                "p<0.05" if abs(z_score_wr) > 1.96 else \
                "p<0.10" if abs(z_score_wr) > 1.645 else "not significant"
    print(f"  Statistical significance (WR): {sig_level}")

    sig_level_pnl = "p<0.01" if abs(z_score_pnl) > 2.576 else \
                    "p<0.05" if abs(z_score_pnl) > 1.96 else \
                    "p<0.10" if abs(z_score_pnl) > 1.645 else "not significant"
    print(f"  Statistical significance (PnL): {sig_level_pnl}")

    return {
        "strategy_signals": int(n_strat),
        "strategy_win_rate": round(strat_wr, 6),
        "baseline_win_rate": round(baseline_wr, 6),
        "all_crypto_win_rate": round(all_wr, 6),
        "strategy_avg_pnl_net_dataset": round(strat_avg_pnl_net, 6),
        "strategy_total_pnl_net_dataset": round(strat_total_pnl_net, 2),
        "baseline_avg_pnl_net_dataset": round(baseline_avg_pnl_net, 6),
        "baseline_total_pnl_net_dataset": round(baseline_total_pnl_net, 2),
        "strategy_avg_pnl_simulated_2pct_fee": round(sim_avg_net, 6),
        "strategy_total_pnl_simulated_2pct_fee": round(sim_total_net, 2),
        "buyhold_avg_pnl_simulated_2pct_fee": round(bh_avg_net, 6),
        "buyhold_total_pnl_simulated_2pct_fee": round(bh_total_net, 2),
        "strategy_avg_entry_price": round(float(signals_df["price"].mean()), 4),
        "baseline_avg_entry_price": round(float(baseline_df["price"].mean()), 4),
        "strategy_total_usdc_deployed": round(strat_total_usdc, 2),
        "z_score_wr": round(z_score_wr, 4),
        "z_score_pnl": round(z_score_pnl, 4),
        "stat_sig_wr": sig_level,
        "stat_sig_pnl": sig_level_pnl,
        "tokens_processed": int(tokens_processed),
        "tokens_with_signals": int(tokens_with_signals),
        "strategy_price_distribution": strat_price_buckets,
        "parameters": {
            "bb_period": BB_PERIOD,
            "bb_std": BB_STD,
            "stoch_rsi_period": STOCH_RSI_PERIOD,
            "stoch_k_period": STOCH_K_PERIOD,
            "stoch_k_smooth": STOCH_K_SMOOTH,
            "stoch_d_smooth": STOCH_D_SMOOTH,
            "stoch_k_threshold": STOCH_K_THRESHOLD,
            "taker_fee": TAKER_FEE,
            "min_trades_per_token": MIN_TRADES_PER_TOKEN,
        },
    }


def analyze_resolved_updown_markets(df_markets):
    """
    Analyze resolved crypto Up/Down markets from the market-level dataset.
    """
    print("\n" + "=" * 72)
    print("SECTION 4: RESOLVED CRYPTO UP/DOWN MARKETS (resolved_markets.parquet)")
    print("=" * 72)

    updown = filter_updown_resolved(df_markets)
    print(f"Total crypto Up/Down markets: {len(updown):,}")

    # Parse resolution from parsed_prices / outcome_prices
    # outcome_prices like '["1", "0"]' means YES resolved, '["0", "1"]' means NO
    resolved_yes = 0
    resolved_no = 0
    resolved_unknown = 0

    for _, row in updown.iterrows():
        pp = row.get("parsed_prices")
        if pp is not None and hasattr(pp, "__len__") and len(pp) >= 2:
            try:
                first = float(pp[0])
                if first == 1.0:
                    resolved_yes += 1
                elif first == 0.0:
                    resolved_no += 1
                else:
                    resolved_unknown += 1
            except (ValueError, TypeError):
                resolved_unknown += 1
        else:
            resolved_unknown += 1

    total_resolved = resolved_yes + resolved_no
    yes_frac = resolved_yes / total_resolved if total_resolved > 0 else 0
    no_frac = resolved_no / total_resolved if total_resolved > 0 else 0

    print(f"  Resolved YES (Up): {resolved_yes:,} ({yes_frac:.2%})")
    print(f"  Resolved NO (Down): {resolved_no:,} ({no_frac:.2%})")
    print(f"  Unknown/unparseable: {resolved_unknown:,}")

    # Volume distribution
    vol = updown["volume"]
    vol_stats = {
        "count": int(len(vol)),
        "mean": round(float(vol.mean()), 2),
        "median": round(float(vol.median()), 2),
        "std": round(float(vol.std()), 2),
        "min": round(float(vol.min()), 2),
        "max": round(float(vol.max()), 2),
        "p25": round(float(vol.quantile(0.25)), 2),
        "p75": round(float(vol.quantile(0.75)), 2),
        "p90": round(float(vol.quantile(0.90)), 2),
        "p99": round(float(vol.quantile(0.99)), 2),
        "total": round(float(vol.sum()), 2),
    }
    print(f"\n  Volume distribution:")
    print(f"    Mean:   ${vol_stats['mean']:>12,.2f}")
    print(f"    Median: ${vol_stats['median']:>12,.2f}")
    print(f"    P25:    ${vol_stats['p25']:>12,.2f}")
    print(f"    P75:    ${vol_stats['p75']:>12,.2f}")
    print(f"    P90:    ${vol_stats['p90']:>12,.2f}")
    print(f"    P99:    ${vol_stats['p99']:>12,.2f}")
    print(f"    Max:    ${vol_stats['max']:>12,.2f}")
    print(f"    Total:  ${vol_stats['total']:>14,.2f}")

    # Volume by asset
    asset_volumes = {}
    for kw in ["Bitcoin", "BTC", "Ethereum", "ETH", "Solana", "SOL", "XRP"]:
        am = updown["question"].str.contains(kw, case=False, na=False)
        asset_vol = updown[am]["volume"]
        if len(asset_vol) > 0:
            asset_volumes[kw] = {
                "n_markets": int(len(asset_vol)),
                "total_volume": round(float(asset_vol.sum()), 2),
                "avg_volume": round(float(asset_vol.mean()), 2),
            }
            print(f"\n  {kw}: {len(asset_vol):,} markets, "
                  f"total vol ${asset_vol.sum():,.0f}, "
                  f"avg ${asset_vol.mean():,.0f}")

    # Markets with zero volume
    zero_vol = int((vol == 0).sum())
    print(f"\n  Markets with zero volume: {zero_vol:,} ({zero_vol/len(vol):.1%})")

    return {
        "total_crypto_updown_markets": int(len(updown)),
        "resolved_yes_up": int(resolved_yes),
        "resolved_no_down": int(resolved_no),
        "yes_fraction": round(yes_frac, 4),
        "no_fraction": round(no_frac, 4),
        "volume_stats": vol_stats,
        "volume_by_asset": asset_volumes,
        "zero_volume_markets": int(zero_vol),
    }


def main():
    """Run the complete backtest pipeline."""
    start_time = datetime.now()
    print("BB+StochRSI Mean-Reversion Backtest on Polymarket Trade Data")
    print(f"Started: {start_time.isoformat()}")
    print(f"Data: {TRADES_PATH}")
    print()

    # ── Load data ───────────────────────────────────────────────────
    df_trades, df_markets = load_data()

    # ── Filter crypto trades ────────────────────────────────────────
    crypto_df = filter_crypto_trades(df_trades)

    if len(crypto_df) == 0:
        print("ERROR: No crypto trades found. Exiting.")
        return

    # Quick summary
    print(f"\n  Date range: {crypto_df['ts_approx'].min()} to {crypto_df['ts_approx'].max()}")
    print(f"  Unique token_ids: {crypto_df['token_id'].nunique()}")
    print(f"  Total USDC volume: ${crypto_df['usdc'].sum():,.2f}")
    print(f"  Overall win rate: {crypto_df['won'].mean():.4f}")
    print(f"  Mean entry price: {crypto_df['price'].mean():.4f}")
    print(f"  is_buy distribution: {crypto_df['is_buy'].value_counts().to_dict()}")

    # ── Section 1: Price bucket analysis ────────────────────────────
    price_bucket_results = analyze_price_buckets(crypto_df)

    # ── Section 2: Binary payoff asymmetry ──────────────────────────
    asymmetry_results = compute_binary_payoff_asymmetry(crypto_df)

    # ── Section 3: BB+StochRSI backtest ─────────────────────────────
    backtest_results = run_bb_stochrsi_backtest(crypto_df)

    # ── Section 4: Resolved Up/Down markets ─────────────────────────
    resolved_results = analyze_resolved_updown_markets(df_markets)

    # ── Compile final results ───────────────────────────────────────
    elapsed = (datetime.now() - start_time).total_seconds()

    results = {
        "metadata": {
            "script": "parquet_backtest_for_paper.py",
            "data_file": str(TRADES_PATH),
            "total_trades_in_dataset": int(len(df_trades)),
            "crypto_trades_analyzed": int(len(crypto_df)),
            "unique_crypto_markets": int(crypto_df["question"].nunique()),
            "unique_crypto_tokens": int(crypto_df["token_id"].nunique()),
            "date_range_start": str(crypto_df["ts_approx"].min()),
            "date_range_end": str(crypto_df["ts_approx"].max()),
            "total_usdc_volume": round(float(crypto_df["usdc"].sum()), 2),
            "overall_win_rate": round(float(crypto_df["won"].mean()), 6),
            "overall_mean_entry_price": round(float(crypto_df["price"].mean()), 6),
            "elapsed_seconds": round(elapsed, 2),
            "timestamp": datetime.now().isoformat(),
        },
        "price_bucket_analysis": price_bucket_results,
        "binary_payoff_asymmetry": asymmetry_results,
        "bb_stochrsi_backtest": backtest_results,
        "resolved_updown_markets": resolved_results,
    }

    # ── Save results ────────────────────────────────────────────────
    with open(RESULTS_PATH, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, ensure_ascii=False, default=str)

    print(f"\n{'=' * 72}")
    print(f"RESULTS SAVED to {RESULTS_PATH}")
    print(f"Elapsed: {elapsed:.1f}s")
    print(f"{'=' * 72}")

    return results


if __name__ == "__main__":
    main()
