# GENGAR Reviewed Ledger

> This file is appended by the self-improve skill after every audit. It tracks what has been reviewed, when, and the action status. **Never delete entries — they form the compounding memory.**

---

## Format per entry

```
### YYYY-MM-DD — Audit #N
- Commit: <hash>
- Trigger: <type>
- Strategies reviewed: [list]
- Phase 5 buckets run: [A, B, C, D]
- Top 3 actions:
  1. [OPT-XX] <title> — status: PROPOSED / DONE / DECLINED
  2. ...
  3. ...
- New areas discovered: [list]
- Notes: <free text>
```

---

## Entries

### 2026-04-10 — Audit #1

- Commit: 5096858 (self-improve skill v2 + research bot + partner README)
- Trigger: User request (/review) + trade volume optimization
- Strategies reviewed: [copy_trader, elite_copy, whale_detector, latency_arb, arb_scanner, auto_btc, kelly_engine]
- Phase 5 buckets run: [A, B, C, D]
- Research: 11 new papers ingested + 13 new papers found via web search
- Backtest: bt_volume_optimization.py — 2M trades, 6 tests, 296,133 resolved buys
- Brain consulted: knowledge.json (5 price buckets, 5 patterns, 4 paper_insights), rules.json
- Top 5 actions:
  1. [OPT-02] MIN_COPY_PRICE 0.65→0.60 — status: ✅ DONE (commit 3f1b424)
  2. [OPT-03] MIN_WHALE_USDC $20→$15 — status: ✅ DONE (commit 3f1b424)
  3. [OPT-06] Stale cache 90s→45s — status: ✅ DONE (commit 3f1b424)
  4. [OPT-05] Elite kelly_max 0.15→0.10 — status: ✅ DONE (commit 3f1b424)
  5. [S1] Remove hardcoded Alchemy key — status: ✅ DONE (commit 3f1b424)
  6. [TRACK-B] strategy_tag en JournalEntry — status: ✅ DONE (13 callsites tagged)
- Findings:
  - CRITICAL: Lower price floor = HIGHER EV (counterintuitive, validated by 2M trades)
  - CRITICAL: Sim→live gap in BTC 5-min is >1000× (Liu 2026). Do not trust auto_btc WR with N=8.
  - HIGH: arb_scanner is saturated (2.7s avg duration, 73% captured by <100ms bots)
  - HIGH: Brain calibrations show DRIFT — leader-filtered WR >> all-taker WR
  - MEDIUM: elite_copy kelly_max=0.15 exceeds 0.10 cap
  - LOW: Hardcoded Alchemy key in research/lse_analysis.py
- New areas discovered: VPIN-adjusted whale detection, leader disagreement scoring, multi-asset Kelly correlation
- Next unreviewed: auto_btc detailed daily performance, haunter RSI thresholds, pattern_trader confidence scores
- Notes: First full audit. Established baseline. 13 new academic papers found and cross-referenced with brain+backtest. All 5 tier-1 actions pending user approval.
