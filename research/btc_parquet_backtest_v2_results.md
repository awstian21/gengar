# BTC Up/Down Parquet Backtest v2 — Results

**Script:** `research/btc_parquet_backtest_v2.py`
**Run date:** 2026-04-07

---

## Dataset Summary

| Item | Value |
|------|-------|
| Raw trades file | `research/btc_updown_raw_trades.parquet` |
| Total raw trades | 425,640 |
| Buy trades (USDC→token) | 358,663 |
| After price filter (0.01–0.99) | 358,536 |
| Block range | 76,562,231 – 77,461,880 |
| Fetched at | 2026-01-31 |
| Markets matched | 2,111 |
| Token sides matched | 4,222 |
| Market type | BTC Up/Down **15m only** |
| Date range | Sep 17 – Oct 9, 2025 |
| Total volume | ~$12.9M USDC |

---

## Key Schema Findings

- `maker_asset_id` is stored as a **string** (`'0'`, not integer `0`) — critical for filtering
- `timestamp` column is `None` for all rows — use `block_number` for ordering
- Market slug patterns: `btc-updown-15m-TIMESTAMP` and `btc-up-or-down-15m-TIMESTAMP` (both 15m)
- `outcome_prices = ["1","0"]` → Up won; `["0","1"]` → Down won

---

## 5m vs 15m Availability

| Timeframe | Markets in DB | In Trade Dataset |
|-----------|--------------|-----------------|
| 15m | 13,846 | **YES** — 2,111 matched markets |
| 5m | 11,444 | **NO** — 5m launched Dec 18, 2025; trades predated |

**All 358,536 buy trades are exclusively on 15m markets.**
5m market data requires a separate trade collection run covering Dec 2025–Jan 2026 blocks.

---

## Analysis 1 — All Trades by Entry Price Bucket

Fee model: 2% taker fee deducted from EV.

| Price Bucket | N Trades | WR% | Avg Price | EV/$ | Volume |
|-------------|---------|-----|-----------|------|--------|
| 0.01–0.10 | 28,593 | 6.4% | 0.0545 | +0.0080 | $60K |
| 0.10–0.20 | 23,629 | 16.5% | 0.1609 | +0.0006 | $134K |
| 0.20–0.30 | 29,293 | 25.4% | 0.2579 | -0.0088 | $277K |
| 0.30–0.35 | 15,745 | 32.8% | 0.3301 | -0.0085 | $180K |
| **0.35–0.40** | **16,234** | **39.2%** | **0.3813** | **+0.0034** | **$242K** |
| **0.40–0.45** | **19,575** | **44.5%** | **0.4322** | **+0.0038** | **$332K** |
| 0.45–0.50 | 48,114 | 48.3% | 0.4843 | -0.0113 | $6.6M |
| 0.50–0.55 | 29,870 | 53.2% | 0.5257 | -0.0046 | $642K |
| 0.55–0.60 | 17,839 | 58.3% | 0.5797 | -0.0087 | $439K |
| 0.60–0.62 | 5,051 | 61.1% | 0.6147 | -0.0164 | $112K |
| 0.62–0.65 | 9,311 | 64.4% | 0.6398 | -0.0085 | $240K |
| **0.65–0.70** | **15,947** | **70.0%** | **0.6806** | **+0.0061** | **$423K** |
| 0.70–0.80 | 29,066 | 77.1% | 0.7556 | +0.0004 | $793K |
| 0.80–0.90 | 23,743 | 86.1% | 0.8584 | -0.0148 | $788K |
| 0.90–0.99 | 35,582 | 97.0% | 0.9662 | -0.0158 | $1.6M |

---

## Analysis 2 — Per-Market-Side by End-of-Market VWAP

Each row = 1 token side. VWAP = volume-weighted avg price across all trades on that side.

| VWAP Bucket | N Sides | WR% | VWAP | EV | Volume |
|------------|---------|-----|------|----|--------|
| 0.01–0.20 | 21 | 0.0% | 0.167 | -0.170 | $7.9K |
| 0.20–0.30 | 187 | 1.1% | 0.258 | -0.253 | $101K |
| 0.30–0.35 | 216 | 0.5% | 0.327 | -0.329 | $122K |
| 0.35–0.40 | 284 | 1.4% | 0.376 | -0.369 | $205K |
| 0.40–0.45 | 318 | 5.0% | 0.427 | -0.385 | $315K |
| 0.45–0.50 | 563 | 6.0% | 0.490 | -0.440 | $2.9M |
| **0.50–0.55** | **450** | **47.1%** | **0.524** | **-0.063** | **$3.3M** |
| **0.55–0.60** | **300** | **58.7%** | **0.569** | **+0.006** | **$1.4M** |
| 0.60–0.62 | 99 | 61.6% | 0.610 | -0.006 | $307K |
| **0.62–0.65** | **166** | **69.3%** | **0.634** | **+0.046** | **$391K** |
| **0.65–0.70** | **282** | **83.0%** | **0.675** | **+0.141** | **$721K** |
| **0.70–0.80** | **671** | **90.8%** | **0.752** | **+0.140** | **$1.5M** |
| **0.80–0.99** | **665** | **97.3%** | **0.862** | **+0.094** | **$1.5M** |

**Interpretation:** The VWAP here is the **end-of-market** consensus price — a hindsight measure.
Sides with VWAP > 0.55 won with high probability, but you don't know final VWAP until the market closes.

---

## Analysis 3 — Follow-Consensus Strategy (Look-Ahead Warning)

Bet the side with higher end-of-market VWAP in each market. **THIS USES LOOK-AHEAD BIAS — not a live strategy.**

| VWAP Threshold | N Markets | WR% | Avg VWAP | EV |
|---------------|-----------|-----|----------|----|
| >= 0.50 | 2,111 | 91.0% | 0.732 | +0.163 |
| >= 0.55 | 1,942 | 90.8% | 0.750 | +0.144 |
| >= 0.60 | 1,773 | 91.8% | 0.767 | +0.136 |
| >= 0.62 | 1,704 | 92.5% | 0.773 | +0.136 |
| >= 0.65 | 1,577 | 93.4% | 0.784 | +0.134 |
| >= 0.70 | 1,319 | 94.6% | 0.806 | +0.125 |

The high WR simply reflects: the market correctly priced the winning side higher. Not exploitable without a predictive signal.

---

## Requested Price Buckets

### BTC 15m markets:

| Bucket | N Trades | WR% | EV/$ | Notes |
|--------|---------|-----|------|-------|
| Price [0.35–0.45] | 35,809 | 42.1% | +0.4% | Marginally positive |
| Price [0.45–0.55] | 77,984 | 50.1% | -1.7% | Negative EV (house edge) |
| Price [0.55–0.62] | 22,890 | 58.9% | -1.8% | Negative despite high WR |

### BTC 5m markets:

**Not available.** 5m markets launched Dec 18, 2025. Trade dataset covers pre-5m blocks only.
To analyze 5m: collect CTF Exchange trades from blocks covering Dec 2025–Jan 2026 where `taker_asset_id` matches 5m market token IDs.

---

## VERDICT

### Timeframe
Only **15m markets** are present in `btc_updown_raw_trades.parquet` (2,111 markets, Sep 17 – Oct 9, 2025).
5m markets require a separate data collection targeting Dec 2025+ blocks.

### Edge Assessment
The BTC 15m market is **efficient** — entry price closely approximates true outcome probability. No exploitable edge is found from raw trade price alone:

- **0.35–0.45** range shows +0.4% EV — very small, likely within noise
- **0.45–0.55** (50/50 zone, 77K trades, bulk of volume) — negative EV after fee (-1.7%)
- **0.55–0.62** — negative EV despite >55% WR
- **0.62–0.70** — near breakeven (+0.1%), requires extremely high frequency to matter

### Recommendation
1. **Collect 5m trade data** — these shorter-duration markets may show different dynamics
2. **Look for opening-price signal** — entry in first 1-2 minutes before consensus forms
3. **Identify large trades** — whale buys at specific prices may have predictive value
4. **Cross-reference with BTC price data** — momentum signal at market open
5. The "follow consensus" strategy (91% WR) is only valid with hindsight; building a live proxy for early consensus momentum is the research direction.
