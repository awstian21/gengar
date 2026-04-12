"""
bt_calibration_sol_xrp.py
==========================
Calibration backtest: SOL and XRP "Up or Down" Polymarket tokens.

Goals:
  A. Which UTC hours have the highest YES resolution rate (best session windows)
  B. What volume proxy (trade count in first 30 min ~900 blocks) correlates with higher WR
  C. Distribution of YES vs NO by market age at entry

Timestamp note: the 'timestamp' column in trades is always null.
We derive time from block_number using Polygon genesis + avg block time (~2.2s/block).
Polygon genesis: 2020-05-30 UTC, block 0.

Run from D:/claude/polybot:
    python research/bt_calibration_sol_xrp.py
"""

import sys
sys.stdout.reconfigure(encoding="utf-8")

import json
import warnings
warnings.filterwarnings("ignore")

from pathlib import Path
from collections import defaultdict

import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# PATHS & CONSTANTS
# ---------------------------------------------------------------------------

MARKETS_DIR = Path("C:/Users/W10/gengar-haunter/prediction-market-analysis/data/polymarket/markets")
TRADES_DIR  = Path("C:/Users/W10/gengar-haunter/prediction-market-analysis/data/polymarket/trades")
OUT_JSON    = Path("D:/claude/polybot/research/bt_calibration_results.json")

ENTRY_MIN   = 0.35
ENTRY_MAX   = 0.47
STEP        = 60          # sample every Nth trade file (40454 → ~675 files)
RESOLVE_YES = 0.95

# Polygon block-to-UTC mapping
# Polygon PoS mainnet genesis: 2020-05-30, avg block time ~2.2s
POLYGON_GENESIS_TS = pd.Timestamp("2020-05-30", tz="UTC").timestamp()
POLYGON_BLOCK_SECS = 2.2

# ~30 minutes in blocks  (30 * 60 / 2.2 ≈ 818)
BLOCKS_30MIN = 818

VOL_LOW_MAX = 10
VOL_MID_MAX = 50   # high = 50+

# ---------------------------------------------------------------------------
# HELPERS
# ---------------------------------------------------------------------------

def block_to_hour_utc(block: int) -> int:
    ts = POLYGON_GENESIS_TS + block * POLYGON_BLOCK_SECS
    return pd.Timestamp(ts, unit="s", tz="UTC").hour

def block_to_unix(block: int) -> float:
    return POLYGON_GENESIS_TS + block * POLYGON_BLOCK_SECS

def vol_bucket(v: int) -> str:
    if v < VOL_LOW_MAX:
        return "low"
    elif v <= VOL_MID_MAX:
        return "mid"
    return "high"

def wr_table(sub: pd.DataFrame, group_col: str) -> dict:
    result = {}
    if sub.empty or group_col not in sub.columns:
        return result
    for val, grp in sub.groupby(group_col):
        total = len(grp)
        yes_n = int(grp["yes"].sum())
        result[str(val)] = {
            "yes":    yes_n,
            "no":     total - yes_n,
            "total":  total,
            "wr_pct": round(yes_n / total * 100, 2) if total > 0 else 0.0,
        }
    return result

# ---------------------------------------------------------------------------
# STEP 1: LOAD MARKETS (vectorized)
# ---------------------------------------------------------------------------

print("=" * 62)
print("bt_calibration_sol_xrp  |  loading markets ...")
print("=" * 62)

market_files = sorted(MARKETS_DIR.glob("markets_*.parquet"))
print(f"  Market parquet files found : {len(market_files)}")

frames = []
for mf in market_files:
    try:
        frames.append(pd.read_parquet(
            mf,
            columns=["question", "outcome_prices", "clob_token_ids", "created_at"],
        ))
    except Exception as e:
        print(f"  [SKIP] {mf.name}: {e}")

all_markets = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
print(f"  Total market rows : {len(all_markets)}")

# Filter: SOL / XRP "up or down"
q_low = all_markets["question"].str.lower().fillna("")
sol_mask = q_low.str.contains("solana", na=False) & q_low.str.contains("up or down", na=False)
xrp_mask = (
    (q_low.str.contains(r"\bxrp\b", na=False, regex=True) | q_low.str.contains("ripple", na=False))
    & q_low.str.contains("up or down", na=False)
)
rel = all_markets[sol_mask | xrp_mask].copy()

# Assign asset column before filtering changes index
rel["asset"] = "XRP"
# Re-apply sol_mask aligned to rel's index
rel.loc[rel.index[sol_mask[sol_mask | xrp_mask].values], "asset"] = "SOL"

# Parse outcome_prices
def _parse_prices(raw) -> tuple | None:
    try:
        lst = json.loads(raw) if isinstance(raw, str) else list(raw)
        return float(lst[0]), float(lst[1])
    except Exception:
        return None

pp = rel["outcome_prices"].apply(_parse_prices)
rel["yes_p"] = pp.apply(lambda x: x[0] if x else None)
rel["no_p"]  = pp.apply(lambda x: x[1] if x else None)
rel = rel.dropna(subset=["yes_p"])
rel = rel[(rel["yes_p"] >= RESOLVE_YES) | (rel["no_p"] >= RESOLVE_YES)].copy()
rel["yes"] = rel["yes_p"] >= RESOLVE_YES   # True = YES (UP resolved)

# market start ts (seconds)
rel["market_start_ts"] = (
    pd.to_datetime(rel["created_at"], utc=True, errors="coerce")
    .astype("int64") // 10**9
)
rel.loc[rel["market_start_ts"] < 0, "market_start_ts"] = None

# Parse clob_token_ids → explode
def _parse_ids(raw) -> list[str]:
    try:
        return [str(t) for t in (json.loads(raw) if isinstance(raw, str) else list(raw))]
    except Exception:
        return []

rel["token_ids"] = rel["clob_token_ids"].apply(_parse_ids)
rel_ex = rel.explode("token_ids").rename(columns={"token_ids": "token_id"})
rel_ex = rel_ex[rel_ex["token_id"].str.len() > 2]   # skip empty / "0"

token_df = (
    rel_ex[["token_id", "asset", "yes", "market_start_ts"]]
    .drop_duplicates("token_id")
    .set_index("token_id")
)
token_meta: dict[str, dict] = token_df.to_dict("index")
token_set: set = set(token_meta.keys())

sol_count = sum(1 for v in token_meta.values() if v["asset"] == "SOL")
xrp_count = sum(1 for v in token_meta.values() if v["asset"] == "XRP")
print(f"  Resolved tokens : SOL={sol_count}  XRP={xrp_count}  total={len(token_meta)}")

if not token_set:
    print("  ERROR: no resolved tokens. Exiting.")
    sys.exit(1)

# ---------------------------------------------------------------------------
# STEP 2: LOAD TRADES (sampled every STEP files, fast unique-intersect filter)
# ---------------------------------------------------------------------------

print(f"\nLoading trades (step={STEP}) ...")

trade_files = sorted([
    f for f in TRADES_DIR.glob("trades_*.parquet")
    if not f.name.startswith("._")
])
sampled = trade_files[::STEP]
print(f"  Total trade files : {len(trade_files)}  |  sampled : {len(sampled)}")

REQUIRED = {"maker_asset_id", "taker_asset_id", "maker_amount", "taker_amount", "block_number"}

# token_id → list of (block_number, price)
token_trades: dict[str, list[tuple[int, float]]] = defaultdict(list)
loaded = skipped = files_with_hits = 0

for tf in sampled:
    try:
        tdf = pd.read_parquet(tf)
    except Exception:
        skipped += 1
        continue

    if not REQUIRED.issubset(tdf.columns):
        skipped += 1
        continue

    # Determine non-USDC (token) side for each row
    maker_str = tdf["maker_asset_id"].astype(str)
    taker_str = tdf["taker_asset_id"].astype(str)
    maker_usdc = maker_str == "0"
    taker_usdc = taker_str == "0"

    tid_arr = np.where(maker_usdc, taker_str, taker_usdc.map({True: maker_str, False: ""}))
    # Simpler: use numpy
    tid_arr = np.where(maker_usdc.values, taker_str.values, maker_str.values)
    # Rows where neither side is USDC → not a USDC trade, skip (token_id = maker)
    # Rows where maker_asset_id == taker_asset_id == 0 → skip
    valid_trade = maker_usdc.values | taker_usdc.values

    # FAST PATH: intersect unique IDs in file with token_set before row-level ops
    unique_ids_in_file = set(tid_arr[valid_trade]) - {"0", ""}
    matching = unique_ids_in_file & token_set
    if not matching:
        loaded += 1
        continue

    files_with_hits += 1

    # Only process rows whose token_id is in matching
    match_mask = valid_trade & np.isin(tid_arr, list(matching))
    tdf2 = tdf[match_mask].copy()

    tdf2["maker_amount"] = pd.to_numeric(tdf2["maker_amount"], errors="coerce")
    tdf2["taker_amount"] = pd.to_numeric(tdf2["taker_amount"], errors="coerce")
    tdf2 = tdf2.dropna(subset=["maker_amount", "taker_amount"])
    tdf2 = tdf2[tdf2["taker_amount"] > 0]

    if tdf2.empty:
        loaded += 1
        continue

    maker_u2 = tdf2["maker_asset_id"].astype(str) == "0"
    taker_u2 = tdf2["taker_asset_id"].astype(str) == "0"

    tdf2["price"] = np.nan
    tdf2.loc[maker_u2, "price"] = (
        tdf2.loc[maker_u2, "maker_amount"] / tdf2.loc[maker_u2, "taker_amount"]
    )
    tdf2.loc[taker_u2 & ~maker_u2, "price"] = (
        tdf2.loc[taker_u2 & ~maker_u2, "taker_amount"]
        / tdf2.loc[taker_u2 & ~maker_u2, "maker_amount"]
    )
    tdf2["token_id"] = np.where(
        tdf2["maker_asset_id"].astype(str) == "0",
        tdf2["taker_asset_id"].astype(str),
        tdf2["maker_asset_id"].astype(str),
    )
    tdf2 = tdf2.dropna(subset=["price"])

    for row in tdf2[["block_number", "price", "token_id"]].itertuples(index=False):
        token_trades[row.token_id].append((int(row.block_number), row.price))

    loaded += 1

print(f"  Files loaded : {loaded}  |  skipped : {skipped}  |  files with hits : {files_with_hits}")
print(f"  Tokens with trade data : {len(token_trades)}")

# ---------------------------------------------------------------------------
# STEP 3: ANALYSE PER-TOKEN
# ---------------------------------------------------------------------------

print("\nAnalysing tokens in entry price range ...")

records = []

for tid, trades in token_trades.items():
    meta = token_meta.get(tid)
    if meta is None:
        continue

    trades_sorted = sorted(trades, key=lambda x: x[0])
    blocks = [b for b, _ in trades_sorted]
    prices = [p for _, p in trades_sorted]

    entry_price = prices[0]
    if not (ENTRY_MIN <= entry_price <= ENTRY_MAX):
        continue

    first_block = blocks[0]
    first_hour_utc = block_to_hour_utc(first_block)

    # Volume proxy: trades in first ~30 minutes
    cutoff_block = first_block + BLOCKS_30MIN
    volume_proxy = sum(1 for b in blocks if b <= cutoff_block)

    # Market age at first trade
    mstart = meta.get("market_start_ts")
    trade_ts_secs = block_to_unix(first_block)
    if mstart and mstart > 0 and trade_ts_secs > mstart:
        market_age_hours = (trade_ts_secs - float(mstart)) / 3600.0
    else:
        market_age_hours = None

    records.append({
        "token_id":     tid,
        "asset":        meta["asset"],
        "yes":          bool(meta["yes"]),
        "entry_price":  entry_price,
        "hour_utc":     first_hour_utc,
        "volume_proxy": volume_proxy,
        "market_age_h": market_age_hours,
    })

df = pd.DataFrame(records)
print(f"  Tokens in entry range [{ENTRY_MIN}-{ENTRY_MAX}]: {len(df)}")

if df.empty and token_trades:
    # Diagnostics
    sample_prices = []
    for trades in list(token_trades.values())[:500]:
        if trades:
            sample_prices.append(sorted(trades, key=lambda x: x[0])[0][1])
    if sample_prices:
        s = pd.Series(sample_prices)
        print(f"  Entry price stats (sampled): min={s.min():.3f}  "
              f"median={s.median():.3f}  max={s.max():.3f}  n={len(s)}")
else:
    df["vol_bucket"] = df["volume_proxy"].apply(vol_bucket)

# ---------------------------------------------------------------------------
# STEP 4: OUTPUT METRICS
# ---------------------------------------------------------------------------

results: dict = {}

for asset in ["SOL", "XRP"]:
    sub = df[df["asset"] == asset].copy() if not df.empty else pd.DataFrame()
    print(f"\n{'='*26}  {asset}  {'='*26}")
    print(f"  Tokens analysed: {len(sub)}")

    # A: WR by UTC hour
    hour_tbl = wr_table(sub, "hour_utc")
    print(f"\n  [A] WR by UTC hour  ({len(hour_tbl)} hours with data)")
    for h in range(24):
        row = hour_tbl.get(str(h))
        if row:
            bar = "#" * int(row["wr_pct"] / 5)
            flag = " <--" if row["wr_pct"] > 55 and row["total"] >= 3 else ""
            print(f"    {h:02d}h  WR={row['wr_pct']:5.1f}%  n={row['total']:4d}  {bar}{flag}")

    # B: WR by volume proxy
    vol_tbl = wr_table(sub, "vol_bucket")
    print(f"\n  [B] WR by volume proxy (trades in first 30 min, ~{BLOCKS_30MIN} blocks)")
    for bkt, label in [("low", f"<{VOL_LOW_MAX}"), ("mid", f"{VOL_LOW_MAX}-{VOL_MID_MAX}"), ("high", f"{VOL_MID_MAX}+")]:
        row = vol_tbl.get(bkt)
        if row:
            print(f"    {bkt:4s} ({label:6s})  WR={row['wr_pct']:5.1f}%  n={row['total']:4d}")

    # C: Market age at entry
    print(f"\n  [C] YES/NO distribution by market age at first trade")
    if not sub.empty and "market_age_h" in sub.columns and sub["market_age_h"].notna().any():
        sub2 = sub.copy()
        bins   = [0, 1, 6, 24, 72, 168, float("inf")]
        labels = ["<1h", "1-6h", "6-24h", "1-3d", "3-7d", "7d+"]
        sub2["age_bin"] = pd.cut(sub2["market_age_h"], bins=bins, labels=labels)
        age_tbl = wr_table(sub2, "age_bin")
        for lb in labels:
            row = age_tbl.get(lb)
            if row:
                print(f"    {lb:7s}  WR={row['wr_pct']:5.1f}%  YES={row['yes']:3d}  NO={row['no']:3d}")
        age_data = {lb: age_tbl.get(lb, {}) for lb in labels}
    else:
        print("    (no market start timestamps available)")
        age_data = {}

    # Top 3 hours with WR > 55%
    top_hours = sorted(
        [(int(h), r["wr_pct"]) for h, r in hour_tbl.items()
         if r["wr_pct"] > 55 and r["total"] >= 3],
        key=lambda x: -x[1],
    )[:3]
    print(f"\n  [TOP] Best session hours (WR > 55%, n >= 3):")
    if top_hours:
        for h, wr in top_hours:
            print(f"    UTC {h:02d}:00  WR={wr:.1f}%")
    else:
        print("    None found (insufficient data or WR <= 55%)")

    results[asset] = {
        "token_count":    int(len(sub)),
        "wr_by_hour":     hour_tbl,
        "wr_by_volume":   vol_tbl,
        "wr_by_age":      age_data,
        "top_hours_gt55": top_hours,
    }

# ---------------------------------------------------------------------------
# STEP 5: SAVE JSON
# ---------------------------------------------------------------------------

OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
with open(OUT_JSON, "w", encoding="utf-8") as f:
    json.dump(results, f, indent=2, ensure_ascii=False)

print(f"\n{'='*62}")
print(f"Results saved to : {OUT_JSON}")
print("Done.")
