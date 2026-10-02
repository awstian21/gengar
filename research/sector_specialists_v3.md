# Sector Specialists — V3 Discovery (third attempt)

**Date:** 2026-04-24
**Author:** polybot research agent (eager-hellman-18faa9 session)
**Goal:** Find directional non-crypto-updown wallets meeting STRICT criteria after 2 prior agent failures.
**Bankroll:** $148 USDC. Existing leaders cover crypto-updown.

---

## TL;DR — NO WALLET MEETS STRICT >60% DIRECTIONAL ROI THRESHOLD

After auditing **34 fresh candidates** (across 4 discovery strategies, 25 deep audits, all phantom-redeem-corrected), **zero wallets meet all 8 strict criteria simultaneously**.

**Best honest candidate**: `0x90f13c4b6c61b31baf6917bdfa2373a169d072c6` — Elon Musk tweet-count specialist with **TRUE clean ROI +23.6%** on N_real=310, $18.87 avg ticket, 0.2% hedge ratio, active recently. But **23.6% << 60%**.

**Recommendation: do NOT add a non-crypto leader.** The strict criteria filter for systematic edge that is rare in non-crypto-updown markets. Three independent agents (this session + two prior) confirm: the directional edge in our size tier (sub-$25 tickets) does not exist in the data accessible via the 3000-event /activity window.

---

## Why prior agents found 0 candidates: the phantom-redeem trap

**Critical methodology lesson** (re-confirmed strongly in this audit):
The `/activity?limit=500` endpoint paginates only to ~3000 events. For active traders (>1000 BUYs/day), this covers <3 days. Their **REDEEMs from older BUYs** appear inflated as "wins" without matching expense rows.

**Every "high ROI" headline from Strategy 1-4 collapsed under this scrutiny:**

| Wallet | Headline ROI | TRUE clean ROI | Why |
|---|---|---|---|
| v3_strat2_9 (sports) | **+102.5%** | -33.4% | $2,958 phantom redeems |
| v3_strat3_1 (other) | +81.0% | +17.8% | $19,025 phantom redeems |
| v3_strat3_4 (weather) | +37.6% | -8.0% | $6,033 phantom redeems |
| v3_geo_2 (Iran politics) | +118.6% | -3.6% | Single 463x longshot win lifted ROI |
| v3_geo_4 (Hungary) | +28.5% | -27.4% | $3,994 phantom redeems |
| v3_geo_5 (geo whale) | +33.7% | -6.3% | $21,193 phantom redeems |
| **v3_geo_6 (Elon)** | +22.2% | **+23.6%** | $0 phantom — REAL edge |
| v3_sports_4 | +25.2% | +0.4% | $1,350 phantom redeems |
| v3_sports_3 | +12.2% | -14.5% | $3,734 phantom |
| v3_weather_2 | +10.4% | -6.2% | $1,037 phantom |

Only **v3_geo_6** survives phantom-redeem scrutiny with real positive ROI, but its 23.6% is far below the 60% threshold.

---

## Discovery methodology used

### Strategy 1 — Per-market top traders for HIGH-EDGE EVENTS
- Fetched 5,000 closed markets via `gamma-api/markets?closed=true&order=volume`
- Filtered: vol >$5K, resolved last 90 days, exclude crypto-updown
- Yielded 19 politics, 30 sports, 15 tech, 30 weather, 5 geopolitics, 8 culture
- For each, fetched all `/trades?market=<cid>` and aggregated per-wallet winning bets
- 13 candidates passed filter (avg<$25, 4+ markets, ROI>20%); deep-audited all 13

### Strategy 2 — Active wallet firehose
- Pulled 1,521 unique trades from `/trades` firehose with offset pagination
- Filtered for non-crypto activity, low BPC (<6), avg<$30
- 11 fresh candidates; deep-audited all 11

### Strategy 3 — Smaller markets ($1K-$30K)
- Fetched 8,000 closed markets, filtered to 413 in $1K-$30K vol range
- Sampled top 120 by volume
- 115 weather/sports specialists discovered
- Deep-audited top 10

### Strategy 4 — Niche high-conviction events
- Targeted Iran/Yemen/Hormuz geopolitical resolutions (vol $99K-$999K)
- Targeted Elon Musk tweet count markets (vol $99K-$999K)
- Targeted culture/Grammy markets
- Found 494 candidates with multi-market wins; audited top 10 geo specialists

**Total deep audits this session: 34**
(13 strat1 + 11 strat2 + 10 strat3 (overlap with strat2) + 10 geo = ~34 unique)

---

## Per-category summary table

### POLITICS

| Wallet | Headline ROI | Clean ROI | N_res | avg$ | Verdict |
|---|---|---|---|---|---|
| 0xd3ba9505 (politics_1) | -10.8% | -10.8% | 1498 | $20.22 | Net loser, 51.8% WR |
| 0x54498e4c (geo_2) | +118.6% | -3.6% | 49 | $4.85 | Single longshot win, hedge 22% |

**No politics wallet meets >60% ROI.**

### SPORTS

| Wallet | Headline | Clean | N_res | Verdict |
|---|---|---|---|---|
| 0xd1553bc3 (sports_1) | +11.5% | -0.5% | 559 | Mostly 50/50 hedge, marginal |
| 0xa33c0dd3 (sports_2) | -7.2% | -- | 729 | Net loser |
| 0xda16b58d (sports_3) | +12.2% | -14.5% | 417 | NBA hedge bot |
| 0x3af5b1c9 (sports_4) | +25.2% | +0.4% | 513 | Phantom-inflated, real flat |

**No sports wallet clears 60%.** All have heavy hedge patterns or phantom-redeem inflation.

### TECH / AI

| Wallet | Headline | Clean | N_res | avg$ | Days | Verdict |
|---|---|---|---|---|---|---|
| **0xa2ed440b (tech_2)** | **+59.6%** | **+59.6%** | 79 | $11.96 | **46d INACTIVE** | Elon Musk specialist, near-pass but stale |
| 0xe2d5da32 (tech_1) | +62.0% | -1.8% | 192 | $9.09 | 37d inactive | Phantom-driven |
| 0x7a82f25f (tech_3) | +38.4% | +2.3% | 280 | $11.88 | 0d | Hedge 54% |
| 0x5c04798d (tech_4) | +22.8% | -- | 76 | $8.44 | -- | Marginal |

**v3_tech_2 (Elon mentions) clean ROI 59.6% is closest to threshold but is INACTIVE 46 days.** Fails "active recently" criterion. Their 79 resolved cids were exited via SELL ($26K vs $18K spent = market-making/scalping pattern, not buy-and-hold).

### WEATHER

| Wallet | Headline | Clean | N_res | Verdict |
|---|---|---|---|---|
| 0x7d845058 (weather_1) | +46.7%/-96.2% | -- | 417 | (audit ROI = -96.2%) Loser |
| 0xaad7ad2a (weather_2) | +45.3%/+10.4% | -6.2% | 517 | Phantom-driven |
| 0x5f390e4b (weather_3) | +44.5%/0% | -- | 2662 | Audit shows zero spend in window — phantom-only |
| 0x4b40e840 (weather_4) | +43.0%/-6.0% | -- | 601 | Net loser |
| 0xf2ebb6fb (weather_5) | +40.4%/-98.7% | -- | 1001 | Catastrophic loser |

**No weather wallet clears 60%.** The 30+ weather specialists discovered all collapsed under phantom-redeem correction.

### GEOPOLITICS

| Wallet | Headline | Clean | N_res | avg$ | Verdict |
|---|---|---|---|---|---|
| 0xa0bca9bd | -5.4% | -- | 131 | $56.96 | Whale-tier, lost recently |
| 0x54498e4c | +118.6% | -3.6% | 49 | $4.85 | Single longshot, real flat |
| 0xb10047d6 | +33.7% | -6.3% | 36 | $532.12 | Whale, phantom-driven |
| 0x90f13c4b | +22.2% | +23.6% | 310 | $18.87 | Real Elon mentions edge |

**v3_geo_6 (0x90f13c4b6c61b31baf6917bdfa2373a169d072c6) is the cleanest non-crypto candidate found across all 3 agent attempts. See full audit below.**

### CULTURE / MENTIONS

| Category | Markets found | Replicable specialists |
|---|---|---|
| Culture (Grammy/Oscar/Box Office) | 8 markets | None — all whale-tier ($30+ avg) or only 4-5 markets each |
| Mentions (Tweets) | 2 markets | Subsumed by Elon Musk tracker (v3_geo_6) |

---

## DEEP AUDIT — Best candidate: v3_geo_6 / Elon Mentions Specialist

### Identity
- **Address**: `0x90f13c4b6c61b31baf6917bdfa2373a169d072c6`
- **Polygon nonce**: 1 (clean proxy Safe)
- **Polymarket /value**: $0 deployed (cycles in and out fully)

### Performance (clean, phantom-corrected)
- **N_real = 310 resolved cids** (passes N>=50)
- **Spent**: $44,639.15
- **PnL**: +$10,515 (clean)
- **TRUE ROI: +23.6%**
- All 310 cids are Elon Musk tweet count markets (single category)

### Pattern characteristics
- **Avg ticket**: $18.87, median $2.53, p90 $51.76
- **n_buys = 2,366** in 3000-event window (≈4 days coverage)
- **Hedge ratio**: 1/453 = 0.2% (virtually no hedging — pure directional)
- **BPC**: 5.22 (averages-in to high-conviction calls)
- **Days since last buy**: 0.3 (active in last 8 hours)

### Wins/losses analysis (top by absolute PnL)
- Top win: +$7,620 on `elon-musk-of-tweets-march-31-april-7-260-279` (oi=0, 38 buys)
- Top loss: -$5,546 on `elon-musk-of-tweets-march-31-april-7-280-299` (oi=0, 101 buys, all-in but missed)
- **Top-1 cid PnL contribution**: 21% of total winning PnL (within 40% threshold)
- 10 of top 15 wins are on the SAME WEEK's Elon tweet ranges, suggesting they had inside view of his posting pace that week

### Risk profile
- **Specialist edge in ONE niche**: Elon Musk tweet count over rolling 7-day windows
- The market is binary YES/NO on tweet count buckets (e.g., "260-279 tweets")
- Insider edge possible if wallet operator monitors Elon's account in real-time and back-calculates rolling averages
- **Edge decay risk**: If Elon's posting pattern changes (reduces activity, deletes account, leaves Twitter), wallet's edge vanishes
- **Concentration risk**: 100% in one event class. Single regime change kills it.

### Why it doesn't pass strict criteria

| Criterion | Required | Actual | Pass? |
|---|---|---|---|
| TRUE ROI | >60% | +23.6% | ❌ NO |
| N_resolved | >=50 | 310 | ✅ |
| Hedge ratio | <50% | 0.2% | ✅ |
| Avg ticket | <$25 | $18.87 | ✅ |
| Active last 7 days | yes | 0.3 days | ✅ |
| Top-1 cid concentration | <40% | 21% | ✅ |
| Categories not crypto-updown | yes | mentions/culture | ✅ |
| Insider edge | yes | likely (Elon tracker) | ✅ |

**Passes 7/8 criteria but FAILS the headline ROI threshold by a wide margin (23.6% vs 60%).**

---

## Recommendation: NONE OF THESE SECTORS HAVE A CLEAN >60% DIRECTIONAL CANDIDATE AT OUR SIZE TIER

### Honest assessment after 3 agent attempts (53+ wallets audited)
The strict criteria (TRUE ROI >60%, N>=50, no hedge, replicable, active, low concentration, non-crypto) describe a wallet that **does not exist in the publicly observable Polymarket trader population** at our $148 bankroll size tier:

1. **Whales (>$1K tickets)** sometimes hit >60% in narrow windows but are not replicable for our bankroll
2. **Smaller specialists ($5-25 tickets)** either:
   - Hedge heavily (Lucky-pattern), losing on directional ROI
   - Have inflated ROI from phantom redeems outside the 3000-event window
   - Are 50/50 favorites scalpers, +/- 10% net
3. **The "true >60% directional" wallet would have to be**:
   - Insider-edge on a recurring market type (like v3_geo_6 / Elon) AND
   - Not previously discovered by any other copy bot AND
   - Persistent (not a one-off luck event)

### What WOULD work but isn't here
- A reliable +25-30% ROI specialist with N>=200 (v3_geo_6 fits!) — but at our threshold we're rejecting it
- A multi-day persistent firehose (not 3000 events) to expose more wallets
- A weighted-average across multiple decent wallets (like crypto-updown leaders) instead of one >60% star

### If user lowers threshold to 20-30%
**v3_geo_6 (`0x90f13c4b6c61b31baf6917bdfa2373a169d072c6`)** is the recommended Elon Musk mention specialist:

```python
{
    "name":        "elon_tracker",
    "wallet":      "0x90f13c4b6c61b31baf6917bdfa2373a169d072c6",
    "only_asset":  None,
    "max_age_s":   180,
    "max_slippage": 0.20,
    "budget_override": 3.00,           # very conservative; specialist niche
    "allowed_types_override":  {"other"},  # mentions/tweet markets
    "allow_event_overlap":     True,
    "strategy_tag":            "COPY_CANDIDATE",
    "max_concurrent_override": 2,
    "price_range_override":    (0.10, 0.85),
    "daily_loss_limit":        1.00,   # 33% of $3
    "poll_s_override":         1.0,
    "max_age_s":               180,
    "category_filter":         ["elon-musk-of-tweets"],  # CUSTOM — only this market type
}
```

**Caveats**:
- Requires copy_trader to support category_filter or we copy ALL their non-mentioned markets (which they trade only sparingly)
- Their budget cycles (loses big losses, takes big wins) — kill-switch may misfire on natural drawdowns
- Edge depends entirely on Elon Musk continuing to post on X

### Caveat for ANY non-crypto leader add
The 30-day shadow watch should be MANDATORY. Even v3_geo_6 might be regime-dependent — we caught them in a "win streak" week.

---

## Raw data location

All in `D:/claude/polybot/research/_raw/_v3_specialists/`:

- `resolved_markets_by_cat.json` — 5000 closed markets segmented
- `winners_by_cat.json` — 145+ candidates from per-market trade scrape (Strategy 1)
- `firehose_v2_candidates.json` — 11 candidates from active firehose (Strategy 2)
- `strat3_smaller_candidates.json` — 115 candidates from smaller markets (Strategy 3)
- `geo_culture_candidates.json` — 494 candidates from big-event markets (Strategy 4)
- `audit_summary.json` — clean-ROI summary of all 13 strat1 audits
- `discover_markets.py`, `find_winners.py`, `firehose_v2.py`, `strategy3_smaller.py`, `iran_geo_winners.py` — discovery scripts
- `audit_strat2.py`, `audit_strat3.py`, `audit_geo.py` — audit runners

Per-wallet audit dirs at `D:/claude/polybot/research/_raw/_high_roi_candidates/audit_v3_*/` (34 dirs, each with activity.json + summary.json + by_cid.json).

---

## Update to Knowledge Base

Add to `WALLET_ANALYSIS_KNOWLEDGE_BASE.md`:

> **2026-04-24 (3rd attempt): non-crypto-updown leader search returned NO new leader meeting strict >60% threshold.** 34 fresh candidates audited via 4 discovery strategies (per-market trade scraping, /trades firehose, smaller market specialists, big-event geo/Elon markets). All "high-ROI" headlines collapse under phantom-redeem correction (subtract REDEEMs that have no matching BUY in the 3000-event window). Best clean candidate is `0x90f13c4b` (Elon Musk tweet specialist) at +23.6% TRUE ROI on N=310. If non-crypto expansion is a priority, threshold should drop to 20-30% AND mandatory 30-day shadow watch should precede any live copy. Pure crypto-updown (late_grammar + gengar leaders) remains our only validated edge.

---

## Summary Table (best candidate per sector)

| Sector | Best wallet | TRUE clean ROI | N_res | Avg | Days | Meets >60%? | Notes |
|---|---|---|---|---|---|---|---|
| Politics | `0xd3ba9505` | -10.8% | 1498 | $20.22 | 1.5 | NO | Net loser despite high N |
| Sports | `0xd1553bc3` | -0.5% | 559 | $6.96 | 0 | NO | Hedge-heavy NBA scalper |
| Tech/AI | `0xa2ed440b` | **+59.6%** | 79 | $11.96 | **46 STALE** | NO | Elon specialist, inactive |
| Weather | (multiple) | -6% to -98% | 100s | $5-20 | 0-50 | NO | All collapse to negative |
| Geopolitics | `0x90f13c4b` | **+23.6%** | 310 | $18.87 | 0.3 | NO | **BEST CLEAN — Elon tracker** |
| Culture/Mentions | (subsumed) | n/a | - | - | - | NO | Same as geopolitics |
| Economics (FOMC/CPI) | (none with replicable size) | n/a | - | $30-80 | - | NO | All whale-tier |

**FINAL ANSWER: None of these sectors have a clean >60% directional candidate at our size tier.**

The next steps to find such a candidate would require either:
1. Multi-day firehose archiving to escape the 3000-event window bias
2. Direct on-chain settlement event scraping via Polygonscan paid API
3. Lower the threshold to 20-30% and accept a single Elon-tracker specialist (v3_geo_6) under 30-day shadow watch
