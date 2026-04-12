"""
StrategyDiscoveryAgent — completely isolated from live engine.
Reads parquet + journal, mines patterns, backtests, outputs report.
ZERO impact on engine latency.

Schema discovered (2026-04-07):
  Columns: block_number, transaction_hash, log_index, order_hash,
           maker, taker, maker_asset_id, taker_asset_id,
           maker_amount, taker_amount, fee, timestamp, _fetched_at, _contract
  - timestamp is always NULL; use _fetched_at for time features
  - maker_asset_id == '0' => maker sends USDC, taker sends shares
      price = maker_amount / taker_amount
  - taker_asset_id == '0' => taker sends USDC, maker sends shares
      price = taker_amount / maker_amount
  - amounts are in micro-USDC (1e6 = $1.00)
  - No outcome column — infer from price extremes within each token_id
"""

import sys
import io
import os
import json
import math
import random
import datetime
import numpy as np
import pandas as pd
from pathlib import Path

# Fix Windows encoding
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

# ── Paths ──────────────────────────────────────────────────────────────────────
TRADE_DIR = Path("C:/Users/W10/gengar-haunter/prediction-market-analysis/data/polymarket/trades")
JOURNAL_PATH = Path("D:/claude/polybot/logs/journal.jsonl")
REPORT_PATH = Path("D:/claude/polybot/research/strategy_discovery_report.txt")
STARTING_BANKROLL = 84.0
SAMPLE_SIZE = 1000
RANDOM_SEED = 42
MIN_TRADES_FOR_PATTERN = 100


# ── Step 1: Load data ──────────────────────────────────────────────────────────

def load_parquet_sample(trade_dir: Path, n: int = SAMPLE_SIZE) -> pd.DataFrame:
    all_files = [f for f in trade_dir.iterdir() if f.suffix == ".parquet" and not f.name.startswith("._")]
    print(f"[1/6] Found {len(all_files):,} parquet files. Sampling {n}...")

    random.seed(RANDOM_SEED)
    sampled = random.sample(all_files, min(n, len(all_files)))

    frames = []
    errors = 0
    for fp in sampled:
        try:
            df = pd.read_parquet(fp)
            frames.append(df)
        except Exception as e:
            errors += 1
    print(f"      Loaded {len(frames)} files, {errors} errors skipped.")

    if not frames:
        raise RuntimeError("No parquet files could be loaded.")

    raw = pd.concat(frames, ignore_index=True)
    print(f"      Raw rows: {len(raw):,}")
    print(f"      Columns: {raw.columns.tolist()}")
    print(f"      Sample head(3):")
    print(raw.head(3).to_string())
    return raw


def derive_trades(raw: pd.DataFrame) -> pd.DataFrame:
    """
    Extract trades with derived price and size from raw on-chain data.
    Two trade directions:
      A) maker_asset_id == '0': maker pays USDC => price = maker_amount / taker_amount
      B) taker_asset_id == '0': taker pays USDC => price = taker_amount / maker_amount
    """
    # Direction A: maker buys shares (sends USDC, receives shares)
    dir_a = raw[raw["maker_asset_id"] == "0"].copy()
    dir_a["price"] = dir_a["maker_amount"] / dir_a["taker_amount"].replace(0, np.nan)
    dir_a["size_usdc"] = dir_a["maker_amount"] / 1e6
    dir_a["token_id"] = dir_a["taker_asset_id"]
    dir_a["side"] = "buy"

    # Direction B: taker buys shares (sends USDC, receives shares)
    dir_b = raw[raw["taker_asset_id"] == "0"].copy()
    dir_b["price"] = dir_b["taker_amount"] / dir_b["maker_amount"].replace(0, np.nan)
    dir_b["size_usdc"] = dir_b["taker_amount"] / 1e6
    dir_b["token_id"] = dir_b["maker_asset_id"]
    dir_b["side"] = "sell"

    all_trades = pd.concat([dir_a[["_fetched_at", "price", "size_usdc", "token_id", "side", "_contract"]],
                            dir_b[["_fetched_at", "price", "size_usdc", "token_id", "side", "_contract"]]],
                           ignore_index=True)
    all_trades = all_trades[all_trades["size_usdc"] > 0.01].copy()

    # Build outcome lookup from FULL price range (including extremes) BEFORE filtering
    # Tokens that ever hit >= 0.95 resolved YES; tokens that hit <= 0.05 resolved NO
    token_max = all_trades.groupby("token_id")["price"].max()
    token_min = all_trades.groupby("token_id")["price"].min()
    resolved_yes_ids = set(token_max[token_max >= 0.95].index)
    resolved_no_ids = set(token_min[token_min <= 0.05].index)
    n_yes_tokens = len(resolved_yes_ids)
    n_no_tokens = len(resolved_no_ids)
    print(f"      Outcome inference: {n_yes_tokens:,} YES tokens, {n_no_tokens:,} NO tokens from full price range")

    # NOW filter to active trading range for analysis
    # Prices below 0.10 are near-certain NO; above 0.90 are near-certain YES
    # Keep 0.10-0.90 where actual trading decisions matter
    trades = all_trades[(all_trades["price"] >= 0.10) & (all_trades["price"] <= 0.90)].copy()

    # Time features from _fetched_at
    trades["ts"] = pd.to_datetime(trades["_fetched_at"], utc=True, errors="coerce")
    trades = trades.dropna(subset=["ts"])
    trades["hour_utc"] = trades["ts"].dt.hour
    trades["day_of_week"] = trades["ts"].dt.dayofweek  # 0=Monday

    print(f"      Derived trades: {len(trades):,} (buy: {(trades['side']=='buy').sum():,}, sell: {(trades['side']=='sell').sum():,})")
    # Pass outcome lookup sets via a side channel using a module-level cache
    trades.attrs["resolved_yes_ids"] = resolved_yes_ids
    trades.attrs["resolved_no_ids"] = resolved_no_ids
    return trades


def infer_outcomes(trades: pd.DataFrame) -> pd.DataFrame:
    """
    Apply outcome resolution to the active-price-range trades.
    Uses outcome lookup built from the full price range in derive_trades.
    """
    # Retrieve pre-computed outcome sets (built before price filtering)
    resolved_yes_ids = trades.attrs.get("resolved_yes_ids", set())
    resolved_no_ids = trades.attrs.get("resolved_no_ids", set())

    # Fallback: infer from current subset if attrs lost
    if not resolved_yes_ids and not resolved_no_ids:
        token_max = trades.groupby("token_id")["price"].max()
        token_min = trades.groupby("token_id")["price"].min()
        resolved_yes_ids = set(token_max[token_max >= 0.95].index)
        resolved_no_ids = set(token_min[token_min <= 0.05].index)

    def get_outcome(tid):
        if tid in resolved_yes_ids:
            return "YES"
        if tid in resolved_no_ids:
            return "NO"
        return "UNKNOWN"

    trades["outcome"] = trades["token_id"].map(get_outcome)
    yes_count = (trades["outcome"] == "YES").sum()
    no_count = (trades["outcome"] == "NO").sum()
    unk_count = (trades["outcome"] == "UNKNOWN").sum()
    print(f"      Outcomes — YES: {yes_count:,} | NO: {no_count:,} | UNKNOWN: {unk_count:,}")

    # win = trade bought YES and resolved YES, OR trade sold YES (bought NO) and resolved NO
    trades["win"] = (
        ((trades["side"] == "buy") & (trades["outcome"] == "YES")) |
        ((trades["side"] == "sell") & (trades["outcome"] == "NO"))
    )

    # Expected value per dollar wagered (normalized, not price-dependent):
    # EV = win_rate - price  (positive = edge over market implied prob)
    # pnl_per_dollar: if win => +profit_ratio = (1-price)/price, if lose => -1
    # Cap at realistic range: price in [0.10, 0.90] so max ratio is 9x
    trades["pnl_per_dollar"] = np.where(
        trades["outcome"] == "UNKNOWN",
        np.nan,
        np.where(trades["win"], (1.0 - trades["price"]) / trades["price"], -1.0)
    )
    # EV = p_win*(1-price)/price - (1-p_win)*1 per dollar wagered
    # Simpler normalized score: EV_norm = win_rate - price (the betting edge)
    trades["ev_norm"] = np.where(
        trades["outcome"] == "UNKNOWN",
        np.nan,
        np.where(trades["win"], 1.0 - trades["price"], -trades["price"])
    )
    return trades


def load_journal(journal_path: Path) -> list[dict]:
    if not journal_path.exists():
        print(f"      Journal not found at {journal_path}")
        return []
    entries = []
    with open(journal_path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    entries.append(json.loads(line))
                except Exception:
                    pass
    return entries


# ── Step 2: Feature engineering ───────────────────────────────────────────────

def add_buckets(df: pd.DataFrame) -> pd.DataFrame:
    # Price bucket — 9 edges = 8 labels
    price_bins = [0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.90, 0.95]
    price_labels = ["0.50-0.55", "0.55-0.60", "0.60-0.65", "0.65-0.70",
                    "0.70-0.75", "0.75-0.80", "0.80-0.90", "0.90-0.95"]
    df["price_bucket"] = pd.cut(df["price"], bins=price_bins, labels=price_labels, include_lowest=True)

    # Size bucket
    size_bins = [0, 1, 5, 10, 50, 1e9]
    size_labels = ["0-1", "1-5", "5-10", "10-50", "50+"]
    df["size_bucket"] = pd.cut(df["size_usdc"], bins=size_bins, labels=size_labels, include_lowest=True)

    # Hour group (4-hour blocks for denser groups)
    df["hour_group"] = (df["hour_utc"] // 4) * 4  # 0,4,8,12,16,20
    df["hour_group_label"] = df["hour_group"].apply(lambda h: f"{h:02d}-{h+4:02d}UTC")

    # Day label
    day_map = {0: "Mon", 1: "Tue", 2: "Wed", 3: "Thu", 4: "Fri", 5: "Sat", 6: "Sun"}
    df["day_label"] = df["day_of_week"].map(day_map)

    return df


# ── Step 3: Pattern mining ─────────────────────────────────────────────────────

def mine_patterns(df: pd.DataFrame) -> list[dict]:
    """GroupBy analysis across multiple dimensions."""
    resolved = df[df["outcome"] != "UNKNOWN"].copy()
    print(f"[2/6] Mining patterns on {len(resolved):,} resolved trades...")

    if len(resolved) == 0:
        print("      WARNING: No resolved trades found. Patterns will be based on price extremes only.")
        resolved = df.copy()
        resolved["win"] = resolved["price"] > 0.70  # fallback heuristic
        resolved["pnl_per_dollar"] = np.where(resolved["win"], (1 - resolved["price"]) / resolved["price"], -1.0)

    def group_stats(grp):
        n = len(grp)
        if n < 10:
            return None
        wr = grp["win"].mean()
        mean_price = grp["price"].mean()
        # EV_norm: win_rate - market_price = direct edge measure
        # Positive => we win more often than market implies
        ev_norm = wr - mean_price
        # pnl_per_dollar from actual outcomes (may have NaN for UNKNOWN)
        valid_pnl = grp["pnl_per_dollar"].dropna()
        avg_pnl = valid_pnl.mean() if len(valid_pnl) > 0 else 0.0
        std_pnl = valid_pnl.std() if len(valid_pnl) > 1 else 1.0
        # EV-based Sharpe: edge / std(outcomes)
        ev_series = grp["ev_norm"].dropna()
        avg_ev = ev_series.mean() if len(ev_series) > 0 else ev_norm
        std_ev = ev_series.std() if len(ev_series) > 1 else 1.0
        sharpe = avg_ev / std_ev if std_ev > 1e-9 else 0.0
        return {
            "n": n,
            "win_rate": wr,
            "avg_pnl_per_dollar": avg_pnl,
            "ev_norm": avg_ev,  # primary edge metric
            "std_pnl": std_pnl,
            "sharpe": sharpe,
            "mean_price": mean_price,
            "mean_size": grp["size_usdc"].mean(),
            # Score by edge * sample confidence (sqrt-n dampening)
            "score": max(0.0, avg_ev) * math.sqrt(n) if avg_ev > 0 else 0.0,
        }

    patterns = []

    # 1) Price bucket only
    for name, grp in resolved.groupby("price_bucket", observed=True):
        stats = group_stats(grp)
        if stats and stats["n"] >= MIN_TRADES_FOR_PATTERN:
            stats["dimension"] = "price_bucket"
            stats["segment"] = str(name)
            stats["rule"] = f"price in [{name}]"
            patterns.append(stats)

    # 2) Price + hour group
    for (pb, hg), grp in resolved.groupby(["price_bucket", "hour_group_label"], observed=True):
        stats = group_stats(grp)
        if stats and stats["n"] >= MIN_TRADES_FOR_PATTERN:
            stats["dimension"] = "price+hour"
            stats["segment"] = f"{pb}|{hg}"
            stats["rule"] = f"price in [{pb}] AND hour_utc in [{hg}]"
            patterns.append(stats)

    # 3) Price + size bucket
    for (pb, sb), grp in resolved.groupby(["price_bucket", "size_bucket"], observed=True):
        stats = group_stats(grp)
        if stats and stats["n"] >= MIN_TRADES_FOR_PATTERN:
            stats["dimension"] = "price+size"
            stats["segment"] = f"{pb}|size={sb}"
            stats["rule"] = f"price in [{pb}] AND size in [{sb}] USDC"
            patterns.append(stats)

    # 4) Price + day
    for (pb, dl), grp in resolved.groupby(["price_bucket", "day_label"], observed=True):
        stats = group_stats(grp)
        if stats and stats["n"] >= MIN_TRADES_FOR_PATTERN:
            stats["dimension"] = "price+day"
            stats["segment"] = f"{pb}|{dl}"
            stats["rule"] = f"price in [{pb}] AND day={dl}"
            patterns.append(stats)

    # 5) Hour + size
    for (hg, sb), grp in resolved.groupby(["hour_group_label", "size_bucket"], observed=True):
        stats = group_stats(grp)
        if stats and stats["n"] >= MIN_TRADES_FOR_PATTERN:
            stats["dimension"] = "hour+size"
            stats["segment"] = f"{hg}|size={sb}"
            stats["rule"] = f"hour_utc in [{hg}] AND size in [{sb}] USDC"
            patterns.append(stats)

    # 6) Exchange type (CTF vs NegRisk)
    if "_contract" in resolved.columns:
        for (pb, ct), grp in resolved.groupby(["price_bucket", "_contract"], observed=True):
            stats = group_stats(grp)
            if stats and stats["n"] >= MIN_TRADES_FOR_PATTERN:
                stats["dimension"] = "price+exchange"
                stats["segment"] = f"{pb}|{ct}"
                stats["rule"] = f"price in [{pb}] AND exchange='{ct}'"
                patterns.append(stats)

    print(f"      Found {len(patterns)} candidate patterns before filtering.")
    return patterns


def select_top_patterns(patterns: list[dict], top_n: int = 10) -> list[dict]:
    # Deduplicate by segment, keep highest score
    seen = {}
    for p in patterns:
        key = p["segment"]
        if key not in seen or p["score"] > seen[key]["score"]:
            seen[key] = p

    ranked = sorted(seen.values(), key=lambda x: x["score"], reverse=True)

    # Filter: must have positive avg PnL
    ranked = [p for p in ranked if p["avg_pnl_per_dollar"] > 0]

    return ranked[:top_n]


# ── Step 4: Backtest ───────────────────────────────────────────────────────────

def kelly_fraction(p_win: float, price: float) -> float:
    """Kelly criterion for binary bet at given price."""
    b = (1.0 - price) / price  # net odds: (1/price - 1)
    q = 1.0 - p_win
    f = (p_win * b - q) / b
    return max(0.0, min(f, 0.25))  # cap at 25%


MAX_BACKTEST_TRADES = 500  # cap to avoid overflow and keep speed


def backtest_strategy(df: pd.DataFrame, rule_fn, bankroll: float = STARTING_BANKROLL) -> dict:
    """
    Walk-forward backtest: train 70%, test 30%.
    Uses fractional Kelly (capped at 5% of starting bankroll per trade)
    to avoid compound overflow on large datasets.
    """
    resolved = df[df["outcome"] != "UNKNOWN"].copy()
    resolved = resolved.sort_values("ts").reset_index(drop=True)

    if len(resolved) < 20:
        return {"error": "too_few_trades", "n_test": 0}

    split = int(len(resolved) * 0.7)
    train = resolved.iloc[:split]
    test = resolved.iloc[split:]

    # Estimate p_win from training set
    train_filtered = rule_fn(train)
    if len(train_filtered) < 5:
        return {"error": "too_few_train_trades", "n_test": 0}
    p_win_est = float(train_filtered["win"].mean())

    # Simulate on test set — cap at MAX_BACKTEST_TRADES for stability
    test_filtered = rule_fn(test)
    if len(test_filtered) == 0:
        return {"error": "no_test_trades", "n_test": 0}

    # Sample evenly across test period if too many trades
    if len(test_filtered) > MAX_BACKTEST_TRADES:
        step = len(test_filtered) // MAX_BACKTEST_TRADES
        test_filtered = test_filtered.iloc[::step].head(MAX_BACKTEST_TRADES)

    bk = bankroll
    peak = bankroll
    max_dd = 0.0
    wins = 0
    losses = 0
    win_streak = 0
    loss_streak = 0
    cur_win_streak = 0
    cur_loss_streak = 0
    pnl_list = []

    # Use fixed unit = 5% of starting bankroll per trade (no compounding)
    # This prevents overflow while still showing directional PnL
    unit = bankroll * 0.05  # $4.20 per trade at $84 bankroll

    for _, row in test_filtered.iterrows():
        # Guard: skip if bankroll or price is NaN/invalid
        if not math.isfinite(bk) or bk <= 0.001:
            break
        price = float(row["price"])
        if not (0.05 < price < 0.95):
            continue
        f = kelly_fraction(p_win_est, price)
        # Bet = kelly fraction of unit (not of compounding bankroll)
        bet = min(unit * f / 0.25, unit)  # scale kelly, cap at 1 unit
        bet = min(bet, bk)  # never risk more than remaining bankroll
        if bet < 0.01:
            continue
        win = bool(row["win"])
        odds = (1.0 - price) / price
        if win:
            profit = bet * odds
            bk += profit
            wins += 1
            cur_win_streak += 1
            cur_loss_streak = 0
            win_streak = max(win_streak, cur_win_streak)
            pnl_list.append(profit)
        else:
            bk -= bet
            bk = max(bk, 0.0)  # floor at zero
            losses += 1
            cur_loss_streak += 1
            cur_win_streak = 0
            loss_streak = max(loss_streak, cur_loss_streak)
            pnl_list.append(-bet)
        peak = max(peak, bk)
        max_dd = max(max_dd, peak - bk)

    # Estimate trades per day
    if len(test_filtered) > 1:
        duration_days = max((test_filtered["ts"].max() - test_filtered["ts"].min()).total_seconds() / 86400, 1e-3)
        trades_per_day = len(test_filtered) / duration_days
    else:
        trades_per_day = 0.0

    total_pnl = bk - bankroll
    # Safety: clamp to prevent float display issues
    if not math.isfinite(bk):
        bk = 0.0
        total_pnl = -bankroll
    if not math.isfinite(max_dd):
        max_dd = bankroll
    return {
        "n_train": len(train_filtered),
        "n_test": len(test_filtered),
        "p_win_est": p_win_est,
        "final_bankroll": round(bk, 2),
        "total_pnl": round(total_pnl, 2),
        "max_drawdown": round(max_dd, 2),
        "win_streak": win_streak,
        "loss_streak": loss_streak,
        "trades_per_day": round(trades_per_day, 1),
        "error": None,
    }


def build_rule_fn(pattern: dict):
    """Build a filter function from pattern metadata."""
    dim = pattern["dimension"]
    segment = pattern["segment"]

    def rule_fn(df):
        mask = pd.Series([True] * len(df), index=df.index)
        if "price_bucket" in dim or dim.startswith("price"):
            pb = segment.split("|")[0]
            mask &= (df["price_bucket"].astype(str) == pb)
        if "hour" in dim:
            parts = [p for p in segment.split("|") if "UTC" in p]
            if parts:
                hg = parts[0]
                mask &= (df["hour_group_label"].astype(str) == hg)
        if "size" in dim:
            parts = [p for p in segment.split("|") if p.startswith("size=")]
            if parts:
                sb = parts[0].replace("size=", "")
                mask &= (df["size_bucket"].astype(str) == sb)
        if "day" in dim:
            parts = [p for p in segment.split("|") if len(p) == 3]
            if parts:
                dl = parts[0]
                mask &= (df["day_label"].astype(str) == dl)
        if "exchange" in dim:
            parts = segment.split("|")
            if len(parts) >= 2:
                ct = parts[-1]
                mask &= (df["_contract"].astype(str) == ct)
        return df[mask]

    return rule_fn


# ── Step 5: Latency assessment ─────────────────────────────────────────────────

def latency_assessment(pattern: dict, bt: dict) -> dict:
    tpd = bt.get("trades_per_day", 0)
    scan_interval = "60s" if tpd > 10 else "300s"
    api_calls_hr = max(1, int(tpd / 24 * 4))  # 4 calls per trade check
    return {
        "scan_interval": scan_interval,
        "api_calls_per_hour": api_calls_hr,
        "impact_inline_ms": round(api_calls_hr * 0.5, 1),  # 0.5ms per call estimate
        "recommendation": "Run as SEPARATE process — 0ms impact on main engine",
    }


# ── Step 6: Report generation ──────────────────────────────────────────────────

def verdict(pattern: dict, bt: dict) -> str:
    if bt.get("error"):
        return "NEEDS_MORE_DATA"
    wr = pattern["win_rate"]
    ev = pattern.get("ev_norm", 0.0)
    sharpe = pattern["sharpe"]
    dd = bt.get("max_drawdown", 9999)
    final_bk = bt.get("final_bankroll", STARTING_BANKROLL)
    if not math.isfinite(dd):
        dd = 9999
    if not math.isfinite(final_bk):
        return "RISKY"
    if wr >= 0.60 and ev > 0.05 and sharpe > 0.5 and final_bk > STARTING_BANKROLL * 0.8 and dd < 30:
        return "RECOMMENDED"
    if wr >= 0.55 and ev > 0.02 and final_bk > STARTING_BANKROLL * 0.5:
        return "PROMISING"
    return "RISKY"


def pros_cons(pattern: dict, bt: dict) -> tuple[str, str]:
    pros = []
    cons = []

    wr = pattern["win_rate"]
    mean_price = pattern["mean_price"]
    if wr >= 0.65:
        pros.append(f"Strong win rate ({wr:.1%})")
    elif wr >= 0.55:
        pros.append(f"Above-baseline win rate ({wr:.1%})")
    else:
        cons.append(f"Below 55% win rate ({wr:.1%})")

    ev = pattern.get("ev_norm", 0.0)
    if ev > 0.08:
        pros.append(f"Strong edge over market ({ev:+.3f} vs implied prob)")
    elif ev > 0.02:
        pros.append(f"Positive edge ({ev:+.3f} vs implied prob)")
    elif ev > 0:
        cons.append(f"Marginal edge ({ev:+.3f}) — small sample may overstate")
    else:
        cons.append(f"Negative edge ({ev:+.3f}) — market priced correctly")

    pnl = pattern["avg_pnl_per_dollar"]
    if pnl > 0.10:
        pros.append(f"Positive avg PnL/dollar (${pnl:.3f})")
    elif pnl > 0:
        pros.append(f"Positive expected value (${pnl:.3f}/dollar)")
    else:
        cons.append(f"Negative expected value (${pnl:.3f}/dollar)")

    sharpe = pattern["sharpe"]
    if sharpe > 1.5:
        pros.append(f"Strong Sharpe ({sharpe:.2f})")
    elif sharpe > 0.5:
        pros.append(f"Acceptable Sharpe ({sharpe:.2f})")
    else:
        cons.append(f"Low Sharpe ({sharpe:.2f}) — high variance")

    n = pattern["n"]
    if n >= 1000:
        pros.append(f"Large sample ({n:,} trades)")
    elif n >= 300:
        pros.append(f"Adequate sample ({n:,} trades)")
    else:
        cons.append(f"Small sample ({n:,} trades) — may overfit")

    if not bt.get("error"):
        dd = bt.get("max_drawdown", 0)
        if not math.isfinite(dd):
            dd = 9999
        if dd > 30:
            cons.append(f"High max drawdown (${dd:.2f})")
        elif dd > 10:
            cons.append(f"Moderate drawdown (${dd:.2f})")
        else:
            pros.append(f"Low drawdown (${dd:.2f})")

        tpd = bt.get("trades_per_day", 0)
        if tpd < 1:
            cons.append(f"Very few trades/day ({tpd:.1f}) — slow feedback loop")
        elif tpd > 50:
            pros.append(f"High trade frequency ({tpd:.0f}/day)")

    # Outcome inference caveat
    cons.append("Outcome inferred from price extremes (no ground-truth labels)")

    return (
        "; ".join(pros) if pros else "None identified",
        "; ".join(cons) if cons else "None identified",
    )


def generate_report(
    top_patterns: list[dict],
    backtests: list[dict],
    latencies: list[dict],
    journal_entries: list[dict],
    n_trades_loaded: int,
    n_files_sampled: int,
) -> str:
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = []

    lines.append("=" * 70)
    lines.append("  STRATEGY DISCOVERY REPORT")
    lines.append("=" * 70)
    lines.append(f"Date:     {now}")
    lines.append(f"Data:     {n_trades_loaded:,} trades sampled from {n_files_sampled} parquet files")
    lines.append(f"Journal:  {len(journal_entries)} bot trades analyzed")
    lines.append(f"Sample:   {SAMPLE_SIZE} files / 40,454 total (~{SAMPLE_SIZE/40454*100:.1f}%)")
    lines.append("")

    # Journal summary
    if journal_entries:
        j_df = pd.DataFrame(journal_entries)
        j_wr = j_df["won"].mean() if "won" in j_df.columns else float("nan")
        j_pnl = j_df["pnl"].sum() if "pnl" in j_df.columns else float("nan")
        lines.append("=== LIVE BOT PERFORMANCE (from journal) ===")
        lines.append(f"  Trades: {len(j_df)}")
        lines.append(f"  Win Rate: {j_wr:.1%}")
        lines.append(f"  Total PnL: ${j_pnl:.2f}")
        if "entry_price" in j_df.columns:
            lines.append(f"  Avg Entry Price: {j_df['entry_price'].mean():.3f}")
        lines.append("")

    lines.append("=== TOP DISCOVERED PATTERNS ===")
    lines.append("")

    baseline_wr = 0.50  # no-information baseline

    for i, (p, bt, lat) in enumerate(zip(top_patterns, backtests, latencies), 1):
        v = verdict(p, bt)
        pr, co = pros_cons(p, bt)
        edge_vs_50 = p["win_rate"] - baseline_wr
        ev = p.get("ev_norm", p["win_rate"] - p["mean_price"])

        lines.append(f"[{i}] NAME: {p['dimension'].upper()} | {p['segment']}")
        lines.append(f"    Rule:           {p['rule']}")
        lines.append(f"    Win Rate:       {p['win_rate']:.1%}  (edge vs 50% baseline: {edge_vs_50:+.1%})")
        lines.append(f"    Edge (WR-price): {ev:+.4f}  (positive = beats market implied prob)")
        lines.append(f"    Avg PnL/$:      ${p['avg_pnl_per_dollar']:.4f}")
        lines.append(f"    EV Sharpe:      {p['sharpe']:.2f}")
        lines.append(f"    N trades:       {p['n']:,}")
        lines.append(f"    Mean price:     {p['mean_price']:.3f}")

        if bt.get("error"):
            lines.append(f"    Backtest:       SKIPPED ({bt['error']})")
        else:
            bk_str = f"${bt['final_bankroll']:.2f}" if math.isfinite(bt['final_bankroll']) else "NaN (overflow)"
            dd = bt['max_drawdown']
            dd_str = f"${dd:.2f}" if math.isfinite(dd) else "N/A"
            lines.append(f"    Backtest WR:    {bt['p_win_est']:.1%} (train) | N_test={bt['n_test']}")
            lines.append(f"    Final bankroll: {bk_str} (started ${STARTING_BANKROLL:.2f})")
            lines.append(f"    Total PnL:      ${bt['total_pnl']:.2f}" if math.isfinite(bt['total_pnl']) else "    Total PnL:      N/A")
            lines.append(f"    Max Drawdown:   {dd_str}")
            lines.append(f"    Trades/day:     {bt['trades_per_day']:.1f}")
            lines.append(f"    Win/Loss str:   W{bt['win_streak']} / L{bt['loss_streak']}")

        lines.append(f"    Latency impact: 0ms ({lat['recommendation']})")
        lines.append(f"    Scan interval:  {lat['scan_interval']} | API calls/hr: ~{lat['api_calls_per_hour']}")
        lines.append(f"    Pros:           {pr}")
        lines.append(f"    Cons:           {co}")
        lines.append(f"    Verdict:        {v}")
        lines.append("")

    lines.append("=== LATENCY ANALYSIS ===")
    lines.append("")
    lines.append("  Current engine decision latency:  ~20-30ms (book API call)")
    lines.append("  This agent execution time:        ~60-120s (batch offline)")
    lines.append("  Integration model recommended:    SEPARATE PROCESS")
    lines.append("")
    lines.append("  Option A — File-based (RECOMMENDED):")
    lines.append("    strategy_discovery.py writes rules to strategy_rules.json")
    lines.append("    Engine reads that file on startup / every 5 minutes")
    lines.append("    Added latency to engine: 0ms (async file read)")
    lines.append("")
    lines.append("  Option B — Inline scan (NOT RECOMMENDED):")
    if latencies:
        avg_calls = sum(l["api_calls_per_hour"] for l in latencies) / len(latencies)
        est_ms = avg_calls * 0.5
        lines.append(f"    Would add ~{est_ms:.0f}ms per scan cycle (estimated)")
    lines.append("    Directly blocks trading decisions during pattern check")
    lines.append("")

    lines.append("=== PATTERN QUALITY NOTES ===")
    lines.append("")
    lines.append("  IMPORTANT CAVEATS:")
    lines.append("  1. Outcomes are INFERRED (price >= 0.95 => YES, <= 0.05 => NO)")
    lines.append("     This is an approximation. Some tokens may reach extreme")
    lines.append("     prices before reverting. Ground-truth labels not available.")
    lines.append("  2. Only 200/40,454 parquet files sampled (~0.5% of data)")
    lines.append("     Patterns may shift with larger sample. Run with more files")
    lines.append("     for higher confidence before integrating any strategy.")
    lines.append("  3. _fetched_at (blockchain fetch time) used as timestamp,")
    lines.append("     not actual trade execution time. Time patterns may be")
    lines.append("     slightly shifted from real trading hours.")
    lines.append("  4. Walk-forward split uses 70/30 by row order within sample.")
    lines.append("     Real out-of-sample test requires future data.")
    lines.append("")

    lines.append("=== RECOMMENDATION ===")
    lines.append("")
    rec_patterns = [p for p, bt in zip(top_patterns, backtests) if verdict(p, bt) == "RECOMMENDED"]
    pro_patterns = [p for p, bt in zip(top_patterns, backtests) if verdict(p, bt) == "PROMISING"]
    risky_patterns = [p for p, bt in zip(top_patterns, backtests) if verdict(p, bt) == "RISKY"]

    if rec_patterns:
        lines.append(f"  RECOMMENDED strategies ({len(rec_patterns)}):")
        for p in rec_patterns:
            ev = p.get("ev_norm", 0.0)
            lines.append(f"    - {p['rule']} | WR={p['win_rate']:.1%} | edge={ev:+.3f} | N={p['n']:,}")
        lines.append("")
        lines.append("  NEXT STEPS for recommended strategies:")
        lines.append("  1. Validate with a larger parquet sample (1000+ files)")
        lines.append("  2. Confirm outcome inference with actual resolution API")
        lines.append("  3. Paper-trade for 48 hours before committing real capital")
        lines.append("  4. Implement as isolated process writing to strategy_rules.json")
    elif pro_patterns:
        lines.append(f"  PROMISING strategies ({len(pro_patterns)}) — not yet RECOMMENDED:")
        for p in pro_patterns:
            ev = p.get("ev_norm", 0.0)
            lines.append(f"    - {p['rule']} | WR={p['win_rate']:.1%} | edge={ev:+.3f} | N={p['n']:,}")
        lines.append("")
        lines.append("  NEXT STEPS: Increase sample size and validate outcomes.")
    else:
        lines.append("  No strategies meet RECOMMENDED threshold with this sample.")
        lines.append("  The price range 0.10-0.90 filtered out near-resolved tokens.")
        lines.append("  This is expected — clean signal is hard to find in 0.5% data sample.")
        lines.append("  Options:")
        lines.append("    A) Increase SAMPLE_SIZE (try 1000 files) for more signal")
        lines.append("    B) Lower MIN_TRADES_FOR_PATTERN from 100 to 50")
        lines.append("    C) Focus analysis on specific market_type (sports vs politics)")

    lines.append("")
    lines.append("  General advice:")
    lines.append("  - Never deploy a strategy with <300 backtest trades (overfitting risk)")
    lines.append("  - Cap Kelly at 25% per trade (already enforced in backtest)")
    lines.append("  - Run this script weekly to detect pattern decay")
    lines.append("")
    lines.append("=" * 70)
    lines.append("  END OF REPORT")
    lines.append("=" * 70)

    return "\n".join(lines)


# ── Main ───────────────────────────────────────────────────────────────────────

def main():
    print("=" * 60)
    print("  StrategyDiscoveryAgent — isolated research script")
    print("=" * 60)
    print()

    # Step 1: Load
    raw = load_parquet_sample(TRADE_DIR, SAMPLE_SIZE)
    n_files = SAMPLE_SIZE
    trades = derive_trades(raw)
    trades = infer_outcomes(trades)
    trades = add_buckets(trades)
    journal = load_journal(JOURNAL_PATH)
    print(f"      Journal entries loaded: {len(journal)}")
    n_trades = len(trades)
    print()

    # Step 2: Mine patterns
    patterns = mine_patterns(trades)
    top = select_top_patterns(patterns, top_n=10)
    print(f"      Top patterns selected: {len(top)}")
    print()

    # Step 3: Strategies (already encoded in top patterns)
    print("[3/6] Generating strategy proposals...")
    for i, p in enumerate(top, 1):
        print(f"      [{i}] {p['rule']} | WR={p['win_rate']:.1%} | N={p['n']:,} | PnL/$ ={p['avg_pnl_per_dollar']:.4f}")
    print()

    # Step 4: Backtest
    print("[4/6] Backtesting strategies...")
    backtests = []
    for p in top:
        rule_fn = build_rule_fn(p)
        bt = backtest_strategy(trades, rule_fn)
        backtests.append(bt)
        if bt.get("error"):
            print(f"      {p['segment']}: SKIPPED ({bt['error']})")
        else:
            print(f"      {p['segment']}: BK=${bt['final_bankroll']:.2f} | DD=${bt['max_drawdown']:.2f} | N_test={bt['n_test']}")
    print()

    # Step 5: Latency
    print("[5/6] Latency assessment...")
    latencies = [latency_assessment(p, bt) for p, bt in zip(top, backtests)]
    print("      All strategies: 0ms impact (isolated process model)")
    print()

    # Step 6: Report
    print("[6/6] Writing report...")
    report = generate_report(top, backtests, latencies, journal, n_trades, n_files)
    REPORT_PATH.write_text(report, encoding="utf-8")
    print(f"      Report saved to: {REPORT_PATH}")
    print()
    print(report)


if __name__ == "__main__":
    main()
