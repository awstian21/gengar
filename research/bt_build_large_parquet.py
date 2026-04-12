"""
bt_build_large_parquet.py
==========================
Builds an enriched dataset from raw Polymarket parquet trade files joined
against resolved markets. Samples every 4th file (~10k files x 10k trades).

Output: D:/claude/polybot/research/bt_large_10m.parquet
"""

import sys
import io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

import os
import json
import time
import numpy as np
import pandas as pd
from pathlib import Path

t0 = time.time()
def elapsed():
    return f"{time.time()-t0:.1f}s"

TRADES_DIR   = Path("C:/Users/W10/gengar-haunter/prediction-market-analysis/data/polymarket/trades")
RM_PATH      = Path("D:/claude/polybot/research/resolved_markets.parquet")
OUT_PATH     = Path("D:/claude/polybot/research/bt_large_10m.parquet")
CHUNK_SIZE   = 200    # files per batch
FILE_STRIDE  = 4      # every 4th file
FEE_RATE     = 0.02

print("=" * 70)
print("  POLYMARKET LARGE DATASET BUILD (optimized)")
print("=" * 70)

# ─────────────────────────────────────────────────────────────────
# 1. Build token lookup from resolved_markets.parquet
# ─────────────────────────────────────────────────────────────────
print(f"\n[{elapsed()}] Loading resolved_markets...")
rm = pd.read_parquet(RM_PATH, columns=["id", "question", "clob_token_ids", "outcome_prices", "end_date"])
print(f"  Loaded {len(rm):,} markets")

# Pre-allocate dicts
token_id_to_won      = {}
token_id_to_question = {}
token_id_to_end_date = {}

n_parsed = 0
for _, row in rm.iterrows():
    try:
        clob   = json.loads(row["clob_token_ids"]) if isinstance(row["clob_token_ids"], str) else row["clob_token_ids"]
        prices = json.loads(row["outcome_prices"])  if isinstance(row["outcome_prices"],  str) else row["outcome_prices"]
        if not clob or not prices:
            continue
        prices_f = [float(p) for p in prices]
        q   = row["question"]
        edt = row["end_date"] if pd.notna(row["end_date"]) else None
        for i, tid in enumerate(clob):
            tid = str(tid)
            token_id_to_won[tid]      = (i < len(prices_f) and prices_f[i] == 1.0)
            token_id_to_question[tid] = q
            token_id_to_end_date[tid] = edt
        n_parsed += 1
    except Exception:
        pass

known_tokens = set(token_id_to_won.keys())
print(f"  Parsed {n_parsed:,} markets, {len(known_tokens):,} known token IDs")

# ─────────────────────────────────────────────────────────────────
# 2. Select every 4th raw file (skip macOS hidden ._* files)
# ─────────────────────────────────────────────────────────────────
all_files = sorted([
    TRADES_DIR / f for f in os.listdir(TRADES_DIR)
    if f.endswith(".parquet") and not f.startswith("._")
])
files = all_files[::FILE_STRIDE]
print(f"\n[{elapsed()}] Total files: {len(all_files):,}, sampling every {FILE_STRIDE}th → {len(files):,} files")
print(f"  Estimated raw trades: ~{len(files) * 10_000:,}")

COLS = ["block_number", "maker", "taker", "maker_asset_id", "taker_asset_id",
        "maker_amount", "taker_amount"]

# ─────────────────────────────────────────────────────────────────
# 3. Process in chunks — OPTIMIZED
# ─────────────────────────────────────────────────────────────────
results   = []
total_raw = total_match = 0

n_chunks = (len(files) + CHUNK_SIZE - 1) // CHUNK_SIZE

for ci in range(n_chunks):
    batch = files[ci * CHUNK_SIZE : (ci + 1) * CHUNK_SIZE]

    # Load all files in batch, concat
    dfs = []
    for fpath in batch:
        try:
            dfs.append(pd.read_parquet(fpath, columns=COLS))
        except Exception:
            pass
    if not dfs:
        continue

    big = pd.concat(dfs, ignore_index=True)
    n_raw = len(big)
    total_raw += n_raw

    # Filter: keep only USDC-side rows
    mask_buy  = big["maker_asset_id"] == "0"
    mask_sell = big["taker_asset_id"] == "0"
    big = big[mask_buy | mask_sell].copy()
    if not len(big):
        continue

    # Get token_id per row (the non-USDC side)
    mb = mask_buy[big.index].values
    token_col = np.where(mb, big["taker_asset_id"].values, big["maker_asset_id"].values)

    # Fast set membership via list comprehension (400x faster than isin on large sets)
    mask_known = np.array([t in known_tokens for t in token_col], dtype=bool)
    if not mask_known.any():
        continue

    big  = big[mask_known].reset_index(drop=True)
    mb   = mb[mask_known]
    tc   = token_col[mask_known]
    n_match = len(big)
    total_match += n_match

    ma = big["maker_amount"].values.astype(np.float64)
    ta = big["taker_amount"].values.astype(np.float64)

    # Price computation
    price = np.where(
        mb,
        np.where(ta > 0, ma / ta, np.nan),
        np.where(ma > 0, ta / ma, np.nan),
    )
    usdc = np.where(mb, ma / 1e6, ta / 1e6)
    price = np.clip(price, 0.0, 1.0)

    # Lookups via list comp (fast on Python dicts)
    won_arr  = np.array([token_id_to_won[t]      for t in tc], dtype=bool)
    q_arr    = [token_id_to_question[t]           for t in tc]
    ed_arr   = [token_id_to_end_date[t]           for t in tc]

    pnl_net = np.where(won_arr, (1 - price) * usdc, -price * usdc) - FEE_RATE * usdc

    out = pd.DataFrame({
        "block_number": big["block_number"].values,
        "maker":        big["maker"].values,
        "taker":        big["taker"].values,
        "token_id":     tc,
        "price":        price,
        "usdc":         usdc,
        "is_buy":       mb.astype(bool),
        "won":          won_arr,
        "is_winner":    won_arr,
        "question":     q_arr,
        "pnl_net":      pnl_net,
        "end_date":     ed_arr,
    })
    # Drop nan/zero rows
    valid = np.isfinite(out["price"]) & np.isfinite(out["usdc"]) & (out["usdc"] > 0) & (out["price"] > 0) & (out["price"] < 1)
    out = out[valid]
    if len(out):
        results.append(out)

    rows_so_far = sum(len(r) for r in results)
    pct = (ci + 1) / n_chunks * 100
    print(f"  [{elapsed()}] Chunk {ci+1}/{n_chunks} ({pct:.0f}%) | "
          f"raw={total_raw:,} match={total_match:,} enriched={rows_so_far:,}", flush=True)

# ─────────────────────────────────────────────────────────────────
# 4. Assemble and save
# ─────────────────────────────────────────────────────────────────
print(f"\n[{elapsed()}] Concatenating all chunks...")
if not results:
    print("ERROR: No data matched! Exiting.")
    sys.exit(1)

final = pd.concat(results, ignore_index=True)

print(f"\n{'='*70}")
print(f"  Raw trades scanned:          {total_raw:,}")
print(f"  Matched known token IDs:     {total_match:,}")
print(f"  Final enriched dataset rows: {len(final):,}")
print(f"  Columns: {final.columns.tolist()}")
print(f"  Memory usage: {final.memory_usage(deep=True).sum() / 1e6:.1f} MB")
print(f"  Won rate: {final['won'].mean():.4f}")
print(f"  Price stats: min={final['price'].min():.4f} max={final['price'].max():.4f} mean={final['price'].mean():.4f}")
print(f"  USDC stats:  min={final['usdc'].min():.2f} max={final['usdc'].max():.2f} mean={final['usdc'].mean():.2f}")
print(f"{'='*70}")

print(f"\n[{elapsed()}] Saving to {OUT_PATH}...")
final.to_parquet(OUT_PATH, index=False, compression="snappy")
print(f"[{elapsed()}] Done. File size: {OUT_PATH.stat().st_size / 1e6:.1f} MB")
