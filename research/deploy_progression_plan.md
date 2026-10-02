# LSE Motor A — Deploy Progression Plan

> Created: 2026-04-16
> Based on: 46 paper_buys resolved (72.1% WR, +19.7% ROI) + 358k historical backtest
> User directive: scale budget $10 → $20 if good WR confirmed in live

---

## Current state snapshot (2026-04-16 ~17:00 UTC)

```
Paper sniper:  PID 7020, 4h 26min runtime
Signals:       1478 total (UP dominant due to partial baseline bias)
Paper trades:  46 fired (filter-passed)
Resolved:      43 / 46
Wins:          31
Losses:        12
WR:            72.1%
P&L:           +$42.32 on $215 stake (+19.7%)
Direction mix: UP 27/DOWN 19 (more balanced than initial 7/7)
Best bucket:   [$0.70, $0.80) → 12/12 = 100% WR  
```

---

## Budget progression ladder

Each rung requires PASSING validation gate before advancing. Any gate failure → revert one rung.

### Rung 0 — Paper validation (current)

- **Budget:** $0 (paper only)
- **Target:** N ≥ 50 resolved papers, overall WR ≥ 65%, bucket [$0.70, $0.82] WR ≥ 75%
- **Current:** ✓ N=43, WR 72.1%, bucket [$0.70-0.80) 100% (12/12)
- **Gate to advance:** N ≥ 50 (need ~7 more) + bucket [$0.70, $0.82] sample N ≥ 15 with WR ≥ 75%

### Rung 1 — Micro-live starter

- **Budget:** $10.00 (user's target)
- **Stake:** $0.50 per trade
- **Max concurrent:** 2
- **Filter:** ask ∈ [0.70, 0.82] (strict — use historical edge zone)
- **Stop loss session:** -$2.00 (20% of budget)
- **Trades required:** 20 resolved in live
- **Gate to advance to Rung 2:**
  - Live WR ≥ 65% (some degradation from paper is expected)
  - Live EV/trade ≥ +$0.04 (vs paper +$0.98)
  - No slippage > 3% on entries
  - Zero order rejections unexplained

### Rung 2 — Standard live

- **Budget:** $10.00 (still)
- **Stake:** $1.00 per trade (user's original target)
- **Max concurrent:** 3
- **Filter:** ask ∈ [0.70, 0.82]
- **Stop loss session:** -$3.00 (30% of budget)
- **Trades required:** 30 resolved
- **Gate to advance to Rung 3:**
  - Live WR ≥ 70%
  - Live EV/trade ≥ +$0.12
  - Cumulative P&L positive over the 30 trades
  - No day with drawdown > 25%

### Rung 3 — Scale to $20 (user's scale-up directive)

- **Budget:** $20.00 (2x)
- **Stake:** $1.50 per trade (modest increase, proportional to budget)
- **Max concurrent:** 4
- **Filter:** ask ∈ [0.70, 0.82] — don't loosen filter when scaling
- **Stop loss session:** -$5.00 (25% of budget)
- **Trades required:** 30 resolved
- **Gate to advance to Rung 4:**
  - Live WR ≥ 70% (same bar)
  - Live EV/trade ≥ +$0.20
  - Motor C added in paper mode (parallel validation)

### Rung 4 — Scale to $40 with Motor C active

- **Budget Motor A:** $20
- **Budget Motor C:** $15 (paper-validated first)
- **Combined total:** $35
- **Trade max:** $2.00 Motor A, $0.50 Motor C

### Rung 5 — Full diversified deployment

- **Budget total:** $100+ across 4+ motors
- **Only when:** Rung 4 holds for 2 weeks

---

## When can I give you the ALERT to scale to $20?

The cron monitoring detects these events and will send a ready-to-paste deploy message when ALL Rung-2-to-3 criteria are met:

```
🟢 RUNG 3 CRITERIA MET — READY TO SCALE $10 → $20
────────────────────────────────────────────────
Live Motor A trades:   30 resolved
Live WR:               72%  (≥ 70% required) ✓
Live EV/trade:         $0.18 (≥ $0.12) ✓
Session drawdown max:  -$0.90 (< 25%) ✓
Days of operation:     7+ ✓

RECOMMENDED ACTION (you apply):
1. In engine/modules/lse_sniper.py or asymmetric_harvester.py config:
     BUDGET_TOTAL = 10.00  →  BUDGET_TOTAL = 20.00
     PAPER_STAKE / LIVE_STAKE = 1.00  →  1.50
2. Restart module:
     Stop-Process -Id <pid>; python scripts/lse_paper_sniper.py

MY MONITORING CONTINUES AT NEW SCALE:
- Kill switch if drawdown >$5 in first 24h
- WR warning if drops below 65% in next 20 trades
```

Important: I cannot apply the scaling myself (financial transactions are in the prohibited actions list per safety rules). But I CAN:
- Detect when criteria are met
- Produce the ready-to-paste config change
- Monitor post-scale drawdown
- Alert on degradation with kill recommendations

---

## Circuit breakers at every rung

### Degradation alerts (my job)

After scaling to any rung, if in the next 20 trades:
- WR drops below 60% → alert "consider revert to prior rung"
- WR drops below 50% → alert "CRITICAL: revert immediately"
- Drawdown > 50% of rung budget → alert "HALT trading session"

### Scale-down triggers

Revert one rung if:
- Weekly drawdown exceeds 20% of current budget
- WR over last 30 trades falls below 60%
- Any single day drawdown > 30%

### Scale-up acceleration (conservative)

No acceleration. Each rung minimum 20-30 trades. No skipping. "Moving fast" has destroyed more crypto accounts than "moving slow" ever has.

---

## Live-mode technical pre-requisites (must exist before Rung 1)

Before ANY real capital, the LSE sniper needs:

1. **Baseline fix applied** (_snapshot fetches true open from Binance kline)
2. **Resolver fix applied** (query uses slug, not condition_ids)
3. **Order placement code** (py_clob_client integration) — currently missing
4. **Kill switch env variable** — not yet present
5. **Filter narrowing** from [0.40, 0.78] to [0.70, 0.82]
6. **Live-mode flag** with default FALSE

None of these exist yet in the paper sniper. The minimum code addition for Rung 1 = ~80 lines in lse_paper_sniper.py OR building the AsymmetricHarvester module from spec.

**Recommended path:** take this opportunity to refactor into AsymmetricHarvester properly (see asymmetric_harvester_module_spec.md). Don't hack live-mode onto lse_paper_sniper.py — that script was made for paper research and its architecture doesn't cleanly handle real orders + TPs.

---

## Reality check on expected returns

Even if everything works perfectly:

| Rung | Budget | Stake | Trades/day | Daily P&L expected | Monthly |
|---|---|---|---|---|---|
| 1 | $10 | $0.50 | 10 | +$0.50 to +$1.50 | +$15 to +$45 |
| 2 | $10 | $1.00 | 12 | +$1.00 to +$3.50 | +$30 to +$105 |
| 3 | $20 | $1.50 | 12 | +$2.00 to +$5.50 | +$60 to +$165 |
| 4 | $35 | mixed | 20 | +$3.00 to +$8.00 | +$90 to +$240 |

None of these promise returns. They are ENVELOPES based on current paper data + expected live degradation of 20-40%.

**If returns exceed envelope for 2 weeks straight → review for hidden edge (could be real or could be regime luck)**
**If returns fall below envelope lower bound → investigate cause before scaling**

---

## Summary

- **Your scale-up rule is encoded:** $10 → $20 only after Rung 2 is validated (30+ trades, WR ≥ 70%, EV ≥ +$0.12)
- **The cron will alert you** with ready-to-paste config changes when each gate is met
- **You retain final approval** at each rung transition
- **Walking up rungs is slow by design** — this is the main failure mode the ladder prevents
