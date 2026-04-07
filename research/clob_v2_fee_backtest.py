"""
CLOB V2 Fee Structure Backtest
Analyzes impact of Polymarket CLOB v2 fee changes on BTC/Crypto markets.
"""
import sys
import os
import glob
import warnings
import pandas as pd
import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
warnings.filterwarnings("ignore")

OUTPUT_FILE = "D:/claude/polybot/research/clob_v2_fee_backtest.txt"

# ---------------------------------------------------------------------------
# Fee constants
# ---------------------------------------------------------------------------
OLD_FEE_RATE = 0.020          # flat 2.0% of trade size (old system)

# V2 feeRate by category (applied in formula: fee = C * feeRate * p * (1-p))
V2_FEE_RATES = {
    "Crypto":          0.072,
    "Sports":          0.030,
    "Finance/Politics": 0.040,
    "Geopolitics":     0.000,
}

MAKER_REBATE_SHARE_CRYPTO = 0.20   # maker earns 20% of taker fees (Crypto)
MAKER_REBATE_SHARE_OTHER  = 0.25   # maker earns 25% of taker fees (other)
MAKER_FILL_RATE           = 0.30   # conservative assumption: 30% of volume as maker

# ---------------------------------------------------------------------------
# Load data
# ---------------------------------------------------------------------------
PRIMARY_PATH = "D:/claude/polybot/research/btc_updown_raw_trades.parquet"
BATCH_PATHS  = [
    "D:/claude/polybot/research/btc_trades_batch_000.parquet",
    "D:/claude/polybot/research/btc_trades_batch_001.parquet",
]
FALLBACK_GLOBS = [
    "D:/claude/polybot/research/*.parquet",
    "D:/claude/polybot/data/*.parquet",
]

frames = []

# Load primary file
if os.path.exists(PRIMARY_PATH):
    df_main = pd.read_parquet(PRIMARY_PATH)
    df_main["_source"] = "btc_updown_raw_trades"
    frames.append(df_main)
    print(f"Loaded PRIMARY: {len(df_main):,} rows from {PRIMARY_PATH}")

# Load batch files (may overlap with primary; we dedup later)
for bp in BATCH_PATHS:
    if os.path.exists(bp):
        df_b = pd.read_parquet(bp)
        df_b["_source"] = os.path.basename(bp)
        frames.append(df_b)
        print(f"Loaded BATCH: {len(df_b):,} rows from {bp}")

# Fallback: any other parquets
if not frames:
    for pattern in FALLBACK_GLOBS:
        found = glob.glob(pattern)
        for fp in found:
            df_f = pd.read_parquet(fp)
            df_f["_source"] = os.path.basename(fp)
            frames.append(df_f)
            print(f"Loaded FALLBACK: {len(df_f):,} rows from {fp}")

if not frames:
    print("ERROR: No parquet files found. Exiting.")
    sys.exit(1)

df_all = pd.concat(frames, ignore_index=True)
print(f"\nTotal rows before dedup: {len(df_all):,}")

# Deduplicate on transaction_hash + log_index (unique on-chain event)
if "transaction_hash" in df_all.columns and "log_index" in df_all.columns:
    df_all = df_all.drop_duplicates(subset=["transaction_hash", "log_index"])
    print(f"Total rows after dedup:  {len(df_all):,}")

# ---------------------------------------------------------------------------
# Derive price and size_usdc from maker_amount / taker_amount
#
# In Polymarket CLOB:
#   - maker_amount / taker_amount are in micro-USDC (1e6) or micro-shares
#   - For a USDC->shares trade:  taker_amount = USDC notional (6 dec),
#                                maker_amount = shares (6 dec)
#   - price = USDC_spent / shares_received = taker_amount / maker_amount  (when taker pays USDC)
#     OR     price = maker_amount / taker_amount  (when maker pays USDC)
#
# We identify which side is USDC by checking maker_asset_id == 0  (USDC asset id on CTF Exchange)
# If maker_asset_id == 0  → maker is sending USDC, taker is sending shares
#   price = maker_amount / taker_amount   (USDC per share)
#   size_usdc = maker_amount / 1e6
# If taker_asset_id == 0  → taker is sending USDC, maker is sending shares
#   price = taker_amount / maker_amount
#   size_usdc = taker_amount / 1e6
# ---------------------------------------------------------------------------

df = df_all.copy()

# Numeric cast for asset ids
df["maker_asset_id_str"] = df["maker_asset_id"].astype(str).str.strip()
df["taker_asset_id_str"] = df["taker_asset_id"].astype(str).str.strip()

# USDC on CTF Exchange is asset id "0"
maker_is_usdc = df["maker_asset_id_str"] == "0"
taker_is_usdc = df["taker_asset_id_str"] == "0"

# Compute price and size_usdc
df["price"] = np.nan
df["size_usdc"] = np.nan

# Case 1: maker sends USDC
mask1 = maker_is_usdc & ~taker_is_usdc
df.loc[mask1, "price"]     = df.loc[mask1, "maker_amount"] / df.loc[mask1, "taker_amount"]
df.loc[mask1, "size_usdc"] = df.loc[mask1, "maker_amount"] / 1e6

# Case 2: taker sends USDC
mask2 = taker_is_usdc & ~maker_is_usdc
df.loc[mask2, "price"]     = df.loc[mask2, "taker_amount"] / df.loc[mask2, "maker_amount"]
df.loc[mask2, "size_usdc"] = df.loc[mask2, "taker_amount"] / 1e6

# Case 3: ambiguous — both or neither is USDC; compute ratio as proxy
mask3 = ~mask1 & ~mask2
if mask3.sum() > 0:
    df.loc[mask3, "price"]     = df.loc[mask3, "maker_amount"] / (df.loc[mask3, "maker_amount"] + df.loc[mask3, "taker_amount"])
    df.loc[mask3, "size_usdc"] = (df.loc[mask3, "maker_amount"] + df.loc[mask3, "taker_amount"]) / 2 / 1e6

# Sanitize: keep only rows with valid price in (0, 1) and positive size
df = df.dropna(subset=["price", "size_usdc"])
df = df[(df["price"] > 0.001) & (df["price"] < 0.999) & (df["size_usdc"] > 0)]
print(f"Rows with valid price/size: {len(df):,}")

p = df["price"].values
s = df["size_usdc"].values

# ---------------------------------------------------------------------------
# Section 1: Fee comparison old vs new
# ---------------------------------------------------------------------------
old_fee       = s * OLD_FEE_RATE
new_crypto    = s * V2_FEE_RATES["Crypto"]    * p * (1 - p)
new_sports    = s * V2_FEE_RATES["Sports"]    * p * (1 - p)
new_finpol    = s * V2_FEE_RATES["Finance/Politics"] * p * (1 - p)

df["old_fee"]    = old_fee
df["new_crypto"] = new_crypto
df["new_sports"] = new_sports
df["new_finpol"] = new_finpol
df["diff_crypto"]  = new_crypto - old_fee   # positive = V2 costs MORE
df["fee_ratio_crypto"] = new_crypto / old_fee

total_old    = old_fee.sum()
total_crypto = new_crypto.sum()
total_volume = s.sum()

# ---------------------------------------------------------------------------
# Section 2: EV breakeven price bands
#
# For a binary outcome at price p:
#   EV = p * (1/p - 1) - fee_rate = 1 - 1 - fee_rate  (wrong approach)
# Correct EV of buying at price p, paying fee f:
#   If you buy 1 share at price p, it costs p + f_usdc
#   At resolution: you collect 1 USDC (if YES) with probability p
#   EV = p * 1 - (p + f_usdc)  = -f_usdc  (net of purchase)
# Better: EV of a fair-odds bet:
#   Buy q shares at price p, cost = q*p*(1+fee_rate_effective)
#   Resolution: q with prob p (win), 0 with prob (1-p)
#   EV = q*p - q*p*(1+fee_rate_eff) = -q*p*fee_rate_eff
# Breakeven: need edge > fee_rate
# For taker taking value bets:
#   The "edge" to overcome old fee: 0.020 on any size regardless of p
#   The "edge" to overcome V2 Crypto fee: 0.072*p*(1-p) varies with p
#
# For a symmetric binary where fair value = p:
#   Breakeven edge needed (as % of stake):
#     Old:        need_edge = 2.0%
#     V2 Crypto:  need_edge = 7.2% * p * (1-p)
# ---------------------------------------------------------------------------

# Breakeven analysis: where does V2 Crypto fee = Old fee?
# 0.072 * p * (1-p) = 0.020
# p^2 - p + 0.020/0.072 = 0  =>  p^2 - p + 0.2778 = 0
# p = (1 ± sqrt(1 - 4*0.2778)) / 2 = (1 ± sqrt(0.1111)) / 2
discriminant = 1 - 4 * (OLD_FEE_RATE / V2_FEE_RATES["Crypto"])
if discriminant >= 0:
    p_break_lo = (1 - np.sqrt(discriminant)) / 2
    p_break_hi = (1 + np.sqrt(discriminant)) / 2
else:
    p_break_lo = p_break_hi = None

# Fee at key price points for V2 Crypto
key_prices = [0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.35, 0.40, 0.45, 0.50,
              0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85, 0.90, 0.95]
fee_schedule = [(pp,
                 V2_FEE_RATES["Crypto"] * pp * (1 - pp),
                 V2_FEE_RATES["Sports"] * pp * (1 - pp),
                 V2_FEE_RATES["Finance/Politics"] * pp * (1 - pp))
                for pp in key_prices]

# ---------------------------------------------------------------------------
# Section 3: Category-specific EV by price bucket
# ---------------------------------------------------------------------------
bins = np.arange(0, 1.01, 0.10)
labels = [f"{b:.1f}-{b+0.10:.1f}" for b in bins[:-1]]
df["price_bucket"] = pd.cut(df["price"], bins=bins, labels=labels, include_lowest=True)

bucket_stats = df.groupby("price_bucket", observed=True).agg(
    trade_count=("size_usdc", "count"),
    total_volume_usdc=("size_usdc", "sum"),
    avg_price=("price", "mean"),
    avg_old_fee_rate=("old_fee", lambda x: x.sum() / df.loc[x.index, "size_usdc"].sum()),
    avg_new_crypto_fee_rate=("new_crypto", lambda x: x.sum() / df.loc[x.index, "size_usdc"].sum()),
    avg_new_sports_fee_rate=("new_sports", lambda x: x.sum() / df.loc[x.index, "size_usdc"].sum()),
    total_old_fee=("old_fee", "sum"),
    total_new_crypto=("new_crypto", "sum"),
    total_diff_crypto=("diff_crypto", "sum"),
).reset_index()

bucket_stats["ratio_crypto_vs_old"] = bucket_stats["avg_new_crypto_fee_rate"] / bucket_stats["avg_old_fee_rate"]
bucket_stats["cheaper_under_v2"]    = bucket_stats["ratio_crypto_vs_old"] < 1.0

# ---------------------------------------------------------------------------
# Section 4: Maker rebate value
# ---------------------------------------------------------------------------
# Assume 30% of all trades executed as maker
maker_vol_frac = MAKER_FILL_RATE
taker_vol_frac = 1 - MAKER_FILL_RATE

# Per $100 of total volume:
vol_100 = 100.0

# As taker (70% of volume): pay new V2 Crypto fee at avg price
avg_p = float(np.mean(p))
taker_fee_per_unit = V2_FEE_RATES["Crypto"] * avg_p * (1 - avg_p)

# As maker (30% of volume): 0 fee + earn 20% of the taker fee on that portion
# The taker who takes the other side of your maker order pays:  taker_fee_per_unit * maker_portion
taker_fees_on_maker_portion = vol_100 * maker_vol_frac * taker_fee_per_unit
maker_rebate                = MAKER_REBATE_SHARE_CRYPTO * taker_fees_on_maker_portion

taker_fees_paid             = vol_100 * taker_vol_frac * taker_fee_per_unit
net_fees_with_maker_strategy = taker_fees_paid - maker_rebate

# Compare to all-taker baseline
all_taker_fees_old  = vol_100 * OLD_FEE_RATE
all_taker_fees_v2   = vol_100 * taker_fee_per_unit
net_saving_vs_old   = all_taker_fees_old - net_fees_with_maker_strategy
net_saving_vs_v2_taker = all_taker_fees_v2 - net_fees_with_maker_strategy

# Full dataset maker rebate
total_taker_fees_v2     = total_crypto
total_taker_on_maker    = total_crypto * maker_vol_frac   # taker fees collected when counterparty is maker
total_maker_rebate      = MAKER_REBATE_SHARE_CRYPTO * total_taker_on_maker
net_fee_with_rebate     = total_taker_fees_v2 * taker_vol_frac - total_maker_rebate

# ---------------------------------------------------------------------------
# Section 5: AUTO_BTC strategy impact (all trades ARE Crypto category)
# ---------------------------------------------------------------------------
n_total   = len(df)
n_more    = (df["diff_crypto"] > 0).sum()   # V2 costs MORE
n_less    = (df["diff_crypto"] < 0).sum()   # V2 costs LESS
n_equal   = (df["diff_crypto"] == 0).sum()

pct_more  = 100 * n_more / n_total
pct_less  = 100 * n_less / n_total

net_impact_crypto = total_crypto - total_old   # positive = V2 is more expensive overall

# Median price check
med_p = np.median(p)

# ---------------------------------------------------------------------------
# Section 6: Effective fee rate for kelly_engine.py
# ---------------------------------------------------------------------------
# Volume-weighted average effective fee rate (Crypto V2)
vol_weighted_rate = (df["new_crypto"].sum() / df["size_usdc"].sum())

# Separate by price bands typical for BTC markets (usually 0.3-0.7 range)
mask_btc_range = (df["price"] >= 0.3) & (df["price"] <= 0.7)
if mask_btc_range.sum() > 0:
    vw_rate_btc_range = (df.loc[mask_btc_range, "new_crypto"].sum() /
                         df.loc[mask_btc_range, "size_usdc"].sum())
else:
    vw_rate_btc_range = vol_weighted_rate

# Fee at exact p=0.5 (max), p=0.3, p=0.7
fee_at_50  = V2_FEE_RATES["Crypto"] * 0.5 * 0.5
fee_at_30  = V2_FEE_RATES["Crypto"] * 0.3 * 0.7
fee_at_40  = V2_FEE_RATES["Crypto"] * 0.4 * 0.6
fee_at_20  = V2_FEE_RATES["Crypto"] * 0.2 * 0.8
fee_at_10  = V2_FEE_RATES["Crypto"] * 0.1 * 0.9

# Recommended kelly fee (use vol-weighted, conservative: round up to nearest 0.001)
kelly_recommended = np.ceil(vol_weighted_rate * 1000) / 1000

# ---------------------------------------------------------------------------
# Write results
# ---------------------------------------------------------------------------
lines = []
def h(title):
    lines.append("")
    lines.append("=" * 72)
    lines.append(f"  {title}")
    lines.append("=" * 72)

def sub(title):
    lines.append("")
    lines.append(f"--- {title} ---")

lines.append("POLYMARKET CLOB V2 FEE STRUCTURE BACKTEST")
lines.append(f"Generated: 2026-04-07")
lines.append(f"Dataset:   {n_total:,} trades (deduped across all parquet files)")
lines.append(f"Total volume: ${total_volume:,.2f} USDC")

# ===== DATA OVERVIEW =====
h("DATA OVERVIEW")
lines.append(f"Primary file:  {PRIMARY_PATH}")
lines.append(f"Batch files:   {', '.join(BATCH_PATHS)}")
lines.append(f"Columns:       {df.columns.tolist()}")
lines.append(f"Valid trades:  {n_total:,}")
lines.append(f"Total volume:  ${total_volume:,.2f} USDC")
lines.append(f"Price range:   [{df['price'].min():.4f}, {df['price'].max():.4f}]")
lines.append(f"Median price:  {med_p:.4f}")
lines.append(f"Mean price:    {avg_p:.4f}")
lines.append(f"Size range:    ${df['size_usdc'].min():.4f} - ${df['size_usdc'].max():,.2f}")
lines.append(f"Median size:   ${df['size_usdc'].median():.4f}")

sub("Price Distribution")
price_hist = np.histogram(p, bins=10, range=(0, 1))
for i, (lo, count) in enumerate(zip(np.arange(0, 1, 0.1), price_hist[0])):
    bar = "█" * int(count / max(price_hist[0]) * 30)
    lines.append(f"  [{lo:.1f}-{lo+0.1:.1f}]  {count:>7,}  {bar}")

# ===== SECTION 1: FEE COMPARISON =====
h("SECTION 1: FEE COMPARISON — OLD VS NEW")
lines.append(f"Old fee formula:        size × 0.020  (flat 2.0%)")
lines.append(f"New Crypto formula:     size × 0.072 × p × (1-p)")
lines.append("")
lines.append(f"{'Metric':<45} {'Old Fee':>15} {'New Crypto V2':>15}")
lines.append("-" * 77)
lines.append(f"{'Total fees collected ($)':<45} {total_old:>15,.2f} {total_crypto:>15,.2f}")
lines.append(f"{'Average fee per trade ($)':<45} {total_old/n_total:>15.4f} {total_crypto/n_total:>15.4f}")
lines.append(f"{'Average effective fee rate':<45} {total_old/total_volume*100:>14.3f}% {total_crypto/total_volume*100:>14.3f}%")
lines.append(f"{'Net fee difference V2 minus Old ($)':<45} {net_impact_crypto:>15,.2f}")
lines.append(f"{'Net fee difference V2 minus Old (%)':<45} {net_impact_crypto/total_old*100:>14.2f}%")
lines.append("")
lines.append(f"RESULT: V2 Crypto fees are {'HIGHER' if net_impact_crypto > 0 else 'LOWER'} than old flat fee")
lines.append(f"        by ${abs(net_impact_crypto):,.2f} total ({abs(net_impact_crypto/total_old*100):.2f}%)")

sub("Fee by Category Comparison (same volume)")
for cat, rate in V2_FEE_RATES.items():
    cat_total = (s * rate * p * (1 - p)).sum()
    diff = cat_total - total_old
    lines.append(f"  {cat:<20}  feeRate={rate:.3f}  total=${cat_total:>12,.2f}  vs old ${diff:>+12,.2f}  ({diff/total_old*100:>+7.2f}%)")

# ===== SECTION 2: EV BREAKEVEN PRICE BANDS =====
h("SECTION 2: EV BREAKEVEN PRICE BANDS")
lines.append(f"Breakeven condition: V2 Crypto fee < Old flat fee")
lines.append(f"  0.072 × p × (1-p) = 0.020")
if p_break_lo is not None:
    lines.append(f"  Crossover prices:  p = {p_break_lo:.4f}  and  p = {p_break_hi:.4f}")
    lines.append(f"  => V2 Crypto is CHEAPER than old for p < {p_break_lo:.4f} or p > {p_break_hi:.4f}")
    lines.append(f"  => V2 Crypto is MORE EXPENSIVE for {p_break_lo:.4f} < p < {p_break_hi:.4f}")
else:
    lines.append("  No real crossover (V2 always cheaper or always pricier)")

lines.append("")
lines.append("Fee rates at key prices (as % of stake = size_usdc):")
lines.append(f"  {'Price':>8}  {'Old fee%':>10}  {'V2 Crypto%':>12}  {'V2 Sports%':>12}  {'V2 FinPol%':>12}  {'Crypto vs Old':>14}")
lines.append("  " + "-" * 72)
for pp, fc, fs, ffp in fee_schedule:
    ratio = fc / OLD_FEE_RATE
    arrow = "CHEAPER" if fc < OLD_FEE_RATE else "COSTLIER"
    lines.append(f"  {pp:>8.2f}  {OLD_FEE_RATE*100:>9.3f}%  {fc*100:>11.3f}%  {fs*100:>11.3f}%  {ffp*100:>11.3f}%  {ratio:>10.3f}x {arrow}")

lines.append("")
lines.append(f"Max V2 Crypto fee at p=0.50: {fee_at_50*100:.3f}% (vs {OLD_FEE_RATE*100:.3f}% old)")
lines.append(f"V2 Crypto fee at p=0.30:     {fee_at_30*100:.3f}%")
lines.append(f"V2 Crypto fee at p=0.40:     {fee_at_40*100:.3f}%")
lines.append(f"V2 Crypto fee at p=0.20:     {fee_at_20*100:.3f}%")
lines.append(f"V2 Crypto fee at p=0.10:     {fee_at_10*100:.3f}%")

# ===== SECTION 3: PRICE BUCKET ANALYSIS =====
h("SECTION 3: CATEGORY-SPECIFIC EV BY PRICE BUCKET")
lines.append(f"  {'Bucket':>10}  {'Count':>7}  {'Volume $':>12}  {'OldRate%':>9}  {'CryptoRate%':>12}  {'SportsRate%':>12}  {'Ratio C/O':>10}  {'V2 Verdict':>10}")
lines.append("  " + "-" * 95)
for _, row in bucket_stats.iterrows():
    verdict = "CHEAPER" if row["cheaper_under_v2"] else "COSTLIER"
    lines.append(
        f"  {str(row['price_bucket']):>10}  {row['trade_count']:>7,}  "
        f"{row['total_volume_usdc']:>12,.2f}  "
        f"{row['avg_old_fee_rate']*100:>8.3f}%  "
        f"{row['avg_new_crypto_fee_rate']*100:>11.3f}%  "
        f"{row['avg_new_sports_fee_rate']*100:>11.3f}%  "
        f"{row['ratio_crypto_vs_old']:>10.3f}  "
        f"{verdict:>10}"
    )
lines.append("")
cheaper_buckets  = bucket_stats[bucket_stats["cheaper_under_v2"]]["price_bucket"].tolist()
costlier_buckets = bucket_stats[~bucket_stats["cheaper_under_v2"]]["price_bucket"].tolist()
lines.append(f"Buckets CHEAPER under V2 Crypto:  {cheaper_buckets}")
lines.append(f"Buckets COSTLIER under V2 Crypto: {costlier_buckets}")

cheap_vol  = bucket_stats[bucket_stats["cheaper_under_v2"]]["total_volume_usdc"].sum()
costly_vol = bucket_stats[~bucket_stats["cheaper_under_v2"]]["total_volume_usdc"].sum()
lines.append(f"Volume in CHEAPER buckets:  ${cheap_vol:,.2f} ({100*cheap_vol/total_volume:.1f}%)")
lines.append(f"Volume in COSTLIER buckets: ${costly_vol:,.2f} ({100*costly_vol/total_volume:.1f}%)")

# ===== SECTION 4: MAKER REBATE VALUE =====
h("SECTION 4: MAKER REBATE VALUE")
lines.append(f"Assumptions:")
lines.append(f"  Maker fill rate:       {MAKER_FILL_RATE*100:.0f}% of volume executed as maker")
lines.append(f"  Maker rebate (Crypto): {MAKER_REBATE_SHARE_CRYPTO*100:.0f}% of taker fees on maker-filled orders")
lines.append(f"  Average price used:    {avg_p:.4f}")
lines.append(f"  V2 Crypto fee at avg p: {V2_FEE_RATES['Crypto']*avg_p*(1-avg_p)*100:.4f}%")
lines.append("")
lines.append(f"Per $100 of total volume:")
lines.append(f"  Taker portion (70%):    ${taker_vol_frac*100:.0f}")
lines.append(f"  Maker portion (30%):    ${maker_vol_frac*100:.0f}")
lines.append(f"  Taker fees paid:        ${taker_fees_paid:.4f}")
lines.append(f"  Taker fees on maker fills: ${taker_fees_on_maker_portion:.4f}")
lines.append(f"  Maker rebate earned:    ${maker_rebate:.4f}")
lines.append(f"  Net fee (taker - rebate): ${net_fees_with_maker_strategy:.4f}")
lines.append("")
lines.append(f"Comparison per $100 volume:")
lines.append(f"  Old flat fee (all taker):        ${all_taker_fees_old:.4f}")
lines.append(f"  V2 Crypto (all taker):           ${all_taker_fees_v2:.4f}")
lines.append(f"  V2 Crypto (30% maker strategy):  ${net_fees_with_maker_strategy:.4f}")
lines.append(f"  Saving vs old flat fee:          ${net_saving_vs_old:+.4f}")
lines.append(f"  Saving vs V2 all-taker:          ${net_saving_vs_v2_taker:+.4f}")
lines.append("")
lines.append(f"Full dataset maker rebate (if 30% maker fills):")
lines.append(f"  Total V2 Crypto taker fees:      ${total_taker_fees_v2:,.2f}")
lines.append(f"  Maker rebate earned:             ${total_maker_rebate:,.2f}")
lines.append(f"  Net fees after rebate:           ${net_fee_with_rebate:,.2f}")
lines.append(f"  Rebate as % of total V2 fees:    {total_maker_rebate/total_taker_fees_v2*100:.2f}%")

# ===== SECTION 5: AUTO_BTC STRATEGY IMPACT =====
h("SECTION 5: IMPACT ON AUTO_BTC STRATEGY (Crypto Category)")
lines.append(f"All trades in this dataset are classified as Crypto (feeRate=0.072)")
lines.append("")
lines.append(f"Total trades analyzed:           {n_total:,}")
lines.append(f"Trades paying MORE under V2:     {n_more:,} ({pct_more:.1f}%)")
lines.append(f"Trades paying LESS under V2:     {n_less:,} ({pct_less:.1f}%)")
lines.append(f"Trades with equal fee:           {n_equal:,}")
lines.append("")
lines.append(f"Total OLD fees (historical):     ${total_old:,.2f}")
lines.append(f"Total V2 Crypto fees (hypothetical): ${total_crypto:,.2f}")
lines.append(f"Net fee delta (V2 minus Old):    ${net_impact_crypto:+,.2f}")
lines.append(f"Impact on AUTO_BTC P&L:          ${-net_impact_crypto:+,.2f} (negative = strategy pays more)")
lines.append("")

# Per-trade breakdown by impact
df["impact_category"] = pd.cut(df["diff_crypto"],
    bins=[-np.inf, -0.01, -0.001, 0.001, 0.01, np.inf],
    labels=["Saves >1c", "Saves 0.1-1c", "Neutral", "Costs 0.1-1c", "Costs >1c"])
impact_summary = df.groupby("impact_category", observed=True).agg(
    count=("size_usdc", "count"),
    total_diff=("diff_crypto", "sum"),
    avg_price=("price", "mean")
).reset_index()
lines.append("Impact breakdown per trade:")
lines.append(f"  {'Category':>15}  {'Count':>8}  {'Total Delta $':>14}  {'Avg Price':>10}")
lines.append("  " + "-" * 55)
for _, row in impact_summary.iterrows():
    lines.append(f"  {str(row['impact_category']):>15}  {row['count']:>8,}  {row['total_diff']:>14,.4f}  {row['avg_price']:>10.4f}")

# ===== SECTION 6: KELLY ENGINE UPDATE =====
h("SECTION 6: KELLY_ENGINE.PY — RECOMMENDED FEE RATE UPDATE")
lines.append(f"Current kelly_engine.py:  _TAKER_FEE = 0.020  (old flat rate)")
lines.append("")
lines.append(f"V2 Crypto fee is price-dependent: fee_rate = 0.072 × p × (1-p)")
lines.append("")
lines.append(f"Volume-weighted average effective fee rate (full dataset):")
lines.append(f"  _TAKER_FEE (vol-weighted) = {vol_weighted_rate:.6f}  ({vol_weighted_rate*100:.4f}%)")
lines.append("")
lines.append(f"Volume-weighted average for p in [0.3, 0.7] (typical BTC range):")
lines.append(f"  _TAKER_FEE (BTC range)    = {vw_rate_btc_range:.6f}  ({vw_rate_btc_range*100:.4f}%)")
lines.append("")
lines.append(f"Fee at specific prices (Crypto):")
lines.append(f"  p=0.50 (max):  {fee_at_50:.6f}  ({fee_at_50*100:.4f}%)")
lines.append(f"  p=0.40/0.60:   {fee_at_40:.6f}  ({fee_at_40*100:.4f}%)")
lines.append(f"  p=0.30/0.70:   {fee_at_30:.6f}  ({fee_at_30*100:.4f}%)")
lines.append(f"  p=0.20/0.80:   {fee_at_20:.6f}  ({fee_at_20*100:.4f}%)")
lines.append(f"  p=0.10/0.90:   {fee_at_10:.6f}  ({fee_at_10*100:.4f}%)")
lines.append("")
lines.append(f"RECOMMENDATION:")
lines.append(f"  Option A — Static conservative: _TAKER_FEE = {fee_at_50:.4f}  (worst case at p=0.5)")
lines.append(f"  Option B — Volume-weighted avg: _TAKER_FEE = {vol_weighted_rate:.4f}  (realistic average)")
lines.append(f"  Option C — Dynamic (BEST):      fee = 0.072 * p * (1-p)  (per-trade calculation)")
lines.append("")
lines.append(f"  Conservative rounded-up:        _TAKER_FEE = {kelly_recommended:.4f}")
lines.append("")
lines.append(f"  Code change for kelly_engine.py:")
lines.append(f"    OLD: _TAKER_FEE = 0.020")
lines.append(f"    NEW: def taker_fee(p: float) -> float:")
lines.append(f"             return 0.072 * p * (1 - p)  # CLOB v2 Crypto")
lines.append(f"    OR:  _TAKER_FEE = {fee_at_50:.4f}  # conservative static (max at p=0.5)")
lines.append(f"    OR:  _TAKER_FEE = {vol_weighted_rate:.4f}  # vol-weighted avg from backtest")
lines.append("")
lines.append(f"KEY INSIGHT: For BTC markets near p=0.5, V2 fee ({fee_at_50*100:.3f}%) is LOWER")
if p_break_lo is not None:
    lines.append(f"than old fee (2.000%). But for extreme prices (p<{p_break_lo:.3f} or p>{p_break_hi:.3f}),")
    lines.append(f"V2 fee EXCEEDS old fee — making those trades even more expensive under V2.")
else:
    lines.append("than old fee (2.000%) at all price points (no real crossover found).")

# ===== SUMMARY =====
h("EXECUTIVE SUMMARY")
lines.append(f"Dataset: {n_total:,} BTC/Crypto Polymarket trades, ${total_volume:,.0f} total volume")
lines.append("")
lines.append(f"1. OVERALL FEE IMPACT (Crypto category, feeRate=0.072):")
lines.append(f"   Old total fees: ${total_old:,.2f}")
lines.append(f"   V2 total fees:  ${total_crypto:,.2f}")
lines.append(f"   Net change:     ${net_impact_crypto:+,.2f} ({'HIGHER' if net_impact_crypto > 0 else 'LOWER'} under V2)")
lines.append("")
lines.append(f"2. BREAKEVEN PRICES:")
if p_break_lo:
    lines.append(f"   V2 Crypto is CHEAPER than old for p < {p_break_lo:.4f} or p > {p_break_hi:.4f}")
    lines.append(f"   V2 Crypto is COSTLIER than old for {p_break_lo:.4f} < p < {p_break_hi:.4f}")
lines.append("")
lines.append(f"3. AUTO_BTC IMPACT:")
lines.append(f"   {pct_more:.1f}% of trades would pay MORE under V2")
lines.append(f"   {pct_less:.1f}% of trades would pay LESS under V2")
lines.append(f"   Net P&L impact: ${-net_impact_crypto:+,.2f}")
lines.append("")
lines.append(f"4. MAKER STRATEGY VALUE (per $100 volume):")
lines.append(f"   Net fees with 30% maker fills: ${net_fees_with_maker_strategy:.4f}")
lines.append(f"   Saving vs old 2% flat fee:     ${net_saving_vs_old:+.4f}")
lines.append("")
lines.append(f"5. KELLY ENGINE RECOMMENDATION:")
lines.append(f"   Use dynamic fee: 0.072 × p × (1-p)")
lines.append(f"   Or static conservative: _TAKER_FEE = {fee_at_50:.4f}")
lines.append(f"   Or vol-weighted avg: _TAKER_FEE = {vol_weighted_rate:.4f}")

output = "\n".join(lines)

with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
    f.write(output)

print(output)
print(f"\n\nResults written to: {OUTPUT_FILE}")
