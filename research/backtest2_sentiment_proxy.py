"""
Backtest 2: Price-based Sentiment Proxy (BettaFish proxy)
Does crowd momentum (many small trades in same direction) predict outcome?

Key insight from data exploration:
- maker_asset_id = '0' means USDC collateral (buying outcome tokens)
- taker_asset_id = outcome token being purchased
- price = maker_amount/taker_amount = cents per token (0-1 range)
- Tokens priced >0.5 = YES side, <0.5 = NO side
"""

import sys
sys.stdout.reconfigure(encoding="utf-8")
import numpy as np
import pandas as pd
import warnings
warnings.filterwarnings("ignore")

OUTPUT_PATH = "D:/claude/polybot/research/backtest_sentiment_proxy.txt"
output = []

def log(msg=""):
    print(msg)
    output.append(str(msg))

log("=" * 60)
log("BACKTEST 2: Price-based Sentiment Proxy (BettaFish proxy)")
log("=" * 60)

# ── 1. Load and filter to USDC buy trades ─────────────────────
log("\n[1] Loading parquet and filtering to buy trades...")
df = pd.read_parquet("D:/claude/polybot/research/btc_updown_raw_trades.parquet")
log(f"    Total trades: {len(df):,}")

# Focus on USDC buys (maker_asset_id=0 = USDC collateral)
buys = df[df["maker_asset_id"] == "0"].copy()
log(f"    USDC buy trades: {len(buys):,} ({len(buys)/len(df)*100:.1f}% of all trades)")

buys["trade_size_usdc"] = buys["maker_amount"] / 1e6  # USDC paid
buys["price"] = buys["maker_amount"] / buys["taker_amount"].replace(0, np.nan)  # $/token
buys = buys[buys["price"].notna() & (buys["price"] > 0.001) & (buys["price"] < 1.0)].copy()
log(f"    After price filter (0.001-1.0): {len(buys):,} trades")

# YES = price > 0.5, NO = price <= 0.5
buys["is_yes_buy"] = (buys["price"] > 0.5).astype(float)
log(f"    YES buys (price>0.5): {buys['is_yes_buy'].mean()*100:.1f}%")

# ── 2. Determine market resolution ────────────────────────────
log("\n[2] Determining market resolution per token...")

# Resolution proxy: token that ends at highest price wins.
# Use last trade price per token as resolution proxy.
# Higher final price = market believes this is the winner.
block_min = buys["block_number"].min()
buys["block_offset"] = buys["block_number"] - block_min

# Get the last (max block) trade price per token
last_price = (
    buys.sort_values("block_number")
    .groupby("taker_asset_id")
    .agg(
        last_price=("price", "last"),
        first_price=("price", "first"),
        total_volume_usdc=("trade_size_usdc", "sum"),
        n_trades=("price", "count"),
    )
    .reset_index()
)

# We need to pair YES and NO tokens.
# Strategy: each token_id pair where price_YES + price_NO ≈ 1.0 are complementary.
# Since we only have taker_asset_ids (one side), use last price directly.
# Tokens with last_price > 0.5 = won (resolved YES)
# Tokens with last_price < 0.5 = lost (resolved NO)
last_price["resolved_yes"] = (last_price["last_price"] > 0.5).astype(float)

# For tokens near 0.5, use volume as tiebreaker
near_50 = (last_price["last_price"] >= 0.45) & (last_price["last_price"] <= 0.55)
log(f"    Tokens near 50c (ambiguous): {near_50.sum():,} / {len(last_price):,}")
log(f"    Tokens resolved YES (last price >0.5): {(last_price['last_price'] > 0.5).sum():,}")
log(f"    Tokens resolved NO  (last price <0.5): {(last_price['last_price'] < 0.5).sum():,}")

# Merge resolution back
buys = buys.merge(
    last_price[["taker_asset_id", "resolved_yes", "last_price"]],
    on="taker_asset_id", how="left"
)

overall_yes_rate = buys["resolved_yes"].mean()
log(f"    Overall YES resolution rate: {overall_yes_rate:.4f} ({overall_yes_rate*100:.2f}%)")

# ── 3. Time windows ───────────────────────────────────────────
log("\n[3] Creating 15-minute windows (block-based)...")

BLOCKS_PER_15M = 450   # ~2s/block * 450 = 900s = 15min
buys["window_15m"] = buys["block_offset"] // BLOCKS_PER_15M

log(f"    Total 15-min windows: {buys['window_15m'].nunique()}")
log(f"    Avg trades per window: {len(buys) / buys['window_15m'].nunique():.1f}")

# ── 4. Compute sentiment per window ───────────────────────────
log("\n[4] Computing sentiment (YES volume fraction) per 15-min window...")

def compute_window_sentiment(group):
    yes_vol = group[group["is_yes_buy"] == 1]["trade_size_usdc"].sum()
    no_vol  = group[group["is_yes_buy"] == 0]["trade_size_usdc"].sum()
    total = yes_vol + no_vol
    if total < 1.0:  # skip micro windows
        return None
    sentiment = yes_vol / total
    n_trades = len(group)
    avg_resolved_yes = group["resolved_yes"].mean()
    return {
        "sentiment": sentiment,
        "yes_vol": yes_vol,
        "no_vol": no_vol,
        "total_vol": total,
        "n_trades": n_trades,
        "resolved_yes": avg_resolved_yes,
    }

log("    Aggregating by window (this may take a moment)...")
window_rows = []
for window_id, grp in buys.groupby("window_15m"):
    result = compute_window_sentiment(grp)
    if result is not None:
        result["window_15m"] = window_id
        window_rows.append(result)

wdf = pd.DataFrame(window_rows).sort_values("window_15m").reset_index(drop=True)
log(f"    Valid windows computed: {len(wdf):,}")
log(f"    Sentiment stats: mean={wdf['sentiment'].mean():.3f}, std={wdf['sentiment'].std():.3f}")

# ── 5. Predict next window direction from current sentiment ───
log("\n[5] Next-window prediction accuracy by sentiment regime...")

wdf["next_sentiment"] = wdf["sentiment"].shift(-1)
wdf_pred = wdf.dropna(subset=["next_sentiment"]).copy()

# Direction: does sentiment > 0.5 predict next window sentiment > 0.5?
wdf_pred["bullish_call"] = (wdf_pred["sentiment"] > 0.5).astype(float)
wdf_pred["next_bullish"] = (wdf_pred["next_sentiment"] > 0.5).astype(float)
wdf_pred["correct"] = (wdf_pred["bullish_call"] == wdf_pred["next_bullish"]).astype(float)

# Overall momentum accuracy
overall_momentum_acc = wdf_pred["correct"].mean()
log(f"    Overall momentum accuracy: {overall_momentum_acc:.4f} ({overall_momentum_acc*100:.2f}%)")

# By sentiment regime
for label, cond in [
    ("Strong Bullish (>0.65)", wdf_pred["sentiment"] > 0.65),
    ("Strong Bearish (<0.35)", wdf_pred["sentiment"] < 0.35),
    ("Neutral (0.35-0.65)",    (wdf_pred["sentiment"] >= 0.35) & (wdf_pred["sentiment"] <= 0.65)),
]:
    subset = wdf_pred[cond]
    if len(subset) == 0:
        log(f"    {label}: no data")
        continue
    n = len(subset)
    acc = subset["correct"].mean()
    avg_next_sent = subset["next_sentiment"].mean()
    log(f"    {label}: n={n}, acc={acc:.4f} ({acc*100:.2f}%), avg_next_sentiment={avg_next_sent:.3f}")

# ── 6. Sentiment -> YES resolution rate ───────────────────────
log("\n[6] Does strong bullish sentiment predict YES resolution?")

log(f"    Overall YES rate in dataset: {wdf['resolved_yes'].mean():.4f} ({wdf['resolved_yes'].mean()*100:.2f}%)")

for label, cond in [
    ("Very Bullish >0.80", wdf["sentiment"] > 0.80),
    ("Bullish    >0.65", wdf["sentiment"] > 0.65),
    ("Mild Bull 0.55-0.65", (wdf["sentiment"] > 0.55) & (wdf["sentiment"] <= 0.65)),
    ("Neutral 0.45-0.55", (wdf["sentiment"] >= 0.45) & (wdf["sentiment"] <= 0.55)),
    ("Mild Bear 0.35-0.45", (wdf["sentiment"] >= 0.35) & (wdf["sentiment"] < 0.45)),
    ("Bearish    <0.35", wdf["sentiment"] < 0.35),
    ("Very Bearish <0.20", wdf["sentiment"] < 0.20),
]:
    subset = wdf[cond]
    if len(subset) == 0:
        continue
    yes_rate = subset["resolved_yes"].mean()
    n = len(subset)
    coverage = n / len(wdf) * 100
    log(f"    {label}: n={n} ({coverage:.1f}%), YES_rate={yes_rate:.4f} ({yes_rate*100:.2f}%)")

# ── 7. Volume-weighted sentiment ──────────────────────────────
log("\n[7] Volume-weighted: does high-volume sentiment signal have more power?")

wdf["high_vol"] = wdf["total_vol"] > wdf["total_vol"].median()

for label, vol_mask in [("High volume", wdf["high_vol"]), ("Low volume", ~wdf["high_vol"])]:
    for sent_label, sent_cond_fn in [
        ("Bullish>0.65", lambda d: d["sentiment"] > 0.65),
        ("Bearish<0.35", lambda d: d["sentiment"] < 0.35),
    ]:
        subset = wdf[vol_mask & sent_cond_fn(wdf)]
        if len(subset) == 0:
            continue
        yes_rate = subset["resolved_yes"].mean()
        n = len(subset)
        log(f"    {label} + {sent_label}: n={n}, YES_rate={yes_rate:.4f} ({yes_rate*100:.2f}%)")

# ── 8. Autocorrelation of sentiment ───────────────────────────
log("\n[8] Sentiment autocorrelation (does today predict tomorrow?)")
for lag in [1, 2, 4, 8]:
    corr = wdf["sentiment"].autocorr(lag=lag)
    log(f"    Lag {lag:2d} windows ({lag*15} min): autocorr = {corr:.4f}")

# ── 9. Summary ────────────────────────────────────────────────
log("\n[9] Summary:")
log(f"    Dataset: {len(buys):,} USDC buy trades, {len(wdf):,} 15-min windows")
log(f"    Strong bullish windows (>0.65): {(wdf['sentiment'] > 0.65).sum():,} ({(wdf['sentiment'] > 0.65).mean()*100:.1f}%)")
log(f"    Strong bearish windows (<0.35): {(wdf['sentiment'] < 0.35).sum():,} ({(wdf['sentiment'] < 0.35).mean()*100:.1f}%)")
log(f"    Momentum accuracy (all windows): {overall_momentum_acc:.4f} ({overall_momentum_acc*100:.2f}%)")

bullish_yes = wdf[wdf["sentiment"] > 0.65]["resolved_yes"].mean() if (wdf["sentiment"] > 0.65).any() else 0
bearish_yes = wdf[wdf["sentiment"] < 0.35]["resolved_yes"].mean() if (wdf["sentiment"] < 0.35).any() else 0
base_yes = wdf["resolved_yes"].mean()

log(f"    YES rate when bullish>0.65: {bullish_yes:.4f} vs baseline {base_yes:.4f} (lift: {bullish_yes-base_yes:+.4f})")
log(f"    YES rate when bearish<0.35: {bearish_yes:.4f} vs baseline {base_yes:.4f}")

if bullish_yes > base_yes + 0.03:
    log("    FINDING: Bullish sentiment (>0.65) has meaningful YES resolution uplift (>3pp)")
    log("    RECOMMENDATION: Use volume-imbalance sentiment as entry filter")
elif overall_momentum_acc > 0.55:
    log("    FINDING: Momentum has predictive power for next-window direction")
    log("    RECOMMENDATION: Use sentiment momentum for short-term directional trades")
else:
    log("    FINDING: Sentiment signal is weak in this dataset")
    log("    RECOMMENDATION: Sentiment proxy alone insufficient; stack with other signals")

log("\n" + "=" * 60)
log("END BACKTEST 2")
log("=" * 60)

with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
    f.write("\n".join(output))

print(f"\nSaved to {OUTPUT_PATH}")
