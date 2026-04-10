"""Backtest: volume optimization analysis for GENGAR review."""
import sys, io, os
if sys.platform == "win32":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")
os.environ["TMPDIR"] = "D:/tmp"
os.environ["TMP"] = "D:/tmp"
os.environ["TEMP"] = "D:/tmp"

# Redirect all output to file on D: drive (C: is full)
_outf = open("D:/tmp/bt_results.txt", "w", encoding="utf-8")
def print(*args, **kwargs):
    kwargs["file"] = _outf
    kwargs["flush"] = True
    __builtins__["print"](*args, **kwargs) if isinstance(__builtins__, dict) else __builtins__.print(*args, **kwargs)

import pandas as pd
import numpy as np
from pathlib import Path

PARQUET = Path("D:/claude/polybot/research/sample_spread.parquet")
TRADE_SIZE = 3.50
FEE_RATE = 0.02

print("Loading parquet...")
df = pd.read_parquet(PARQUET)
print(f"Total rows: {len(df):,}")
print(f"Columns: {list(df.columns)}")
print()

# Classify resolution
ts = df.groupby("token_id").agg(
    mx=("price", "max"), mn=("price", "min"),
    n=("price", "count"), lb=("block_number", "max")
).reset_index()

def classify(r):
    if r["mx"] >= 0.995: return "YES"
    elif r["mn"] <= 0.005 and r["n"] >= 10: return "NO"
    return "U"

ts["res"] = ts.apply(classify, axis=1)
print(f"Markets: {len(ts):,} total | YES={len(ts[ts.res=='YES']):,} | NO={len(ts[ts.res=='NO']):,} | U={len(ts[ts.res=='U']):,}")

# Buys on resolved markets
buys = df[df["is_buy"]].merge(ts[["token_id", "res", "lb"]], on="token_id")
res = buys[buys["res"].isin(["YES", "NO"])].copy()
res["won"] = (res["res"] == "YES")
print(f"Resolved buy trades: {len(res):,}")
print()

def compute_metrics(subset, label=""):
    n = len(subset)
    if n == 0:
        return {"label": label, "n": 0, "wr": 0, "ev": 0, "sharpe": 0}
    wr = subset["won"].mean()
    pnl = np.where(subset["won"],
        TRADE_SIZE * (1 - subset["price"]) / subset["price"] - TRADE_SIZE * FEE_RATE,
        -TRADE_SIZE)
    ev = pnl.mean()
    sharpe = pnl.mean() / pnl.std() * np.sqrt(252) if pnl.std() > 0 else 0
    return {"label": label, "n": n, "wr": wr, "ev": ev, "sharpe": sharpe}

# ──────────────────────────────────────────────────────────────────────────────
# 1. MIN_COPY_PRICE floor relaxation
# ──────────────────────────────────────────────────────────────────────────────
print("=" * 70)
print("  TEST 1: MIN_COPY_PRICE FLOOR RELAXATION")
print("=" * 70)

# Use top takers as proxy for leaders
W = res[res["usdc"] >= 20].copy()
top6 = W.groupby("taker").size().sort_values(ascending=False).head(6).index.tolist()
L = W[W["taker"].isin(top6)]
print(f"  Top-6 leader trades (usdc>=20): {len(L):,}")

for floor in [0.55, 0.58, 0.60, 0.62, 0.63, 0.65]:
    sub = L[(L["price"] >= floor) & (L["price"] <= 0.92)]
    m = compute_metrics(sub, f"floor={floor:.2f}")
    conf = "HIGH" if m["n"] > 1000 else "MEDIUM" if m["n"] > 100 else "LOW"
    print(f"  {m['label']:12s} | N={m['n']:>6,} | WR={m['wr']:.1%} | EV=${m['ev']:+.3f} | Sharpe={m['sharpe']:.2f} | {conf}")

# ──────────────────────────────────────────────────────────────────────────────
# 2. MAX_COPY_PRICE ceiling expansion
# ──────────────────────────────────────────────────────────────────────────────
print()
print("=" * 70)
print("  TEST 2: MAX_COPY_PRICE CEILING")
print("=" * 70)

for ceil in [0.88, 0.90, 0.92, 0.95]:
    sub = L[(L["price"] >= 0.65) & (L["price"] <= ceil)]
    m = compute_metrics(sub, f"ceil={ceil:.2f}")
    print(f"  {m['label']:12s} | N={m['n']:>6,} | WR={m['wr']:.1%} | EV=${m['ev']:+.3f} | Sharpe={m['sharpe']:.2f}")

# ──────────────────────────────────────────────────────────────────────────────
# 3. Whale threshold analysis
# ──────────────────────────────────────────────────────────────────────────────
print()
print("=" * 70)
print("  TEST 3: WHALE THRESHOLD (MIN_WHALE_USDC)")
print("=" * 70)

for thresh in [10, 15, 20, 30, 50, 100]:
    whales = res[(res["usdc"] >= thresh) & (res["price"] >= 0.50) & (res["price"] <= 0.90)]
    m = compute_metrics(whales, f"whale>=${thresh}")
    print(f"  {m['label']:12s} | N={m['n']:>6,} | WR={m['wr']:.1%} | EV=${m['ev']:+.3f} | Sharpe={m['sharpe']:.2f}")

# ──────────────────────────────────────────────────────────────────────────────
# 4. Leader count impact
# ──────────────────────────────────────────────────────────────────────────────
print()
print("=" * 70)
print("  TEST 4: LEADER COUNT IMPACT")
print("=" * 70)

top_takers = W.groupby("taker").size().sort_values(ascending=False)
for count in [6, 10, 15, 20, 30, 50]:
    top_n = top_takers.head(count).index.tolist()
    sub = W[W["taker"].isin(top_n) & (W["price"] >= 0.65) & (W["price"] <= 0.92)]
    m = compute_metrics(sub, f"top-{count}")

    # Estimate daily volume (6 months = ~180 days)
    daily = m["n"] / 180 if m["n"] > 0 else 0
    print(f"  {m['label']:12s} | N={m['n']:>6,} | ~{daily:.1f}/day | WR={m['wr']:.1%} | EV=${m['ev']:+.3f} | Sharpe={m['sharpe']:.2f}")

# ──────────────────────────────────────────────────────────────────────────────
# 5. Price bucket WR (all resolved buys, no leader filter)
# ──────────────────────────────────────────────────────────────────────────────
print()
print("=" * 70)
print("  TEST 5: WR BY PRICE BUCKET (ALL BUYS)")
print("=" * 70)

for lo, hi in [(0.50,0.55),(0.55,0.60),(0.60,0.65),(0.65,0.70),(0.70,0.75),(0.75,0.80),(0.80,0.85),(0.85,0.90),(0.90,0.95)]:
    sub = res[(res["price"] >= lo) & (res["price"] < hi)]
    m = compute_metrics(sub, f"[{lo:.2f},{hi:.2f})")
    beven = lo + FEE_RATE  # rough breakeven WR
    edge = "EDGE" if m["wr"] > beven else "NO EDGE"
    print(f"  {m['label']:12s} | N={m['n']:>6,} | WR={m['wr']:.1%} | EV=${m['ev']:+.3f} | {edge}")

# ──────────────────────────────────────────────────────────────────────────────
# 6. BEST COMBO: relaxed floor + more leaders
# ──────────────────────────────────────────────────────────────────────────────
print()
print("=" * 70)
print("  TEST 6: COMBO — RELAXED FLOOR + MORE LEADERS")
print("=" * 70)

combos = [
    (0.65, 6, "CURRENT"),
    (0.62, 6, "floor=0.62"),
    (0.60, 6, "floor=0.60"),
    (0.65, 15, "top-15"),
    (0.62, 15, "floor62+top15"),
    (0.60, 15, "floor60+top15"),
    (0.65, 20, "top-20"),
    (0.60, 20, "floor60+top20"),
]

for floor, n_leaders, label in combos:
    top_n = top_takers.head(n_leaders).index.tolist()
    sub = W[W["taker"].isin(top_n) & (W["price"] >= floor) & (W["price"] <= 0.92)]
    m = compute_metrics(sub, label)
    daily = m["n"] / 180
    daily_pnl = daily * m["ev"] if m["ev"] > 0 else daily * m["ev"]
    print(f"  {label:18s} | N={m['n']:>6,} | ~{daily:.1f}/day | WR={m['wr']:.1%} | EV=${m['ev']:+.3f} | ~${daily_pnl:+.2f}/day")

print()
print("DONE.")
_outf.close()
