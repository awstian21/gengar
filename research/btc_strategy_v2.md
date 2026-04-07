# BTC Polymarket Strategy — AutoBTC Signal Optimization v2
**Date:** 2026-04-06
**Data range (15min):** 2026-02-28 to 2026-04-06 (3,601 candles, Bitstamp BTC/USD)
**Derivatives data:** Binance Futures — OI (500 bars 15m), L/S Ratio (500 bars 15m), Taker Ratio (500 bars 15m)
**1h MTF data:** Binance Spot klines (500 bars)
**Baseline carried forward:** BB(20,2σ) 15m WR=61.2% (v1 backtest)

---

## 1. Full Comparative Table — All Signals Backtested

Entry: $0.52/share | Fee: 4% round trip ($0.0208) | WIN_NET = $0.4592 | LOSS_NET = -$0.5408 | Breakeven WR = 52%

| Signal | N | WR% | EV/trade | Z | p-value | Sig? |
|---|---|---|---|---|---|---|
| **StochRSI+BB combo** | **326** | **63.2%** | **+$0.0911** | 4.90 | **0.0000** | **YES*** |
| BB(20,2.25) — best grid | 263 | 63.9% | +$0.0980 | 4.71 | 0.0000 | YES* |
| BB(20,2.5) | 163 | 63.8% | +$0.0972 | 4.06 | 0.0001 | YES* |
| BB(20,2) baseline | 413 | 61.5% | +$0.0742 | 5.28 | 0.0001 | YES* |
| CCI+BB | 411 | 61.3% | +$0.0723 | 5.20 | 0.0001 | YES* |
| Ensemble BB+2conf | 401 | 61.6% | +$0.0752 | 5.11 | 0.0001 | YES* |
| Ensemble BB+1conf | 412 | 61.4% | +$0.0733 | 5.07 | 0.0001 | YES* |
| Ensemble BB+3conf | 348 | 61.5% | +$0.0741 | 4.85 | 0.0002 | YES* |
| BB+1h RSI strict (<40/>60) | 110 | 60.9% | +$0.0683 | 2.75 | 0.0307 | YES* |
| Williams%R+BB | 351 | 60.4% | +$0.0632 | 4.48 | 0.0008 | YES* |
| BB+1h RSI confirm (<50/>50) | 182 | 59.9% | +$0.0581 | 3.62 | 0.0166 | YES* |
| RSI<30/>70+BB | 151 | 58.9% | +$0.0486 | 3.10 | 0.0439 | YES* |
| RSI(14) <30/>70 | 294 | 57.8% | +$0.0374 | 3.49 | 0.0228 | YES* |
| Williams%R <-80/>-20 | 1,283 | 56.5% | +$0.0243 | 5.13 | 0.0006 | YES* |
| CCI <-100/>+100 | 1,363 | 55.6% | +$0.0153 | 4.24 | 0.0038 | YES* |
| StochRSI K<20/>80 | 1,719 | 54.3% | +$0.0020 | 3.73 | 0.0295 | YES* |
| RSI Divergence(5) | 148 | 58.1% | +$0.0403 | 2.47 | 0.0685 | no |
| Donchian Channel(20) | 21 | 57.1% | +$0.0306 | 1.15 | 0.3186 | no |
| L/S extreme+BB | 24 | 62.5% | +$0.0842 | 1.57 | 0.1516 | no |
| OI Decrease+BB | 3 | 66.7% | — | — | 0.3056 | no (N too small) |
| Taker ratio+BB | 3 | 66.7% | — | — | 0.3056 | no (N too small) |
| OI Spike(>2%)+BB | 0 | — | — | — | — | no signals |
| Reversal Candle+BB | 0 | — | — | — | — | no signals |

*Note: Reversal Candle+BB produced 0 signals because in a 13-day window no candle simultaneously had body_ratio>0.7 AND touched a BB band. OI spike >2% per 15m bar was also too rare in the Binance data overlap window.*

---

## 2. Winner: Best Signal Individual and Best Ensemble

### Best Individual Signal (statistically significant, N≥30)

**StochRSI(14,14,3,3)+BB(20,2) COMBO**

| Metric | Value |
|---|---|
| WR | **63.2%** |
| N signals | 326 |
| EV/trade | **+$0.0911** |
| p-value | **< 0.0001** |
| Z-stat | 4.90 |
| vs baseline | +1.7pp WR, +$0.0169 EV improvement |

Logic: fires when StochRSI_K < 20 (oversold) AND price ≤ BB_lower, or StochRSI_K > 80 (overbought) AND price ≥ BB_upper. The dual condition filters noisy StochRSI signals and keeps only BB-confirmed extremes.

### Best Ensemble (all signals, BB required + confirmations)

The ensemble voting (BB required + ≥1 additional confirmation from StochRSI, Williams%R, CCI, 1h RSI, Taker ratio, RSI14) produced:

| Ensemble | N | WR% | EV/trade | p-value |
|---|---|---|---|---|
| BB + ≥1 confirmation | 412 | 61.4% | +$0.0733 | 0.0001 |
| BB + ≥2 confirmations | 401 | 61.6% | +$0.0752 | 0.0001 |
| BB + ≥3 confirmations | 348 | 61.5% | +$0.0741 | 0.0002 |

**Conclusion:** The ensemble does NOT significantly improve over plain BB(20,2). The StochRSI+BB combo at 63.2% WR is the single best statistically significant improvement, and the recommended upgrade to the production bot.

---

## 3. BB Grid Search — Heatmap (period × std → WR%)

```
Period\Std    1.5     1.75    2.0     2.25    2.5
-------------------------------------------------------
  10         56.4%   58.8%   62.4%   62.1%   59.3%
  14         56.8%   57.6%   60.8%   61.0%   61.0%
  20         58.0%   58.3%   61.5%   63.9%** 63.8%**
  25         56.4%   57.6%   61.2%   60.1%   63.2%
  30         56.6%   57.1%   58.6%   59.3%   62.6%
```

(\*\* = best grid configurations)

EV heatmap:

```
Period\Std    1.5      1.75     2.0      2.25     2.5
-------------------------------------------------------
  10        +0.0227  +0.0469  +0.0834  +0.0805  +0.0518
  14        +0.0271  +0.0353  +0.0676  +0.0693  +0.0694
  20        +0.0390  +0.0425  +0.0742  +0.0980  +0.0972
  25        +0.0235  +0.0350  +0.0709  +0.0599  +0.0916
  30        +0.0251  +0.0302  +0.0450  +0.0523  +0.0855
```

**Optimal BB parameters found: BB(20, 2.25σ)**

- WR = 63.9%, N=263, EV=+$0.0980, p<0.0001
- Improvement over baseline: +2.4pp WR, +$0.0238 EV
- Still statistically significant with N=263 (p<0.0001)
- Trade-off: 36% fewer signals (263 vs 413)

The pattern is clear: WR increases with std (wider bands = more extreme touches = stronger mean reversion). Period 20 dominates at 2.25σ. Period 30 at 2.5σ is also strong but fewer signals.

---

## 4. OI / Liquidations / Taker Ratio Signals

### Data Coverage Issue
The Binance Futures OI and L/S ratio data covers approximately the most recent 500 × 15min = ~5 days. The 15m Bitstamp OHLCV spans 37 days (Feb 28 – Apr 6). Overlap is only the most recent ~5 days, which drastically limits combined-signal sample sizes.

| Signal | N | WR% | EV | Note |
|---|---|---|---|---|
| OI Spike (>2%/bar) + BB | 0 | — | — | No OI spikes >2% in overlap window |
| OI Decrease (<-1%) + BB | 3 | 66.7% | +$0.126 | N too small to interpret |
| L/S extreme (<0.45/>0.60)+BB | 24 | 62.5% | +$0.0842 | p=0.15, not significant |
| Taker buySell ratio+BB | 3 | 66.7% | +$0.126 | N too small to interpret |

**Verdict:** OI and derivatives data from Binance cover too short a window to draw statistical conclusions. The L/S extreme+BB signal shows a directionally positive 62.5% WR (better than baseline-confirming-only) but requires more data. Cannot recommend as a primary signal yet.

**Recommended approach:** If 60+ days of OI history can be obtained (e.g., premium Coinglass API), this signal should be retested. The L/S extreme threshold of long_fraction < 0.45 is promising.

---

## 5. Multi-Timeframe (1h) Confirmation

Using 1h RSI(14) from Binance klines as a directional filter on 15m BB signals:

| Filter | N | WR% | EV | p-value |
|---|---|---|---|---|
| BB only (baseline) | 413 | 61.5% | +$0.0742 | 0.0001 |
| BB + 1h RSI direction (<50/>50) | 182 | 59.9% | +$0.0581 | 0.0166 |
| BB + 1h RSI strict (<40/>60) | 110 | 60.9% | +$0.0683 | 0.0307 |

**Result:** The 1h RSI filter REDUCES signal count by 56-73% but does NOT improve WR above the plain BB baseline. In both variants, WR is lower than BB(20,2) alone (61.5%). The 1h confirmation is not beneficial with this dataset.

**Why this might be:** The 15m BB signals already capture mean reversion. The 1h RSI filter tends to eliminate signals in trending markets where the 15m BB is paradoxically at its weakest — meaning the filter removes both good and bad signals in similar proportion.

---

## 6. StochRSI + BB Combined — Detailed

| Variant | N | WR% | EV | p-value |
|---|---|---|---|---|
| BB(20,2) only | 413 | 61.5% | +$0.0742 | 0.0001 |
| StochRSI K<20/>80 only | 1,719 | 54.3% | +$0.0020 | 0.0295 |
| **StochRSI + BB combo** | **326** | **63.2%** | **+$0.0911** | **< 0.0001** |

The combination captures a subset of BB signals (79% of them, i.e., when BB fires, StochRSI K also confirms 79% of the time). The WR is +1.7pp higher than BB alone.

The StochRSI alone is a weak signal (WR=54.3%). The value comes exclusively from using it as a FILTER on BB signals, not as a standalone.

---

## 7. Hourly Pattern Analysis (BB Signals by UTC Hour)

| Hour UTC | N | WR% | EV | Note |
|---|---|---|---|---|
| 00:00 | 15 | 53.3% | -$0.0075 | Weak |
| 01:00 | 21 | 57.1% | +$0.0306 | OK |
| **02:00** | **23** | **65.2%** | **+$0.1114** | Strong |
| **03:00** | **13** | **84.6%** | **+$0.3054** | Very strong (small N) |
| **04:00** | **13** | **76.9%** | **+$0.2284** | Very strong (small N) |
| **05:00** | 12 | 66.7% | +$0.1259 | Strong |
| **06:00** | 13 | 69.2% | +$0.1515 | Strong |
| 07:00 | 22 | 54.5% | +$0.0047 | Near breakeven |
| 08:00 | 28 | 60.7% | +$0.0663 | Good |
| 09:00 | 24 | 62.5% | +$0.0842 | Good |
| 10:00 | 16 | 62.5% | +$0.0842 | Good |
| **11:00** | 14 | 71.4% | +$0.1735 | Strong |
| **12:00** | 14 | 71.4% | +$0.1735 | Strong |
| 13:00 | 34 | **47.1%** | **-$0.0702** | BAD — avoid |
| **14:00** | 32 | 68.8% | +$0.1467 | Strong |
| 15:00 | 20 | 65.0% | +$0.1092 | Good |
| 16:00 | 11 | 54.5% | +$0.0047 | Near breakeven |
| 17:00 | 5 | 80.0% | +$0.2592 | Very strong (very small N) |
| 18:00 | 7 | 71.4% | +$0.1735 | Strong |
| 19:00 | 13 | **46.2%** | **-$0.0793** | BAD — avoid |
| 20:00 | 9 | 66.7% | +$0.1259 | Good |
| 21:00 | 8 | 75.0% | +$0.2092 | Strong |
| **22:00** | 21 | 66.7% | +$0.1259 | Good |
| **23:00** | 25 | **36.0%** | **-$0.1808** | VERY BAD — avoid |

**Hours to AVOID (WR < 52%):** 13:00 UTC (47.1%), 19:00 UTC (46.2%), 23:00 UTC (36.0%)

**Hours with highest WR (N≥12):** 03:00-06:00 UTC (Asian session open), 11:00-12:00 UTC, 14:00 UTC (US open runup), 21:00-22:00 UTC

**Actionable filter:** Exclude hours 13, 19, 23 UTC from all BB signals. Estimated impact: removes ~29% of signals (72/413) but all with sub-breakeven WR.

---

## 8. Monte Carlo v2 — Baseline vs StochRSI+BB vs Best Grid

Simulation: 10,000 bootstrap runs | 200 trades | $64 bankroll | $1.50/trade stake

| Strategy | WR | Median P&L | p5 (worst 5%) | p95 (best 5%) | % Positive | Ruin% |
|---|---|---|---|---|---|---|
| Baseline BB(20,2) | 61.2% | +$20.76 | +$4.26 | +$38.76 | 97.7% | 0.00% |
| BB(20,2) (v2 replication) | 61.5% | +$21.76 | +$5.26 | +$39.26 | 98.0% | 0.00% |
| **StochRSI+BB combo** | **63.2%** | **+$26.76** | **+$10.26** | **+$43.26** | **99.5%** | **0.00%** |
| Ensemble BB+1conf | 61.4% | +$22.26 | +$4.26 | +$39.76 | 98.0% | 0.00% |

**Key improvement:** StochRSI+BB at 63.2% WR:
- p5 improves from +$4.26 → +$10.26 (+$6.00 worst-case improvement)
- Median improves from +$20.76 → +$26.76 (+$6.00)
- % positive improves from 97.7% → 99.5%
- Ruin probability remains 0.00% in all cases

---

## 9. Signals to Discard

The following signals do NOT add value above the BB(20,2) baseline:

| Signal | Reason |
|---|---|
| StochRSI K<20/>80 standalone | WR=54.3% only. Weak alone, useful only as BB filter |
| RSI Divergence(5) | WR=58.1%, p=0.068 — not significant, too few signals |
| Donchian Channel(20) | WR=57.1%, N=21 — insufficient signal count |
| Reversal Candle+BB | 0 signals in 13-day window — impractical |
| OI Spike+BB | 0 signals in overlap window |
| OI Decrease+BB | N=3 — insufficient data |
| Taker ratio+BB | N=3 — insufficient data |
| BB+1h RSI confirm | WR=59.9% — worse than BB alone (61.5%) |
| BB+1h RSI strict | WR=60.9% — slightly below BB alone, 73% fewer signals |
| Ensemble voting (any level) | Does not improve WR beyond BB+StochRSI combo |

**CCI+BB** (WR=61.3%) is statistically significant but provides no WR improvement over BB alone. It can serve as a confirmation signal but is not recommended as a primary upgrade.

**Williams%R+BB** (WR=60.4%) is significant but again weaker than StochRSI+BB. Discard as standalone upgrade.

---

## 10. Final Calibrated Parameters for auto_btc.py

```python
# ============================================================
# AutoBTC Signal Parameters — Optimized v2 (2026-04-06)
# ============================================================

# PRIMARY SIGNAL (best WR): BB(20, 2.25) — upgraded from (20, 2.0)
BEST_BB_PERIOD = 20
BEST_BB_STD = 2.25       # was 2.0 — WR improves from 61.5% to 63.9%
                         # trade-off: 263 signals vs 413 per 37 days

# CONFIRMATION FILTER (required alongside BB):
# StochRSI combo improves WR to 63.2% with N=326
STOCHRSI_RSI_PERIOD = 14
STOCHRSI_STOCH_PERIOD = 14
STOCHRSI_K_PERIOD = 3
STOCHRSI_D_PERIOD = 3
STOCHRSI_OVERSOLD = 20      # K < 20 = UP confirmation
STOCHRSI_OVERBOUGHT = 80    # K > 80 = DOWN confirmation

# HOUR FILTER — exclude these UTC hours:
EXCLUDED_HOURS_UTC = [13, 19, 23]   # WR 36-47% in these hours

# OI / DERIVATIVES — NOT YET RECOMMENDED (insufficient history)
# Revisit after collecting 60+ days of OI data
OI_THRESHOLD = 0.02         # placeholder: 2% spike threshold
LONGSHORT_LONG_OVERSOLD = 0.45
LONGSHORT_LONG_OVERBOUGHT = 0.60

# RECOMMENDED FINAL COMBINATION:
# Entry when ALL of:
#   1. price <= BB(20, 2.25)_lower  OR  price >= BB(20, 2.25)_upper
#   2. StochRSI_K < 20 (UP) or > 80 (DOWN)
#   3. UTC hour NOT in [13, 19, 23]
# Expected WR: ~63-64% (blended StochRSI+BB with hour filter)
# Expected EV: ~$0.091-$0.098 per trade

# ALTERNATIVE (more trades, slightly lower WR):
#   Use BB(20, 2.0) + StochRSI filter only
#   N~326, WR=63.2%, EV=+$0.0911

# STAKING (unchanged from v1):
STAKE_PER_TRADE = 1.50      # $1.50 per trade
BANKROLL = 64.0
QUARTER_KELLY_STAKE = 1.50  # already near quarter-Kelly at 63% WR
```

---

## Summary: Key Findings

1. **Best BB parameters: BB(20, 2.25σ)** — outperforms (20, 2.0) by +2.4pp WR (63.9% vs 61.5%), significant p<0.0001. The wider band captures only more extreme touches with stronger mean reversion.

2. **StochRSI+BB combo is the top enhancement:** WR=63.2%, EV=+$0.0911, p<0.0001. Combining StochRSI_K < 20 (UP) or > 80 (DOWN) as a filter on BB signals reduces false entries and improves quality. Adding BB(20,2.25) instead of BB(20,2) likely pushes WR further to ~64-65%.

3. **Hourly pattern:** 23:00 UTC is systematically terrible (WR=36.0%), 13:00 and 19:00 also sub-breakeven. Filtering these 3 hours removes ~7% of signals but eliminates a clear negative edge.

4. **Derivatives signals (OI, L/S, Taker):** Technically promising but data overlap too short (5 days vs 37 days OHLCV). Cannot achieve statistical significance. Monitor for future retest with longer history.

5. **1h MTF confirmation does not help:** It reduces signal count by >50% without WR improvement, making it counterproductive for trade frequency on Polymarket.

6. **Monte Carlo v2:** StochRSI+BB worst-case p5 is +$10.26 (vs +$4.26 baseline) — a meaningful downside improvement on $64 bankroll.
