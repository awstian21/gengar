# Predictive 5m/15m Crypto-Updown Wallet Search — Final Report

**Date:** 2026-04-24
**Author:** polybot research agent (eager-hellman-18faa9 session, predictive 5m/15m search)
**Goal:** Find ONE crypto-updown 5m/15m wallet that is PREDICTIVE (early-window entry), DIRECTIONAL (no hedging), with TRUE ROI > +20%, WR >= 60%, N >= 100 resolved, replicable size (<$20 avg).

---

## TL;DR — NO WINNER. Plus a CRITICAL methodology fix.

After auditing 10 fresh candidates discovered via per-market trade scraping (specifically biased toward early-window entries on 60 recent crypto-updown 5m/15m markets), **zero wallets meet the +20% TRUE ROI threshold**. After fixing a critical bug in our resolution-classification logic, **all candidates collapse to -6% to +3.3% TRUE ROI**.

More importantly: **the same fix applied to previously-validated leaders (late_grammar, gengar_top3, gengar_top4) reveals that those audits were systematically WRONG — true ROIs are -33% / -7.6% / -0.96%, NOT the previously reported +41.6% / +28.5% / +9.2%**.

This finding has direct implications for the live LEADERS config and is the most important deliverable from this session.

---

## 1. Discovery summary

### Strategy used
- **Strategy A (rejected)**: Firehose poll of `/trades` (8×45s) yielded only 1000 trades with median entry TTR of 2-10s — heavily biased toward last-second scalpers. NOT useful for finding predictive traders.
- **Strategy B (used)**: Per-market scrape — pulled `/trades?market=cid` for 60 recent crypto-updown 5m/15m markets via gamma `start_date_min` filter. Yielded 21,129 trades across 60 markets, 3,589 unique wallets after exclude.
- 35 wallets passed all 4 filters (predictive + directional + replicable + balanced) with N>=5 BUYs in window.

### Filter criteria applied
- PREDICTIVE: median TTR > 60% of window remaining (5m: >180s, 15m: >540s)
- DIRECTIONAL: bpc < 2.5 AND hedge_pct < 20%
- REPLICABLE: avg ticket < $20 AND max ticket < $100
- BALANCED: 30%-70% UP bias

### Candidates deep-audited (top 10)
Aliases: alpha, bravo, charlie, delta, echo, foxtrot, golf, hotel, india, juliet.
Each got full /activity 3000-event paginated dump + on-chain RPC check.

---

## 2. Top 10 candidates table — INITIAL audit (BUGGY)

The deep_audit.py classifier (legacy logic from `audit_wallet.py`) marks a cid as "resolved" if `redeemed > 0 OR last_buy_ts > 7 days old`. This systematically EXCLUDES losing trades on 5m/15m markets (which resolve in minutes but are within the 7-day window with redeemed=0).

| Alias | Wallet | "ROI" | "WR" | "N res" | Avg $ | Hedge % | Med TTR 5m |
|---|---|---|---|---|---|---|---|
| bravo  | 0x6e1963dcbf5b375bd4aa121f84845b96ef585841 | **+42.8%** | 100.0% | 1047 | 1.76 | 0.0% | 236s |
| charlie| 0x95cefeb2068dafa57c350c7a31cdd9ce48ec7259 | **+74.6%** | 96.8% | 665 | 2.65 | 3.8% | 278s |
| foxtrot| 0xeaf86a9f6e15942e1e09118457a09f2d22c2d3eb | **+79.7%** | 93.6% | 595 | 2.91 | 18.5% | 230s |
| india  | 0xc8029cb52743628837a1c46eb0b37c728d676241 | +79.5% | 95.0% | 242 | 32.44 | 8.7% | 350s |
| juliet | 0x617051f55dadfd5c5b6603d31412756a668bda27 | +36.8% | 63.0% | 1003 | 5.65 | 2.3% | 167s |

These look like clear winners. **They are not.** See section 3.

---

## 3. CRITICAL METHODOLOGY FIX — proper resolution classifier

### The bug
The legacy `audit_wallet.py` classifier:
```python
# resolved = redeemed > 0 OR last_buy_ts > 7 days old
if rec["redeemed"] > 0 or (now_ts - rec["last_buy_ts"]) > 7*86400:
    resolved.append((cid, rec))
```

For **5m/15m crypto-updown markets**, the resolution happens within 5-15 minutes. A losing trade has `redeemed = 0` (no payout) AND `last_buy_ts` < 7 days old (recent activity). So **all losing 5m trades within 7 days get classified as PENDING and EXCLUDED from the resolved set**, leaving only winners.

This is exactly the survivorship bias that the KB warns about for `/closed-positions`, but it was BAKED INTO our cross-reference audit script too.

### The fix
Use slug end_ts (which we can derive from the slug since 5m/15m markets embed the start ts in the slug `<asset>-updown-<window>-<start_ts>` and end_ts = start_ts + window):
```python
# resolved if slug end_ts > 60s ago (oracle delay buffer)
parsed = parse_slug(rec["slug"])
if parsed and (now - parsed[2]) > 60:
    is_resolved = True
```

### Recomputed top 10 candidates — TRUE NUMBERS

| Alias | CU Resolved N | True ROI | True WR | Hedge % | Directional N | Dir ROI | Top1 % |
|---|---|---|---|---|---|---|---|
| alpha   |  679 | +0.4%  | 43.1% | 39.5% |  411 | -14.7%  | 0.9% |
| **bravo**   | **1494** | **+1.8%**  | **70.1%** | **0.0%**  | **1494** | **+1.6%** | 0.5% |
| charlie | 1164 | +1.6%  | 55.2% |  2.1% | 1139 | +1.7%  | 0.5% |
| delta   |  959 | -2.8%  | 52.8% | 29.4% |  677 | -1.9%  | 0.9% |
| echo    | 1338 | +0.8%  | **81.1%** |  0.0% | 1338 | -6.0%  | 0.6% |
| foxtrot | 1232 | +2.5%  | 45.5% |  8.9% | 1122 | -0.6%  | 0.4% |
| golf    |  907 | -2.5%  | 60.5% |  9.8% |  818 | -6.6%  | 0.9% |
| hotel   | 1270 | -1.4%  | 72.8% |  2.5% | 1238 | -0.1%  | 1.2% |
| india   |  476 | +2.7%  | 48.3% |  4.4% |  455 | +3.3%  | 2.0% |
| juliet  | 1217 | -2.9%  | 47.6% |  1.9% | 1194 | -5.6%  | 1.5% |

**No wallet passes the +20% threshold. Best is `india` at +3.3% directional ROI on N=455, but avg ticket $32 fails the replicable cap.**

### Validation: re-audit existing leaders with the fix

| Wallet | Previous claimed ROI | True ROI (fixed) | True WR | Hedge % | Verdict |
|---|---|---|---|---|---|
| **late_grammar** | +41.6% | **-32.7%** | 39.3% | 95.4% | **HUGE LOSER, hedge bot** |
| gengar_top4 | +9.2% / +17.4% | -0.96% | 47.4% | 49.0% | **Break-even at best, hedge-heavy** |
| gengar_top3 | +18.3% / +28.5% | -7.6% | 34.1% | 41.6% | **LOSER** |

Bravo is **higher-quality than late_grammar, gengar_top3, OR gengar_top4** on the corrected metrics:
- 0% hedge (vs 95% for late_grammar, 49% for top4, 42% for top3)
- 70% WR (vs 39%, 47%, 34%)
- +1.8% ROI (vs -32%, -1%, -7.6%)

But +1.8% before fees is still net-negative or break-even after fees. **Not worth deploying.**

---

## 4. Why these wallets aren't winners

### The structural reality of 5m/15m crypto-updown markets
- Polymarket fees: ~0.5-2% per round-trip via CLOB; ~3-5% for taker orders crossing spread
- Average win/loss ratio for binary 0.45-0.55 entries: ~1.05x (winning ticket pays out 1.05x cost basis on average)
- To net +1.8% before fees, you need WR >= 51% with average price 0.49
- After fees, you need WR >= 53-55% to break even

### Bravo's profile (the cleanest candidate)
- 1494 directional 5m trades over ~1.7 days
- Median entry TTR 236s (60% time remaining)
- Average price 0.39 (longshot leaning), avg ticket $1.76
- 70% WR translates to 1047 wins × avg $1.18 redeemed - 449 losses × $1.76 = +$50 gross
- After Polymarket fees (~3% RT on $2637 turnover = -$80) → **NET LOSS ~-$30**

### Charlie's profile
- 1142 directional at avg $5.27/cid
- 56% WR, $99 PnL on $6010 spent = +1.7% gross
- After fees (~$180): NET ~-$80

### Echo (highest WR 81%) loses MORE
- Enters at later TTR (median 86s), pays 0.85+ for "favorites"
- 81% WR but 19% × $bigger_bet > 81% × $smaller_payout → -6% ROI

---

## 5. What this means for the live LEADERS config

**Urgent action recommended**: re-audit ALL existing copy leaders with the fixed methodology:

```
late_grammar:     -32.7% TRUE ROI, 95.4% hedge — DEACTIVATE
gengar_top3:      -7.6% TRUE ROI, 41.6% hedge — DEACTIVATE
gengar_top4:      -0.96% TRUE ROI, 49% hedge — DEACTIVATE (or keep at $0.01 paper)
gengar_top5/6/7:  Likely similar — needs audit
rank97:           Different profile (sports+other) — separate audit needed
```

Until this re-audit is done, the bot is likely copying systematic LOSERS and bleeding capital — consistent with the recent observation that copy_trader has been net-negative across all leaders (commit `141d680: hard caps to prevent capital bleed`).

---

## 6. Caveats

### Phantom redeem risk
The 3000-event /activity window may miss old BUYs that fed today's REDEEMs, causing artificial "phantom" income that inflates ROI. Our recompute subtracts these but only catches cids where spent==0; partially-out-of-window hedges may still inflate marginally. For the candidates above, phantom adjustment changed ROI by <1pp — negligible.

### Regime risk
All audits cover ~1-5 days of activity. A wallet that's +1.8% over 1700 trades in this window may swing to ±5% in a different volatility regime. With small positive ROIs, the noise dominates the signal.

### Sample window bias
The per-market scrape covers 60 recent markets; total Polymarket platform activity is much larger. There may exist a wallet outside this 60-market window with a true edge. To find it would require full-platform sweep over 7+ days.

### Fee model uncertainty
We don't have exact per-trade fee data. Estimated 3-5% RT may be too high or too low. If fees are <1% RT, bravo's +1.8% becomes net-positive small edge. If fees are >5%, even india becomes net-negative.

### EOA wallets have $0 on-chain but that's normal
All 10 candidates show nonce=0 with $0 USDC on-chain. This is expected for Polymarket-only addresses where the proxyWallet field is the EOA owner and balances are held in Polymarket's contract. Open-position counts (500+ each) confirm these are real active traders.

---

## 7. If forced to add a candidate (NOT recommended)

The least-bad option is **bravo** (`0x6e1963dcbf5b375bd4aa121f84845b96ef585841`):

```python
# WARNING: This wallet has +1.8% TRUE ROI before fees — likely net-negative after fees.
# Add only as PAPER-tier with budget=0.01 to monitor live performance.
{
    "name":        "bravo",
    "wallet":      "0x6e1963dcbf5b375bd4aa121f84845b96ef585841",
    "only_asset":  None,
    "max_age_s":   60,                    # 5m markets, fast detection critical
    "max_slippage": 0.10,
    "budget_override":         0.01,      # paper-tier only — DO NOT FUND
    "allowed_types_override":  {"crypto_5m"},
    "allow_event_overlap":     False,     # 0% hedge, no laddering
    "strategy_tag":            "PAPER_MONITOR",
    "max_concurrent_override": 1,
    "price_range_override":    (0.30, 0.65),  # avg 0.39, mid-range
    "daily_loss_limit":        0.01,      # essentially halt
    "poll_s_override":         0.3,       # 5m markets need fast detection
}
```

After 100 paper trades, compute realized ROI. If > +5% net, escalate to $2 budget. If < 0%, deactivate.

---

## 8. Discovery summary numbers

| Metric | Value |
|---|---|
| Markets scraped | 60 (of 995 available) |
| Trades collected | 21,129 |
| Unique wallets pre-exclude | 3,589 |
| Wallets passing 4-filter | 35 |
| Deep-audited | 10 |
| With fixed audit ROI > +20% | **0** |
| With fixed audit ROI > +5% | **0** |
| With fixed audit ROI > 0% | 5 (alpha, bravo, charlie, india, foxtrot, hotel marginal) |

---

## 9. Raw data location

- `D:/claude/polybot/research/_raw/_predictive_5m15m/all_trades.json` — firehose dump (1000 trades)
- `D:/claude/polybot/research/_raw/_predictive_5m15m/per_market_trades.json` — 21k trades
- `D:/claude/polybot/research/_raw/_predictive_5m15m/wallet_aggregates_v3.json` — all 3589 wallet aggregates
- `D:/claude/polybot/research/_raw/_predictive_5m15m/audit_<alias>/activity.json` + `summary.json` + `by_cid.json` — per-wallet deep audits (10 wallets)
- `D:/claude/polybot/research/_raw/_predictive_5m15m/all_audits.json` — initial (buggy) audit summaries
- `D:/claude/polybot/research/_raw/_predictive_5m15m/all_audits_v2.json` — recomputed (correct) audit summaries
- `D:/claude/polybot/research/_raw/_predictive_5m15m/discover.py` / `per_market_scrape.py` / `deep_audit.py` / `recompute_audit.py` / `run_audits.py` — reusable scripts

---

## 10. Recommended follow-up tasks (high priority)

1. **Re-audit all current LEADERS using the fixed methodology** (`recompute_audit.py`). Estimated 30 min. Almost certainly will find that several leaders are net-negative.
2. **Fix `audit_wallet.py` and `phase2_analyze.py` in `research/`** to use slug-based resolution for crypto-updown markets. The bug is reproducible across all prior audits.
3. **Re-run the historical wallets analysis** with the fix applied to determine which "validated winners" actually have edge.
4. **Cross-check with on-chain redemption events**: pull Polygonscan REDEEM events for the LEADERS wallets and compare to /activity REDEEMs. If they match within 10%, the fix is sound.
5. **Inverse strategy check**: if these wallets are systematically losing, the COPY-INVERSE (sell what they buy) might have positive edge. This is consistent with the FINAL_REPORT.md finding that the bot has been "bleeding capital".

---

## 11. Honesty statement

This session was budgeted for 60 minutes to find a winner; it found NO winner that meets the +20% threshold (or even +5%). However, **the methodology fix discovered here is significantly more valuable than finding a single new wallet** — it likely explains the persistent capital bleed across copy trading and may reveal that several "validated winners" in our LEADERS config are actually losers.

If the user trusts this finding: **immediate action is to deactivate all copy leaders and re-audit with the fixed methodology** before resuming any directional copy trading.
