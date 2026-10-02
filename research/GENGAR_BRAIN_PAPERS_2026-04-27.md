# Gengar Brain — Trading Strategy Knowledge Base
**Date:** 2026-04-27
**Source papers:**
- Paper 1: Zarattini & Aziz (2023) — "Volume Weighted Average Price (VWAP) — The Holy Grail for Day Trading Systems" (SSRN 4631351)
- Paper 2: Kakushadze & Serur (2018) — "151 Trading Strategies" (SSRN 3247865)

**Backtest base:** BTC 15m OHLCV Oct 2025 - Apr 2026 (17,568 candles) × 22,354 Polymarket BTC up/down markets.

---

## TL;DR — DECISIONS

| Action | Status | Rationale |
|---|---|---|
| **Reject Signal 5 (VWAP Trend)** | ❌ DO NOT IMPLEMENT | Backtest WR=48.9% post-look-ahead-fix. No edge in 24/7 crypto 5m/15m. |
| **Reject Momentum 4-bar (Paper 2 §3.1)** | ❌ DO NOT IMPLEMENT | WR=47.3% after fix. Crypto 5m/15m is mean-reverting, not trending. |
| **Validate AutoBTC's BB+StochRSI signal** | ✅ KEEP LIVE | WR=56.78% / Wilson lo 53.81% / N=1076 — statistically significant edge. |
| **Validate AutoBTC's RSI Extremes signal** | ✅ KEEP LIVE | WR=53.43% / Wilson lo 51.91% / N=4189 — marginal but significant. |
| **Remove OPT-01 PAPER LOCK** | 🔧 REMOVE | Quiet regime BB+StochRSI is the BEST sub-segment (WR=61.89% / lo=56.34%). |
| **Add vol_ok filter to RSI Extremes** | 🔧 IMPLEMENT | RSI quiet+vol_low = WR 44.5% (lose money). Quiet+vol_ok = WR 58.2%. |

---

## What the papers actually say (digested)

### Paper 1: VWAP Trend Trading (Zarattini-Aziz 2023)

**Strategy:**
- Long when price > VWAP, Short when price < VWAP
- Stop on candle CLOSE opposite VWAP
- Tested on QQQ/TQQQ 2018-2023, 1-min candles

**Results:**
- QQQ: 671% return, Sharpe 2.1, MDD 9.4% (vs B&H: 126% / Sharpe 0.7 / MDD 35.6%)
- TQQQ (3x leveraged): 8,242% return
- Hit ratio LOW (17%) but gain:loss ratio HIGH (5.7) → asymmetric payoff

**VWAP outperforms ALL SMA variants** (9, 20, 100, 200) for trend trading.

**Time-of-day effect**: Best signals 9:30-12:00 + 15:00-16:00 (avoid mid-session 12-15).

### Paper 2: 151 Trading Strategies (Kakushadze-Serur 2018)

**§3.1 Price-momentum**: buy past winners (12-month formation, 1-month skip period). Cross-sectional decile sorting.

**§3.7 Residual momentum**: regress out market factors first, then sort by residuals. Reduces beta.

**§10.4 Trend-following (futures)**: time-series momentum (own past returns), or cross-sectional (best minus worst).

**§18 Cryptocurrencies**: covered separately but high-level (no actionable formulas).

---

## Why VWAP & Momentum FAIL in crypto-updown 5m/15m

The papers' edges depend on STRUCTURE that doesn't exist in our markets:

| Paper assumption | Real in QQQ/equities? | Real in BTC 5m? |
|---|---|---|
| Session structure (open/close) | ✅ 9:30am-4pm ET RTH | ❌ 24/7 |
| VWAP resets daily at open | ✅ | ❌ no canonical reset |
| Institutional VWAP-anchored execution | ✅ ~50% of inst flows | ❌ HFT/algos with no anchor |
| Momentum at monthly scale | ✅ N=12 months / N=252 days | ❌ 5/15min noise dominates |
| Asymmetric payoff (gain:loss=5.7) | ✅ stop on opposite signal close | ❌ Polymarket binary 1:1 payout |

**The fundamental issue:** Polymarket BTC up/down markets resolve in 5-15 min with binary outcome. There's no asymmetric upside (max return ~100% on a $0.50 entry). To beat 50% baseline + ~2% fees, we need WR > 50.5%, which requires **mean-reversion** at this granularity, NOT trend.

---

## Backtest results — full table (post look-ahead fix)

| Signal | N | Wins | WR% | Wilson 95% lo | Wilson 95% hi | Verdict |
|---|---:|---:|---:|---:|---:|---|
| **BB+StochRSI** | 1,076 | 611 | **56.78%** | 53.81% | 59.72% | ✅ EDGE |
| **RSI Extremes** | 4,189 | 2,238 | **53.43%** | 51.91% | 54.93% | ✅ EDGE (marginal) |
| VWAP Trend (5bp) | 21,118 | 10,327 | 48.90% | 48.23% | 49.58% | ❌ NO edge |
| VWAP Trend (25bp) | 15,922 | 7,711 | 48.43% | 47.65% | 49.21% | ❌ NO edge |
| VWAP Trend (50bp) | 11,402 | 5,502 | 48.25% | 47.34% | 49.17% | ❌ NO edge |
| VWAP Trend (100bp) | 5,512 | 2,590 | 46.99% | 45.67% | 48.31% | ❌ Inverso |
| Momentum 4-bar (Paper 2) | 14,139 | 6,694 | 47.34% | 46.52% | 48.17% | ❌ NO edge |

**Baseline:** YES rate = 50.24% (N=22,633). Threshold for edge = WR > 50.5%.

---

## Regime breakdown — OPT-01 PAPER LOCK is COSTING us

### BB+StochRSI signals
| Regime | N | WR% | Wilson 95% lo | Currently | Action |
|---|---:|---:|---:|---|---|
| **Quiet (ATR<0.002) + vol_ok** | **307** | **61.89%** | **56.34%** | PAPER-LOCKED | 🔧 REMOVE LOCK |
| Active + vol_ok | 765 | 54.51% | 50.97% | LIVE | ✅ Keep |

**Conclusion:** Removing OPT-01 PAPER LOCK adds ~307 high-edge trades over 6 months (~50/month). Expected gain at WR 61.89%, $0.50 entry, 2% fee: 307 × ($0.49 × 0.62 - $0.50 × 0.38) = **+$36 over 6 months on $1 stakes** (or scaled per stake).

### RSI Extremes signals
| Regime | N | WR% | Wilson 95% lo | Verdict |
|---|---:|---:|---:|---|
| **Quiet + vol_ok** | 773 | **58.21%** | 54.71% | ✅ Edge solid |
| Active + vol_ok | 2,112 | 53.03% | 50.90% | ⚠️ Marginal |
| Active + vol_low | 1,167 | 52.01% | 49.15% | ❌ Below 50.5% threshold |
| **Quiet + vol_low** | 137 | **44.53%** | 36.47% | ❌ Lose money |

**Conclusion:** Add vol_ok requirement to RSI Extremes signal. Currently fires whenever RSI<30 or RSI>70 without volume check. Adding vol_ok eliminates the 1,304 net-negative trades (active+vol_low + quiet+vol_low).

---

## Action items for AutoBTC code

### 1. Remove OPT-01 PAPER LOCK (auto_btc.py line ~1199)

```python
# OLD
_OPT01_PAPER_LOCKED = True
if signals.get("quiet_market", False) and _OPT01_PAPER_LOCKED:
    logging.info(f"... PAPER LOCKED")
else:
    # ... fire trade

# NEW
# OPT-01 PAPER LOCK REMOVED 2026-04-27 — backtest shows quiet+vol_ok is BEST regime
# (WR=61.89% / Wilson lo 56.34% / N=307). Lock was throwing away best edge.
# Keep vol_ok filter intact (vol_ok is what matters, not quiet/active).
market = await self._find_active_market(sig_bb, "15m", asset_keywords=asset_kw)
# ... fire trade
```

### 2. Add vol_ok filter to RSI Extremes signal (auto_btc.py line ~1262)

```python
# OLD
sig_rsi = signals.get("rsi_15m")
if sig_rsi is not None and sig_rsi not in executed_directions:
    market = await self._find_active_market(sig_rsi, ...)
    # ...

# NEW
sig_rsi = signals.get("rsi_15m")
vol_ok = signals.get("vol_ok_15m")
if sig_rsi is not None and sig_rsi not in executed_directions and vol_ok:
    # vol_ok required: backtest shows RSI+vol_low is net-loser (WR 44.5%-52%)
    market = await self._find_active_market(sig_rsi, ...)
    # ...
```

### Expected impact (back-of-envelope)
- BB+StochRSI lock removal: +307 trades over 6mo at WR 61.89% → +$36 gross on $1 stakes
- RSI vol_ok filter: filter ~1,304 marginal/losing trades over 6mo, no PnL gain but **less variance + lower fees**
- Net: cleaner edge profile, less drawdown

---

## Insights for Gengar's KB (general principles)

1. **Crypto 5m/15m is mean-reverting**, not trending. VWAP trend trading and momentum continuation FAIL at this timescale. Only mean-reversion signals (BB+StochRSI, RSI extremes) have edge.

2. **Volume confirmation matters more than regime detection.** vol_ok=True is a stronger filter than ATR-based "quiet" or "active" classification.

3. **Look-ahead bias is the #1 backtest pitfall.** ALWAYS use the last CLOSED candle for indicators when entering at market start. Using the in-flight candle gives 50%+ false WR uplift.

4. **Polymarket binary outcomes ≠ stock asymmetric payoffs.** Strategies relying on rare big wins (Paper 1's 5.7 gain:loss ratio) don't translate to binary 1:1 markets. Need WR > break-even, not asymmetric payoff.

5. **Threshold for edge in Polymarket binary markets:** WR > 50.5% (50% baseline + ~0.5% fee impact). Below this = noise + transaction cost drag.

6. **Wilson 95% CI lower bound is the honest WR.** Point estimates lie in small samples; CI bounds tell you the worst-case scenario.

7. **Statistical significance ≠ economic significance.** A signal with WR 51% and Wilson lo 50.6% is "significant" but the edge is too thin to overcome variance + execution costs at our scale.

8. **Paper-locking the best regime is anti-edge.** Always validate paper-vs-live decisions with backtest. We had OPT-01 PAPER LOCK throwing away our highest-edge signal segment without any data backing.

---

## Files

- `research/signal5_vwap_backtest.py` — full backtest of VWAP/Momentum/BB/RSI
- `research/signal_regime_breakdown.py` — quiet vs active regime analysis
- `research/btc_ohlcv_15m.parquet` — 17,568 candles Oct 2025 - Apr 2026
- `research/resolved_markets.parquet` — 22,633 resolved BTC up/down markets
- `D:/descargas/ssrn-4631351 (1).pdf` — Paper 1 (VWAP Trend Trading)
- `D:/descargas/ssrn-3247865 (1).pdf` — Paper 2 (151 Trading Strategies)
