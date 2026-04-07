import sys
import io
import os
import time
import numpy as np
import pandas as pd
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

START_TIME = time.time()

DATA_DIR = Path("C:/Users/W10/gengar-haunter/prediction-market-analysis/data/polymarket/trades/")
OUTPUT_PATH = Path("D:/claude/polybot/research/conditional_reversal_results.md")

# ── 1. Load every 67th file (sorted) ────────────────────────────────────────
all_files = sorted(DATA_DIR.glob("*.parquet"))
sampled_files = all_files[::67]
print(f"Total files: {len(all_files)}, sampled: {len(sampled_files)}")

COLS = ["block_number", "maker_asset_id", "taker_asset_id", "maker_amount", "taker_amount"]
frames = []
for i, f in enumerate(sampled_files):
    try:
        df = pd.read_parquet(f, columns=COLS)
        frames.append(df)
    except Exception as e:
        print(f"  skip {f.name}: {e}")
    if i % 100 == 0:
        elapsed = time.time() - START_TIME
        print(f"  loaded {i}/{len(sampled_files)} files ({elapsed:.1f}s)")

raw = pd.concat(frames, ignore_index=True)
print(f"Raw rows: {len(raw):,}  ({time.time()-START_TIME:.1f}s)")

# ── 2. Compute price ─────────────────────────────────────────────────────────
# maker_asset_id == "0"  → maker pays USDC, taker gets token
#   price = maker_amount / taker_amount   (USDC per share)
# taker_asset_id == "0"  → taker pays USDC, maker gets token
#   price = taker_amount / maker_amount

ma = raw["maker_asset_id"].astype(str)
ta = raw["taker_asset_id"].astype(str)

mask_maker_usdc = ma == "0"
mask_taker_usdc = ta == "0"
valid = mask_maker_usdc | mask_taker_usdc

raw = raw[valid].copy()
ma = ma[valid]
ta = ta[valid]

ma_amt = raw["maker_amount"].astype(float)
ta_amt = raw["taker_amount"].astype(float)

price = np.where(
    mask_maker_usdc[valid],
    ma_amt / ta_amt.replace(0, np.nan),
    ta_amt / ma_amt.replace(0, np.nan),
)

raw["price"] = price
raw["token_id"] = np.where(mask_maker_usdc[valid], ta[valid], ma[valid])

# Sanity: keep prices in (0, 1]
raw = raw[(raw["price"] > 0) & (raw["price"] <= 1.0)].copy()
print(f"After price filter: {len(raw):,} rows, {raw['token_id'].nunique():,} tokens")

# ── 3. Per-token trajectory & outcome ────────────────────────────────────────
raw.sort_values(["token_id", "block_number"], inplace=True)

results = []   # one dict per token

for token_id, grp in raw.groupby("token_id", sort=False):
    if len(grp) < 10:
        continue

    prices = grp["price"].values
    blocks = grp["block_number"].values

    last_price = prices[-1]
    if last_price >= 0.95:
        outcome = "YES"
    elif last_price <= 0.05:
        outcome = "NO"
    else:
        outcome = "OPEN"

    n = len(prices)
    q1_end = max(1, n // 4)
    q4_start = max(1, int(n * 0.75))

    first_quartile_prices = prices[:q1_end]
    last_quartile_prices  = prices[q4_start:]

    late_price  = float(np.median(last_quartile_prices))
    early_price = float(np.median(first_quartile_prices[:min(3, len(first_quartile_prices))]))
    max_price   = float(np.max(prices))
    min_price   = float(np.min(first_quartile_prices))

    # Peak position and post-peak late price
    peak_idx   = int(np.argmax(prices))
    post_peak  = prices[peak_idx:]
    final_10_start = max(0, len(post_peak) - max(1, len(post_peak) // 10))
    post_peak_late = float(np.median(post_peak[final_10_start:])) if len(post_peak) > 0 else max_price

    results.append({
        "token_id":         token_id,
        "outcome":          outcome,
        "n_trades":         n,
        "last_price":       last_price,
        "late_price":       late_price,
        "early_price":      early_price,
        "max_price":        max_price,
        "min_price":        min_price,
        "drop_from_peak":   max_price - post_peak_late,
        "peak_idx":         peak_idx,
    })

tokens_df = pd.DataFrame(results)
print(f"Tokens analysed: {len(tokens_df):,}  ({time.time()-START_TIME:.1f}s)")
print(tokens_df["outcome"].value_counts().to_string())

# Known-outcome subset
known = tokens_df[tokens_df["outcome"].isin(["YES", "NO"])].copy()
print(f"Known outcome tokens: {len(known):,}")


# ── ANALYSIS A ── Conditional reversal by late_price bucket ─────────────────
print("\n" + "="*60)
print("ANALYSIS A — 'Currently at price X' conditional reversal")
print("="*60)

a_buckets = [
    (0.50, 0.60), (0.60, 0.70), (0.70, 0.80),
    (0.80, 0.85), (0.85, 0.90), (0.90, 0.95), (0.95, 0.99),
]

a_rows = []
for lo, hi in a_buckets:
    subset = known[(known["late_price"] >= lo) & (known["late_price"] < hi)]
    total = len(subset)
    if total == 0:
        continue
    yes_n = (subset["outcome"] == "YES").sum()
    no_n  = total - yes_n
    yes_pct = yes_n / total
    no_pct  = no_n  / total
    ev_hold = yes_pct * 1.0
    mid = (lo + hi) / 2
    a_rows.append({
        "bucket":    f"{lo:.2f}-{hi:.2f}",
        "n":         total,
        "YES_n":     yes_n,
        "NO_n":      no_n,
        "YES_pct":   round(yes_pct * 100, 1),
        "NO_pct":    round(no_pct * 100, 1),
        "EV_hold":   round(ev_hold, 4),
        "mid_price": mid,
    })
    print(f"  [{lo:.2f}-{hi:.2f}]  n={total:4d}  YES={yes_pct*100:5.1f}%  NO={no_pct*100:5.1f}%  EV={ev_hold:.3f}")

a_df = pd.DataFrame(a_rows)

# ── ANALYSIS B ── Peak-then-drop trailing stop ───────────────────────────────
print("\n" + "="*60)
print("ANALYSIS B — Peak-then-drop trailing stop")
print("="*60)

peaked = known[known["max_price"] >= 0.80].copy()
print(f"Tokens peaked >= 0.80: {len(peaked):,}")

b_buckets = [
    (0.00, 0.05), (0.05, 0.10), (0.10, 0.15),
    (0.15, 0.20), (0.20, 0.30), (0.30, 1.01),
]

b_rows = []
for lo, hi in b_buckets:
    subset = peaked[(peaked["drop_from_peak"] >= lo) & (peaked["drop_from_peak"] < hi)]
    total = len(subset)
    if total == 0:
        continue
    yes_n  = (subset["outcome"] == "YES").sum()
    no_n   = total - yes_n
    no_pct = no_n / total
    label  = f"{lo:.2f}-{hi:.2f}" if hi < 1.0 else f">{lo:.2f}"
    b_rows.append({
        "bucket": label,
        "n":      total,
        "YES_n":  yes_n,
        "NO_n":   no_n,
        "YES_pct": round(yes_n / total * 100, 1),
        "NO_pct":  round(no_pct * 100, 1),
    })
    print(f"  drop [{label:>12s}]  n={total:4d}  YES={yes_n/total*100:5.1f}%  NO={no_pct*100:5.1f}%")

b_df = pd.DataFrame(b_rows)

# ── ANALYSIS C ── Bracket EV simulation ─────────────────────────────────────
print("\n" + "="*60)
print("ANALYSIS C — Bracket EV simulation (low→high bracket)")
print("="*60)

bracket = known[(known["min_price"] < 0.30) & (known["max_price"] >= 0.85)].copy()
print(f"Bracket tokens (min<0.30, max>=0.85): {len(bracket):,}")

if len(bracket) > 0:
    total  = len(bracket)
    yes_n  = (bracket["outcome"] == "YES").sum()
    no_n   = total - yes_n
    yes_pct = yes_n / total
    no_pct  = no_n  / total

    ev_hold    = yes_pct * 1.0  # hold to resolution
    ev_tp_85   = 0.85           # certain exit at 0.85
    avg_entry  = float(bracket["early_price"].mean())

    profit_hold  = ev_hold  - avg_entry
    profit_tp85  = ev_tp_85 - avg_entry

    print(f"  n={total}  YES={yes_pct*100:.1f}%  NO={no_pct*100:.1f}%")
    print(f"  avg entry price: {avg_entry:.3f}")
    print(f"  EV(hold to resolution) = {ev_hold:.4f}  → profit vs entry = {profit_hold:+.4f}")
    print(f"  EV(TP at 0.85)         = {ev_tp_85:.4f}  → profit vs entry = {profit_tp85:+.4f}")
    print(f"  Decision: {'HOLD' if ev_hold > ev_tp_85 else 'TAKE PROFIT'} at 0.85")

    c_data = {
        "n": total, "yes_n": yes_n, "no_n": no_n,
        "yes_pct": yes_pct, "no_pct": no_pct,
        "avg_entry": avg_entry, "ev_hold": ev_hold,
        "ev_tp_85": ev_tp_85,
        "profit_hold": profit_hold, "profit_tp85": profit_tp85,
    }
else:
    print("  No bracket tokens found.")
    c_data = {}

print(f"\nTotal elapsed: {time.time()-START_TIME:.1f}s")

# ── Save Markdown results ────────────────────────────────────────────────────
lines = []
lines.append("# Conditional Reversal Analysis — Polymarket\n")
lines.append(f"_Generated: {pd.Timestamp.now().strftime('%Y-%m-%d %H:%M')}_\n")
lines.append(f"- Sampled files: {len(sampled_files)} / {len(all_files)}\n")
lines.append(f"- Raw rows: {len(raw):,}\n")
lines.append(f"- Known-outcome tokens: {len(known):,} (YES: {(known['outcome']=='YES').sum()}, NO: {(known['outcome']=='NO').sum()})\n")
lines.append(f"- Elapsed: {time.time()-START_TIME:.1f}s\n")

lines.append("\n---\n")
lines.append("## Analysis A — \"Currently at price X\" conditional reversal\n")
lines.append("Late price = median of last 25% of trades (by block number)\n\n")
lines.append("| Late Price Bucket | n | YES n | NO n | YES % | NO % | EV(hold) |\n")
lines.append("|---|---|---|---|---|---|---|\n")
for r in a_rows:
    lines.append(f"| {r['bucket']} | {r['n']} | {r['YES_n']} | {r['NO_n']} | {r['YES_pct']}% | {r['NO_pct']}% | {r['EV_hold']} |\n")

lines.append("\n---\n")
lines.append("## Analysis B — Peak-then-drop trailing stop signal\n")
lines.append("Tokens that touched max_price >= 0.80. drop_from_peak = max_price - post_peak_late_price.\n\n")
lines.append("| Drop from Peak | n | YES n | NO n | YES % | NO % |\n")
lines.append("|---|---|---|---|---|---|\n")
for r in b_rows:
    lines.append(f"| {r['bucket']} | {r['n']} | {r['YES_n']} | {r['NO_n']} | {r['YES_pct']}% | {r['NO_pct']}% |\n")

lines.append("\n**Interpretation:** Higher drop_from_peak → higher probability the market resolves NO (trailing stop signal).\n")

lines.append("\n---\n")
lines.append("## Analysis C — Bracket EV simulation (min<0.30, max>=0.85)\n")
if c_data:
    lines.append(f"- n = {c_data['n']} (YES: {c_data['yes_n']}, NO: {c_data['no_n']})\n")
    lines.append(f"- YES% = {c_data['yes_pct']*100:.1f}%  |  NO% = {c_data['no_pct']*100:.1f}%\n")
    lines.append(f"- Average entry price (median first 3 trades): {c_data['avg_entry']:.3f}\n")
    lines.append(f"- EV(hold to resolution): {c_data['ev_hold']:.4f}  (profit vs entry: {c_data['profit_hold']:+.4f})\n")
    lines.append(f"- EV(TP at 0.85):         {c_data['ev_tp_85']:.4f}  (profit vs entry: {c_data['profit_tp85']:+.4f})\n")
    decision = "HOLD" if c_data['ev_hold'] > c_data['ev_tp_85'] else "TAKE PROFIT"
    lines.append(f"- **Recommendation at 0.85: {decision}**\n")
else:
    lines.append("No bracket tokens found.\n")

OUTPUT_PATH.write_text("".join(lines), encoding="utf-8")
print(f"\nResults saved to {OUTPUT_PATH}")
