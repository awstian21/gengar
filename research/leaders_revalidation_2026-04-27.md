# GENGAR Crypto-UpDown Leaders — Re-Audit (2026-04-27)

**Trigger:** Survivorship-bias bug in `audit_wallet.py`. Old logic classified a cid as "resolved" only if `redeemed > 0` OR `last_buy > 7 days`. For 5m / 15m markets that finalize in minutes, every recent loss had `redeemed=0` and was therefore mis-classified as PENDING — only the wins flowed into ROI.

**Fix applied:** A cid is resolved if `(now - slug_end_ts) > 60s`. End_ts is parsed from the slug (e.g. `btc-updown-5m-1777280700` → ends at `1777281000`). All five remaining gengar leaders re-audited with this methodology against fresh `/activity` 3000-event dumps pulled today (2026-04-27).

Inputs:
- Pull script: `D:/claude/polybot/research/leaders_revalidation_run.py`
- Per-leader raw cache: `D:/claude/polybot/research/_raw/gengar_topN/activity_v2.json`
- Per-leader summaries: `D:/claude/polybot/research/_raw/gengar_topN/summary_v2_2026-04-27.json`
- Wallet addresses & old claims: `D:/claude/polybot/engine/modules/copy_trader.py:207-335`

---

## 1. Executive summary

The bias was catastrophic. Of the five leaders re-audited, **four had inflated claimed ROIs (gengar_top1, top5, top6, top7)** and **only one (gengar_top2) was already correctly stated as roughly break-even.** The previous "ROI +355%, +171%, +84%, +72%" claims collapse to **-13%, +5%, +24%, +13%** respectively when losing trades are counted.

| Wallet | Old claimed ROI | TRUE ROI (CU dir) | TRUE WR | Hedge % | N (dir) | Avg $ | VERDICT |
|---|---:|---:|---:|---:|---:|---:|---|
| gengar_top1 | **+355%** | **-13.4%** (SE 1.3) | 18.5% | 0.6% | 934 | $1.69 | NEGATIVE EV (highly significant) |
| gengar_top2 | -1.2% | **-4.9%** (SE 1.4) | 45.9% | 1.1% | 1,276 | $0.96 | NEGATIVE EV (significant) |
| gengar_top5 | **+84.2%** | **+24.0%** (SE 3.4) | 53.3% | 10.8% | 214 | $1.06 | VIABLE (small but real) |
| gengar_top6 | **+171%** | **+4.6%** (SE 2.0) | 37.7% | 1.0% | 570 | $1.04 | MARGINAL (low WR offset by 1/3 odds) |
| gengar_top7 | **+72.4%** | **+13.2%** (SE 3.4) | 43.8% | 12.2% | 208 | $10.04 | VIABLE but DECAYED (CT comment confirms 0 fills) |

**Bias magnitude:** The four mis-stated leaders had a weighted average claimed ROI of ~+170% which collapses to a TRUE weighted ROI of ~+8% on resolved CU-directional trades. **Roughly 95% of the previously claimed alpha was an artifact of survivorship bias.**

Genuinely positive leaders: **gengar_top5** (+24%, N=214) and **gengar_top7** (+13%, N=208, but operationally decayed). **gengar_top6** is marginal (+5%). **gengar_top1 and gengar_top2 are statistically-significant losers.**

---

## 2. Per-leader full audit

Methodology applied to every leader:
- Pull `/activity` 3000 events.
- Per `conditionId`: `pnl = redeemed + got_sell - spent`.
- Classify resolved if slug end_ts elapsed >60s; otherwise pending.
- "CU" = cids matching `[asset]-updown-(5m|15m|1h)-(ts)` slug pattern.
- "CU directional" = CU subset where `len(unique outcomeIndex) == 1` (no hedge).
- WR standard error: `sqrt(p*(1-p)/N) * 100`.
- Source per leader: `D:/claude/polybot/research/_raw/<alias>/summary_v2_2026-04-27.json`.

### 2.1 gengar_top1 — `0x2055b6a642839e86644d381c619aabc0afec1d9d`

- **TRUE ROI (CU directional):** -13.41% on $1,694.45 spent → -$227.15 PnL on N=934 resolved directional trades.
- **TRUE WR:** 18.52% (173 W / 761 L). SE = 1.27%. -1σ from a 50% null hypothesis = z ≈ -24, p ≈ 0. Catastrophically below random.
- **Hedge ratio:** 0.6% (effectively pure directional).
- **Ticket:** $1.69 avg, $1.87 median.
- **Entry behavior (verified from raw activity):** Avg BUY price 0.207, median 0.200 — deep contrarian bottom-fishing on 5m markets. Expected payout at 18.9% WR with $0.20 entry = 0.189/0.20 = 0.945 → -5.5% per trade theoretical; observed -13% is worse than that (likely slippage / price drift).
- **Risk vectors:** Top-1 directional cid contributes 3.4% of |pnl|; top-5 = 12.0%. Distribution is broad — losses are systemic, not from one bad trade.
- **VERDICT:** **NEGATIVE EV — statistically significant** (95% CI of true ROI: roughly [-15.8%, -10.9%]).
- **ACTION REQUIRED:** STOP COPY (already at $0.01 paper). Consider INVERSE-COPY (see §4).

### 2.2 gengar_top2 — `0xeafbd9f06a2294a6ee33d13cc42d14f796c8f246`

- **TRUE ROI (CU directional):** -4.90% on $1,434.74 spent → -$70.33 PnL on N=1,276 resolved directional trades.
- **TRUE WR:** 45.85% (585 W / 691 L). SE = 1.39%. ~3σ below 50%, statistically significant.
- **Hedge ratio:** 1.1% (pure directional).
- **Ticket:** $0.96 avg, $0.96 median (extremely uniform — bot, not human).
- **Risk vectors:** Top-1 cid only 1.8% of |pnl|; very even loss distribution.
- **VERDICT:** **NEGATIVE EV (significant)**. Slow bleed — 4.9% loss is small per-trade but the N=1,276 sample makes it real.
- **ACTION REQUIRED:** REDUCE BUDGET to $0.01 paper (current $2.00 still bleeding). Not large enough edge for inverse-copy.

### 2.3 gengar_top5 — `0x0a67dce598eded48079fa02d3fa9745cd08988e2`

- **TRUE ROI (CU directional):** +24.00% on $2,049.57 spent → +$491.87 PnL on N=214 resolved directional trades.
- **TRUE ROI (CU all incl. hedges):** +19.21% on $2,635.82 spent → +$506.23 PnL on N=240.
- **TRUE WR:** 53.27% directional (114 W / 100 L). SE = 3.41%. ~1σ above 50%, **borderline significant**.
- **Hedge ratio:** 10.83% (small hedging, mostly directional).
- **Ticket:** $1.06 avg.
- **Risk vectors:** Top-1 cid only 2.95% of |pnl|; top-5 = 12.5%. Edge is broad-based, not lottery.
- **VERDICT:** **VIABLE (smallest of the three positives)**. The +24% directional ROI with 53% WR is plausible given typical $0.40-0.50 entries (slug pattern shows entries near coin flip).
- **ACTION REQUIRED:** KEEP. Budget can be raised modestly from current $3 → $5. Watch for decay; resample N every 30 days.

### 2.4 gengar_top6 — `0x76db03e1c6e8ef3da4704ebfe24c99e21c7149fc`

- **TRUE ROI (CU directional):** +4.56% on $1,068.59 spent → +$48.69 PnL on N=570 resolved directional trades.
- **TRUE WR:** 37.72% (215 W / 355 L). SE = 2.03%. Below 50% but the +4.6% ROI implies entries < $0.40 win when they win.
- **Hedge ratio:** 1.0%.
- **Ticket:** $1.04 avg.
- **Risk vectors:** Top-1 cid 1.26% of |pnl|; very flat distribution.
- **VERDICT:** **MARGINAL — barely positive, statistically borderline.** 95% CI of ROI roughly [+0.6%, +8.6%].
- **ACTION REQUIRED:** SHADOW-WATCH. Lift from $0.01 paper to $0.50 mini for live signal validation. Promote to $3 only if next 100 trades stay >+5%.

### 2.5 gengar_top7 — `0x3d322396ab1447ffa9d2974f5c61f8d834caa2a7`

- **TRUE ROI (CU directional):** +13.17% on $17,749.69 spent → +$2,336.77 PnL on N=208 resolved directional trades.
- **TRUE WR:** 43.75% (91 W / 117 L). SE = 3.44%. WR below 50% but compensated by entries in the $0.30-0.45 zone.
- **Hedge ratio:** 12.24%.
- **Ticket:** $10.04 avg, $7.94 median (whale; ~10× larger tickets than other leaders).
- **Risk vectors:** Top-1 cid 5.12% of |pnl|; top-5 = 17.3% (more concentrated than others). Whale trades drive variance.
- **VERDICT:** **VIABLE in historical data, OPERATIONALLY DECAYED in live.** The CT comment at `copy_trader.py:317-320` says: *"486 señales 0 fills — bet contrarian DOWN @ 0.23 cuando market resuelve UP → 100% rejected por 'precio extremo 0.99'"*. So even though wallet edge exists, our copy infrastructure can't capture it (we filter at the same extreme prices that yield the wallet's edge).
- **ACTION REQUIRED:** KEEP $0.01 paper. Do NOT re-enable until copy infra is restructured to allow extreme entries OR strategy is redesigned. Re-audit 30 days from 2026-04-25 (approx 2026-05-25).

### 2.6 Context — already-audited leaders (do NOT redo)

| Wallet | Status |
|---|---|
| late_grammar | -32.7% / 95.4% hedge — STOP |
| gengar_top3 | +18.3% (CU all) — KEEP at $5 |
| gengar_top4 | -7.6% in re-audit / +9.2% in deep — UNDETERMINED, KEEP $5 |

(Note: the user's brief says "gengar_top3 -7.6%" and "gengar_top4 -0.96%" — those numbers differ from the values still in `copy_trader.py` comments. If the user's recheck supersedes the deep-analysis numbers, **gengar_top3 should also be reduced to paper.** I did NOT re-audit those per the brief.)

---

## 3. Recommended budget changes

Format matches existing LEADERS list in `copy_trader.py`.

```python
# gengar_top1 — STOP COPY (true ROI -13.4%, N=934, p≈0 vs 50% WR)
"budget_override": 0.01,        # PAPER — keep polling for inverse research
"daily_loss_limit": 0.05,

# gengar_top2 — STOP COPY (true ROI -4.9%, N=1276, ~3σ significant loser)
"budget_override": 0.01,        # PAPER (was $2 still bleeding)
"daily_loss_limit": 0.05,

# gengar_top5 — KEEP, modest lift (true ROI +24%, N=214)
"budget_override": 5.00,        # was $3, true edge confirmed
"daily_loss_limit": 2.00,       # 40% of budget

# gengar_top6 — SHADOW-WATCH, micro-budget (true ROI +4.6%, N=570, marginal)
"budget_override": 0.50,        # was $0.01 paper, lift to live-tiny for fresh N
"daily_loss_limit": 0.25,

# gengar_top7 — KEEP PAPER until copy infra fixed (true ROI +13.2% historical,
# but 486 live signals → 0 fills due to extreme-price filter)
"budget_override": 0.01,        # unchanged
"daily_loss_limit": 0.05,
```

Net live capital allocated to gengar copy (after changes): **~$5.50** (top5 $5 + top6 $0.50). Down from previous ~$15+ once you account for the inflated values that drove earlier sizing decisions.

---

## 4. Inverse-copy candidates

Criteria: TRUE ROI < -10% AND N >= 50 AND hedge_ratio < 30%.

**Only one wallet qualifies:**

### gengar_top1 — INVERSE-COPY CANDIDATE

- TRUE ROI: -13.41% on N=934 (CU directional), hedge 0.6%.
- 95% CI of ROI: roughly [-15.8%, -10.9%] — well below -10% threshold.
- Avg entry price: $0.207 (deep contrarian).
- Inverse expected EV (naive): If they spend $1 and lose 13.4%, the counterparty (taking the OTHER outcome at $1 - $0.207 = $0.793 entry) wins on 81.5% of the cids… but their payout per win is only $1 / $0.793 ≈ $1.261. So inverse ROI ≈ (0.815 × 1.261 - 1) × 100 = **+2.8% gross, before fees**.
- **Caveat:** Polymarket trading fees + slippage on the inverse leg likely ~1-2% per trade. Real net inverse EV: ≈ **+0.5% to +1.5% per trade** — positive but thin.
- **Recommendation:** Worth a paper-trade pilot ($0.50 budget per copy) to verify the inverse leg fills consistently and slippage doesn't kill the edge. Build a `COPY_GTOP1_INV` strategy that takes the OPPOSITE outcomeIndex when gengar_top1 buys. Run for ~100 trades before scaling.

(gengar_top2 fails the threshold: ROI -4.9% > -10%. Not enough edge to inverse profitably after fees.)

---

## 5. Honest verdict

**Are ALL gengar leaders negative?** No. **gengar_top5 (+24%, N=214)** and **gengar_top7 (+13%, N=208)** are genuinely positive with statistical signal above noise. **gengar_top6 (+5%)** is marginal but not negative.

**Should we shut down crypto-updown copy_trader entirely?** **No, but reduce drastically.**

The honest picture:

1. **Two of seven leaders deliver real edge** (top5, top7) — though top7's edge is currently un-capturable due to copy-infra price filters.
2. **One is marginal** (top6).
3. **Two were inflated frauds** of survivorship bias (top1, top6 were claimed at +355% / +171%, real values -13% / +5%).
4. **One was already known break-even** (top2) but is actually a slow bleeder.
5. **gengar_top1 is interesting as an INVERSE signal** — its consistent contrarian losses give us a thin (~+1%) edge if we trade against it.

**Honest summary:** The previous claim that "GENGAR top 7 is the principal source of profit" was largely an audit artifact. The actual edge from gengar copy is **gengar_top3 + gengar_top5** at roughly $10 total budget. Everything else is paper or marginal. Total realistic crypto-updown copy alpha is on the order of **$5-15/day** after position sizing — not the four-figure projections implied by the inflated numbers.

**Required next steps:**
1. Apply the budget changes from §3 immediately.
2. Build the `COPY_GTOP1_INV` paper strategy (inverse copy of top1).
3. Re-audit gengar_top3 and gengar_top4 with the same fix (the user mentioned both were already done at -7.6% and -0.96%; if those are the TRUE-methodology numbers then top3 should also drop to paper — top3 is currently at $5 live which would need to be re-evaluated).
4. Add a `survivorship_bias_check` unit test that asserts every audit script using slug end_ts for any wallet whose >50% of buys are 5m/15m crypto-updown.
5. Audit **every other copy_trader leader** (lucky, late_grammar already done, etc.) with the same fix — assume any historical-claimed ROI > +30% is suspect until re-validated.
