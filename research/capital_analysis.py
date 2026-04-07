import sys
import io
import os
import json
import math
import glob
import warnings
warnings.filterwarnings("ignore")

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

import pandas as pd
import numpy as np
from collections import defaultdict
from datetime import datetime

OUTPUT_PATH = "D:/claude/polybot/research/capital_analysis_results.md"
JOURNAL_PATH = "D:/claude/polybot/logs/journal.jsonl"
TRADES_DIR = "C:/Users/W10/gengar-haunter/prediction-market-analysis/data/polymarket/trades/"

lines_out = []

def emit(s=""):
    print(s)
    lines_out.append(s)

def section(title):
    emit()
    emit("=" * 70)
    emit(f"  {title}")
    emit("=" * 70)

def subsection(title):
    emit()
    emit(f"--- {title} ---")

# ============================================================
# PART 1 — JOURNAL ANALYSIS
# ============================================================

section("PART 1 — JOURNAL ANALYSIS")

trades = []
with open(JOURNAL_PATH, "r", encoding="utf-8") as f:
    for line in f:
        line = line.strip()
        if line:
            trades.append(json.loads(line))

emit(f"Total trades loaded: {len(trades)}")

# Parse fields
for t in trades:
    t["won"] = bool(t.get("won", False))
    t["pnl"] = float(t.get("pnl", 0))
    t["size_usdc"] = float(t.get("size_usdc", 0))
    t["entry_price"] = float(t.get("entry_price", 0))
    t["exit_price"] = float(t.get("exit_price", 0))
    t["ts"] = float(t.get("ts", 0))

# ---- Overall stats ----
subsection("OVERALL STATISTICS")

total_invested = sum(t["size_usdc"] for t in trades)
total_pnl_raw = sum(t["pnl"] for t in trades)
net_pnl = total_pnl_raw - total_invested  # actual net (pnl field already includes cost?)
# Check: pnl appears to be profit/loss on the position (positive = won money, negative = lost stake)
# Re-examine: won=True with entry_price=0.42, exit_price=1.0, size_usdc=3.71, pnl=5.13
# 3.71 / 0.42 = 8.83 shares * 1.0 = 8.83 → profit = 8.83 - 3.71 = 5.12 ✓
# So pnl = net profit (positive) or -size (loss). Let's verify loss case:
# pnl=-7.6, size=7.6032 → yes, pnl is net profit/loss
gross_pnl = total_pnl_raw  # this is already net profit/loss

wins = [t for t in trades if t["won"]]
losses = [t for t in trades if not t["won"]]

win_count = len(wins)
loss_count = len(losses)
wr = win_count / len(trades) * 100

avg_win = np.mean([t["pnl"] for t in wins]) if wins else 0
avg_loss = np.mean([t["pnl"] for t in losses]) if losses else 0  # negative number
avg_loss_abs = abs(avg_loss)

win_loss_ratio = avg_win / avg_loss_abs if avg_loss_abs > 0 else float('inf')
breakeven_wr = avg_loss_abs / (avg_win + avg_loss_abs) if (avg_win + avg_loss_abs) > 0 else float('nan')

emit(f"Total invested (sum of sizes):  ${total_invested:.2f}")
emit(f"Sum of PnL (net profit/loss):   ${gross_pnl:.2f}")
emit(f"Win count:   {win_count}  |  Loss count: {loss_count}")
emit(f"Win rate:    {wr:.1f}%")
emit(f"Avg win pnl: ${avg_win:.2f}")
emit(f"Avg loss pnl: ${avg_loss:.2f}")
emit(f"Win/Loss ratio: {win_loss_ratio:.2f}x")
emit(f"Breakeven WR required: {breakeven_wr*100:.1f}%  (we need > this to be profitable)")
emit(f"Edge over breakeven WR: {(wr/100 - breakeven_wr)*100:+.1f}pp")

# ---- By leader ----
subsection("BY LEADER")

leader_stats = defaultdict(lambda: {"wins": 0, "losses": 0, "pnl": [], "sizes": []})
for t in trades:
    ldr = t.get("leader", "unknown")
    if t["won"]:
        leader_stats[ldr]["wins"] += 1
    else:
        leader_stats[ldr]["losses"] += 1
    leader_stats[ldr]["pnl"].append(t["pnl"])
    leader_stats[ldr]["sizes"].append(t["size_usdc"])

emit(f"{'Leader':<20} {'W':>4} {'L':>4} {'WR%':>6} {'AvgPnL':>8} {'TotPnL':>9} {'AvgSize':>8}")
emit("-" * 65)
for ldr, s in sorted(leader_stats.items()):
    total_trades_ldr = s["wins"] + s["losses"]
    wr_ldr = s["wins"] / total_trades_ldr * 100
    avg_pnl_ldr = np.mean(s["pnl"])
    tot_pnl_ldr = sum(s["pnl"])
    avg_size_ldr = np.mean(s["sizes"])
    emit(f"{ldr:<20} {s['wins']:>4} {s['losses']:>4} {wr_ldr:>5.1f}% ${avg_pnl_ldr:>7.2f} ${tot_pnl_ldr:>8.2f} ${avg_size_ldr:>7.2f}")

# ---- Subtype detection ----
subsection("BY MARKET SUBTYPE")

def detect_subtype(title):
    t_lower = title.lower()
    if "draw" in t_lower or "empate" in t_lower:
        return "draw"
    elif "both teams" in t_lower or "btts" in t_lower:
        return "btts"
    elif "o/u" in t_lower or "over" in t_lower or "under" in t_lower:
        return "ou"
    elif "will" in t_lower and "win" in t_lower:
        return "win"
    else:
        return "other"

subtype_stats = defaultdict(lambda: {"wins": 0, "losses": 0, "pnl": [], "sizes": [], "trades": []})
for t in trades:
    st = detect_subtype(t.get("title", ""))
    t["subtype"] = st
    if t["won"]:
        subtype_stats[st]["wins"] += 1
    else:
        subtype_stats[st]["losses"] += 1
    subtype_stats[st]["pnl"].append(t["pnl"])
    subtype_stats[st]["sizes"].append(t["size_usdc"])
    subtype_stats[st]["trades"].append(t)

emit(f"{'Subtype':<10} {'N':>4} {'W':>4} {'L':>4} {'WR%':>6} {'TotPnL':>9} {'AvgPnL':>8} {'AvgSize':>8}")
emit("-" * 60)
for st in ["win", "draw", "btts", "ou", "other"]:
    s = subtype_stats[st]
    n = s["wins"] + s["losses"]
    if n == 0:
        continue
    wr_st = s["wins"] / n * 100
    emit(f"{st:<10} {n:>4} {s['wins']:>4} {s['losses']:>4} {wr_st:>5.1f}% ${sum(s['pnl']):>8.2f} ${np.mean(s['pnl']):>7.2f} ${np.mean(s['sizes']):>7.2f}")

# Draw loss analysis
draw_losses = [t for t in subtype_stats["draw"]["trades"] if not t["won"]]
total_loss_amount = sum(abs(t["pnl"]) for t in losses)
draw_loss_amount = sum(abs(t["pnl"]) for t in draw_losses)
draw_pct_of_losses = draw_loss_amount / total_loss_amount * 100 if total_loss_amount > 0 else 0
emit()
emit(f"DRAW loss analysis:")
emit(f"  Draw losses: {len(draw_losses)} trades, ${draw_loss_amount:.2f} lost")
emit(f"  Total losses: {len(losses)} trades, ${total_loss_amount:.2f} lost")
emit(f"  Draw markets account for {draw_pct_of_losses:.1f}% of total loss amount")

# ---- By entry_price bucket ----
subsection("BY ENTRY PRICE BUCKET")

def price_bucket(p):
    if p < 0.50:
        return "<0.50"
    elif p < 0.60:
        return "0.50-0.60"
    elif p < 0.65:
        return "0.60-0.65"
    elif p < 0.72:
        return "0.65-0.72"
    elif p < 0.80:
        return "0.72-0.80"
    else:
        return ">0.80"

bucket_order = ["<0.50", "0.50-0.60", "0.60-0.65", "0.65-0.72", "0.72-0.80", ">0.80"]
bucket_stats = defaultdict(lambda: {"wins": 0, "losses": 0, "pnl": []})
for t in trades:
    bk = price_bucket(t["entry_price"])
    if t["won"]:
        bucket_stats[bk]["wins"] += 1
    else:
        bucket_stats[bk]["losses"] += 1
    bucket_stats[bk]["pnl"].append(t["pnl"])

emit(f"{'Bucket':<12} {'N':>4} {'W':>4} {'L':>4} {'WR%':>6} {'TotPnL':>9} {'AvgPnL':>8}")
emit("-" * 55)
for bk in bucket_order:
    s = bucket_stats[bk]
    n = s["wins"] + s["losses"]
    if n == 0:
        continue
    wr_bk = s["wins"] / n * 100
    emit(f"{bk:<12} {n:>4} {s['wins']:>4} {s['losses']:>4} {wr_bk:>5.1f}% ${sum(s['pnl']):>8.2f} ${np.mean(s['pnl']):>7.2f}")

# ---- Chronological P&L curve ----
subsection("CHRONOLOGICAL P&L CURVE (running cumulative)")

sorted_trades = sorted(trades, key=lambda t: t["ts"])
running_pnl = 0
emit(f"{'#':>3}  {'Date':<12} {'Leader':<12} {'Subtype':<8} {'EntryP':>7} {'PnL':>7} {'CumPnL':>9}  Title (truncated)")
emit("-" * 100)
for i, t in enumerate(sorted_trades, 1):
    running_pnl += t["pnl"]
    dt = datetime.fromtimestamp(t["ts"]).strftime("%m-%d %H:%M")
    result_sym = "W" if t["won"] else "L"
    title_short = t.get("title", "")[:45]
    emit(f"{i:>3}  {dt:<12} {t.get('leader','?'):<12} {t['subtype']:<8} {t['entry_price']:>6.3f}  {t['pnl']:>+6.2f}  {running_pnl:>+8.2f}  [{result_sym}] {title_short}")

# ---- Top 3 wins / losses ----
subsection("TOP 3 WINS")
top_wins = sorted(wins, key=lambda t: t["pnl"], reverse=True)[:3]
for i, t in enumerate(top_wins, 1):
    emit(f"  {i}. PnL=${t['pnl']:+.2f}  size=${t['size_usdc']:.2f}  entry={t['entry_price']:.3f}  | {t.get('title','')[:60]}")

subsection("TOP 3 LOSSES")
top_losses = sorted(losses, key=lambda t: t["pnl"])[:3]
for i, t in enumerate(top_losses, 1):
    emit(f"  {i}. PnL=${t['pnl']:+.2f}  size=${t['size_usdc']:.2f}  entry={t['entry_price']:.3f}  | {t.get('title','')[:60]}")

# ---- Size analysis: wins vs losses ----
subsection("SIZE ANALYSIS: WINS VS LOSSES")
avg_size_wins = np.mean([t["size_usdc"] for t in wins]) if wins else 0
avg_size_losses = np.mean([t["size_usdc"] for t in losses]) if losses else 0
median_size_wins = np.median([t["size_usdc"] for t in wins]) if wins else 0
median_size_losses = np.median([t["size_usdc"] for t in losses]) if losses else 0
emit(f"  Avg size (wins):   ${avg_size_wins:.2f}")
emit(f"  Avg size (losses): ${avg_size_losses:.2f}")
emit(f"  Median size (wins):   ${median_size_wins:.2f}")
emit(f"  Median size (losses): ${median_size_losses:.2f}")
size_corr = np.corrcoef([t["size_usdc"] for t in trades], [1 if t["won"] else 0 for t in trades])[0, 1]
emit(f"  Correlation (size vs win): {size_corr:+.3f}")
if abs(size_corr) < 0.1:
    emit(f"  -> Sizing appears UNCORRELATED with outcome (r={size_corr:.3f})")
elif size_corr > 0:
    emit(f"  -> Sizing POSITIVELY correlated with wins (larger bets win more)")
else:
    emit(f"  -> Sizing NEGATIVELY correlated with wins (larger bets lose more)")

# ============================================================
# PART 2 — REBUY / AVERAGING BEHAVIOR IN PARQUET
# ============================================================

section("PART 2 — REBUY / AVERAGING BEHAVIOR IN PARQUET")

# Load every 200th file
all_files = sorted(glob.glob(os.path.join(TRADES_DIR, "trades_*.parquet")))
emit(f"Total parquet files available: {len(all_files)}")
sample_files = all_files[::200]
emit(f"Loading every 200th file: {len(sample_files)} files")

dfs = []
for fp in sample_files:
    try:
        df_tmp = pd.read_parquet(fp)
        dfs.append(df_tmp)
    except Exception as e:
        emit(f"  [WARN] Could not load {os.path.basename(fp)}: {e}")

if not dfs:
    emit("ERROR: No parquet files loaded.")
else:
    df = pd.concat(dfs, ignore_index=True)
    emit(f"Total rows loaded: {len(df):,}")
    emit(f"Columns: {df.columns.tolist()}")

    # maker_asset_id == "0" means USDC is maker asset → maker is selling USDC to buy YES tokens
    # i.e., maker is buying YES. maker_amount is USDC spent, taker_amount is YES received
    # Normalize amounts (they're in 6-decimal integer format)
    df["usdc_amount"] = df["maker_amount"] / 1e6
    df["yes_amount"] = df["taker_amount"] / 1e6

    # Identify buy-YES trades
    buy_yes = df[df["maker_asset_id"] == "0"].copy()
    emit(f"\nBuy-YES trades: {len(buy_yes):,} out of {len(df):,} total ({len(buy_yes)/len(df)*100:.1f}%)")

    # Compute implied price per YES share
    buy_yes = buy_yes[buy_yes["yes_amount"] > 0].copy()
    buy_yes["implied_price"] = buy_yes["usdc_amount"] / buy_yes["yes_amount"]
    # Filter to plausible price range (0.01 to 0.99)
    buy_yes = buy_yes[(buy_yes["implied_price"] >= 0.01) & (buy_yes["implied_price"] <= 0.99)]
    emit(f"After price filter (0.01-0.99): {len(buy_yes):,} buy-YES trades")

    # token_id is in taker_asset_id when maker_asset_id==0
    buy_yes["token_id"] = buy_yes["taker_asset_id"]

    # Group by token_id AND maker wallet to find same-wallet multi-entry
    # (same wallet buying same token multiple times = averaging/pyramiding)
    wallet_token = buy_yes.groupby(["token_id", "maker"])

    subsection("MULTI-ENTRY ANALYSIS (same wallet, same token, 3+ buys)")

    multi_entry_records = []
    single_entry_records = []

    for (token_id, wallet), grp in wallet_token:
        grp_sorted = grp.sort_values("_fetched_at") if "_fetched_at" in grp.columns else grp
        n_buys = len(grp_sorted)
        prices = grp_sorted["implied_price"].values
        usdc_vals = grp_sorted["usdc_amount"].values
        first_price = prices[0]
        last_price = prices[-1]
        avg_price = np.average(prices, weights=usdc_vals) if usdc_vals.sum() > 0 else np.mean(prices)
        total_usdc = usdc_vals.sum()

        record = {
            "token_id": token_id,
            "wallet": wallet,
            "n_buys": n_buys,
            "first_price": first_price,
            "last_price": last_price,
            "avg_price": avg_price,
            "total_usdc": total_usdc,
            "price_trend": "pyramiding" if last_price > first_price else "averaging_down",
            "price_delta": last_price - first_price,
        }

        if n_buys >= 3:
            multi_entry_records.append(record)
        else:
            single_entry_records.append(record)

    me_df = pd.DataFrame(multi_entry_records)
    se_df = pd.DataFrame(single_entry_records)

    emit(f"Unique (token, wallet) pairs with 3+ buys: {len(me_df):,}")
    emit(f"Unique (token, wallet) pairs with <3 buys: {len(se_df):,}")

    if len(me_df) > 0:
        # Split into pyramiding vs averaging-down
        pyramid = me_df[me_df["price_trend"] == "pyramiding"]
        avg_down = me_df[me_df["price_trend"] == "averaging_down"]
        flat = me_df[me_df["price_delta"] == 0]

        emit(f"\nAmong multi-entry wallets:")
        emit(f"  Pyramiding (last > first price): {len(pyramid):,}  ({len(pyramid)/len(me_df)*100:.1f}%)")
        emit(f"  Averaging down (last < first):   {len(avg_down):,}  ({len(avg_down)/len(me_df)*100:.1f}%)")
        emit(f"  Flat (same price):               {len(flat):,}  ({len(flat)/len(me_df)*100:.1f}%)")

        subsection("PRICE TREND DETAILS")
        emit(f"{'Metric':<35} {'Pyramiding':>14} {'Avg Down':>14} {'All Multi':>14}")
        emit("-" * 80)
        for label, subset in [("Pyramiding", pyramid), ("Avg Down", avg_down)]:
            if len(subset) == 0:
                continue

        # Stats table
        metrics = [
            ("Avg first buy price", "first_price"),
            ("Avg last buy price", "last_price"),
            ("Avg weighted avg price", "avg_price"),
            ("Avg total USDC invested", "total_usdc"),
            ("Avg number of buys", "n_buys"),
        ]

        for metric_name, col in metrics:
            pval = pyramid[col].mean() if len(pyramid) > 0 else float('nan')
            aval = avg_down[col].mean() if len(avg_down) > 0 else float('nan')
            mval = me_df[col].mean()
            emit(f"  {metric_name:<33} {pval:>14.4f} {aval:>14.4f} {mval:>14.4f}")

        subsection("PRICE DELTA DISTRIBUTION")
        deltas = me_df["price_delta"]
        emit(f"  Mean price delta (last - first):   {deltas.mean():+.4f}")
        emit(f"  Median price delta:                {deltas.median():+.4f}")
        emit(f"  Std dev:                           {deltas.std():.4f}")
        emit(f"  25th percentile:                   {np.percentile(deltas, 25):+.4f}")
        emit(f"  75th percentile:                   {np.percentile(deltas, 75):+.4f}")

        if deltas.mean() > 0.01:
            emit(f"\n  INTERPRETATION: Multi-entry buyers MOSTLY PYRAMID (enter on rising price)")
            emit(f"  This is a bullish confirmation strategy — they add as the market confirms their view.")
        elif deltas.mean() < -0.01:
            emit(f"\n  INTERPRETATION: Multi-entry buyers MOSTLY AVERAGE DOWN (enter on falling price)")
            emit(f"  This is a contrarian/cost-averaging strategy.")
        else:
            emit(f"\n  INTERPRETATION: Mixed behavior — roughly equal pyramiding and averaging down.")

        subsection("TOP 10 MOST ACTIVE MULTI-ENTRY PATTERNS")
        top_me = me_df.sort_values("n_buys", ascending=False).head(10)
        emit(f"{'N_buys':>7} {'TotalUSDC':>10} {'FirstP':>8} {'LastP':>8} {'Delta':>8} {'Trend':<15} Token (truncated)")
        emit("-" * 80)
        for _, row in top_me.iterrows():
            tok_short = str(row["token_id"])[:20]
            emit(f"{row['n_buys']:>7} {row['total_usdc']:>10.2f} {row['first_price']:>8.4f} {row['last_price']:>8.4f} {row['price_delta']:>+8.4f} {row['price_trend']:<15} {tok_short}")

        subsection("SINGLE-ENTRY vs MULTI-ENTRY: SUMMARY COMPARISON")
        emit(f"  Single-entry avg USDC per position: ${se_df['total_usdc'].mean():.2f}")
        emit(f"  Multi-entry avg USDC per position:  ${me_df['total_usdc'].mean():.2f}")
        emit(f"  Multi-entry avg buys per position:  {me_df['n_buys'].mean():.1f}")
        emit(f"  Multi-entry avg price range:        {(me_df['last_price'] - me_df['first_price']).abs().mean():.4f}")

    else:
        emit("No multi-entry patterns found in this sample.")

# ============================================================
# PART 3 — SIZE-TO-CONVICTION / KELLY ANALYSIS
# ============================================================

section("PART 3 — SIZE-TO-CONVICTION / KELLY ANALYSIS")

TRUE_P = 0.75  # our observed WR used as "edge" estimate

emit(f"Assumption: our true win probability = {TRUE_P:.0%} (observed WR from journal)")
emit(f"Kelly fraction = (true_p - entry_price) / (1 - entry_price)")
emit(f"  Positive kelly → market underestimates us → bet is justified")
emit(f"  Negative kelly → market overestimates, entry price too high for our edge")
emit()

emit(f"{'#':>3}  {'EntryP':>7} {'KellyF':>8} {'ActSize':>9} {'Signal':<12}  Title (truncated)")
emit("-" * 80)

kelly_positive = []
kelly_negative = []

for i, t in enumerate(sorted_trades, 1):
    p = t["entry_price"]
    kelly_f = (TRUE_P - p) / (1 - p) if (1 - p) > 0 else 0
    signal = "BET" if kelly_f > 0 else "SKIP"
    outcome = "W" if t["won"] else "L"
    title_short = t.get("title", "")[:40]
    emit(f"{i:>3}  {p:>7.3f} {kelly_f:>+8.3f} ${t['size_usdc']:>8.2f}  {signal:<12}  [{outcome}] {title_short}")
    if kelly_f > 0:
        kelly_positive.append(t)
    else:
        kelly_negative.append(t)

subsection("KELLY SIGNAL ALIGNMENT")
emit(f"Trades with POSITIVE kelly (entry < {TRUE_P:.0%}): {len(kelly_positive)}")
emit(f"Trades with NEGATIVE kelly (entry > {TRUE_P:.0%}): {len(kelly_negative)}")

if kelly_positive:
    wr_pos = sum(1 for t in kelly_positive if t["won"]) / len(kelly_positive) * 100
    emit(f"  WR for kelly-positive trades: {wr_pos:.1f}%")
    emit(f"  PnL for kelly-positive trades: ${sum(t['pnl'] for t in kelly_positive):+.2f}")

if kelly_negative:
    wr_neg = sum(1 for t in kelly_negative if t["won"]) / len(kelly_negative) * 100
    emit(f"  WR for kelly-negative trades: {wr_neg:.1f}%")
    emit(f"  PnL for kelly-negative trades: ${sum(t['pnl'] for t in kelly_negative):+.2f}")

emit()
emit(f"NOTE: At entry > {TRUE_P:.0%}, the market implies a higher probability than our observed WR.")
emit(f"These are the riskiest trades. Consider filtering entry_price <= {TRUE_P:.0%} for better edge.")

# ---- Size vs Kelly alignment ----
subsection("SIZE vs KELLY ALIGNMENT")
emit("Are we sizing UP on high-kelly trades or ignoring kelly signals?")
emit()
emit(f"{'#':>3}  {'KellyF':>8} {'ActSize':>9} {'Aligned':>10}  Alignment judgment")
emit("-" * 65)

# Rank kelly fractions and actual sizes to compare ordering
kelly_fracs = [(TRUE_P - t["entry_price"]) / (1 - t["entry_price"]) if (1 - t["entry_price"]) > 0 else 0 for t in sorted_trades]
sizes = [t["size_usdc"] for t in sorted_trades]
kelly_rank = np.argsort(np.argsort(kelly_fracs))
size_rank = np.argsort(np.argsort(sizes))
rank_corr = np.corrcoef(kelly_rank, size_rank)[0, 1]

for i, (t, kf, ks, ss) in enumerate(zip(sorted_trades, kelly_fracs, kelly_rank, size_rank), 1):
    aligned = "YES" if (kf > 0 and t["size_usdc"] > np.median(sizes)) or (kf <= 0 and t["size_usdc"] <= np.median(sizes)) else "NO"
    emit(f"{i:>3}  {kf:>+8.3f} ${t['size_usdc']:>8.2f} {aligned:>10}")

emit()
emit(f"Rank correlation (kelly vs actual size): {rank_corr:+.3f}")
if rank_corr > 0.3:
    emit("-> Sizing is POSITIVELY aligned with kelly (good capital management signal)")
elif rank_corr < -0.3:
    emit("-> Sizing is NEGATIVELY aligned with kelly (larger bets on worse edge)")
else:
    emit("-> Sizing appears RANDOM relative to kelly fraction (no deliberate sizing)")

# ============================================================
# FINAL SUMMARY
# ============================================================

section("EXECUTIVE SUMMARY")

emit(f"Journal: {len(trades)} trades | WR: {wr:.1f}% | Net PnL: ${gross_pnl:+.2f}")
emit(f"Breakeven WR: {breakeven_wr*100:.1f}% | Edge: {(wr/100 - breakeven_wr)*100:+.1f}pp")
emit()

# Best and worst subtypes
best_st = max(subtype_stats.items(), key=lambda x: sum(x[1]["pnl"]) if x[1]["pnl"] else -999)
worst_st = min(subtype_stats.items(), key=lambda x: sum(x[1]["pnl"]) if x[1]["pnl"] else 999)
emit(f"Best subtype by total PnL:  {best_st[0]} (${sum(best_st[1]['pnl']):+.2f})")
emit(f"Worst subtype by total PnL: {worst_st[0]} (${sum(worst_st[1]['pnl']):+.2f})")
emit()

emit(f"Draw markets: {draw_pct_of_losses:.1f}% of all losses by dollar amount")
emit(f"Size correlation with wins: {size_corr:+.3f} (closer to 0 = no sizing skill)")
emit()
emit(f"Kelly positive trades: {len(kelly_positive)} | Kelly negative: {len(kelly_negative)}")
if kelly_positive:
    emit(f"  Kelly-positive WR: {wr_pos:.1f}% | PnL: ${sum(t['pnl'] for t in kelly_positive):+.2f}")
if kelly_negative:
    emit(f"  Kelly-negative WR: {wr_neg:.1f}% | PnL: ${sum(t['pnl'] for t in kelly_negative):+.2f}")
emit()
emit(f"Kelly-size rank correlation: {rank_corr:+.3f}")

# Write to markdown
md_content = "# Capital Analysis Results\n\n"
md_content += "\n".join(lines_out)
with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
    f.write(md_content)

emit()
emit(f"Results saved to: {OUTPUT_PATH}")
